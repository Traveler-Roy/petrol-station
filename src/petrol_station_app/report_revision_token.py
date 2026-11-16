"""Opaque report CAS tokens: own edits plus shared evidence, never client revision guesses."""
import hashlib
import json
from .report_fact_scope import REPORT_FIELDS
from .database import borrow_transaction
from .station_settings_service import StationSettingsService


def report_tokens(repo, station, day, facts):
    data = facts['data'] or {}
    owned = set().union(*REPORT_FIELDS.values())
    shared = {k:v for k,v in data.items() if k not in owned and k != 'source_bindings'}
    markers = repo.report_revision_markers(station, day)
    day_id = repo.day(station, day)
    settings = StationSettingsService(lambda: borrow_transaction(repo.connection))
    common = dict(station=station, day=day, day_id=day_id, shared=shared,
                  sources=repo.source_bindings(day_id), confirmation=repo.report_confirmation(day_id),
                  configuration=settings.configuration_snapshot_for_station(station, day+' 12:00:00'),
                  runtime_configuration=settings.runtime_configuration_snapshot_for_station(station),
                  # Tombstones prevent reusing an old token after source deletion.
                  tombstone=facts['revision'] if facts['data'] is None else None)
    result = {}
    for scope, fields in REPORT_FIELDS.items():
        value = dict(common, scope=scope, marker=markers[scope],
                     fields={k:data[k] for k in fields if k in data})
        if scope == 'payment':
            value.update(channels=repo.report_channels(station,day_id), refunds=repo.refunds(day_id))
        result[scope] = hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
            separators=(',',':')).encode()).hexdigest()
    return result
