"""One worksheet layout for browser editing and exported customer main sheets.

Bindings are presentation metadata only; Excel receives values and print layout,
never editor controls. Financial values still come from the confirmed model.
"""
from datetime import date, datetime
from decimal import Decimal, localcontext, ROUND_HALF_UP
from copy import deepcopy, copy
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, Border, Side, PatternFill
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
from .confirmed_report_models import cell, metric
from .excel_renderer import descriptor_value
from .settlement_calculator import money
from .tank_report_arithmetic import tank_outflow


def put(ws, coordinate, descriptor):
    descriptor = deepcopy(descriptor)
    if getattr(ws, '_report_reference', False) and descriptor.get('format') not in (None, 'text') and descriptor.get('value') is not None:
        descriptor['status'] = 'reference'
        descriptor['source'] = '参考／待核对；' + descriptor.get('source', '')
    descriptor['missing'] = descriptor.get('value') in (None, '', '待录入', '现场实测（可选）')
    if descriptor.get('editable') and descriptor.get('key'):
        descriptor['fact_target'] = {'group':'legacy','field':descriptor['key']}
    if descriptor['missing']:descriptor['value']=None
    out = ws[coordinate]
    out.value = descriptor_value(descriptor)
    if descriptor.get('fact_target',{}).get('field') in ('scope','kind'):
        out.value={'detail':'明细','summary':'汇总','price_discount':'价差优惠','consumption_redemption':'消费抵扣','other_confirmed':'其他已核对优惠'}.get(out.value,out.value)
    if isinstance(out.value, str):
        out.data_type = 's'
    sales_volume = descriptor.get('format') == 'volume' and ws.title in ('销售快报', '快报明细')
    out.number_format = '0.00' if sales_volume or descriptor.get('display_price_to_cents') else {'money': '0.00', 'price': '0.############', 'volume': '0.############', 'tons': '0.00', 'count': '0'}.get(descriptor.get('format'), 'General')
    out.comment = Comment(f"{descriptor.get('source', '')}；{descriptor.get('status', '')}；{descriptor.get('display_note', '')}", '来源')
    ws._report_cells[coordinate] = descriptor


def calculated(ws, coordinate, descriptor, operation, refs, label):
    descriptor = {**descriptor, 'calculation': {'operation': operation, 'refs': refs}, 'change_label': label}
    put(ws, coordinate, descriptor)


def bound(data, group, field, *, index=None, **identity):
    target = dict(group=group, field=field, **identity)
    if index is not None:
        target['index'] = index
    rows = [data] if group in ('discount','report') else data.get(group, [])
    found = rows[index] if index is not None and index < len(rows) else next((r for r in rows if all(r.get(k) == v for k,v in identity.items())), {})
    value = found.get(field) if not field.startswith('report_channels.') else (found.get('report_channels') or {}).get(field.split('.')[1])
    from .confirmed_report_models import numeric
    marker={('price_tiers','net_liters'):'report_aligned_net_liters',('pumps','gross_liters'):'report_aligned_gross_liters'}.get((group,field))
    alignment={'automatic_alignment':True,'calculation':{'operation':'reference','refs':[]}} if marker and numeric(value) is not None and numeric(found.get(marker))==numeric(value) else {}
    return cell(value, format='text' if field in ('oil','source','evidence_key','group_key','kind','scope','discount_source','payment_note','payment_fuel_note','payment_recharge_note','payment_non_oil_note','original_order_no','refunded_at','channel_id','source_event_id','manually_confirmed') else 'price' if field == 'unit_price' else 'money' if group in ('settlements','discount','discount_evidence','_refunds') else 'volume',
                status='confirmed' if data.get('confirmed') else 'reference', source=data.get('source', ''), fact_target=target, **alignment)


def base(ws, title, width, end):
    ws._report_cells = {}
    ws._report_rows = {}
    ws.merge_cells(start_row=1,start_column=1,end_row=1,end_column=width)
    ws.cell(1,1,title).data_type='s'
    ws.row_dimensions[1].height=30
    styles = {}
    for row in ws.iter_rows(min_row=1,max_row=end,min_col=1,max_col=width):
        for c in row:
            header = c.row <= 3
            if header not in styles:
                c.font=Font(name='宋体',size=11,bold=header)
                c.alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
                c.border=Border(**{side:Side(style='thin') for side in ('left','right','top','bottom')})
                styles[header] = copy(c._style)
            else:
                # Style arrays are mutable; each cell needs its own array.
                c._style = copy(styles[header])
    for col in range(1,width+1): ws.column_dimensions[get_column_letter(col)].width=15
    ws.print_area=f'A1:{get_column_letter(width)}{end}'
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.orientation='landscape' if width>10 else 'portrait'
    ws.page_setup.paperSize=ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=1
    ws.print_options.horizontalCentered=True


def write_main_sheets(document, identifier, model, workbook, shift_input):
    view=shift_input['confirmed_financial'];data=view.get('data') or {}
    if view.get('source_binding_status')=='changed':data={**data,'confirmed':False,'source':str(data.get('source') or '')+'；原确认来源已变化，待复核'}
    heading=f"{shift_input['station_name']} {shift_input['business_date']}"
    if identifier=='sales_daily':
        ws=document.create_sheet('销售快报',0)
        rows=model['summary_block']['rows'];end=4+len(rows)
        base(ws,heading+' 销售日报',7,end+len(rows)+2)
        ws._report_review_layout = dict(
            kind='sales_summary', recharge_columns=dict(label=1, current=2, previous=4, change=5),
            base_columns=[1, 2, 3, 4],
        )
        ws._report_row_roles = {}
        ws._report_reference = view.get('preview_reference', False)
        for col,label in enumerate(('品名','销量（升数）','销量（吨）','前日销量','增减情况','车流量（辆）','累计数量'),1):ws.cell(2,col,label)
        for row,values in enumerate(rows+[model['summary_block']['total_row']],3):
            ws._report_row_roles[row] = 'total' if row == end - 1 else 'summary'
            for col,descriptor in enumerate(values[:7],1):put(ws,f'{get_column_letter(col)}{row}',descriptor)
        ws.cell(end,1,'油充值金额');put(ws,f'B{end}',metric(view,'recharge_principal'))
        ws._report_row_roles[end] = 'recharge'
        previous_recharge=(shift_input.get('confirmed_sales_history') or {}).get('previous_recharge_principal')
        put(ws,f'D{end}',cell(previous_recharge,format='money',source='同站前一自然业务日已填充值本金参考；不含赠金，不授予财务确认'))
        put(ws,f'E{end}',cell(None,format='money',allow_negative=True,source='本日充值本金减前日充值本金',
                             calculation={'operation':'subtract','refs':[f'B{end}',f'D{end}']},change_label='油充值金额 · 较前日增减'))
        for row,values in enumerate(rows,3):
            field={'92#':'traffic_92','95#':'traffic_95','0#':'traffic_0'}.get(values[0]['value'])
            if field:
                count=bound(data,'report',field)
                count.update(value=values[5]['value'],format='count',source='该油品当日车流量；与快报明细共用')
                put(ws,f'F{row}',count)
        ws.cell(end+2,1,'累计基数补录')
        ws.cell(end+2,2,'截至前日累计吨数/T')
        ws.cell(end+2,3,'今日吨数/T')
        ws.cell(end+2,4,'截至今日累计吨数/T')
        for offset,values in enumerate(rows,end+3):
            ws._report_row_roles[offset] = 'base'
            oil=values[0]['value'];ws.cell(offset,1,oil)
            field={'92#':'cumulative_before_92','95#':'cumulative_before_95','0#':'cumulative_before_0'}.get(oil)
            if field:
                anchor=bound(data,'report',field)
                if field not in data:anchor['value']=(shift_input.get('confirmed_sales_history') or {}).get('cumulative_before_tons_by_oil',{}).get(oil)
                anchor.update(format='tons',source='截至前日的累计吨数；可原格补录，今日累计自动相加；无需填每日历史')
                put(ws,f'B{offset}',anchor)
            put(ws,f'C{offset}',values[2]);put(ws,f'D{offset}',values[6])
        ws.print_area=f'A1:G{end+2+len(rows)}'
        from .sales_quick_sheet import write_quick_sheet
        return [ws,write_quick_sheet(document,model,shift_input,data)]
    if identifier=='payment_detail':
        ws=document.create_sheet('班结收款明细',0);block=model['customer_block'];width=len(block['headers'])
        from .payment_layout import prepare_payment_sheet, restore_payment_number_formats
        day=date.fromisoformat(shift_input['business_date'])
        cash_col=get_column_letter(max(21,width+1))
        prepare_payment_sheet(ws,f'{day.year}年{day.month}月{day.day}日{shift_input["station_name"]}班结收款明细',max(21,width+1))
        from .report_models import CUSTOMER_PAYMENT_BINDINGS
        channels = [i for i, (section, _) in enumerate(CUSTOMER_PAYMENT_BINDINGS, 1) if section == 'split']
        ws._report_review_layout = dict(kind='payment', channel_start=channels[0], channel_end=channels[-1])
        ws._report_row_roles = {2: 'heading', 3: 'channels', 8: 'total'}
        ws._report_reference = view.get('preview_reference', False)
        for col,label in enumerate(block['headers'],1):
            ws.cell(2 if col<=3 else 3,col,label).data_type='s'
            if col<=3:ws.merge_cells(start_row=2,start_column=col,end_row=3,end_column=col)
        ws.merge_cells('D2:R2')
        for row,values in enumerate(block['rows'],4):
            ws._report_row_roles[row] = 'receipts'
            for col,descriptor in enumerate(values,1):put(ws,f'{get_column_letter(col)}{row}',descriptor)
        bonus=bound(data,'report','recharge_bonus_total')
        if 'recharge_bonus_total' not in data:
            bonus['value']=block['rows'][1][7]['value']
            bonus['pending']=bonus['value'] is None
        bonus.update(format='money',source='当日充值赠金；本表充值合计含赠金，资金看板本金和资金流入不含赠金')
        put(ws,'H5',bonus)
        for row,field in enumerate(('payment_fuel_note','payment_recharge_note','payment_non_oil_note'),4):
            note=bound(data,'report',field)
            note.update(placeholder='备注（选填）',source='本行业务备注；选填',pending=False,multiline=True)
            put(ws,f'T{row}',note)
            ws[f'T{row}'].alignment=Alignment(horizontal='left',vertical='top',wrap_text=True)
        returned=bound(data,'report','return_oil_amount')
        returned.update(format='money',source='凭证列明的回罐金额；与回罐升数分开，不计实收或优惠')
        put(ws,'R4',returned)
        for col,descriptor in enumerate(block['total_row'],1):put(ws,f'{get_column_letter(col)}8',descriptor)
        # The model's accounting explanation belongs outside the original notes
        # total cell; it is not a customer-entered remark or a summed amount.
        put(ws,'T8',cell(None,format='text'))
        ws[f'{cash_col}2']='现金差额\n（交班－油品现金）'
        ws[f'{cash_col}2'].alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
        for r in range(2,9):
            ws[f'{cash_col}{r}'].border=Border(**{side:Side(style='thin') for side in ('left','right','top','bottom')})
        ws.merge_cells(f'{cash_col}2:{cash_col}3')
        ws.column_dimensions[cash_col].width=16
        actual_col=get_column_letter(block['headers'].index('交班表现金')+1)
        source='实点交班现金减本表油品现金；不是应收优惠，不计收入合计；原备注独立保留'
        calculated(ws,f'{cash_col}4',cell(None,format='money',allow_negative=True,source=source),
                   'subtract',[f'{actual_col}4','D4'],'现金差额 · 实点交班现金减油品现金')
        calculated(ws,f'{cash_col}8',cell(None,format='money',allow_negative=True,source=source),
                   'copy',[f'{cash_col}4'],'现金差额 · 合计（只列一次）')
        put(ws,'R8',{k:v for k,v in returned.items() if k!='fact_target'})
        from .confirmed_report_models import numeric
        if any(numeric(r.get('recharge_bonus')) not in (None,0) for r in data.get('settlements',[])):
            ws._report_row_roles[7] = 'bonus'
            ws['A7']='返利分项（已有）'
            for col,identifier in enumerate(block.get('channel_ids',[]),1):
                if identifier:put(ws,f'{get_column_letter(col)}7',bound(data,'settlements','recharge_bonus',channel_id=identifier))
        # Retain the customer's printed notes area; the browser uses a compact editor.
        ws.merge_cells('A9:O11')
        note=bound(data,'report','payment_note')
        note.update(placeholder='备注（选填）：回罐原因、电汇说明等', source='客户原表备注区；选填，不影响生成', pending=False, multiline=True)
        put(ws,'A9',note)
        ws['A9'].alignment=Alignment(horizontal='left',vertical='top',wrap_text=True)
        from .customer_report_export import _line_count
        note_width=sum((ws.column_dimensions[get_column_letter(c)].width or 13)*5.25+3.75 for c in range(1,16))
        note_height=max(66,_line_count(note['value'] or '',note_width,ws['A9'].font.sz or 11)*16+12)
        ws._report_screen_heights={r:note_height/3 for r in (9,10,11)}
        from datetime import timedelta
        next_day=day+timedelta(days=1)
        boundary=str(shift_input.get('business_day_boundary') or '08:00')
        ws['T9']=f'交接班时间：{day.day}日{boundary}至{next_day.day}日{boundary}'
        restore_payment_number_formats(ws)
        return [ws]
    from .handover_layout import write_customer_handover
    tiers=data.get('price_tiers',[]);pumps=data.get('pumps',[])
    tank_rows=[r for r in model['tank_block']['rows'] if r[0].get('key')]
    guns=model['gun_block']['rows']
    layout=write_customer_handover(document,workbook,shift_input, row_counts=(len(tiers),len(tank_rows),len(guns)))
    start=layout['price_start_row']
    sheets=[s for s in document if s.title.startswith(('油交接班表','油交接班续页'))]
    # Explicit linked rows carry the same facts as the price tiers, so edits to
    # gross/returns calculate the tier net once. Unlinked historical rows retain
    # their original identities and are never guessed or silently merged.
    linked={r.get('report_row_id'): (i,r) for i,r in enumerate(pumps) if r.get('report_row_id')}
    for page,ws in enumerate(sheets):
        ws._report_cells={};ws._report_rows={}
        ws._report_reference = view.get('preview_reference', False)
        ws._report_review_layout = dict(kind='handover', gun_rows=[])
        # Screen sections follow today's row counts. The exported workbook is
        # still the single, uninterrupted customer worksheet.
        ws._report_screen_sections=[
            dict(key='guns',label='油枪走字',start=1,end=layout['price_header_row']-1,columns=10),
            dict(key='prices',label='价档明细',start=layout['price_header_row'],end=layout['total_row'],columns=13,
                 data_start=start, display_columns=[1,9,2,3,4,5,6,7,8,10,11,12,13]),
            dict(key='tanks',label='油罐与签字',start=layout['tank_header_row'],end=None,columns=10,
                 data_start=layout['tank_header_row']+1, signature_row=layout['signature_row'], water_column=4),
        ]
        ws.cell(layout['price_header_row'],4,'净销量及渠道分配（升）')
        ws.cell(layout['price_header_row']+1,4,'净销量（升）')
        # Keep each name editable without changing the signed handover actors.
        # The worksheet retains the customer's "角色：姓名" display, while the
        # browser edits only the name portion through a report supplement.
        for col,label,field in ((1,'交班班长：','handover_leader'),(4,'接班班长：','takeover_leader'),
                                (7,'收银员：','cashier'),(9,'记账员：','bookkeeper')):
            coordinate=f"{get_column_letter(col)}{layout['signature_row']}"
            ws._report_cells[coordinate]=cell(str(shift_input.get(field) or ''),format='text',
                source='报表签字人员；不更改交接班流程人员身份',editable=True,
                key=f'signature.{field}',fact_target={'group':'legacy','field':f'signature.{field}'},
                display_prefix=label,max_length=50,pending=False)
        ws.merge_cells('A2:H2')
        ws.oddFooter.center.text='第&P/&N页'
        # Bind all readings to the same dynamically sized worksheet.
        for row in range(4,4+layout['gun_height']):
            for col in range(1,11):ws.cell(row,col).value=None
        for gi,values in enumerate(guns):
            row=4+gi%layout['gun_height'];col=1+(gi//layout['gun_height'])*5
            for offset,index in enumerate((0,1,3,4,5)):
                put(ws,f'{get_column_letter(col+offset)}{row}',values[index])
            if ws.cell(row, col+1).value is not None:
                ws._report_review_layout['gun_rows'].append(dict(row=row, columns=[col+1,col,col+2,col+3,col+4]))
        for row in range(layout['tank_header_row']+1,layout['signature_row']):
            for col in range(1,11):ws.cell(row,col).value=None
        for ti,values in enumerate(tank_rows,layout['tank_header_row']+1):
            for col,value in enumerate(values[:9],1):put(ws,f'{get_column_letter(col)}{ti}',value)
            outflow=tank_outflow(values[4].get('value'),values[5].get('value') if not values[5].get('missing') else None,values[8].get('value'))
            calculated(ws,f'J{ti}',cell(format(outflow,'f') if outflow is not None else None,
                format='volume',allow_negative=True,
                source='沿用客户原表 E+F-I：接班净油升数＋原发进油升数－交班净油升数；未进油可留空；不含移库或订单推算'),
                'tank_outflow',[f'E{ti}',f'F{ti}',f'I{ti}'],'本班出油升数')


        # The template supplies headings, merged cells, gun/tank/signature slots.
        for row in range(start,layout['total_row']):
            for col in range(1,11):ws.cell(row,col).value=None
        for index,tier in enumerate(tiers):
            row=start+index
            channel_prices = tier.get('report_channel_prices', {})
            put(ws,f'A{row}',bound(data,'price_tiers','oil',index=index))
            price_cell = bound(data,'price_tiers','unit_price',index=index)
            if channel_prices:
                price_cell['display_price_to_cents'] = True
            put(ws,f'I{row}',price_cell)
            pair=linked.get(tier.get('report_row_id'))
            if pair:
                pi,pump=pair
                for col,field in (('B','gross_liters'),('C','returned_liters')):put(ws,f'{col}{row}',bound(data,'pumps',field,index=pi))
                calculated(ws,f'D{row}',cell(tier.get('net_liters'),format='volume',source='本行走字数－回罐；三表共用'), 'subtract', [f'B{row}',f'C{row}'], '本档净销量')
            else:
                put(ws,f'D{row}',bound(data,'price_tiers','net_liters',index=index))
                if 'report_returned_liters' in tier:
                    from .confirmed_report_models import numeric
                    returned = numeric(tier.get('report_returned_liters'))
                    net = numeric(tier.get('net_liters'))
                    put(ws,f'C{row}',cell(tier.get('report_returned_liters'), format='volume', source='按油品确认回罐，统一归入原价档；在今日工作回罐核对步骤修改') if 'return_oil_totals' in data else bound(data,'price_tiers','report_returned_liters',index=index))
                    calculated(ws,f'B{row}',cell(str(net+returned) if net is not None and returned is not None else None,
                        format='volume',source='订单价档净量＋本档补录回罐；原始油枪走字另行核对'), 'sum', [f'D{row}',f'C{row}'], '本档走字数')
            for col,key in (('E','cash'),('F','member'),('G','bank'),('H','third_party')):
                put(ws,f'{col}{row}',bound(data,'price_tiers','report_channels.'+key,index=index))
            from .confirmed_report_models import numeric
            for col,record,marker,field in (('D',tier,'report_aligned_net_liters','net_liters'),('B',pair[1] if pair else {},'report_aligned_gross_liters','gross_liters')):
                if numeric(record.get(marker)) is not None and numeric(record.get(marker)) == numeric(record.get(field)):
                    descriptor=ws._report_cells[f'{col}{row}']
                    descriptor.update(automatic_alignment=True,source='按已填渠道升数一键对齐；继续修改渠道后可再次对齐')
                    descriptor.setdefault('calculation',{'operation':'reference','refs':[f'{c}{row}' for c in 'EFGH']})
            from .confirmed_report_models import numeric
            channel_quantities, raw_amounts, rounded_amounts = [], [], []
            for col,key,label in (('J','cash','现金'),('K','bank','银行卡'),('L','third_party','第三方'),('M','member','IC卡')):
                volume=numeric((tier.get('report_channels') or {}).get(key))
                price = numeric(channel_prices.get(key, tier.get('unit_price')))
                price_ref = f'I{row}'
                source = f'本行{label}升数×价档单价'
                attributes = {}
                if key in channel_prices:
                    price_ref = f'@channel_price:{row}:{key}'
                    ws._report_cells[price_ref] = cell(channel_prices[key], format='price', change_label=f'{label}单价')
                    attributes['channel_price'] = channel_prices[key]
                    source = f'本行{label}升数×{label}单价 {price} 元/升'
                with localcontext() as context:
                    context.prec=50
                    raw = volume * price if volume is not None and price is not None else None
                    amount = raw.quantize(Decimal('.01'), rounding=ROUND_HALF_UP) if raw is not None else None
                if volume is not None:
                    channel_quantities.append(volume)
                    if raw is not None:
                        raw_amounts.append(raw)
                        rounded_amounts.append(amount)
                volume_col={'cash':'E','member':'F','bank':'G','third_party':'H'}[key]
                calculated(ws,f'{col}{row}',cell(str(amount) if amount is not None else None,format='money',source=source,**attributes), 'money_product', [f'{volume_col}{row}',price_ref], f'{label}金额')
                if key in channel_prices:
                    output = ws[f'{col}{row}']
                    # Keep Excel amounts numeric and show the applied price on the printed row.
                    output.number_format = f'#,##0.00"\n{money(price)} 元/升"'
                    alignment = copy(output.alignment)
                    alignment.horizontal = 'right'
                    alignment.wrap_text = True
                    output.alignment = alignment
                    ws.row_dimensions[row].height = max(42, ws.row_dimensions[row].height or 0)
            net, tier_price = numeric(tier.get('net_liters')), numeric(tier.get('unit_price'))
            with localcontext() as context:
                context.prec = 50
                if (net is not None and tier_price is not None and channel_quantities
                        and len(raw_amounts) == len(channel_quantities) and sum(channel_quantities) == net):
                    rounded_total = Decimal(money(sum(raw_amounts)))
                    delta = sum(rounded_amounts) - rounded_total
                    if delta and rounded_total == Decimal(money(net * tier_price)):
                        address = f'I{row}'
                        note = f'渠道逐项舍入尾差 {delta:+.2f} 元'
                        ws._report_cells[address]['rounding_note'] = note
                        output = ws[address]
                        output.number_format += f'"\n尾差 {delta:+.2f} 元"'
                        alignment = copy(output.alignment)
                        alignment.wrap_text = True
                        output.alignment = alignment
                        ws.row_dimensions[row].height = max(42, ws.row_dimensions[row].height or 0)
            for col,label in (('B','走字数'),('C','回罐'),('D','净销量'),('E','现金升数'),('F','IC卡升数'),('G','银行卡升数'),('H','第三方升数'),('I','单价'),('J','现金金额'),('K','银行卡金额'),('L','第三方金额'),('M','IC卡金额')):
                descriptor=ws._report_cells.get(f'{col}{row}')
                if descriptor is not None:
                    descriptor['change_label']=f"{tier['oil']} · {tier.get('unit_price') or '未填价'} 元/升 · {label}"
            ws._report_rows[row]={'group':'price_tiers','index':index,'label':'油品单价行',**{key:tier[key] for key in ('report_row_id','report_tier_id') if tier.get(key)}}
            if 'return_oil_totals' in data and numeric(tier.get('report_returned_liters')) not in (None, Decimal(0)):
                ws._report_rows[row]['remove_disabled']=True
        if not tiers and page==0:ws._report_rows[start]={'group':'price_tiers','index':-1,'label':'油品单价行'}
        for col,key in (('B','gross_liters'),('C','returned_liters')):
            from .confirmed_report_models import total
            if any('report_returned_liters' in t for t in tiers):
                value=total(ws[f'{col}{r}'].value for r in range(start,start+len(tiers)))
                source='价档走字与回罐合计；原油枪记录独立保留'
            else:
                from .report_pump_scope import active_pumps
                value=total(r.get(key) for r in active_pumps(data));source='正式泵码走字与回罐合计；历史参考不计入'
            descriptor=cell(value,format='volume',source=source)
            from .report_pump_scope import active_pumps
            if any('report_returned_liters' in t for t in tiers) or (tiers and len(active_pumps(data))==len(tiers) and all(t.get('report_row_id') in linked for t in tiers)):
                calculated(ws,f"{col}{layout['total_row']}",descriptor,'sum',[f'{col}{r}' for r in range(start,start+len(tiers))], '走字数合计' if col=='B' else '回罐合计')
            else:put(ws,f"{col}{layout['total_row']}",descriptor)
        calculated(ws,f"D{layout['total_row']}",cell(total(t.get('net_liters') for t in tiers),format='volume',source='本表各价档净量合计；缺项不补零'), 'sum', [f'D{r}' for r in range(start,start+len(tiers))], '净销量合计')
        for col in ('E','F','G','H','J','K','L','M'):
            from .confirmed_report_models import visible_sum
            refs=[f'{col}{r}' for r in range(start,start+len(tiers))]
            inputs=[ws._report_cells[ref] for ref in refs]
            label={'E':'现金升数合计','F':'IC卡升数合计','G':'银行卡升数合计','H':'第三方升数合计','J':'现金金额合计','K':'银行卡金额合计','L':'第三方金额合计','M':'IC卡金额合计'}[col]
            descriptor=visible_sum(inputs,source='本列已填数值相加；缺项不补零，未填齐时仅为已填小计')
            descriptor.update(format='money' if col in ('J','K','L','M') else 'volume',subtotal=True)
            missing=sum(numeric(d.get('value')) is None for d in inputs)
            if missing:
                descriptor.update(partial=True,missing_count=missing,
                    display_note=f'{"已填小计" if descriptor["value"] is not None else "待补齐"}，缺 {missing} 项')
            address=f"{col}{layout['total_row']}"
            calculated(ws,address,descriptor,'known_sum',refs,label)
            if missing:
                if descriptor['value'] is None:
                    ws[address]=descriptor['display_note'];ws[address].data_type='s'
                elif ws[address].data_type!='s':
                    places=2 if descriptor['format']=='money' else max(0,-numeric(descriptor['value']).normalize().as_tuple().exponent)
                    ws[address].number_format=('0'+('.'+'0'*places if places else ''))+'" *"'
                if not hasattr(ws,'_report_screen_heights'):ws._report_screen_heights={}
                ws._report_screen_heights[layout['total_row']]=36
        incomplete=[d for d in ws._report_cells.values() if d.get('subtotal') and d.get('partial')]
        if incomplete:
            notes=[f"{d['change_label'].replace('合计','')}缺{d['missing_count']}项" for d in incomplete]
            ws._report_subtotal_footer='* 为已填小计，缺项未计入\n'+'\n'.join('、'.join(notes[i:i+2]) for i in range(0,len(notes),2))
            ws.oddFooter.left.text=ws._report_subtotal_footer
            ws.oddFooter.left.size=8
        # Unlinked pump facts remain in the financial document for audit; they
        # are not a fourth, repeated table below the customer's signature row.
        ws.print_area=f"A1:M{layout['signature_row']}"
    return sheets


def serialize(ws):
    """Serialize the very worksheet that the export writer uses."""
    from openpyxl.utils.cell import range_boundaries
    area=str(ws.print_area).split('!')[-1].replace('$','').strip("'")
    try:_,_,width,height=range_boundaries(area)
    except ValueError:width,height=ws.max_column,ws.max_row
    merged={};covered=set()
    for r in ws.merged_cells.ranges:
        merged[(r.min_row,r.min_col)]=(r.max_row-r.min_row+1,r.max_col-r.min_col+1)
        covered.update((y,x) for y in range(r.min_row,r.max_row+1) for x in range(r.min_col,r.max_col+1) if (y,x)!=(r.min_row,r.min_col))
    rows=[]
    for y in range(1,height+1):
        cells=[]
        for x in range(1,width+1):
            if (y,x) in covered:continue
            c=ws.cell(y,x);value=c.value
            if isinstance(value,(date,datetime)):
                # Do not pass Chinese literals through the Windows locale codec.
                value=f'{value.year:04d}年{value.month:02d}月{value.day:02d}日'
            if isinstance(value,Decimal):value=format(value,'f')
            span=merged.get((y,x),(1,1));descriptor=getattr(ws,'_report_cells',{}).get(c.coordinate,{})
            display='' if value is None else str(value)
            if descriptor.get('display_price_to_cents') and value is not None:
                display = money(Decimal(str(descriptor['value'])))
            elif isinstance(c.value,(int,float,Decimal)):
                fmt=descriptor.get('format')
                places={'money':2,'tons':2,'count':0}.get(fmt)
                if fmt == 'volume' and ws.title in ('销售快报', '快报明细'):places=2
                if places is not None:
                    with localcontext() as context:
                        context.prec=50
                        display=format(Decimal(str(c.value)).quantize(Decimal(1).scaleb(-places),rounding=ROUND_HALF_UP),'f')
                if c.number_format == 'General':
                    display=format(Decimal(str(c.value)), 'f')
                    if '.' in display:display=display.rstrip('0').rstrip('.')
            style={'textAlign':c.alignment.horizontal if c.alignment.horizontal not in (None,'general') else 'right' if isinstance(c.value,(int,float,Decimal)) else 'left',
                   'verticalAlign':{'center':'middle'}.get(c.alignment.vertical,c.alignment.vertical or 'middle'),
                   'fontFamily':c.font.name or '宋体','fontWeight':'bold' if c.font.bold else 'normal','fontSize':f'{c.font.sz or 11}pt',
                   'whiteSpace':'pre-wrap' if c.alignment.wrap_text else 'pre','lineHeight':'normal'}
            if c.font.color and c.font.color.type=='rgb':style['color']='#'+c.font.color.rgb[-6:]
            for side in ('left','right','top','bottom'):
                border=getattr(c.border,side)
                weight='2px' if border.style in ('medium','thick','double') else '1px'
                line=border.style if border.style in ('dashed','dotted','double') else 'solid'
                color='#'+border.color.rgb[-6:] if border.color and border.color.type=='rgb' else '#000'
                style['border'+side.title()]=f'{weight} {line} {color}' if border.style else 'none'
            cells.append(dict(address=c.coordinate,column=x,value=value,display=display,rowspan=span[0],colspan=span[1],descriptor=descriptor,style=style))
        rows.append(dict(number=y,height=getattr(ws,'_report_screen_heights',{}).get(y,ws.row_dimensions[y].height or 22),cells=cells,action=getattr(ws,'_report_rows',{}).get(y)))
        role = getattr(ws, '_report_row_roles', {}).get(y)
        if role:
            rows[-1]['review_role'] = role
    return dict(review_layout=getattr(ws, '_report_review_layout', None), calculation_inputs={k:v for k,v in ws._report_cells.items() if k.startswith('@')},review_outputs=getattr(ws,'_report_outputs',[]),checks=getattr(ws,'_report_checks',[]),name=ws.title,editing_only=getattr(ws,'_report_editing_only',False),rows=rows,widths=[ws.column_dimensions[get_column_letter(i)].width or 13 for i in range(1,width+1)],print_area=str(ws.print_area),orientation=ws.page_setup.orientation,fit_height=ws.page_setup.fitToHeight,screen_sections=getattr(ws,'_report_screen_sections',None))
