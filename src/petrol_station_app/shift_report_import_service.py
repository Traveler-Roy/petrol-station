from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .business_day_repository import BusinessDayRepository
from .station_write_service import begin_station_write
from .business_date_policy import assert_business_dates_writable
from .database import connect, now_text, begin_immediate
from .file_utils import business_date_text, relative_path
from .operation_log_repository import OperationLogRepository
from .report_batch_repository import ReportBatchRepository
from .revision_service import RevisionService, RevisionConflictError
from .import_revision_repository import ImportRevisionRepository
from .import_mutation_service import validate_import_mutation, validate_import_deletion, ImportRevisionConflictError
from .shift_report_query_service import shift_report_from_row
from .source_deletion_cleanup import clear_sourceless_days


class ShiftReportImportRepository:
    """Shift-report import SQL. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def duplicate(self, station_name: str, file_hash: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT r.id, d.business_date
            FROM shift_report_imports r
            LEFT JOIN business_days d ON d.id = r.business_day_id
            WHERE r.station_name = ? AND r.file_hash = ?
            ORDER BY r.created_at
            LIMIT 1
            """,
            (station_name, file_hash),
        ).fetchone()

    def current_for_day(self, business_day_id: int) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM shift_report_imports WHERE business_day_id = ?", (business_day_id,)
        ).fetchone()

    def find_for_delete(self, import_id: str, station_name: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT r.*, d.business_date, d.status AS business_day_status, d.shift_report_mode
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.id = ? AND r.station_name = ?
            """,
            (import_id, station_name),
        ).fetchone()

    def find_for_confirmation(self, business_date: str, station_name: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT r.*, d.business_date, d.status AS business_day_status, d.shift_report_mode
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.business_date = ? AND d.station_name = ? AND r.station_name = ?
            """,
            (business_date, station_name, station_name),
        ).fetchone()

    def delete(self, import_id: str) -> None:
        self.connection.execute("DELETE FROM shift_report_imports WHERE id = ?", (import_id,))

    def insert(self, values: tuple[Any, ...]) -> None:
        self.connection.execute(
            """
            INSERT INTO shift_report_imports(
                id, business_day_id, station_name, filename, file_hash, stored_path,
                shift_label, shift_date, shift_start, shift_end, report_station_name,
                gun_payload_json, oil_payload_json, tank_payload_json, finance_payload_json,
                warnings_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )

    def mark_available(self, business_day_id: int, current: str) -> None:
        self.connection.execute(
            """
            UPDATE business_days
            SET shift_report_mode = 'available', status = 'open', updated_at = ?
            WHERE id = ?
            """,
            (current, business_day_id),
        )

    def mark_pending(self, station_name: str, business_date: str, current: str) -> None:
        self.connection.execute(
            """
            UPDATE business_days
            SET shift_report_mode = 'pending', status = 'open', updated_at = ?
            WHERE station_name = ? AND business_date = ?
            """,
            (current, station_name, business_date),
        )

    def mark_confirmed(self, business_day_id: int, current: str) -> None:
        self.connection.execute(
            """
            UPDATE business_days
            SET status = 'confirmed', shift_report_mode = 'available', updated_at = ?
            WHERE id = ?
            """,
            (current, business_day_id),
        )

    def invalidate_reports(self, station_name: str, business_date: str) -> None:
        self.connection.execute(
            """
            UPDATE report_batches
            SET needs_regeneration = 1
            WHERE station_name = ? AND business_date = ? AND needs_regeneration = 0
            """,
            (station_name, business_date),
        )

class ShiftReportImportService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.revisions = RevisionService(self.connection_factory, self.now)

    def record(
        self,
        filename: str,
        file_hash: str,
        stored_path: Path,
        report: Any,
        business_date: str | None,
        station_name: str,
        require_active_station: bool = False,
        expected_replacement_revision: str | None = None,
        replacement_reason: str = '',
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date or report.shift_date)
        created_at = self.now()
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            if require_active_station:
                begin_station_write(connection, station_name)
            repository = ShiftReportImportRepository(connection)
            duplicate = repository.duplicate(station_name, file_hash)
            if duplicate:
                effective_date = str(duplicate["business_date"] or business_date)
                return {
                    "import_id": str(duplicate["id"]),
                    "business_date": effective_date,
                    "shift_date": report.shift_date,
                    "gun_count": len(report.guns),
                    "file_duplicate": True,
                    "replaced": False,
                    "warnings": list(report.warnings),
                }

            assert_business_dates_writable(connection, station_name, [business_date], allow_initial=not require_active_station)
            business_day_id = BusinessDayRepository(connection).ensure_day(station_name, business_date, created_at)
            replaced = repository.current_for_day(business_day_id)
            if replaced:
                snapshot=ImportRevisionRepository(connection).snapshot(replaced['id'],station_name,'shift_report')
                replacement_reason=validate_import_mutation(snapshot,expected_replacement_revision,replacement_reason)
                self.revisions.append_fact_in_connection(
                    connection,
                    station_name,
                    business_date,
                    "shift_report",
                    "current",
                    "superseded",
                    {'before':shift_report_from_row(replaced,business_date),
                     'after':{'filename':filename,'file_hash':file_hash,'guns':report.guns,'oils':report.oils,
                         'tanks':report.tanks,'finance':report.finance},'source_revision':expected_replacement_revision},
                    source_id=str(replaced["id"]),
                    reason=replacement_reason,
                )
                repository.delete(str(replaced["id"]))
            elif expected_replacement_revision is not None:
                raise ImportRevisionConflictError(None)

            import_id = f"shiftreport_{file_hash[:16]}_{uuid4().hex[:8]}"
            stored_relative_path = relative_path(stored_path)
            repository.insert(
                (
                    import_id,
                    business_day_id,
                    station_name,
                    filename,
                    file_hash,
                    stored_relative_path,
                    report.shift_label,
                    report.shift_date,
                    report.shift_start,
                    report.shift_end,
                    report.station_name,
                    json.dumps({"guns": report.guns, "total": report.gun_total}, ensure_ascii=False),
                    json.dumps({"oils": report.oils, "total": report.oil_total}, ensure_ascii=False),
                    json.dumps({"tanks": report.tanks, "total": report.tank_total}, ensure_ascii=False),
                    json.dumps({"rows": report.finance, "total": report.finance_total}, ensure_ascii=False),
                    json.dumps(list(report.warnings), ensure_ascii=False),
                    created_at,
                )
            )
            repository.mark_available(business_day_id, created_at)
            self.revisions.bump_in_connection(connection, station_name, business_date, 'shift_report_confirmation')
            repository.invalidate_reports(station_name, business_date)
            self.revisions.append_fact_in_connection(
                connection,
                station_name,
                business_date,
                "shift_report",
                "current",
                "replacement_imported" if replaced else "imported",
                {
                    "filename": filename,
                    "file_hash": file_hash,
                    "stored_path": stored_relative_path,
                    "shift_date": report.shift_date,
                    "shift_label": report.shift_label,
                    "guns": report.guns,
                    "gun_total": report.gun_total,
                    "oils": report.oils,
                    "oil_total": report.oil_total,
                    "tanks": report.tanks,
                    "tank_total": report.tank_total,
                    "finance": report.finance,
                    "finance_total": report.finance_total,
                    "warnings": list(report.warnings),
                },
                source_id=import_id,
                reason=replacement_reason,
            )
            if replaced:
                OperationLogRepository(connection).add(
                    "shift_report_import_replaced",
                    f"{business_date} 综合班报表重传替换：{replaced['filename']} → {filename}",
                    "warning",
                    self.now(),
                )
            else:
                OperationLogRepository(connection).add(
                    "shift_report_imported", f"{business_date} 导入综合班报表：{filename}", "info", self.now()
                )
        return {
            "import_id": import_id,
            "business_date": business_date,
            "shift_date": report.shift_date,
            "gun_count": len(report.guns),
            "file_duplicate": False,
            "replaced": bool(replaced),
            "warnings": list(report.warnings),
        }

    def delete(self, import_id: str, station_name: str, *, expected_revision: str | None = None, reason: str = '') -> dict[str, Any] | None:
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            repository = ShiftReportImportRepository(connection)
            row = repository.find_for_delete(import_id, station_name)
            if row is None:
                return None

            business_date = str(row["business_date"])
            assert_business_dates_writable(connection, station_name, [business_date])
            snapshot = ImportRevisionRepository(connection).snapshot(import_id, station_name, 'shift_report')
            reason = validate_import_deletion(snapshot, expected_revision, reason)
            self.revisions.append_fact_in_connection(
                connection,
                station_name,
                business_date,
                "shift_report",
                "current",
                "deleted",
                {'before': snapshot['source'], 'after': None, 'source_revision': expected_revision},
                source_id=str(row["id"]),
                reason=reason,
            )
            current = self.now()
            repository.delete(str(row["id"]))
            repository.mark_pending(station_name, business_date, current)
            self.revisions.bump_in_connection(connection, station_name, business_date, 'shift_report_confirmation')
            cleared_days = clear_sourceless_days(connection, station_name, [business_date], self.revisions, reason)
            invalidation = ReportBatchRepository(connection).invalidate_for_business_days(
                station_name,
                [business_date],
                "报表来源已删除，原批次仅保留审计记录，必须重新生成。",
                current,
            )
            operation_logs = OperationLogRepository(connection)
            if invalidation["batches"]:
                operation_logs.add(
                    "business_day_reports_invalidated",
                    f"{business_date} 随来源删除逻辑失效 {invalidation['batches']} 个报表批次，"
                    f"保留 {invalidation['preserved_files']} 个文件登记",
                    "warning",
                    self.now(),
                )
            operation_logs.add(
                "shift_report_import_deleted",
                f"删除综合班报表：{row['filename']}（业务日 {business_date}），"
                f"清理 {invalidation['batches']} 个报表批次",
                "warning",
                self.now(),
            )
        return {
            "import_id": str(row["id"]),
            "filename": str(row["filename"]),
            "business_date": business_date,
            "reports_invalidated": invalidation["batches"],
            "report_files_removed": 0,
            "cleared_business_dates": cleared_days,
        }

    def confirm(
        self, business_date: str, confirmed_by: str, station_name: str, *, expected_revision: int | None = None, reason: str = ''
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        current = self.now()
        confirmer = str(confirmed_by).strip()
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            repository = ShiftReportImportRepository(connection)
            source_row = repository.find_for_confirmation(business_date, station_name)
            if source_row is None:
                raise ValueError("该业务日尚未导入综合班报表，无法确认班报。")

            assert_business_dates_writable(connection, station_name, [business_date])
            reason = str(reason or '').strip()
            if not reason or len(reason) > 500:
                raise ValueError('确认班报必须填写原因，且不超过500字。')
            revision = self.revisions.object_revision_in_connection(connection, station_name, business_date, 'shift_report_confirmation')
            if type(expected_revision) is not int or expected_revision < 0:
                raise ValueError('确认班报必须提供当前修订号。')
            if expected_revision != revision:
                raise RevisionConflictError('班报来源或确认状态已被其他窗口修改，请刷新；保留你的未保存内容。',
                    current_revision=revision, current_value={'business_date':business_date,'source_id':source_row['id']})
            report = shift_report_from_row(source_row, business_date)
            repository.mark_confirmed(int(source_row["business_day_id"]), current)
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, 'shift_report_confirmation')
            report['confirmation_revision'] = revision
            self.revisions.append_fact_in_connection(
                connection,
                station_name,
                business_date,
                "shift_report",
                "confirmation",
                "confirmed",
                {
                    "confirmed_by": confirmer,
                    "confirmed_at": current,
                    "source_id": report["id"],
                    "source_hash": report["file_hash"],
                    "before": {'status':source_row['business_day_status'], 'shift_report_mode':source_row['shift_report_mode']},
                    "after": {'status':'confirmed', 'shift_report_mode':'available'},
                },
                source_id=report["id"],
                actor=confirmer,
                reason=reason,
                revision=revision,
            )
            OperationLogRepository(connection).add(
                "shift_report_confirmed",
                f"{business_date} 班报已确认" + (f"（确认人：{confirmer}）" if confirmer else ""),
                "info",
                self.now(),
            )
        return {
            "business_date": business_date,
            "business_day_status": "confirmed",
            "confirmed_by": confirmer,
            "confirmed_at": current,
            "shift_report": report,
            "confirmation_revision": revision,
        }
