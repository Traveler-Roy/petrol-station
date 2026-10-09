"""Station-scoped, audited manual resolution of legacy followups."""
from __future__ import annotations

from .database import connect, now_text
from .customer_identity_repository import CustomerIdentityRepository
from .station_write_service import begin_station_write


class CustomerIdentityError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code
        self.detail = message


class CustomerIdentityService:
    def __init__(self, connection_factory=None, now=None):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    def resolve(self, station_name, identifier, cutoff=None):
        with self.connection_factory() as connection:
            return CustomerIdentityRepository(connection).resolve(station_name, identifier, cutoff)

    def pending(self, station_name, query=""):
        with self.connection_factory() as connection:
            return CustomerIdentityRepository(connection).pending(station_name, query.strip())

    def link_followup(self, station_name, followup_id, customer_key, revision, reason):
        reason = str(reason or '').strip()
        if not reason or len(reason) > 500:
            raise CustomerIdentityError('人工关联必须填写原因，且不超过500个字符。')
        with self.connection_factory() as connection:
            try:
                begin_station_write(connection, station_name)
            except ValueError as exc:
                raise CustomerIdentityError(str(exc), 409) from exc
            repository = CustomerIdentityRepository(connection)
            row = repository.followup(station_name, followup_id)
            if row is None:
                raise CustomerIdentityError('没有找到该站点的跟进记录。', 404)
            before = dict(row)
            if int(before['identity_revision']) != revision:
                raise CustomerIdentityError('跟进关联已被修改，请刷新后重试。', 409)
            identity = repository.resolve(station_name, customer_key)
            if identity is None or identity['customer_key'] != customer_key:
                raise CustomerIdentityError('必须选择当前站点的明确客户身份。', 404)
            after = repository.link_followup(station_name, followup_id, customer_key)
            repository.record_revision(station_name, followup_id, revision + 1, before, after, reason, self.now())
            return after

    def update_flags(self, station_name, customer_key, revision, reason, manually_excluded, suspected_platform, identity_verified=False):
        reason = str(reason or '').strip()
        if not reason or len(reason) > 500:
            raise CustomerIdentityError('修改身份标记必须填写原因，且不超过500个字符。')
        with self.connection_factory() as connection:
            try:
                begin_station_write(connection, station_name)
            except ValueError as exc:
                raise CustomerIdentityError(str(exc), 409) from exc
            repository = CustomerIdentityRepository(connection)
            before = repository.resolve(station_name, customer_key)
            if before is None or before['customer_key'] != customer_key:
                raise CustomerIdentityError('没有找到该站点的客户身份。', 404)
            if before['revision'] != revision:
                raise CustomerIdentityError('身份标记已被修改，请刷新后重试。', 409)
            after = repository.update_flags(station_name, customer_key, manually_excluded, suspected_platform, reason, identity_verified)
            repository.record_revision(station_name, customer_key, revision + 1, before, after, reason, self.now(), 'identity')
            return after
