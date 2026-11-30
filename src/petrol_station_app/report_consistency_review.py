"""Durable edit/derived markers and dependency checks across report sheets."""
from copy import deepcopy
from decimal import Decimal, localcontext

from .confirmed_report_models import numeric


def annotate_report_consistency(sheets,station,business_date,shift_input,workbook, *, original_financial=None):
    from .financial_fact_service import FinancialFactService
    from .report_import_reference import preview_financial_view
    from .reports import confirmed_report_documents
    from .printable_report_sheets import serialize
    original=deepcopy(shift_input)
    original['confirmed_financial']=deepcopy(original_financial) if original_financial is not None else preview_financial_view(FinancialFactService().view(
        station,business_date,draft=shift_input.get('system_report_facts') or shift_input['saved_report_facts']))
    for group in ('gun_rows','tank_rows'):
        if 'system_'+group in original:original[group]=deepcopy(original['system_'+group])
    original.update(original.get('system_signatures') or {})
    original['cash_actual']=None
    original['return_oil_supplement']={**original.get('return_oil_supplement',{}),'cash_actual':None}
    baseline={ws.title:serialize(ws) for item in confirmed_report_documents(workbook,original,main_only=True).values() for ws in item[3]}
    current={sheet['name']:sheet for group in sheets.values() for sheet in group}

    def all_cells(sheet):
        return {**{c['address']:c['descriptor'] for row in sheet['rows'] for c in row['cells']},**sheet.get('calculation_inputs',{})}
    graph={name:all_cells(sheet) for name,sheet in current.items()}
    originals={name:all_cells(sheet) for name,sheet in baseline.items()}
    data=shift_input['confirmed_financial'].get('data') or {}
    old_data=original['confirmed_financial'].get('data') or {}

    def semantic_rows(sheet,facts):
        from .report_origin_document import row_identity
        result={}
        for row in sheet['rows']:
            action=row.get('action') or {};group=action.get('group');index=action.get('index',-1)
            if group in ('price_tiers','sales_price_rows') and index>=0 and index<len(facts.get(group,[])):
                result[row_identity(group,facts[group][index],index)]=row['number']
            elif group=='legacy-tank' and index>=0:
                cells={c['address'].rstrip('0123456789'):c for c in row['cells']}
                result[('tank',str(cells.get('A',{}).get('descriptor',{}).get('value')))]=row['number']
        return result

    for name,sheet in current.items():
        cells=graph[name];previous=originals.get(name,{})
        labeled={d['change_label']:d for d in previous.values() if d.get('change_label')}
        now_rows=semantic_rows(sheet,data);old_rows=semantic_rows(baseline.get(name,{'rows':[]}),old_data)
        row_map={row:old_rows.get(identity) for identity,row in now_rows.items()}
        for address,d in cells.items():
            mapped=address;dynamic=False
            if not address.startswith('@'):
                col=address.rstrip('0123456789');r=int(address[len(col):])
                if r in row_map:
                    dynamic=True
                    mapped=f'{col}{row_map[r]}' if row_map[r] is not None else None
            before=previous.get(mapped,{})
            if not dynamic and d.get('change_label') in labeled and (not d.get('fact_target') or d.get('automatic_default') or d.get('automatic_alignment')):
                before=labeled[d['change_label']]
            if d.get('fact_target',{}).get('group') not in (None,'legacy'):
                from .report_edit_origins import _identity,_value
                t=d['fact_target'];identity=_identity(data,t)
                d['edit_origin']=before.get('value') if t['group']=='report' and t['field'] not in old_data else _value(old_data,t['group'],t['field'],identity)
            if not d.get('fact_target') or d.get('automatic_default') or d.get('automatic_alignment'):
                if d.get('automatic_alignment') or d.get('format') in ('money','price','volume','tons','count'):
                    d.setdefault('calculation',{'operation':'reference','refs':[]})
                    d['calculated_origin']=before.get('value')
                    d.setdefault('change_label',name+' '+address)

        def target(ref):
            other,address=ref.split('!',1) if '!' in ref else (name,ref)
            return other,address,graph.get(other,{}).get(address,{})

        def missing(ref,visited=None):
            visited=set() if visited is None else visited
            other,address,d=target(ref);key=other+'!'+address
            if key in visited:return []
            visited=visited|{key}
            if numeric(d.get('value')) is not None and not d.get('partial'):return []
            if d.get('status')=='not_applicable':return []
            if d.get('fact_target'):return [dict(sheet=other,address=address,label=d.get('change_label',address))]
            result=[]
            for dep in d.get('calculation',{}).get('refs',[]):
                result.extend(missing(dep if '!' in dep else other+'!'+dep,visited))
            return result

        for address,d in cells.items():
            refs=d.get('calculation',{}).get('refs',[])
            d['calculation_sources']=[dict(sheet=other,address=addr,label=source.get('change_label',other+' '+addr),value=source.get('value')) for other,addr,source in (target(ref) for ref in refs)]
            if d.get('partial'):
                inputs=[item for ref in refs for item in missing(ref)]
                d['missing_inputs']=list({item['sheet']+'!'+item['address']:item for item in inputs}.values())
        for check in sheet.get('checks',[]):
            groups=[];complete=True
            for side in ('left','right'):
                descriptors=[target(ref)[2] for ref in check[side]]
                values=[numeric(d.get('value')) for d in descriptors]
                if not values or any(v is None for v in values) or any(d.get('partial') for d in descriptors):complete=False
                with localcontext() as context:
                    context.prec=50
                    groups.append(sum((v for v in values if v is not None),Decimal(0)))
            delta=groups[0]-groups[1] if complete else None
            check.update(status='incomplete' if not complete else 'balanced' if delta==0 else 'mismatch',delta=format(delta,'f') if delta is not None else None,
                message='资料未填齐；缺项不等于0。' if not complete else '两项数值一致。' if delta==0 else f'前项 {groups[0]}，后项 {groups[1]}，差额 {delta} {check["unit"]}；保留独立来源，请核对。')
    return sheets
