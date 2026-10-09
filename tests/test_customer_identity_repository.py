import json
import sqlite3

import pytest

from petrol_station_app.customer_identity_repository import (
    CustomerIdentityConflict, CustomerIdentityRepository, IDENTITY_SCHEMA,
)
from petrol_station_app.migrations import _apply_version_specific_schema


def test_identity_text_stability_ambiguity_and_station_isolation():
    connection = sqlite3.connect(':memory:')
    connection.executescript(IDENTITY_SCHEMA)
    repo = CustomerIdentityRepository(connection)
    key = repo.ensure('甲', ' 00123 ', ' 001.0 ')
    assert key == repo.ensure('甲', '00123', '001.0')
    assert key != repo.ensure('乙', '00123', '001.0')
    assert repo.resolve('乙', key) is None
    assert repo.ensure('甲', '', '001.0') is None
    assert repo.resolve('甲', '001.0')['phone'] == '00123'
    repo.ensure('甲', '00456', '001.0')
    with pytest.raises(CustomerIdentityConflict) as error:
        repo.resolve('甲', '001.0')
    assert len(error.value.detail['candidates']) == 2
    assert repo.status(key) == 'pending_review'
    assert repo.resolve('甲', key)['customer_key'] == key


def test_migration_preserves_orders_and_unresolved_followups():
    connection = sqlite3.connect(':memory:')
    connection.executescript('''
        CREATE TABLE business_days(id INTEGER, station_name TEXT, business_date TEXT);
        CREATE TABLE order_records(id INTEGER, business_day_id INTEGER, payload_json TEXT);
        CREATE TABLE customer_followups(id INTEGER, station_name TEXT, customer_id TEXT, note TEXT);
        CREATE TABLE customer_daily_metrics(id INTEGER);
        CREATE TABLE customer_intelligence_state(id INTEGER);
        INSERT INTO business_days VALUES(1, '甲', '2026-09-29');
        INSERT INTO customer_followups VALUES(1, '甲', '01', '唯一');
        INSERT INTO customer_followups VALUES(2, '甲', '02', '歧义');
        INSERT INTO customer_followups VALUES(3, '甲', '03', '无候选');
    ''')
    for i, (phone, customer) in enumerate([('001', '01'), ('002', '02'), ('003', '02'), ('', '04')]):
        connection.execute('INSERT INTO order_records VALUES (?, 1, ?)',
                           (i, json.dumps({'手机号': phone, '客户子编号': customer})))
    original = connection.execute('SELECT * FROM order_records').fetchall()
    _apply_version_specific_schema(connection, 12)
    rows = connection.execute('SELECT customer_key, identity_status, note FROM customer_followups ORDER BY id').fetchall()
    assert rows[0][0] and rows[0][1:] == ('linked', '唯一')
    assert rows[1:] == [(None, 'pending_confirmation', '歧义'), (None, 'pending_confirmation', '无候选')]
    assert connection.execute('SELECT COUNT(*) FROM customer_identity_anomalies').fetchone()[0] == 1
    _apply_version_specific_schema(connection, 12)
    assert connection.execute('SELECT customer_key, identity_status, note FROM customer_followups ORDER BY id').fetchall() == rows
    assert connection.execute('SELECT * FROM order_records').fetchall() == original


def test_manual_followup_link_requires_reason_revision_and_same_station(tmp_path):
    from petrol_station_app.customer_identity_service import CustomerIdentityError, CustomerIdentityService
    database = tmp_path / 'identity.db'

    def connect():
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        return connection

    with connect() as connection:
        connection.executescript(IDENTITY_SCHEMA)
        connection.executescript('''
            CREATE TABLE stations(id INTEGER, station_name TEXT, display_order INTEGER, retired_at TEXT);
            INSERT INTO stations VALUES(1, '甲', 0, '');
            INSERT INTO stations VALUES(2, '乙', 1, '');
            CREATE TABLE customer_followups(id INTEGER PRIMARY KEY, station_name TEXT, customer_id TEXT,
                note TEXT, customer_key TEXT, identity_status TEXT, identity_revision INTEGER);
            INSERT INTO customer_followups VALUES(1, '甲', '01', '保留原记录', NULL, 'pending_confirmation', 0);
        ''')
        repo = CustomerIdentityRepository(connection)
        key = repo.ensure('甲', '001', '01')
        other = repo.ensure('乙', '001', '01')
    service = CustomerIdentityService(connect, lambda: '2026-09-30 12:00:00')
    with pytest.raises(CustomerIdentityError):
        service.link_followup('甲', 1, key, 0, ' ')
    with pytest.raises(CustomerIdentityError):
        service.link_followup('甲', 1, other, 0, '核实')
    linked = service.link_followup('甲', 1, key, 0, '已核实原始联系方式')
    assert linked['customer_key'] == key
    assert linked['note'] == '保留原记录'
    with pytest.raises(CustomerIdentityError) as error:
        service.link_followup('甲', 1, key, 0, '过期标签页')
    assert error.value.status_code == 409
    with connect() as connection:
        rows = connection.execute('SELECT * FROM customer_identity_revisions').fetchall()
        assert len(rows) == 1
        assert json.loads(rows[0]['before_json'])['customer_key'] is None
        assert json.loads(rows[0]['after_json'])['customer_key'] == key
        assert connection.execute('SELECT COUNT(*) FROM customer_followups').fetchone()[0] == 1
    assert service.pending('甲')['followups'] == []


def test_manual_link_rolls_back_when_revision_audit_cannot_be_saved(tmp_path):
    from petrol_station_app.customer_identity_service import CustomerIdentityService
    database = tmp_path / 'rollback.db'

    def connect():
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        return connection

    with connect() as connection:
        connection.executescript(IDENTITY_SCHEMA)
        connection.executescript('''
            CREATE TABLE stations(id INTEGER, station_name TEXT, display_order INTEGER, retired_at TEXT);
            INSERT INTO stations VALUES(1, '甲', 0, '');
            CREATE TABLE customer_followups(id INTEGER PRIMARY KEY, station_name TEXT, customer_id TEXT,
                note TEXT, customer_key TEXT, identity_status TEXT, identity_revision INTEGER);
            INSERT INTO customer_followups VALUES(1, '甲', '01', '原文', NULL, 'pending_confirmation', 0);
            CREATE TRIGGER reject_identity_audit BEFORE INSERT ON customer_identity_revisions
            BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END;
        ''')
        key = CustomerIdentityRepository(connection).ensure('甲', '001', '01')
    with pytest.raises(sqlite3.IntegrityError, match='audit unavailable'):
        CustomerIdentityService(connect).link_followup('甲', 1, key, 0, '已核对')
    with connect() as connection:
        row = connection.execute('SELECT customer_key, identity_revision FROM customer_followups').fetchone()
        assert tuple(row) == (None, 0)
