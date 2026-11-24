from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Callable

from .database import begin_immediate, connect, now_text
from .file_identity import file_identity
from .file_utils import business_date_text, relative_path
from .operation_log_repository import OperationLogRepository
from .report_batch_repository import ReportBatchRepository


class ReportSourceChangedError(ValueError):
    """The persisted report source changed while a generation was in progress."""


class ReportBatchWorkflowService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    @staticmethod
    def _configuration_lookup_time(created_at: str) -> str:
        """Include auto-created versions from the same wall-clock second."""
        return created_at if "." in created_at else f"{created_at}.999999"

    def record(
        self, business_date: str, reports: dict[str, Path], station_name: str, report_basis: str,
        *, report_mode: str = 'legacy_unverified'
    ) -> int:
        business_date = business_date_text(business_date)
        created_at = self.now()
        first_path = next(iter(reports.values()))
        batch_key = f"business-day:{business_date}:{first_path.parent.name}"
        with self.connection_factory() as connection:
            repository = ReportBatchRepository(connection)
            config_version_id = repository.effective_config_version_id(
                station_name, self._configuration_lookup_time(created_at)
            )
            batch_id = repository.create_batch(
                (
                    batch_key,
                    f"业务日订单-{business_date}",
                    business_date,
                    station_name,
                    report_basis,
                    repository.lifecycle_revision(),
                    relative_path(first_path.parent),
                    created_at,
                ),
                status="valid",
                completed_at=created_at,
                station_config_version_id=config_version_id,
                report_mode=report_mode,
            )
            repository.add_files(
                batch_id,
                [
                    (batch_id, report_type, path.name, relative_path(path), *file_identity(path), created_at)
                    for report_type, path in reports.items()
                ],
            )
            OperationLogRepository(connection).add(
                "business_day_reports_generated", f"{business_date} 业务日报表已归档", "info", self.now()
            )
        return batch_id

    def begin(
        self,
        business_date: str,
        station_name: str,
        report_basis: str,
        staging_dir: Path,
        expected_source_revision: int,
        station_config_version_id: int | None = None,
        report_mode: str = 'legacy_unverified',
    ) -> int:
        """Create a generating batch for the configuration snapshot supplied by caller.

        The report application resolves settings before assembling report input.
        Re-querying the effective version here could cross a scheduled
        effective-time boundary and bind output to rules it did not use.
        """
        business_date = business_date_text(business_date)
        created_at = self.now()
        with self.connection_factory() as connection:
            begin_immediate(connection)
            repository = ReportBatchRepository(connection)
            current_revision = repository.lifecycle_revision()
            if current_revision != int(expected_source_revision):
                raise ReportSourceChangedError("报表来源在读取期间已发生变化，请重新核对后生成。")
            return repository.create_batch(
                (
                    f"business-day:{business_date}:{staging_dir.name}",
                    f"业务日订单-{business_date}",
                    business_date,
                    station_name,
                    report_basis,
                    current_revision,
                    relative_path(staging_dir),
                    created_at,
                ),
                status="generating",
                completed_at="",
                station_config_version_id=station_config_version_id,
                report_mode=report_mode,
            )

    def invalidate_for_business_days(self, station_name: str, business_dates: list[str]) -> dict[str, int]:
        """Logically invalidate reports after source deletion, preserving audit evidence."""
        dates = [business_date_text(value) for value in business_dates]
        if not dates:
            return {"batches": 0, "files": 0, "preserved_files": 0, "dirs_removed": 0}
        reason = "报表来源已删除，原批次仅保留审计记录，必须重新生成。"
        with self.connection_factory() as connection:
            invalidation = ReportBatchRepository(connection).invalidate_for_business_days(
                station_name, dates, reason, self.now()
            )
            batch_count = invalidation["batches"]
            preserved_files = invalidation["preserved_files"]
            if batch_count:
                OperationLogRepository(connection).add(
                    "business_day_reports_invalidated",
                    f"{'、'.join(dates)} 随来源删除逻辑失效 {batch_count} 个报表批次，保留 {preserved_files} 个文件登记",
                    "warning",
                    self.now(),
                )
        return {"batches": batch_count, "files": 0, "preserved_files": preserved_files, "dirs_removed": 0}

    def fail(self, batch_id: int, reason: str) -> None:
        with self.connection_factory() as connection:
            ReportBatchRepository(connection).mark_failed(
                int(batch_id), str(reason)[:1000], self.now(), generating_only=True
            )

    def fail_identity(self, batch_id: int, reason: str) -> None:
        with self.connection_factory() as connection:
            ReportBatchRepository(connection).mark_identity_failure(int(batch_id), reason, self.now())

    def complete(
        self,
        batch_id: int,
        reports: dict[str, Path],
        staging_dir: Path,
        output_dir: Path,
        expected_source_revision: int,
        *,
        volume_confirmation: dict | None = None,
    ) -> dict[str, Path]:
        if not reports:
            raise ValueError("报表生成器没有返回任何文件。")
        staging_root = staging_dir.resolve()
        for path in reports.values():
            resolved = path.resolve()
            if staging_root not in resolved.parents or not resolved.is_file() or resolved.stat().st_size <= 0:
                raise ValueError(f"报表暂存文件无效：{path.name}")

        published = False
        conflict_reason = ""
        created_at = self.now()
        final_reports = {kind: output_dir / path.relative_to(staging_dir) for kind, path in reports.items()}
        try:
            with self.connection_factory() as connection:
                begin_immediate(connection)
                repository = ReportBatchRepository(connection)
                row = repository.batch_state(int(batch_id))
                if row is None or str(row["status"]) != "generating":
                    raise ValueError("报表生成批次不存在或已结束。")
                current_revision = repository.lifecycle_revision()
                if current_revision != int(expected_source_revision) or int(row["source_revision"]) != int(expected_source_revision):
                    conflict_reason = "报表生成期间来源数据已发生变化，本次产物未发布。"
                    repository.mark_failed(int(batch_id), conflict_reason, created_at, generating_only=False)
                else:
                    output_dir.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(staging_dir, output_dir)
                    published = True
                    repository.add_files(
                        int(batch_id),
                        [
                            (
                                int(batch_id),
                                report_type,
                                path.name,
                                relative_path(path),
                                *file_identity(path),
                                created_at,
                            )
                            for report_type, path in final_reports.items()
                        ],
                    )
                    repository.mark_valid(int(batch_id), relative_path(output_dir), created_at)
                    if volume_confirmation:
                        from .revision_service import RevisionService
                        RevisionService(now=self.now).append_fact_in_connection(
                            connection, row['station_name'], row['business_date'], 'report_volume_confirmation',
                            str(batch_id), 'confirmed', volume_confirmation, reason='正式出表时确认销量差额')
            if conflict_reason:
                raise ReportSourceChangedError(conflict_reason)
            return final_reports
        except Exception as exc:
            cleanup = output_dir if published else staging_dir
            if cleanup.is_dir():
                shutil.rmtree(cleanup)
            if not conflict_reason:
                self.fail(batch_id, f"生成或发布失败：{exc}")
            raise
