"""Independent customer quick-detail edits with detached initial references."""
from itertools import groupby
from decimal import Decimal, localcontext
from openpyxl.utils import get_column_letter

from .confirmed_report_models import cell, total, difference, tons, numeric
from .report_fact_scope import sales_rows
from .sales_comparison_rows import comparison_rows, tier_key


def write_quick_sheet(document, model, shift_input, data):
    from .printable_report_sheets import base, put, bound
    financial = shift_input['confirmed_financial']
    follows_handover = financial.get('sales_follow_handover')
    legacy = [] if follows_handover else shift_input.get('price_detail_rows') or []
    source_data={**data,'sales_price_rows':sales_rows(data,legacy)}
    history=(shift_input.get('confirmed_sales_history') or {}).get('previous_price_tiers',[])
    tiers=comparison_rows(source_data['sales_price_rows'],history, complete_previous=bool(data.get('sales_reference')))
    manual_keys={tier_key(r) for r in source_data['sales_price_rows'] if 'report_previous_volume' in r}
    assigned_previous=set()
    oils=('92#','95#','0#')
    tiers.sort(key=lambda pair:oils.index(pair[1]['oil']) if pair[1]['oil'] in oils else 3)
    ws=document.create_sheet('快报明细',1)
    end=max(4,len(tiers)+3)
    base(ws,shift_input['business_date'].replace('-','.'),8,end)
    ws.unmerge_cells('A1:H1')
    ws._report_reference=shift_input['confirmed_financial'].get('preview_reference',False)
    ws._report_comparison_rows={}
    columns = [('oil', '项目'), ('unit_price', None), ('net_liters', '今日销量/L'),
               ('tons', '吨数/T'), ('previous_liters', '前日销量/L'), ('change', '较前日增减'),
               ('traffic', '车流量'), ('cumulative_tons', '累计吨数')]
    ws._report_review_layout = {'kind': 'sales_detail', 'columns': {key: i for i, (key, _) in enumerate(columns, 1)}}
    ws._report_row_roles = {row: 'tier' for row in range(3, end)}
    ws._report_row_roles[end] = 'total'
    for col, (_, label) in enumerate(columns, 1):
        ws.cell(2, col, label)
    for col,width in enumerate((14.75,10.75,14.25,12,14.125,15.375,11.875,11.75),1):ws.column_dimensions[get_column_letter(col)].width=width
    density=shift_input.get('financial_density',shift_input.get('density')) or {}
    summary={row[0]['value']:row for row in model['summary_block']['rows']}
    for row,(index,tier) in enumerate(tiers,3):
        ws.row_dimensions[row].height=24
        if index is None:
            source='前日专有价档对比；今日无此人工行，今日量0；只读参考，不保存为今日明细'
            for col,field,fmt in (('A','oil','text'),('B','unit_price','price'),('C','net_liters','volume'),('E','report_previous_volume','volume')):
                descriptor = cell(tier.get(field),format=fmt,source=source,comparison_only=True)
                if field == 'unit_price':
                    descriptor['display_price_to_cents'] = True
                put(ws,f'{col}{row}',descriptor)
            put(ws,f'D{row}',cell(tons('0',density.get(tier['oil'])),format='tons',source=source))
            put(ws,f'F{row}',cell(difference('0',tier.get('report_previous_volume')),format='volume',allow_negative=True,source=source,
                                calculation={'operation':'subtract','refs':[f'C{row}',f'E{row}']}))
            ws._report_comparison_rows[row]=tier
            continue
        put(ws,f'A{row}',bound(source_data,'sales_price_rows','oil',index=index))
        price = bound(source_data,'sales_price_rows','unit_price',index=index)
        price['display_price_to_cents'] = True
        put(ws,f'B{row}',price)
        quantity=bound(source_data,'sales_price_rows','net_liters',index=index)
        quantity['source'] = ('同站同日油交接班价档净销量' if follows_handover else '销售快报人工明细')
        put(ws,f'C{row}',quantity)
        put(ws,f'D{row}',cell(tons(tier.get('net_liters'),density.get(tier['oil'])),format='tons',source='今日销量×当日密度÷1000'))
        previous=bound(source_data,'sales_price_rows','report_previous_volume',index=index)
        if 'report_previous_volume' not in tier:
            matches=[r for r in legacy if r.get('oil')==tier['oil'] and numeric(r.get('unit_price'))==numeric(tier.get('unit_price'))]
            if tier_key(tier) in manual_keys:
                previous['value']=None
            elif matches:previous['value']=total(r.get('previous_volume') for r in matches)
            else:
                matches=[r for r in history if r.get('oil')==tier['oil'] and numeric(r.get('unit_price'))==numeric(tier.get('unit_price'))]
                if matches:
                    previous['value']='0' if tier_key(tier) in assigned_previous else total(r.get('net_liters') for r in matches)
                    assigned_previous.add(tier_key(tier))
                else:
                    oil_rows=[r for r in history if r.get('oil')==tier['oil']]
                    if oil_rows and all(numeric(r.get('net_liters')) is not None for r in oil_rows):previous['value']='0'
        previous['source']='前一自然业务日销售明细，优先已保存值或旧式补录，无新版保存记录时取有效原始资料参考；按同油品、同单价汇总，手动值优先'
        put(ws,f'E{row}',previous)
        put(ws,f'F{row}',cell(difference(tier.get('net_liters'),previous.get('value')),format='volume',allow_negative=True,source='今日销量－前日销量'))
        ws._report_rows[row]={'group':'sales_price_rows','index':index,'report_tier_id':tier['report_tier_id'],'label':'快报单价行'}
    if not tiers:ws._report_rows[3]={'group':'sales_price_rows','index':-1,'label':'快报单价行'}
    for oil,group in groupby(enumerate(tiers,3),key=lambda item:item[1][1]['oil']):
        group=list(group);start,finish=group[0][0],group[-1][0]
        if finish>start:ws.merge_cells(start_row=start,start_column=7,end_row=finish,end_column=7)
        field={'92#':'traffic_92','95#':'traffic_95','0#':'traffic_0'}.get(oil)
        count=bound(data,'report',field) if field else cell(None,format='count')
        if field not in data:count['value']=summary.get(oil,[{}]*6)[5].get('value')
        count.update(format='count',source='该油品当日车流量，只填写一次，销售快报同步')
        put(ws,f'G{start}',count)
    if tiers:
        if len(tiers)>1:ws.merge_cells(start_row=3,start_column=8,end_row=end-1,end_column=8)
        put(ws,'H3',{**model['summary_block']['total_row'][6],'format':'money'})
    ws.cell(end,1,'合计')
    for col,fmt in (('C','volume'),('D','tons'),('E','volume'),('F','volume')):
        put(ws,f'{col}{end}',cell(total(ws._report_cells.get(f'{col}{row}',{}).get('value') for row in range(3,end)),format=fmt,source='明细自动求和；缺项保留待计算'))
    with localcontext() as context:
        context.prec=50
        raw_tons=[numeric(tier.get('net_liters'))*numeric(density.get(tier['oil']))/Decimal(1000)
                  for _,tier in tiers if numeric(tier.get('net_liters')) is not None and numeric(density.get(tier['oil'])) is not None]
        put(ws,f'D{end}',cell(format(sum(raw_tons,Decimal(0)),'f') if raw_tons else None,
            format='tons',source='各档原始升数×对应密度÷1000后汇总，最后显示两位；不累加逐行已舍入吨数'))
    put(ws,f'G{end}',model['summary_block']['total_row'][5])
    put(ws,f'H{end}',{**model['summary_block']['total_row'][6],'format':'money'})
    ws.page_setup.fitToHeight=0
    ws.print_title_rows='1:2'
    return ws
