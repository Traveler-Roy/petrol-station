"""Back up before unlocking; serialize policy changes with business writes."""
import json

from .backup_service import BackupError, create_full_backup, validate_full_backup
from .business_date_policy import BusinessDatePolicy
from .database import begin_immediate, begin_read, connect, now_text
from .history_protection_repository import HistoryProtectionRepository
from .operation_log_repository import OperationLogRepository
from .revision_service import RevisionConflictError


class HistoryProtectionService:
    @staticmethod
    def view(connection):
        state = HistoryProtectionRepository(connection).snapshot()
        bounds = BusinessDatePolicy().permissions(BusinessDatePolicy().today().isoformat(), connection=connection)
        return {**state, 'scope': 'local_system_all_stations',
                'allowed_from': bounds['allowed_from'], 'allowed_to': bounds['allowed_to']}

    def get(self):
        with connect() as connection:
            begin_read(connection)
            return self.view(connection)

    def change(self, enabled, expected_revision, reason, confirmed=False):
        reason = str(reason or '').strip()
        if not reason or len(reason) > 500:
            raise ValueError('请填写开关操作原因（1至500字）。')
        if not enabled and confirmed is not True:
            raise ValueError('关闭前须确认：将解除本机全部站点的历史日期限制，并先创建完整备份。')
        with connect() as connection:
            begin_immediate(connection)
            repo = HistoryProtectionRepository(connection)
            before = repo.snapshot()
            if expected_revision != before['revision']:
                raise RevisionConflictError('历史数据保护设置已变化，请刷新后重试。',
                                            current_revision=before['revision'], current_value=before)
            if before['enabled'] == enabled:
                return self.view(connection)
            backup_path = before['backup_path']
            if not enabled:
                # No database writes precede the backup. A reserved write lock
                # permits the snapshot's readers but excludes other mutations
                # until backup validation, policy update and audit commit.
                try:
                    backup = create_full_backup()
                    validate_full_backup(backup)
                    backup_path = str(backup.resolve())
                except Exception as exc:
                    raise BackupError(f'完整备份失败，历史数据保护仍为开启：{exc}') from exc
            return self._persist(connection, repo, before, enabled, backup_path, reason)

    def restore_on_startup(self):
        with connect() as connection:
            begin_immediate(connection)
            repo = HistoryProtectionRepository(connection)
            before = repo.snapshot()
            if not before['enabled']:
                self._persist(connection, repo, before, True, before['backup_path'], '程序启动，自动恢复历史数据保护')

    def _persist(self, connection, repo, before, enabled, backup_path, reason):
        now = now_text()
        repo.save(enabled, before['revision'] + 1, now, backup_path)
        after = repo.snapshot()
        OperationLogRepository(connection).add('history_protection_changed', json.dumps({
            'schema': 'history-protection-audit/v1', 'scope': 'local_system_all_stations',
            'before': before, 'after': after, 'reason': reason,
        }, ensure_ascii=False), 'info' if enabled else 'warning', now)
        return self.view(connection)
