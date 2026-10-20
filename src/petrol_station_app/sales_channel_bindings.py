"""Stable sales-order channel identities, independent of today's keyword settings."""
import hashlib
import json


def order_binding_key(record):
    # Amount/status corrections do not move an order to a different channel.
    # A replacement source or an explicit payment-method correction is a new binding.
    identity = [record['id'], record['import_batch_id'], record['order_type'],
                record['data'].get('订单号'), str(record['data'].get('支付方式') or '')]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def match_channel(record, channels, cursor):
    name = str(record['data'].get('支付方式') or '').strip()
    channels = list(channels)
    exact_source = [row for row in channels if row['active'] and row['channel_id'].startswith('source-') and row['label'] == name]
    matches = exact_source or [row for row in channels if row['active'] and not row['channel_id'].startswith('source-') and any(word in name for word in row['keywords'])]
    matched = matches[0] if len(matches) == 1 else None
    return {'channel_id': matched['channel_id'] if matched else 'other',
            'channel_revision': matched['revision'] if matched else None,
            'mapping_revision': cursor,
            'status': 'matched' if matched else 'ambiguous' if matches else 'unmatched'}


class SalesChannelBindings:
    def __init__(self, repository):
        self.repository = repository

    def legacy_bindings(self, station, day, facts, records):
        """Recover only orders proven to belong to the original confirmed source.

        Audit IDs, rather than second-resolution timestamps, order configuration
        changes even when a channel is disabled and recreated in the same second.
        """
        expected = (facts.get('source_bindings') or {}).get('order_facts_sha256')
        if not expected:
            return {}
        original_ids = self.repository.confirmed_order_ids(self.repository.day(station, day), expected)
        if not original_ids:
            return {}
        for event in self.repository.financial_history(station, day):
            after = json.loads(event['payload_json']).get('after') or {}
            if not after.get('confirmed') or (after.get('source_bindings') or {}).get('order_facts_sha256') != expected:
                continue
            saved = after.get('order_channel_bindings') or {}
            if saved.get('version') == 1:
                return saved['bindings']
            channels = {row['channel_id']: row for row in self.repository.channels(station)}
            for change in self.repository.channel_history_after(station, event['id']):
                before = json.loads(change['payload_json']).get('before')
                if before is None:
                    channels.pop(change['object_key'], None)
                else:
                    channels[change['object_key']] = before
            # Appended orders are deliberately absent: resolve() binds only those
            # new identities with current settings when finance is reconfirmed.
            return {order_binding_key(row): match_channel(row, channels.values(), event['id'])
                    for row in records if row['id'] in original_ids}
        return {}

    def resolve(self, station, day, facts, records, *, confirming=False):
        facts = facts or {}
        saved = facts.get('order_channel_bindings') or {}
        bindings = saved.get('bindings', {}) if saved.get('version') == 1 else self.legacy_bindings(station, day, facts, records) if facts else {}
        channels = self.repository.channels(station) if confirming else []
        cursor = self.repository.channel_revision_cursor(station) if confirming else None
        result = {}
        for record in records:
            key = order_binding_key(record)
            if key in bindings:
                result[key] = bindings[key]
            elif confirming:
                result[key] = match_channel(record, channels, cursor)
            else:
                # Never infer an old identity from current configuration on a read.
                result[key] = {'channel_id': 'other', 'channel_revision': None,
                               'mapping_revision': None, 'status': 'unconfirmed'}
        return {'version': 1, 'bindings': result}
