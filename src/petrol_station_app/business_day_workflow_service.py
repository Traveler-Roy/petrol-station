from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any, Callable

from .business_day_repository import BusinessDayRepository
from .business_days import business_date_for
from .customer_metrics_service import CustomerMetricsService
from .business_date_policy import assert_business_dates_writable
from .database import connect, now_text, begin_immediate
from .file_utils import business_date_text
from .operation_log_repository import OperationLogRepository
from .revision_service import RevisionService
from .mutation_guard import require_saved_edit


class BusinessDayWorkflowRepository:
    """Business-day workflow SQL. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def day_id_with_orders(self, station_name: str, business_date: str) -> int | None:
        row = self.connection.execute(
            """
            SELECT d.id
            FROM business_days d
            WHERE d.station_name = ? AND d.business_date = ?
              AND EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
            """,
            (station_name, business_date),
        ).fetchone()
        return int(row["id"]) if row else None

    def has_shift_report(self, business_day_id: int) -> bool:
        return self.connection.execute(
            "SELECT 1 FROM shift_report_imports WHERE business_day_id = ?",
            (business_day_id,),
        ).fetchone() is not None

    def mark_shift_report_skipped(self, business_day_id: int, updated_at: str) -> None:
        self.connection.execute(
            "UPDATE business_days SET shift_report_mode = 'skipped', updated_at = ? WHERE id = ?",
            (updated_at, business_day_id),
        )

    def day_state(self, business_day_id: int) -> dict[str, Any]:
        return dict(self.connection.execute("SELECT status, shift_report_mode FROM business_days WHERE id=?",
            (business_day_id,)).fetchone())

    def order_rows(self, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT r.id, r.import_batch_id, r.order_type, r.order_no, r.payment_time,
                   d.business_date AS current_date, b.filename AS import_filename
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            JOIN order_import_batches b ON b.id = r.import_batch_id
            WHERE d.station_name = ?
            ORDER BY r.import_batch_id, r.id
            """,
            (station_name,),
        ).fetchall()

    def move_order(self, order_id: int, business_day_id: int) -> None:
        self.connection.execute(
            "UPDATE order_records SET business_day_id = ? WHERE id = ?",
            (business_day_id, order_id),
        )

    def non_order_data(self, station_name: str, business_dates: list[str]) -> dict[str, dict[str, int]]:
        tables = {
            "shift_sessions": "shift_sessions s",
            "shift_report_imports": "shift_report_imports s",
            "manual_supplements": "manual_supplements s",
            "customer_references": "customer_references s",
        }
        data: dict[str, dict[str, int]] = {name: {} for name in tables}
        if not business_dates:
            data["report_batches"] = {}
            return data
        placeholders = ",".join("?" for _ in business_dates)
        for name, table in tables.items():
            rows = self.connection.execute(
                f"""
                SELECT d.business_date, COUNT(*) AS count
                FROM {table}
                JOIN business_days d ON d.id = s.business_day_id
                WHERE d.station_name = ? AND d.business_date IN ({placeholders})
                GROUP BY d.business_date
                """,
                (station_name, *business_dates),
            ).fetchall()
            data[name] = {str(row["business_date"]): int(row["count"]) for row in rows}
        report_rows = self.connection.execute(
            f"""
            SELECT business_date, COUNT(*) AS count
            FROM report_batches
            WHERE station_name = ? AND business_date IN ({placeholders})
            GROUP BY business_date
            """,
            (station_name, *business_dates),
        ).fetchall()
        data["report_batches"] = {str(row["business_date"]): int(row["count"]) for row in report_rows}
        return data


class BusinessDayWorkflowService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.customer_metrics = CustomerMetricsService(self.connection_factory, self.now)
        self.revisions = RevisionService(self.connection_factory, self.now)

    def skip_shift_report(self, station_name: str, business_date: str,
                          reason: str = "", expected_revision: int | None = None) -> dict[str, str]:
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            repository = BusinessDayWorkflowRepository(connection)
            business_day_id = repository.day_id_with_orders(station_name, business_date)
            if business_day_id is None:
                raise ValueError("该业务日没有可用订单数据，不能跳过班报。")
            if repository.has_shift_report(business_day_id):
                raise ValueError("该业务日已导入综合班报，无需跳过。")
            assert_business_dates_writable(connection, station_name, [business_date])
            before = repository.day_state(business_day_id)
            require_saved_edit(connection, self.revisions, station_name, business_date,
                "shift_report", expected_revision, reason, before)
            repository.mark_shift_report_skipped(business_day_id, self.now())
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, "shift_report")
            self.revisions.append_fact_in_connection(connection, station_name, business_date,
                "shift_report", "current", "skipped",
                {"before": before, "after": {**before, "shift_report_mode": "skipped"}},
                source_id=str(business_day_id), reason=reason, revision=revision)
            OperationLogRepository(connection).add(
                "shift_report_skipped",
                f"{business_date} 确认暂不上传综合班报，报表将仅使用订单数据。",
                "warning",
                self.now(),
            )
        return {"business_date": business_date, "shift_report_mode": "skipped"}

    def rebuild_order_business_days(self, station_name: str, boundary: str,
                                    reason: str = "", expected_revisions: dict[str, int] | None = None,
                                    preview: bool = False) -> dict[str, Any]:
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            repository = BusinessDayWorkflowRepository(connection)
            batches: dict[str, list[sqlite3.Row]] = {}
            for row in repository.order_rows(station_name):
                batches.setdefault(str(row["import_batch_id"]), []).append(row)

            plans: list[dict[str, Any]] = []
            target_keys: dict[tuple[str, str, str], list[int]] = {}
            for batch_rows in batches.values():
                counts = Counter(business_date_for(str(row["payment_time"]), boundary) for row in batch_rows)
                highest = max(counts.values())
                winners = sorted(value for value, count in counts.items() if count == highest)
                if len(winners) != 1:
                    filename = str(batch_rows[0]["import_filename"])
                    choices = "、".join(f"{value}（{counts[value]} 条）" for value in winners)
                    raise ValueError(
                        f"文件“{filename}”的候选业务日数量并列：{choices}。"
                        "为防止归错，本次未做任何修改；请删除该来源文件后重新上传并选择业务日。"
                    )
                target_date = winners[0]
                for row in batch_rows:
                    plan = {
                        "id": int(row["id"]),
                        "from": str(row["current_date"]),
                        "to": target_date,
                        "order_type": str(row["order_type"]),
                        "order_no": str(row["order_no"]),
                    }
                    plans.append(plan)
                    target_keys.setdefault((target_date, plan["order_type"], plan["order_no"]), []).append(plan["id"])

            collisions = [key for key, ids in target_keys.items() if len(ids) > 1]
            if collisions:
                date_text, order_type, order_no = collisions[0]
                raise ValueError(
                    f"重算会在 {date_text} 产生重复订单（{order_type}：{order_no}），未做任何修改。"
                )

            moved = [plan for plan in plans if plan["from"] != plan["to"]]
            affected_dates = sorted({value for plan in moved for value in (plan["from"], plan["to"])})
            if preview:
                return {"station_name": station_name, "boundary": boundary,
                    "affected_dates": affected_dates, "moved_orders": len(moved),
                    "expected_revisions": {day: self.revisions.object_revision_in_connection(
                        connection, station_name, day, "orders") for day in affected_dates}}
            assert_business_dates_writable(connection, station_name, affected_dates)
            for affected_date in affected_dates:
                require_saved_edit(connection, self.revisions, station_name, affected_date, "orders",
                    (expected_revisions or {}).get(affected_date), reason,
                    [plan for plan in moved if affected_date in (plan["from"], plan["to"])])
            moves: dict[tuple[str, str], int] = {}
            for plan in moved:
                key = (plan["from"], plan["to"])
                moves[key] = moves.get(key, 0) + 1

            day_ids = {
                business_date: BusinessDayRepository(connection).ensure_day(station_name, business_date, self.now())
                for business_date in {plan["to"] for plan in plans}
            }
            for plan in moved:
                repository.move_order(plan["id"], day_ids[plan["to"]])

            for affected_date in affected_dates:
                revision = self.revisions.bump_in_connection(connection, station_name, affected_date, "orders")
                self.revisions.append_fact_in_connection(connection, station_name, affected_date,
                    "orders", "current", "reassigned",
                    {"moves": [plan for plan in moved if affected_date in (plan["from"], plan["to"])], "boundary": boundary},
                    source_id="business-day-rebuild", reason=reason, revision=revision)
            non_order_data = repository.non_order_data(station_name, affected_dates)
            if affected_dates:
                self.customer_metrics.refresh_in_connection(connection, station_name, affected_dates)
            warnings = [
                "本次重算只调整订单明细；班次交接、综合班报、手工补录、客户参考表和已生成报表不会自动迁移。请逐日核对相关数据。"
            ]
            remaining_count = sum(sum(counts.values()) for counts in non_order_data.values())
            if remaining_count:
                warnings.append(f"受影响业务日仍保留 {remaining_count} 条非订单数据，已在 non_order_data 中列出。")
            OperationLogRepository(connection).add(
                "order_business_days_rebuilt",
                f"按 {boundary} 重算订单业务日：移动 {len(moved)} 条，未变 {len(plans) - len(moved)} 条。",
                "warning",
                self.now(),
            )
        return {
            "station_name": station_name,
            "boundary": boundary,
            "moved_orders": len(moved),
            "unchanged_orders": len(plans) - len(moved),
            "affected_dates": affected_dates,
            "moves": [
                {"from": source, "to": target, "orders": count}
                for (source, target), count in sorted(moves.items())
            ],
            "non_order_data": non_order_data,
            "warnings": warnings,
        }
