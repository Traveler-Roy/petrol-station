"""Shared arithmetic and reconciliation metadata for every customer worksheet.

Only additive report totals are recalculated here. Independent measurements and
accounting sources remain independent and are compared rather than overwritten.
"""
from decimal import Decimal, localcontext
from openpyxl.utils import get_column_letter

from .confirmed_report_models import cell, numeric, visible_sum, total
from .printable_report_sheets import bound, put


def optional_blanks(ws):
    return ws.title in ('销售快报','快报明细','班结收款明细')


def formula(ws, address, refs, label, operation='reference', *, subtotal=False):
    descriptor=ws._report_cells.get(address)
    if descriptor is None:return
    descriptor.update(calculation={'operation':operation,'refs':refs},change_label=label)
    if not subtotal:return
    inputs=[ws._report_cells.get(ref,cell(None)) for ref in refs]
    result=visible_sum(inputs,source='本组已填明细相加；未使用项可留空' if optional_blanks(ws) else '本组已填明细相加；缺项保留提示，不视为零')
    applicable=[d for d in inputs if d.get('status')!='not_applicable']
    missing=sum((d.get('missing_count',1) if d.get('partial') else 1) for d in applicable if d.get('partial') or numeric(d.get('value')) is None)
    result.update(format=descriptor['format'],subtotal=True,calculation={'operation':'known_sum','refs':refs},change_label=label)
    if missing and not optional_blanks(ws):result.update(partial=True,missing_count=missing,display_note=f'{"已填小计" if result["value"] is not None else "待补齐"}，缺 {missing} 项')
    put(ws,address,result)


def finish_subtotals(ws):
    if optional_blanks(ws):return
    notes=[]
    for address,d in ws._report_cells.items():
        if not d.get('subtotal') or not d.get('partial') or address.startswith('@'):continue
        if d.get('value') is None:ws[address]=d['display_note'];ws[address].data_type='s'
        else:
            places={'money':2,'tons':2,'count':0}.get(d.get('format'),max(0,-numeric(d['value']).normalize().as_tuple().exponent))
            ws[address].number_format=('0'+('.'+'0'*places if places else ''))+'" *"'
        ws._report_screen_heights=getattr(ws,'_report_screen_heights',{})
        ws._report_screen_heights[ws[address].row]=max(36,ws._report_screen_heights.get(ws[address].row,0))
        notes.append(f"{d['change_label'].replace('合计','')}缺{d['missing_count']}项")
    if notes:
        ws._report_subtotal_footer='* 为已填小计，缺项未计入\n'+'\n'.join('、'.join(notes[i:i+2]) for i in range(0,len(notes),2))
        ws.oddFooter.left.text=ws._report_subtotal_footer;ws.oddFooter.left.size=8


def install_sheet_consistency(documents, shift_input, workbook):
    sheets={ws.title:ws for item in documents.values() for ws in item[3]}
    for ws in sheets.values():ws._report_outputs=[];ws._report_checks=[]
    sales=sheets['销售快报'];detail=sheets['快报明细'];payment=sheets['班结收款明细']
    data=shift_input['confirmed_financial'].get('data') or {}
    from .report_pump_scope import active_pump_indices
    current_pumps=active_pump_indices(data)
    from .report_fact_scope import sales_rows as detached_sales_rows
    sales_tiers=detached_sales_rows(data,shift_input.get('price_detail_rows'))
    detail_tiers={r:sales_tiers[action['index']] for r,action in detail._report_rows.items() if action['index']>=0}
    detail_tiers.update(getattr(detail,'_report_comparison_rows',{}))
    density=shift_input.get('financial_density',shift_input.get('density')) or {}
    sales_rows=[r for r in range(3,sales.max_row+1) if sales[f'A{r}'].value in ('92#','95#','0#') and f'F{r}' in sales._report_cells]
    end=next(r for r in range(3,sales.max_row+1) if sales[f'A{r}'].value=='合计')
    detail_end=next(r for r in range(3,detail.max_row+1) if detail[f'A{r}'].value=='合计')
    handover=next(ws for name,ws in sheets.items() if name.startswith('油交接班表'))
    for oil,value in density.items():
        detail._report_cells[f'@density:{oil}']=cell(value,format='price',source='当日生效密度',change_label=f'{oil} · 当日密度')
        sales._report_cells[f'@density:{oil}']=dict(detail._report_cells[f'@density:{oil}'])
    tier_rows={action['index']:r for r,action in handover._report_rows.items() if action['group']=='price_tiers' and action['index']>=0}
    for r,tier in detail_tiers.items():
        oil=tier['oil']
        for col,label in (('A','油品'),('B','单价'),('C','今日销量'),('E','前日销量'),('G','车流量')):
            if f'{col}{r}' in detail._report_cells:detail._report_cells[f'{col}{r}']['change_label']=f'{oil} · {tier.get("unit_price") or "未填价"} · {label}'
        action = detail._report_rows.get(r, {})
        source_row = tier_rows.get(action.get('index'))
        if shift_input['confirmed_financial'].get('sales_follow_handover') and source_row is not None:
            for col, source_col in (('A','A'), ('B','I'), ('C','D')):
                descriptor = detail._report_cells[f'{col}{r}']
                descriptor['automatic_alignment'] = True
                descriptor['calculation'] = {'operation':'reference', 'refs':[f'{handover.title}!{source_col}{source_row}']}
        formula(detail,f'D{r}',[f'C{r}',f'@density:{oil}'],f'{oil} · 本档吨数')
        detail._report_cells[f'D{r}']['source']=f'本档销量×当日密度 {density.get(oil,"未填")}÷1000'
        formula(detail,f'F{r}',[f'C{r}',f'E{r}'],f'{oil} · 本档销量增减','subtract')
    for col,label in (('C','销量'),('E','前日销量'),('F','销量增减')):
        formula(detail,f'{col}{detail_end}',[f'{col}{r}' for r in range(3,detail_end)],f'快报明细 · {label}合计',subtotal=True)
    for r in sales_rows:
        oil=sales[f'A{r}'].value
        pump_refs=[];gross_refs=[]
        for index,pump in enumerate(data.get('pumps',[])):
            if index not in current_pumps or pump.get('oil')!=oil:continue
            inputs=[]
            for field,label in (('gross_liters','走字数'),('returned_liters','回罐')):
                address=f'@pump:{index}:{field}'
                sales._report_cells[address]={**bound(data,'pumps',field,index=index),'change_label':f'{oil} · 第{index+1}条泵码 · {label}'}
                inputs.append(address)
                if field=='gross_liters':gross_refs.append(address)
            key=f'@pump:{index}:net'
            a,b=(numeric(sales._report_cells[ref].get('value')) for ref in inputs)
            sales._report_cells[key]=cell(format(a-b,'f') if a is not None and b is not None else None,format='volume',calculation={'operation':'subtract','refs':inputs},change_label=f'{oil} · 第{index+1}条泵码净量')
            pump_refs.append(key)
        gross_value=total(sales._report_cells[ref]['value'] for ref in gross_refs)
        returned_value=(data.get('return_oil_totals') or {}).get(oil)
        # Incomplete/invalid meters may be showing a labelled order reference.
        # Do not replace that existing value with an incomplete subtraction.
        if 'return_oil_totals' in data and numeric(gross_value) is not None and numeric(returned_value) is not None and numeric(gross_value)>=numeric(returned_value):
            gross_key=f'@gross:{oil}';return_key=f'@return:{oil}'
            sales._report_cells[gross_key]=cell(gross_value,
                format='volume',calculation={'operation':'sum','refs':gross_refs},change_label=f'{oil} · 正式毛走字合计')
            sales._report_cells[return_key]=cell(data['return_oil_totals'].get(oil),format='volume',
                source='今日工作回罐核对的已保存合计，仅扣减一次',change_label=f'{oil} · 回罐合计')
            formula(sales,f'B{r}',[gross_key,return_key],f'{oil} · 净销量','subtract')
        else:formula(sales,f'B{r}',pump_refs,f'{oil} · 净销量')
        if data.get('sales_reference'):
            quantity_refs = [f'快报明细!C{dr}' for dr, tier in detail_tiers.items() if tier['oil'] == oil]
            formula(sales,f'B{r}',quantity_refs,f'{oil} · 本表客户快报销量',subtotal=True)
            sales._report_cells[f'B{r}']['source'] = '本表已采用客户快报明细合计；泵码与交接班价档独立保留'
        anchor=next(row for row in range(end+3,sales.max_row+1) if sales[f'A{row}'].value==oil)
        formula(sales,f'C{r}',[f'B{r}',f'@density:{oil}'],f'{oil} · 吨数')
        previous_refs=[f'快报明细!E{dr}' for dr,tier in detail_tiers.items() if tier['oil']==oil]
        if any('report_previous_volume' in tier for tier in sales_tiers if tier['oil']==oil):
            formula(sales,f'D{r}',previous_refs,f'{oil} · 前日销量合计',subtotal=True)
        formula(sales,f'E{r}',[f'B{r}',f'D{r}'],f'{oil} · 销量增减','subtract')
        formula(sales,f'G{r}',[f'B{anchor}',f'B{r}',f'@density:{oil}'],f'{oil} · 累计吨数')
        formula(sales,f'C{anchor}',[f'C{r}'],f'{oil} · 今日吨数','copy')
        formula(sales,f'D{anchor}',[f'G{r}'],f'{oil} · 截至今日累计吨数','copy')
        for col,label in (('B','净销量'),('D','前日销量'),('F','车流量')):
            sales._report_cells[f'{col}{r}']['change_label']=f'{oil} · {label}'
        # Keep the independent confirmed meter/order quantity; compare tiers.
        refs=[f'快报明细!C{dr}' for dr,tier in detail_tiers.items() if tier['oil']==oil]
        sales._report_checks.append(dict(label=f'{oil} · 销量与价档核对',left=[f'B{r}'],right=refs,address=f'B{r}',unit='升'))
    for col,label in (('B','销量'),('C','吨数'),('D','前日销量'),('E','销量增减'),('F','车流量'),('G','累计吨数')):
        formula(sales,f'{col}{end}',[f'{col}{r}' for r in sales_rows],f'销售快报 · {label}合计',subtotal=True)
    formula(detail,f'D{detail_end}',[f'C{r}' for r in range(3,detail_end)]+[f'@density:{oil}' for oil in density],
            '快报明细 · 原始升数折吨合计')
    for col,src in (('G','F'),('H','G')):
        formula(detail,f'{col}{detail_end}',[f'销售快报!{src}{end}'],f'快报明细 · {"吨数" if col=="D" else "车流量" if col=="G" else "累计吨数"}合计','copy')
    for address,d in detail._report_cells.items():
        if address.startswith('H'):d['format']='tons';detail[address].number_format='0.00';formula(detail,address,[f'销售快报!G{end}'],'累计吨数','copy')
    headers=documents['payment_detail'][1]['customer_block']['headers']
    formula(payment,'B4',[f'销售快报!B{end}'],'油品销售 · 销售数量','copy')
    channel_cols=[get_column_letter(i+1) for i,identifier in enumerate(documents['payment_detail'][1]['customer_block']['channel_ids']) if identifier]
    # Recharge principal is independent of fuel/store completeness and bonuses.
    # Reuse receipt cells so preview edits and exported totals share the inputs.
    recharge_refs=[]
    channels={row['channel_id']:row for row in shift_input['confirmed_financial']['channels']}
    for row in data.get('settlements',[]):
        identifier=row['channel_id']
        if channels.get(identifier,{}).get('kind')=='member':continue
        target={'group':'settlements','field':'recharge_principal','channel_id':identifier}
        address=next((a for a,d in payment._report_cells.items() if d.get('fact_target')==target),None)
        if address is None:
            address=f'@recharge:{identifier}'
            payment._report_cells[address]=bound(data,'settlements','recharge_principal',channel_id=identifier)
        recharge_refs.append(f'{payment.title}!{address}')
    formula(sales,f'B{end+1}',recharge_refs,'销售快报 · 油充值金额（充值本金，不含返利）',subtotal=True)
    sales._report_cells[f'B{end+1}']['source']='各资金渠道已填充值本金汇总；不含充值返利'
    if 'payment_recharge_refund' in data:
        # Customer receipt cells are net of this explicitly entered deduction.
        # Restore the displayed principal once; never create a refund event.
        if any(row.get('recharge_principal') is not None and channels.get(row['channel_id'],{}).get('kind')!='member'
               for row in data.get('settlements',[])):
            formula(sales,f'B{end+1}',recharge_refs+['班结收款明细!J5'],
                    '销售快报 · 油充值本金（已扣退卡加回，不含返利）',subtotal=True)
            sales._report_cells[f'B{end+1}']['source']='本表已填充值收款分项净额加回已扣退卡金额；不含赠金，不登记新的充值或退款流水'
    for r,label in ((4,'油品销售'),(5,'会员充值'),(6,'非油品销售')):
        refs=[f'{col}{r}' for col in channel_cols]
        if r==5:refs.append('H5')
        if r==5 and 'payment_recharge_refund' in data:refs.append('J5')
        imported_total=dict(payment._report_cells[f'P{r}'])
        formula(payment,f'P{r}',refs,f'{label} · 实收合计',subtotal=True)
        hidden=[row for row in data.get('settlements',[]) if row.get('channel_id') not in set(documents['payment_detail'][1]['customer_block']['channel_ids'])]
        field={4:'fuel_sales',5:'recharge_principal',6:'non_oil_sales'}[r]
        if any(numeric(row.get(field)) not in (None,0) for row in hidden):
            imported_total.update(calculation={'operation':'reference','refs':refs},change_label=f'{label} · 实收合计')
            put(payment,f'P{r}',imported_total)
            payment._report_checks.append(dict(label=f'{label} · 可见渠道与实际收款核对',left=[f'P{r}'],right=refs,address=f'P{r}',unit='元'))
        if r==6:
            formula(payment,'C6',refs,'非油品销售 · 应收金额分项合计',subtotal=True)
        formula(payment,f'Q{r}',[f'C{r}',f'P{r}'],f'{label} · 应收减实收差额','subtract')
        a,b=numeric(payment._report_cells[f'C{r}'].get('value')),numeric(payment._report_cells[f'P{r}'].get('value'))
        difference=cell(format(a-b,'f') if a is not None and b is not None and not payment._report_cells[f'P{r}'].get('partial') else None,format='money',source='本行业务应收减实收；独立来源差额，不自动归入优惠',allow_negative=True)
        difference.update(calculation={'operation':'subtract','refs':[f'C{r}',f'P{r}']},change_label=f'{label} · 应收减实收差额')
        put(payment,f'Q{r}',difference)
        payment._report_checks.append(dict(label=f'{label} · 应收与实收核对',left=[f'C{r}'],right=[f'P{r}'],address=f'Q{r}',unit='元'))
    if 'payment_recharge_receivable' not in data:
        target=payment._report_cells['C5']['fact_target']
        put(payment,'C5',{**payment._report_cells['P5'],'fact_target':target,'automatic_default':True,'change_label':'会员充值 · 默认应收'})
        formula(payment,'C5',['P5'],'会员充值 · 默认应收','copy')
        d=payment._report_cells['C5'];p=payment._report_cells['P5']
        put(payment,'Q5',cell('0' if numeric(d.get('value')) is not None and not p.get('partial') else None,format='money',source='会员充值应收减实收',calculation={'operation':'subtract','refs':['C5','P5']},change_label='会员充值 · 应收减实收差额'))
    bonus_refs=[f'{col}7' for col in channel_cols if f'{col}7' in payment._report_cells]
    if 'recharge_bonus_total' not in data:
        payment._report_cells['H5']['automatic_default']=True
        formula(payment,'H5',bonus_refs,'会员充值 · 默认充值赠金')
    if bonus_refs:
        payment._report_checks.append(dict(label='充值赠金总额与分项核对',left=['H5'],right=bonus_refs,address='H5',unit='元'))
    for i,heading in enumerate(headers,1):
        col=get_column_letter(i)
        if i==1 or heading=='备注':continue
        formula(payment,f'{col}8',[f'{col}{r}' for r in (4,5,6) if f'{col}{r}' in payment._report_cells],f'{heading}合计',subtotal=True)
    for ws in sheets.values():
        if not ws.title.startswith('油交接班'):continue
        for address,d in list(ws._report_cells.items()):
            if not address.startswith('@') and ws[f'A{ws[address].row}'].value=='合计' and d.get('calculation',{}).get('operation')=='sum':
                formula(ws,address,d['calculation']['refs'],d['change_label'],subtotal=True)
        guns={}
        for address,d in list(ws._report_cells.items()):
            key=(d.get('fact_target') or {}).get('field','')
            if key.startswith('gun.'):
                _,gun,field=key.split('.');guns.setdefault(gun,{})[field]=address
                d['change_label']=f'{gun}号枪 · '+{'start_meter':'接班字码','end_meter':'交班字码','oil':'油品'}.get(field,field)
        for gun,fields in guns.items():
            start,endaddr=fields.get('start_meter'),fields.get('end_meter')
            if not start or not endaddr:continue
            row=ws[endaddr].row;col=get_column_letter(ws[endaddr].column+1);address=f'{col}{row}'
            formula(ws,address,[endaddr,start],f'{gun}号枪 · 走字数','subtract')
        finish_subtotals(ws)
    # Resolve cross-sheet copies and totals after
    # every sheet exists. No source facts are changed by this presentation pass.
    cache={}
    def resolve(ws,address):
        key=(ws.title,address)
        if key in cache:return cache[key]
        d=ws._report_cells.get(address,{})
        if optional_blanks(ws):
            for field in ('partial','missing_count','display_note','missing_inputs'):d.pop(field,None)
        f=d.get('calculation') or {};op=f.get('operation')
        if op in ('copy','known_sum','subtract'):
            inputs=[]
            for ref in f.get('refs',[]):
                name,addr=ref.split('!',1) if '!' in ref else (ws.title,ref)
                inputs.append(resolve(sheets[name],addr))
            if op=='known_sum':inputs=[item for item in inputs if item.get('status')!='not_applicable']
            values=[numeric(item.get('value')) for item in inputs]
            missing=sum(item.get('missing_count',1) if item.get('partial') else 1 for item in inputs if item.get('partial') or numeric(item.get('value')) is None)
            value=None
            with localcontext() as context:
                context.prec=50
                if op=='known_sum':value=sum((v for v in values if v is not None),Decimal(0)) if any(v is not None for v in values) else None
                elif values and not missing:
                    if op=='copy':value=values[0]
                    elif op=='subtract':value=values[0]-values[1]
            d.update(value=format(value,'f') if value is not None else None,missing=value is None,pending=value is None)
            for field in ('partial','missing_count','display_note'):d.pop(field,None)
            if missing and not optional_blanks(ws):d.update(partial=True,missing_count=missing,display_note=f'{"已填小计" if value is not None else "待补齐"}，缺 {missing} 项')
            if not address.startswith('@'):put(ws,address,d);d=ws._report_cells[address]
        cache[key]=d
        return d
    for ws in sheets.values():
        for address in list(ws._report_cells):resolve(ws,address)
        finish_subtotals(ws)
