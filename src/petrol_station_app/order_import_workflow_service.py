from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable
from uuid import uuid4

from .business_day_repository import BusinessDayRepository
from .customer_metrics_service import CustomerMetricsService
from .station_write_service import begin_station_write
from .business_date_policy import assert_business_dates_writable
from .database import connect, now_text, begin_immediate
from .file_utils import relative_path
from .operation_log_repository import OperationLogRepository
from .report_batch_repository import ReportBatchRepository
from .revision_service import RevisionService
from .mutation_guard import require_saved_edit
from .refund_import_service import RefundImportService
from .store_line_identity import order_record_key, explicit_store_line_identity


REPORT_INVALIDATION_REASON = "报表来源已删除，原批次仅保留审计记录，必须重新生成。"


def records_from_frame(frame: Any) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    return json.loads(frame.to_json(orient="records", force_ascii=False, date_format="iso"))


class OrderConflictError(ValueError):
    """An order identity already exists with materially different content."""

    def __init__(self, conflicts: list[dict[str, Any]], impact: dict[str, Any] | None = None):
        self.conflicts = conflicts
        self.impact = impact or {
            "replacement_orders": len(conflicts),
            "business_dates": sorted({str(item.get("business_date") or "") for item in conflicts}),
            "report_batches_to_invalidate": 0,
        }
        first = conflicts[0]
        fields = "、".join(item["field"] for item in first["differences"][:5])
        super().__init__(
            f"{first['business_date']} 的 {first['order_type']} 订单 {first['order_no']} 与已保存内容冲突"
            + (f"（差异字段：{fields}）" if fields else "")
            + "；本次文件未导入。"
        )


class OrderImportWorkflowRepository:
    """Order-import write SQL. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def batch(self, batch_id: str, station_name: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT id, filename FROM order_import_batches WHERE id = ? AND station_name = ?",
            (batch_id, station_name),
        ).fetchone()

    def affected_business_days(self, batch_id: str, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT d.business_date, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.import_batch_id = ? AND d.station_name = ?
            GROUP BY d.business_date
            ORDER BY d.business_date
            """,
            (batch_id, station_name),
        ).fetchall()

    def batch_orders_for_day(self, batch_id: str, station_name: str, business_date: str) -> list[dict[str, Any]]:
        return [dict(row) for row in self.connection.execute(
            "SELECT r.* FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE r.import_batch_id=? AND d.station_name=? AND d.business_date=?",
            (batch_id, station_name, business_date))]

    def delete_orders(self, batch_id: str, station_name: str) -> None:
        self.connection.execute(
            """
            DELETE FROM order_records
            WHERE import_batch_id = ?
              AND business_day_id IN (SELECT id FROM business_days WHERE station_name = ?)
            """,
            (batch_id, station_name),
        )

    def refund_dependencies(self, batch_id: str, station_name: str) -> list[dict]:
        if not self.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='refund_events'").fetchone():
            return []
        return [dict(row) for row in self.connection.execute('''SELECT f.event_key,d.business_date
            FROM refund_events f JOIN order_records r ON r.id=f.original_order_record_id
            JOIN business_days d ON d.id=f.business_day_id
            WHERE r.import_batch_id=? AND d.station_name=?''',(batch_id,station_name))]

    def delete_batch(self, batch_id: str, station_name: str) -> None:
        self.connection.execute(
            "DELETE FROM order_import_batches WHERE id = ? AND station_name = ?",
            (batch_id, station_name),
        )

    def remaining_orders(self, station_name: str, business_dates: list[str]) -> dict[str, int]:
        if not business_dates:
            return {}
        placeholders = ",".join("?" for _ in business_dates)
        rows = self.connection.execute(
            f"""
            SELECT d.business_date, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND d.business_date IN ({placeholders})
            GROUP BY d.business_date
            """,
            (station_name, *business_dates),
        ).fetchall()
        return {str(row["business_date"]): int(row["count"]) for row in rows}

    def existing_file(self, station_name: str, file_hash: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT id FROM order_import_batches
            WHERE station_name = ? AND file_hash = ?
            ORDER BY created_at
            LIMIT 1
            """,
            (station_name, file_hash),
        ).fetchone()

    def persisted_business_days(self, batch_id: str, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT d.business_date, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.import_batch_id = ? AND d.station_name = ?
            GROUP BY d.business_date
            ORDER BY d.business_date
            """,
            (batch_id, station_name),
        ).fetchall()

    def orders_for_business_day(self, business_day_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT id, import_batch_id, order_type, order_no, payload_json
            FROM order_records
            WHERE business_day_id = ?
            """,
            (business_day_id,),
        ).fetchall()

    def report_batch_count(self, station_name: str, business_dates: list[str]) -> int:
        placeholders = ",".join("?" for _ in business_dates)
        return int(
            self.connection.execute(
                f"""
                SELECT COUNT(*) AS count
                FROM report_batches
                WHERE station_name = ? AND business_date IN ({placeholders}) AND status != 'invalidated'
                """,
                (station_name, *business_dates),
            ).fetchone()["count"]
        )

    def insert_batch(
        self,
        batch_id: str,
        filename: str,
        file_hash: str,
        station_name: str,
        stored_path: str,
        created_at: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO order_import_batches(id, filename, file_hash, station_name, stored_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (batch_id, filename, file_hash, station_name, stored_path, created_at),
        )

    def insert_orders(self, records: list[tuple[Any, ...]]) -> int:
        cursor = self.connection.executemany(
            """
            INSERT OR IGNORE INTO order_records(
                business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )
        return int(cursor.rowcount)

    def replace_order(
        self, import_batch_id: str, payload: dict[str, Any], created_at: str, order_id: int
    ) -> None:
        self.connection.execute(
            """
            UPDATE order_records
            SET import_batch_id = ?, payment_time = ?, payload_json = ?, created_at = ?
            WHERE id = ?
            """,
            (
                import_batch_id,
                str(payload.get("支付时间", "")),
                json.dumps(payload, ensure_ascii=False),
                created_at,
                order_id,
            ),
        )


class OrderImportWorkflowService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.customer_metrics = CustomerMetricsService(self.connection_factory, self.now)
        self.revisions = RevisionService(self.connection_factory, self.now)

    def delete(self, batch_id: str, station_name: str, reason: str = "",
               expected_revisions: dict[str, int] | None = None) -> dict[str, Any] | None:
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            repository = OrderImportWorkflowRepository(connection)
            batch = repository.batch(batch_id, station_name)
            if batch is None:
                return None

            affected = repository.affected_business_days(batch_id, station_name)
            business_dates = [str(row["business_date"]) for row in affected]
            dependencies = repository.refund_dependencies(batch_id, station_name)
            assert_business_dates_writable(connection, station_name, business_dates + [r['business_date'] for r in dependencies])
            if dependencies:
                raise ValueError('原订单已关联实际退款事件，必须保留原消费事实，不能删除该批次。')
            for business_date in business_dates:
                before = repository.batch_orders_for_day(batch_id, station_name, business_date)
                require_saved_edit(connection, self.revisions, station_name, business_date, "orders",
                    (expected_revisions or {}).get(business_date), reason, before)
                revision = self.revisions.bump_in_connection(connection, station_name, business_date, "orders")
                self.revisions.append_fact_in_connection(connection, station_name, business_date,
                    "orders", "current", "deleted", {"before": before, "after": None},
                    source_id=batch_id, reason=reason, revision=revision)
            repository.delete_orders(batch_id, station_name)
            repository.delete_batch(batch_id, station_name)
            remaining_by_date = repository.remaining_orders(station_name, business_dates)
            self.customer_metrics.refresh_in_connection(connection, station_name, business_dates)
            invalidation = ReportBatchRepository(connection).invalidate_for_business_days(
                station_name,
                business_dates,
                REPORT_INVALIDATION_REASON,
                self.now(),
            )

            days = [
                {
                    "business_date": str(row["business_date"]),
                    "deleted_orders": int(row["count"]),
                    "remaining_orders": remaining_by_date.get(str(row["business_date"]), 0),
                }
                for row in affected
            ]
            deleted_orders = sum(item["deleted_orders"] for item in days)
            dates_text = "、".join(item["business_date"] for item in days) or "无"
            operation_logs = OperationLogRepository(connection)
            if invalidation["batches"]:
                operation_logs.add(
                    "business_day_reports_invalidated",
                    f"{'、'.join(business_dates)} 随来源删除逻辑失效 {invalidation['batches']} 个报表批次，"
                    f"保留 {invalidation['preserved_files']} 个文件登记",
                    "warning",
                    self.now(),
                )
            operation_logs.add(
                "orders_import_deleted",
                f"删除上传批次：{batch['filename']}，移除 {deleted_orders} 条订单，涉及业务日 {dates_text}，"
                f"清理 {invalidation['batches']} 个报表批次",
                "warning",
                self.now(),
            )
        return {
            "batch_id": str(batch["id"]),
            "filename": str(batch["filename"]),
            "deleted_orders": deleted_orders,
            "business_dates": days,
            "remaining_days": [item["business_date"] for item in days if item["remaining_orders"] > 0],
            "reports_invalidated": invalidation["batches"],
            "report_files_removed": 0,
        }

    @staticmethod
    def _differences(previous: dict[str, Any], incoming: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {"field": field, "existing": previous.get(field), "incoming": incoming.get(field)}
            for field in sorted(set(previous) | set(incoming))
            if previous.get(field) != incoming.get(field)
        ]

    def record(
        self,
        filename: str,
        file_hash: str,
        stored_path: Any,
        business_workbooks: dict[str, Any],
        station_name: str,
        *,
        replace_conflicts: bool = False,
        replacement_reason: str = "",
        excluded_rows: list[dict[str, Any]] | None = None,
        require_active_station: bool = False,
        expected_revisions: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        import_batch_id = f"import_{file_hash[:16]}_{uuid4().hex[:8]}"
        created_at = self.now()
        results: list[dict[str, Any]] = []
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            if require_active_station:
                begin_station_write(connection, station_name)
            repository = OrderImportWorkflowRepository(connection)
            existing = repository.existing_file(station_name, file_hash)
            operation_logs = OperationLogRepository(connection)
            if existing:
                for persisted_day in repository.persisted_business_days(str(existing["id"]), station_name):
                    results.append(
                        {
                            "business_date": str(persisted_day["business_date"]),
                            "inserted_orders": 0,
                            "duplicate_orders": int(persisted_day["count"]),
                            "import_batch_id": str(existing["id"]),
                            "file_duplicate": True,
                        }
                    )
                return results

            prepared: dict[str, list[tuple[Any, ...]]] = {}
            replacements: dict[str, list[dict[str, Any]]] = {}
            conflicts: list[dict[str, Any]] = []
            duplicate_counts: dict[str, int] = {}
            existing_values: dict[str, list[dict[str, Any]]] = {}
            refund_sources: list[tuple[str, str, str, dict[str, Any]]] = []
            for business_date, workbook in sorted(business_workbooks.items()):
                day_id = BusinessDayRepository(connection).ensure_day(station_name, business_date, created_at)
                existing_by_key = {
                    (str(row["order_type"]), order_record_key("store", json.loads(str(row["payload_json"])))
                     if row["order_type"] == "store" else str(row["order_no"])): {
                        "id": int(row["id"]),
                        "import_batch_id": str(row["import_batch_id"]),
                        "payload": json.loads(str(row["payload_json"])),
                    }
                    for row in repository.orders_for_business_day(day_id)
                }
                existing_values[business_date] = list(existing_by_key.values())
                duplicate_counts[business_date] = 0
                incoming_by_key: dict[tuple[str, str], dict[str, Any]] = {}
                records: list[tuple[Any, ...]] = []
                day_replacements: list[dict[str, Any]] = []
                for order_type, frame in (
                    ("fuel", workbook.fuel),
                    ("recharge", workbook.recharge),
                    ("store", workbook.store),
                ):
                    for payload in records_from_frame(frame):
                        source_order_no = str(payload.get("订单号", "")).strip()
                        order_no = order_record_key(order_type, payload)
                        if not order_no:
                            continue
                        key = (order_type, order_no)
                        incoming_previous = incoming_by_key.get(key)
                        if incoming_previous is not None:
                            ambiguous_item = order_type == "store" and not explicit_store_line_identity(payload)
                            if incoming_previous != payload or ambiguous_item:
                                conflicts.append(
                                    {
                                        "business_date": business_date,
                                        "order_type": order_type,
                                        "order_no": source_order_no,
                                        "differences": self._differences(incoming_previous, payload) or [
                                            {"field": "商品行身份", "before": "缺少唯一来源行号",
                                             "after": "同一商品身份重复，需核对源明细行"}],
                                        "source": "same_file",
                                    }
                                )
                            continue
                        incoming_by_key[key] = payload
                        persisted = existing_by_key.get(key)
                        previous = persisted["payload"] if persisted is not None else None
                        if str(payload.get("订单状态") or "").strip() in {"已退款", "部分退款", "已部分退款", "退款成功"}:
                            refund_sources.append((business_date, order_type, order_no, payload))
                        if RefundImportService(connection, self.now).consume(station_name, business_date,
                            order_type, order_no, payload, previous=previous,
                            original_record_id=persisted["id"] if persisted else None,
                            source=filename, source_signature=file_hash):
                            duplicate_counts[business_date] += 1
                            continue
                        if previous is not None and previous != payload:
                            conflicts.append(
                                {
                                    "business_date": business_date,
                                    "order_type": order_type,
                                    "order_no": source_order_no,
                                    "differences": self._differences(previous, payload),
                                    "source": "saved",
                                }
                            )
                            day_replacements.append(
                                {
                                    "id": persisted["id"],
                                    "old_import_batch_id": persisted["import_batch_id"],
                                    "record_key": order_no,
                                    "order_type": order_type,
                                    "order_no": source_order_no,
                                    "before": previous,
                                    "after": payload,
                                }
                            )
                            continue
                        if previous is not None:
                            duplicate_counts[business_date] += 1
                            continue
                        records.append(
                            (
                                day_id,
                                import_batch_id,
                                order_type,
                                order_no,
                                str(payload.get("支付时间", "")),
                                json.dumps(payload, ensure_ascii=False),
                                created_at,
                            )
                        )
                prepared[business_date] = records
                replacements[business_date] = day_replacements

            if conflicts:
                dates = sorted({str(item["business_date"]) for item in conflicts})
                impact = {
                    "replacement_orders": len(conflicts),
                    "business_dates": dates,
                    "report_batches_to_invalidate": repository.report_batch_count(station_name, dates),
                    "replacement_allowed": not any(item["source"] == "same_file" for item in conflicts),
                }
                if not replace_conflicts or any(item["source"] == "same_file" for item in conflicts):
                    raise OrderConflictError(conflicts, impact)
                if not replacement_reason.strip():
                    raise ValueError("受控替换必须填写替换原因。")

            modified_dates = [day for day in prepared if prepared[day] or replacements[day]]
            # Purely repeated facts remain idempotent even on locked dates.
            assert_business_dates_writable(connection, station_name, modified_dates)
            for modified_date in modified_dates:
                if existing_values[modified_date]:
                    require_saved_edit(connection, self.revisions, station_name, modified_date, "orders",
                        (expected_revisions or {}).get(modified_date), replacement_reason, existing_values[modified_date])
            repository.insert_batch(
                import_batch_id,
                filename,
                file_hash,
                station_name,
                relative_path(stored_path),
                created_at,
            )
            if excluded_rows:
                for business_date in sorted(business_workbooks):
                    self.revisions.append_fact_in_connection(
                        connection,
                        station_name,
                        business_date,
                        "order_import",
                        import_batch_id,
                        "rows_excluded",
                        {
                            "filename": filename,
                            "rows": excluded_rows,
                            "excluded_row_count": len(excluded_rows),
                        },
                        source_id=import_batch_id,
                        reason="用户确认排除已展示的异常订单行",
                    )
            for business_date, records in prepared.items():
                inserted = repository.insert_orders(records)
                revision = self.revisions.bump_in_connection(connection, station_name, business_date, "orders") if business_date in modified_dates else self.revisions.object_revision_in_connection(connection, station_name, business_date, "orders")
                if inserted and existing_values[business_date]:
                    self.revisions.append_fact_in_connection(connection, station_name, business_date,
                        "orders", "current", "augmented",
                        {"before": [item["payload"] for item in existing_values[business_date]],
                         "after": [item["payload"] for item in existing_values[business_date]] +
                                  [json.loads(item[5]) for item in records]},
                        source_id=import_batch_id, reason=replacement_reason, revision=revision)
                replaced = 0
                for replacement in replacements[business_date]:
                    repository.replace_order(
                        import_batch_id, replacement["after"], created_at, replacement["id"]
                    )
                    self.revisions.append_fact_in_connection(
                        connection,
                        station_name,
                        business_date,
                        "order",
                        f'{replacement["order_type"]}:{replacement["record_key"]}',
                        "replaced",
                        {
                            "before": replacement["before"],
                            "after": replacement["after"],
                            "old_import_batch_id": replacement["old_import_batch_id"],
                        },
                        source_id=import_batch_id,
                        reason=replacement_reason,
                        revision=revision,
                    )
                    replaced += 1
                results.append(
                    {
                        "business_date": business_date,
                        "inserted_orders": inserted,
                        "duplicate_orders": duplicate_counts[business_date] + len(records) - inserted,
                        "revision": revision,
                        "replaced_orders": replaced,
                        "excluded_rows": len(excluded_rows or []),
                        "import_batch_id": import_batch_id,
                        "file_duplicate": False,
                    }
                )
            for refund_date, refund_type, refund_no, refund_payload in refund_sources:
                RefundImportService(connection, self.now).consume(station_name, refund_date,
                    refund_type, refund_no, refund_payload, source=filename, source_signature=file_hash)
            self.customer_metrics.refresh_in_connection(connection, station_name, list(business_workbooks))
            replacement_total = sum(int(item.get("replaced_orders", 0)) for item in results)
            action = "orders_import_replaced" if replacement_total else "orders_imported"
            detail = f"订单导入完成：{filename}，覆盖 {len(results)} 个业务日"
            if replacement_total:
                detail += f"，受控替换 {replacement_total} 条；原因：{replacement_reason.strip()}"
            if excluded_rows:
                detail += f"，用户确认排除异常行 {len(excluded_rows)} 行"
            operation_logs.add(action, detail, "warning" if replacement_total else "info", self.now())
        return results
