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


def recover_system_document(base,revisions):
    """Manual changes restore their first preimage; system changes reset it.

    Presence is separate from a blank value, so automatic defaults keep working.
    Stable identities also retain removed rows in the initial aggregate basis.
    """
    import json
    from .report_edit_origins import AUTOMATIC_REASONS,_equal
    result=deepcopy(base or {});origins={};membership={}
    for revision in revisions:
        payload=json.loads(revision['payload_json'])
        automatic=payload.get('system_update') is True if 'system_update' in payload else str(revision['reason'] or '').startswith(AUTOMATIC_REASONS)
        before=payload.get('before');after=payload.get('after')
        if not isinstance(before,dict):before=payload.get('system_initial') if not automatic else None
        if not isinstance(before,dict) or not isinstance(after,dict):continue
        if 'sales_price_rows' not in before and 'sales_price_rows' in after and payload.get('sales_initial') is not None:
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
    for (group,identity),original in membership.items():
        rows=result.setdefault(group,[]);mapped=rows_by_identity(result,group)
        if original is None:
            if identity in mapped:rows.pop(mapped[identity][0])
        elif identity not in mapped:
            index,row=original;rows.insert(min(index,len(rows)),row)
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
    return result
