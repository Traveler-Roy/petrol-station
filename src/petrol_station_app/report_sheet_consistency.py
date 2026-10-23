"""Shared arithmetic and reconciliation metadata for every customer worksheet.

Only additive report totals are recalculated here. Independent measurements and
accounting sources remain independent and are compared rather than overwritten.
"""
from decimal import Decimal, ROUND_HALF_UP, localcontext
from openpyxl.utils import get_column_letter

from .confirmed_report_models import cell, numeric, visible_sum
from .printable_report_sheets import put


def formula(ws, address, refs, label, operation='reference', *, subtotal=False):
    descriptor=ws._report_cells.get(address)
    if descriptor is None:return
    descriptor.update(calculation={'operation':operation,'refs':refs},change_label=label)
    if not subtotal:return
    inputs=[ws._report_cells.get(ref,cell(None)) for ref in refs]
    result=visible_sum(inputs,source='本组已填明细相加；缺项保留提示，不视为零')
    applicable=[d for d in inputs if d.get('status')!='not_applicable']
    missing=sum((d.get('missing_count',1) if d.get('partial') else 1) for d in applicable if d.get('partial') or numeric(d.get('value')) is None)
    result.update(format=descriptor['format'],subtotal=True,calculation={'operation':'known_sum','refs':refs},change_label=label)
    if missing:result.update(partial=True,missing_count=missing,display_note=f'{"已填小计" if result["value"] is not None else "待补齐"}，缺 {missing} 项')
    put(ws,address,result)


def output(ws,address,label,refs,operation,section,fmt='volume'):
    """A compact screen summary, outside the customer's original print layout."""
    sources=[ws._report_cells.get(ref,{}) for ref in refs]
    result=visible_sum(sources,source='同油品已填数据汇总；缺项不作零') if operation=='known_sum' else cell(None,format=fmt)
    values=[numeric(d.get('value')) for d in sources]
    missing=sum(numeric(d.get('value')) is None or d.get('partial',False) for d in sources)
    if operation=='inventory' and all(v is not None for v in values) and not missing:
        with localcontext() as context:
            context.prec=50
            result['value']=format(values[0]+values[1]+values[2]-values[3],'f')
    if operation=='subtract' and all(v is not None for v in values) and not missing:
        result['value']=format(values[0]-values[1],'f')
    result.update(format=fmt,subtotal=True,change_label=label,section=section,
                  calculation={'operation':operation,'refs':refs},review_output=True)
    if missing:result.update(partial=True,missing_count=missing,display_note=f'{"已填小计" if result["value"] is not None else "待补齐"}，缺 {missing} 项')
    ws._report_cells[address]=result
    ws._report_outputs.append(address)
    return result


def finish_subtotals(ws):
    notes=[]
    for address,d in ws._report_cells.items():
        if not d.get('subtotal') or not d.get('partial') or address.startswith('@'):continue
        if d.get('value') is None:ws[address]=d['display_note'];ws[address].data_type='s'
        else:
            places={'money':2,'tons':4,'count':0}.get(d.get('format'),max(0,-numeric(d['value']).normalize().as_tuple().exponent))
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
    density=shift_input.get('financial_density',shift_input.get('density')) or {}
    sales_rows=[r for r in range(3,sales.max_row+1) if sales[f'A{r}'].value in ('92#','95#','0#') and f'F{r}' in sales._report_cells]
    end=next(r for r in range(3,sales.max_row+1) if sales[f'A{r}'].value=='合计')
    detail_end=next(r for r in range(3,detail.max_row+1) if detail[f'A{r}'].value=='合计')
    handover=next(ws for name,ws in sheets.items() if name.startswith('油交接班表'))
    from .analytics import build_dashboard_summary
    order_volumes={item['name']:item['volume'] for item in build_dashboard_summary(workbook).oil_breakdown}
    for oil,value in density.items():
        detail._report_cells[f'@density:{oil}']=cell(value,format='price',source='当日生效密度',change_label=f'{oil} · 当日密度')
        sales._report_cells[f'@density:{oil}']=dict(detail._report_cells[f'@density:{oil}'])
    tier_rows={action['index']:r for r,action in handover._report_rows.items() if action['group']=='price_tiers' and action['index']>=0}
    for r,action in detail._report_rows.items():
        if action['index']<0:continue
        index=action['index'];tier=data['price_tiers'][index];oil=tier['oil']
        for col,label in (('A','油品'),('B','单价'),('C','今日销量'),('E','前日销量'),('G','车流量')):
            if f'{col}{r}' in detail._report_cells:detail._report_cells[f'{col}{r}']['change_label']=f'{oil} · {tier.get("unit_price") or "未填价"} · {label}'
        formula(detail,f'C{r}',[f'{handover.title}!D{tier_rows[index]}'] if index in tier_rows else [],f'{oil} · 本档净销量')
        formula(detail,f'D{r}',[f'C{r}',f'@density:{oil}'],f'{oil} · 本档吨数')
        detail._report_cells[f'D{r}']['source']=f'本档销量×当日密度 {density.get(oil,"未填")}÷1000（保留4位）'
        formula(detail,f'F{r}',[f'C{r}',f'E{r}'],f'{oil} · 本档销量增减','subtract')
    for col,label in (('C','销量'),('E','前日销量'),('F','销量增减')):
        formula(detail,f'{col}{detail_end}',[f'{col}{r}' for r in range(3,detail_end)],f'快报明细 · {label}合计',subtotal=True)
    for r in sales_rows:
        oil=sales[f'A{r}'].value
        from .printable_report_sheets import bound
        pump_refs=[]
        for index,pump in enumerate(data.get('pumps',[])):
            if pump.get('oil')!=oil:continue
            inputs=[]
            for field,label in (('gross_liters','走字数'),('returned_liters','回罐')):
                address=f'@pump:{index}:{field}'
                sales._report_cells[address]={**bound(data,'pumps',field,index=index),'change_label':f'{oil} · 第{index+1}条泵码 · {label}'}
                inputs.append(address)
            key=f'@pump:{index}:net'
            a,b=(numeric(sales._report_cells[ref].get('value')) for ref in inputs)
            sales._report_cells[key]=cell(format(a-b,'f') if a is not None and b is not None else None,format='volume',calculation={'operation':'subtract','refs':inputs},change_label=f'{oil} · 第{index+1}条泵码净量')
            pump_refs.append(key)
        formula(sales,f'B{r}',pump_refs,f'{oil} · 净销量')
        anchor=next(row for row in range(end+3,sales.max_row+1) if sales[f'A{row}'].value==oil)
        formula(sales,f'C{r}',[f'B{r}',f'@density:{oil}'],f'{oil} · 吨数')
        previous_refs=[f'快报明细!E{dr}' for dr,action in detail._report_rows.items() if action['index']>=0 and data['price_tiers'][action['index']]['oil']==oil]
        if any('report_previous_volume' in tier for tier in data.get('price_tiers',[]) if tier['oil']==oil):
            formula(sales,f'D{r}',previous_refs,f'{oil} · 前日销量合计',subtotal=True)
        formula(sales,f'E{r}',[f'B{r}',f'D{r}'],f'{oil} · 销量增减','subtract')
        formula(sales,f'G{r}',[f'B{anchor}',f'B{r}',f'@density:{oil}'],f'{oil} · 累计吨数')
        formula(sales,f'C{anchor}',[f'C{r}'],f'{oil} · 今日吨数','copy')
        formula(sales,f'D{anchor}',[f'G{r}'],f'{oil} · 截至今日累计吨数','copy')
        for col,label in (('B','净销量'),('D','前日销量'),('F','车流量')):
            sales._report_cells[f'{col}{r}']['change_label']=f'{oil} · {label}'
        # Keep the independent confirmed meter/order quantity; compare tiers.
        refs=[f'快报明细!C{dr}' for dr,action in detail._report_rows.items() if action['index']>=0 and data['price_tiers'][action['index']]['oil']==oil]
        sales._report_checks.append(dict(label=f'{oil} · 销量与价档核对',left=[f'B{r}'],right=refs,address=f'B{r}',unit='升'))
    for col,label in (('B','销量'),('C','吨数'),('D','前日销量'),('E','销量增减'),('F','车流量'),('G','累计吨数')):
        formula(sales,f'{col}{end}',[f'{col}{r}' for r in sales_rows],f'销售快报 · {label}合计',subtotal=True)
    for col,src in (('D','C'),('G','F'),('H','G')):
        formula(detail,f'{col}{detail_end}',[f'销售快报!{src}{end}'],f'快报明细 · {"吨数" if col=="D" else "车流量" if col=="G" else "累计吨数"}合计','copy')
    for address,d in detail._report_cells.items():
        if address.startswith('H'):d['format']='tons';detail[address].number_format='0.0000';formula(detail,address,[f'销售快报!G{end}'],'累计吨数','copy')
    headers=documents['payment_detail'][1]['customer_block']['headers']
    formula(payment,'B4',[f'销售快报!B{end}'],'油品销售 · 销售数量','copy')
    channel_cols=[get_column_letter(i+1) for i,identifier in enumerate(documents['payment_detail'][1]['customer_block']['channel_ids']) if identifier]
    for r,label in ((4,'油品销售'),(5,'会员充值'),(6,'非油品销售')):
        refs=[f'{col}{r}' for col in channel_cols]
        if r==5:refs.append('H5')
        imported_total=dict(payment._report_cells[f'P{r}'])
        formula(payment,f'P{r}',refs,f'{label} · 实收合计',subtotal=True)
        hidden=[row for row in data.get('settlements',[]) if row.get('channel_id') not in set(documents['payment_detail'][1]['customer_block']['channel_ids'])]
        field={4:'fuel_sales',5:'recharge_principal',6:'non_oil_sales'}[r]
        if any(numeric(row.get(field)) not in (None,0) for row in hidden):
            imported_total.update(calculation={'operation':'reference','refs':refs},change_label=f'{label} · 实收合计')
            put(payment,f'P{r}',imported_total)
            payment._report_checks.append(dict(label=f'{label} · 可见渠道与实际收款核对',left=[f'P{r}'],right=refs,address=f'P{r}',unit='元'))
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
        guns={};tanks={}
        for address,d in list(ws._report_cells.items()):
            key=(d.get('fact_target') or {}).get('field','')
            if key.startswith('gun.'):
                _,gun,field=key.split('.');guns.setdefault(gun,{})[field]=address
                d['change_label']=f'{gun}号枪 · '+{'start_meter':'接班字码','end_meter':'交班字码','oil':'油品'}.get(field,field)
            if key.startswith('tank.'):
                _,index,field=key.split('.');tanks.setdefault(index,{})[field]=address
                labels={'tank_no':'罐号','oil':'油品','opening_total_height':'接班油水总高','opening_water_height':'接班水高','opening_liters':'接班净油','incoming_liters':'原发进油','transfer_liters':'站内移库','closing_total_height':'交班油水总高','closing_liters':'交班净油'}
                d['change_label']=f'{int(index)+1}号罐 · {labels.get(field,field)}'
        for gun,fields in guns.items():
            start,endaddr=fields.get('start_meter'),fields.get('end_meter')
            if not start or not endaddr:continue
            row=ws[endaddr].row;col=get_column_letter(ws[endaddr].column+1);address=f'{col}{row}'
            formula(ws,address,[endaddr,start],f'{gun}号枪 · 走字数','subtract')
            oil=ws._report_cells.get(fields.get('oil'),{}).get('value')
            fields['walk']=address;fields['oil_value']=oil
        for oil in dict.fromkeys(f.get('oil_value') for f in guns.values()):
            refs=[f['walk'] for f in guns.values() if f.get('oil_value')==oil and 'walk' in f]
            if refs:output(ws,f'@guns:{oil}',f'{oil} · 油枪走字合计',refs,'known_sum','guns')
            pump_refs=[f'销售快报!@pump:{index}:gross_liters' for index,pump in enumerate(data.get('pumps',[])) if pump.get('oil')==oil]
            if refs and pump_refs:ws._report_checks.append(dict(label=f'{oil} · 油枪实测与报表走字核对',left=[f'@guns:{oil}'],right=pump_refs,address=refs[0],unit='升'))
        for oil in dict.fromkeys(ws._report_cells.get(f.get('oil'),{}).get('value') for f in tanks.values()):
            grouped=[f for f in tanks.values() if ws._report_cells.get(f.get('oil'),{}).get('value')==oil]
            addresses=[]
            for field,label in (('opening_liters','接班净油'),('incoming_liters','原发进油'),('transfer_liters','站内移库'),('closing_liters','交班净油')):
                refs=[f[field] for f in grouped if field in f]
                key=f'@tanks:{oil}:{field}';output(ws,key,f'{oil} · {label}合计',refs,'known_sum','tanks');addresses.append(key)
            sale=f'@tank-order-sales:{oil}'
            ws._report_cells[sale]=cell(order_volumes.get(oil),format='volume',source='有效油品订单升数；与油枪实测独立核对',change_label=f'{oil} · 订单销量')
            if sale:
                expected=f'@tanks:{oil}:expected';output(ws,expected,f'{oil} · 理论库存',addresses[:3]+[sale],'inventory','tanks')
                output(ws,f'@tanks:{oil}:difference',f'{oil} · 实存减理论库存',[addresses[3],expected],'subtract','tanks')
                ws._report_checks.append(dict(label=f'{oil} · 库存核对',left=[addresses[3]],right=[expected],address=addresses[3],unit='升'))
        finish_subtotals(ws)
    # Resolve cross-sheet copies and supplementary inventory arithmetic after
    # every sheet exists. No source facts are changed by this presentation pass.
    cache={}
    def resolve(ws,address):
        key=(ws.title,address)
        if key in cache:return cache[key]
        d=ws._report_cells.get(address,{})
        f=d.get('calculation') or {};op=f.get('operation')
        if op in ('copy','inventory','known_sum','subtract') or d.get('review_output'):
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
                    elif op=='inventory':value=values[0]+values[1]+values[2]-values[3]
                    elif op=='subtract':value=values[0]-values[1]
            d.update(value=format(value,'f') if value is not None else None,missing=value is None,pending=value is None)
            for field in ('partial','missing_count','display_note'):d.pop(field,None)
            if missing:d.update(partial=True,missing_count=missing,display_note=f'{"已填小计" if value is not None else "待补齐"}，缺 {missing} 项')
            if not address.startswith('@'):put(ws,address,d);d=ws._report_cells[address]
        cache[key]=d
        return d
    for ws in sheets.values():
        for address in list(ws._report_cells):resolve(ws,address)
        finish_subtotals(ws)
