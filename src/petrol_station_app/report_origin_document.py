"""Reconstruct system fact values for report calculations without changing data."""
from copy import deepcopy


GROUPS=('pumps','price_tiers','settlements','sales_price_rows')


def row_identity(group,row,index):
    for field in (('channel_id',) if group=='settlements' else ('report_row_id','report_tier_id','event_key')):
        if row.get(field):return (field,row[field])
    return ('index',index)


def rows_by_identity(data,group):
    return {row_identity(group,row,index):(index,row) for index,row in enumerate(data.get(group) or [])}


def flattened(data):
    values={}
    for field,value in data.items():
        if field not in GROUPS and field not in ('source','source_bindings','confirmed'):
            values[('report',None,field)]=value
    for group in GROUPS:
        for identity,(_,row) in rows_by_identity(data,group).items():
            for field,value in row.items():
                if field in ('report_row_id','report_tier_id','channel_id','event_key'):continue
                if field=='report_channels':
                    for channel,amount in value.items():values[(group,identity,'report_channels.'+channel)]=amount
                else:values[(group,identity,field)]=value
    return values


def recover_system_document(base,revisions,*, preserve_sales_inheritance=False):
    """Manual changes restore their first preimage; system changes reset it.

    Presence is separate from a blank value, so automatic defaults keep working.
    Stable identities also retain removed rows in the initial aggregate basis.
    """
    import json
    from .report_edit_origins import AUTOMATIC_REASONS,_equal
    result=deepcopy(base or {});origins={};membership={}
    sales_presence = None
    for revision in revisions:
        payload=json.loads(revision['payload_json'])
        automatic=payload.get('system_update') is True if 'system_update' in payload else str(revision['reason'] or '').startswith(AUTOMATIC_REASONS)
        before=payload.get('before');after=payload.get('after')
        if not isinstance(before,dict):before=payload.get('system_initial') if not automatic else None
        if not isinstance(before,dict) or not isinstance(after,dict):continue
        if preserve_sales_inheritance and ('sales_price_rows' in before) != ('sales_price_rows' in after):
            if automatic:
                sales_presence = None
            elif sales_presence is None:
                sales_presence = 'sales_price_rows' in before
        if not preserve_sales_inheritance and 'sales_price_rows' not in before and 'sales_price_rows' in after and payload.get('sales_initial') is not None:
            before = {**before, 'sales_price_rows': payload['sales_initial']}
        old,new=flattened(before),flattened(after)
        for key in old.keys()|new.keys():
            if (key in old)==(key in new) and _equal(old.get(key),new.get(key)):continue
            if automatic:origins.pop(key,None)
            else:origins.setdefault(key,(key in old,deepcopy(old.get(key))))
        for group in GROUPS:
            old_rows,new_rows=rows_by_identity(before,group),rows_by_identity(after,group)
            for identity in old_rows.keys()^new_rows.keys():
                key=(group,identity)
                if automatic:membership.pop(key,None)
                else:membership.setdefault(key,deepcopy(old_rows.get(identity)))
    # Index-only legacy identities shift when an earlier row is removed.
    # Resolve removals before mutating the list, then delete backwards; set
    # iteration order must never leave a half-stripped row in the origin view.
    for group in GROUPS:
        if group not in result and not any(kind==group for kind,_ in membership):continue
        rows=result.setdefault(group,[]);mapped=rows_by_identity(result,group)
        removed={mapped[identity][0] for (kind,identity),original in membership.items()
                 if kind==group and original is None and identity in mapped}
        for index in sorted(removed,reverse=True):rows.pop(index)
        additions=[(identity,original) for (kind,identity),original in membership.items()
                   if kind==group and original is not None]
        for identity,(index,row) in sorted(additions,key=lambda item:item[1][0]):
            if identity not in rows_by_identity(result,group):rows.insert(min(index,len(rows)),deepcopy(row))
    for (group,identity,field),(present,value) in origins.items():
        if group=='report':row=result
        else:
            entry=rows_by_identity(result,group).get(identity)
            if entry is None:continue
            row=entry[1]
        if field.startswith('report_channels.'):
            row=row.setdefault('report_channels',{});field=field.split('.',1)[1]
        if present:row[field]=deepcopy(value)
        else:row.pop(field,None)
    if sales_presence is False:
        result.pop('sales_price_rows',None)
    elif sales_presence is True:
        result.setdefault('sales_price_rows', [])
    return result


def report_initial_snapshot(repository, station, day, shift_input, supplements, revisions, *, shift_cash):
    """Recover the editable report baseline while retaining source ownership."""
    from .report_fact_scope import follows_handover, sales_rows, system_sales_seed
    import json
    from .tank_opening_reference import opening_reference

    saved_facts = repository.facts(repository.day(station, day))['data']
    displayed = shift_input['saved_report_facts']
    original = recover_system_document(
        displayed if saved_facts is None else saved_facts, revisions, preserve_sales_inheritance=True,
    )
    legacy_sales = (supplements.get('price_detail') or {}).get('data', {}).get('rows')
    follows_reference = saved_facts is None and shift_input['confirmed_financial'].get('sales_follow_handover')
    seeded_by_system = revisions and not legacy_sales and system_sales_seed(json.loads(revisions[0]['payload_json']))
    if follows_reference or seeded_by_system or follows_handover(original, legacy_sales):
        original['sales_follow_handover'] = True
        original['sales_price_rows'] = sales_rows({**displayed, 'sales_follow_handover': True})
    elif 'sales_price_rows' not in original:
        original['sales_price_rows'] = sales_rows(original, legacy_sales)
    return {
        'facts': original,
        'legacy': {
            'tank_rows': opening_reference(shift_input.get('system_tank_rows', []), station, day,
                                           connection=repository.connection, inherit_structure=False),
            'gun_rows': shift_input.get('system_gun_rows', []),
            'signatures': shift_input.get('system_signatures', {}),
            'shift_cash': shift_cash,
        },
    }
