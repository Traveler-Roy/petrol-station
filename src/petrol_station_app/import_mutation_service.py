"""Validation shared by order and shift source deletion workflows."""
from __future__ import annotations

from .import_revision_repository import ImportRevisionRepository


class ImportMutationValidationError(ValueError):
    pass


class ImportRevisionConflictError(ValueError):
    def __init__(self, current_revision):
        self.detail = {
            'code': 'revision_conflict',
            'message': '导入来源已被其他窗口修改，请刷新并核对后重试；本次未修改业务资料。',
            'current_revision': current_revision,
        }
        super().__init__(self.detail['message'])


def validate_import_mutation(snapshot, expected_revision, reason):
    return validate_source_revision(ImportRevisionRepository.revision(snapshot), expected_revision, reason)


def validate_import_deletion(snapshot, expected_revision, reason=''):
    # Deletion needs one user confirmation, without a separate reason form.
    # Keep the revision check and give existing audit records an automatic label.
    if not isinstance(reason, str):
        raise ImportMutationValidationError('删除说明格式不正确。')
    return validate_import_mutation(snapshot, expected_revision, reason.strip() or '用户确认删除来源')


def validate_source_revision(current, expected_revision, reason):
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise ImportMutationValidationError('修改既有资料必须填写原因，最多500字。')
    if not isinstance(expected_revision, str) or len(expected_revision) != 64:
        raise ImportMutationValidationError('必须提供查询导入来源时取得的修订号。')
    if expected_revision != current:
        raise ImportRevisionConflictError(current)
    return reason.strip()
