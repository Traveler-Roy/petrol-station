import json
import sqlite3

from petrol_station_app import report_edit_origins


def _sheet(*targets):
    return {'sales': [{'rows': [{'cells': [
        {'descriptor': {'fact_target': target, 'value': None}} for target in targets
    ]}]}]}


def test_saved_report_edits_keep_their_original_values_after_regeneration(tmp_path, monkeypatch):
    path = tmp_path / 'facts.db'
    with sqlite3.connect(path) as connection:
        connection.execute('''CREATE TABLE business_fact_revisions
            (station_name TEXT, business_date TEXT, object_type TEXT, reason TEXT, payload_json TEXT, id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)''')
        initial = {'cumulative_before_92': None, 'price_tiers': [
            {'report_row_id': 'tier-1', 'oil': '92#', 'unit_price': '7.00'}],
            'settlements': [{'channel_id': 'cash', 'fuel_sales': '10.00'}]}
        edited = {'cumulative_before_92': '242.3292', 'price_tiers': [
            {'report_row_id': 'tier-1', 'oil': '92#', 'unit_price': '7.20'}],
            'settlements': [{'channel_id': 'cash', 'fuel_sales': '11.00'}]}
        regenerated = {**edited, 'price_tiers': [
            {'report_row_id': 'tier-1', 'oil': '92#', 'unit_price': '7.30'}]}
        for number, reason, before, after in (
            (1, '初始保存', None, initial),
            (2, '报表原格保存', initial, edited),
            (3, '按今日优惠价重新生成订单价档', edited, regenerated),
        ):
            connection.execute('INSERT INTO business_fact_revisions VALUES (?,?,?,?,?,?,?)',
                ('站点', '2026-06-25', 'financial_facts', reason,
                 json.dumps({'before': before, 'after': after}), number, number))
    def connect():
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        return connection
    monkeypatch.setattr(report_edit_origins, 'connect', connect)
    targets = [
        {'group': 'report', 'field': 'cumulative_before_92'},
        {'group': 'price_tiers', 'index': 0, 'field': 'unit_price'},
        {'group': 'settlements', 'index': 0, 'field': 'fuel_sales'},
    ]
    sheets = _sheet(*targets)
    report_edit_origins.annotate_saved_edit_origins(sheets, '站点', '2026-06-25',
        {'confirmed_financial': {'data': regenerated}})
    descriptors = [cell['descriptor'] for cell in sheets['sales'][0]['rows'][0]['cells']]
    assert descriptors[0]['edit_origin'] is None
    assert 'edit_origin' not in descriptors[1]  # System regeneration supplied 7.30.
    assert descriptors[2]['edit_origin'] == '10.00'


def test_legacy_origins_use_imported_readings_and_pre_override_names():
    targets = [
        {'group': 'legacy', 'field': 'gun.1.end_meter'},
        {'group': 'legacy', 'field': 'tank.0.closing_liters'},
        {'group': 'legacy', 'field': 'signature.cashier'},
        {'group': 'legacy', 'field': 'shift_cash'},
    ]
    sheets = _sheet(*targets)
    report_edit_origins.annotate_saved_edit_origins(sheets, '站点', '2026-06-25', {
        'confirmed_financial': {'data': {}},
        'system_gun_rows': [{'gun_no': 1, 'end_meter': 123.45}],
        'system_tank_rows': [{'closing_liters': 6000}],
        'system_signatures': {'cashier': '原收银员'},
    })
    origins = [cell['descriptor']['edit_origin'] for cell in sheets['sales'][0]['rows'][0]['cells']]
    assert origins == [123.45, 6000, '原收银员', None]


def test_first_saved_document_uses_captured_system_preview_as_origin(tmp_path, monkeypatch):
    path = tmp_path / 'first-save.db'
    with sqlite3.connect(path) as connection:
        connection.execute('''CREATE TABLE business_fact_revisions
            (station_name TEXT, business_date TEXT, object_type TEXT, reason TEXT, payload_json TEXT, id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)''')
        connection.execute('INSERT INTO business_fact_revisions VALUES (?,?,?,?,?,?,?)',
            ('站点', '2026-06-25', 'financial_facts', '报表原格保存',
             json.dumps({'before': None, 'system_initial': {'cumulative_before_92': None},
                         'after': {'cumulative_before_92': '242.3292'}}), 1, 1))
    def connect():
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        return connection
    monkeypatch.setattr(report_edit_origins, 'connect', connect)
    sheets = _sheet({'group': 'report', 'field': 'cumulative_before_92'})
    report_edit_origins.annotate_saved_edit_origins(sheets, '站点', '2026-06-25',
        {'confirmed_financial': {'data': {'cumulative_before_92': '242.3292'}}})
    assert sheets['sales'][0]['rows'][0]['cells'][0]['descriptor']['edit_origin'] is None


def test_source_reset_excludes_old_edits_when_new_report_reuses_the_same_cells(tmp_path, monkeypatch):
    path = tmp_path / 'reimport-origins.db'
    with sqlite3.connect(path) as connection:
        connection.execute('''CREATE TABLE business_fact_revisions
            (station_name TEXT, business_date TEXT, object_type TEXT, reason TEXT, payload_json TEXT, id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)''')
        for number, kind, before, after in (
            (1, 'financial_facts', {'payment_note': '旧来源'}, {'payment_note': '旧人工修改'}),
            (2, 'business_day_reset', None, None),
            (3, 'financial_facts', {'payment_note': '新来源'}, {'payment_note': '新人工修改'}),
        ):
            connection.execute('INSERT INTO business_fact_revisions VALUES (?,?,?,?,?,?,?)',
                ('站点', '2026-06-25', kind, '删除后重新测试',
                 json.dumps({'before': before, 'after': after}), number, number))
    def connect():
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        return connection
    monkeypatch.setattr(report_edit_origins, 'connect', connect)
    sheets = _sheet({'group': 'report', 'field': 'payment_note'})
    shift_input = {'confirmed_financial': {'data': {'payment_note': '新人工修改'}}}
    report_edit_origins.annotate_saved_edit_origins(sheets, '站点', '2026-06-25', shift_input)
    assert sheets['sales'][0]['rows'][0]['cells'][0]['descriptor']['edit_origin'] == '新来源'
    assert shift_input['system_report_facts']['payment_note'] == '新来源'
