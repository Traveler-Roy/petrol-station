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


def validate_source_revision(current, expected_revision, reason):
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise ImportMutationValidationError('修改既有资料必须填写原因，最多500字。')
    if not isinstance(expected_revision, str) or len(expected_revision) != 64:
        raise ImportMutationValidationError('必须提供查询导入来源时取得的修订号。')
    if expected_revision != current:
        raise ImportRevisionConflictError(current)
    return reason.strip()
