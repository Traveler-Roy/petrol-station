"""One worksheet layout for browser editing and exported customer main sheets.

Bindings are presentation metadata only; Excel receives values and print layout,
never editor controls. Financial values still come from the confirmed model.
"""
from datetime import date, datetime
from decimal import Decimal, localcontext, ROUND_HALF_UP
from copy import deepcopy
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, Border, Side, PatternFill
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
from .confirmed_report_models import cell, metric
from .excel_renderer import descriptor_value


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
    if descriptor.get('partial') and out.value is not None and not getattr(ws,'_report_numeric_partial',False):
        # The qualifier is part of the exported cell, not a screen-only badge.
        with localcontext() as context:
            context.prec = 50
            amount = Decimal(str(descriptor['value'])).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        out.value = f"{amount:f}（{descriptor['display_note']}）"
    if descriptor.get('fact_target',{}).get('field') in ('scope','kind'):
        out.value={'detail':'明细','summary':'汇总','price_discount':'价差优惠','consumption_redemption':'消费抵扣','other_confirmed':'其他已核对优惠'}.get(out.value,out.value)
    if isinstance(out.value, str):
        out.data_type = 's'
    out.number_format = {'money': '0.00', 'price': '0.############', 'volume': '0.############', 'tons': '0.0000', 'count': '0'}.get(descriptor.get('format'), 'General')
    out.comment = Comment(f"{descriptor.get('source', '')}；{descriptor.get('status', '')}；{descriptor.get('display_note', '')}", '来源')
    ws._report_cells[coordinate] = descriptor


def bound(data, group, field, *, index=None, **identity):
    target = dict(group=group, field=field, **identity)
    if index is not None:
        target['index'] = index
    rows = [data] if group in ('discount','report') else data.get(group, [])
    found = rows[index] if index is not None and index < len(rows) else next((r for r in rows if all(r.get(k) == v for k,v in identity.items())), {})
    value = found.get(field) if not field.startswith('report_channels.') else (found.get('report_channels') or {}).get(field.split('.')[1])
    return cell(value, format='text' if field in ('oil','source','evidence_key','group_key','kind','scope','discount_source','payment_note','payment_fuel_note','payment_recharge_note','payment_non_oil_note','original_order_no','refunded_at','channel_id','source_event_id','manually_confirmed') else 'money' if group in ('settlements','discount','discount_evidence','_refunds') else 'volume',
                status='confirmed' if data.get('confirmed') else 'reference', source=data.get('source', ''), fact_target=target)


def base(ws, title, width, end):
    ws._report_cells = {}
    ws._report_rows = {}
    ws.merge_cells(start_row=1,start_column=1,end_row=1,end_column=width)
    ws.cell(1,1,title).data_type='s'
    ws.row_dimensions[1].height=30
    for row in ws.iter_rows(min_row=1,max_row=end,min_col=1,max_col=width):
        for c in row:
            c.font=Font(name='宋体',size=11,bold=c.row<=3)
            c.alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
            c.border=Border(**{side:Side(style='thin') for side in ('left','right','top','bottom')})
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
        ws._report_reference = view.get('preview_reference', False)
        for col,label in enumerate(('品名','销量（升数）','销量（吨）','前日销量','增减情况','车流量（辆）','累计数量'),1):ws.cell(2,col,label)
        for row,values in enumerate(rows+[model['summary_block']['total_row']],3):
            for col,descriptor in enumerate(values[:7],1):put(ws,f'{get_column_letter(col)}{row}',descriptor)
        ws.cell(end,1,'油充值金额');put(ws,f'B{end}',metric(view,'recharge_principal'))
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
        prepare_payment_sheet(ws,f'{day.year}年{day.month}月{day.day}日{shift_input["station_name"]}班结收款明细',max(21,width))
        ws._report_numeric_partial=True
        ws._report_reference = view.get('preview_reference', False)
        for col,label in enumerate(block['headers'],1):
            ws.cell(2 if col<=3 else 3,col,label).data_type='s'
            if col<=3:ws.merge_cells(start_row=2,start_column=col,end_row=3,end_column=col)
        ws.merge_cells('D2:R2')
        for row,values in enumerate(block['rows'],4):
            for col,descriptor in enumerate(values,1):put(ws,f'{get_column_letter(col)}{row}',descriptor)
        bonus=bound(data,'report','recharge_bonus_total')
        if 'recharge_bonus_total' not in data:
            bonus['value']=block['rows'][1][7]['value']
            bonus['pending']=bonus['value'] is None
        bonus.update(format='money',source='当日充值赠金；本表充值合计含赠金，资金看板本金和资金流入不含赠金')
        put(ws,'H5',bonus)
        ws._report_cells['J5']['detail_action']='refunds'
        ws._report_rows[5]={'group':'_refunds','label':'充值退款明细'}
        for row,field in enumerate(('payment_fuel_note','payment_recharge_note','payment_non_oil_note'),4):
            note=bound(data,'report',field)
            note.update(placeholder='备注（选填）',source='本行业务备注；选填',pending=False)
            put(ws,f'T{row}',note)
        returned=bound(data,'report','return_oil_amount')
        returned.update(format='money',source='凭证列明的回罐金额；与回罐升数分开，不计实收或优惠')
        put(ws,'R4',returned)
        for col,descriptor in enumerate(block['total_row'],1):put(ws,f'{get_column_letter(col)}8',descriptor)
        # The model's accounting explanation belongs outside the original notes
        # total cell; it is not a customer-entered remark or a summed amount.
        put(ws,'T8',cell(None,format='text'))
        put(ws,'R8',{k:v for k,v in returned.items() if k!='fact_target'})
        from .confirmed_report_models import numeric
        if any(numeric(r.get('recharge_bonus')) not in (None,0) for r in data.get('settlements',[])):
            ws['A7']='返利分项（已有）'
            for col,identifier in enumerate(block.get('channel_ids',[]),1):
                if identifier:put(ws,f'{get_column_letter(col)}7',bound(data,'settlements','recharge_bonus',channel_id=identifier))
        # Compact evidence is part of the printed report notes, with the same cells
        # in the browser. It is not a second financial entry form.
        ws.merge_cells('A9:O11')
        note=bound(data,'report','payment_note')
        note.update(placeholder='备注（选填）：回罐原因、电汇说明等', source='客户原表备注区；选填，不影响生成', pending=False)
        put(ws,'A9',note)
        from datetime import timedelta
        next_day=day+timedelta(days=1)
        boundary=str(shift_input.get('business_day_boundary') or '08:00')
        ws['T9']=f'交接班时间：{day.day}日{boundary}至{next_day.day}日{boundary}'
        ws._report_rows[6]={'action':'channel','label':'新增收款渠道'}
        restore_payment_number_formats(ws)
        # Keep the customer's A1:U11 page intact. Existing confirmed discounts
        # and evidence remain editable on a separate, shared preview/export sheet.
        evidence_sheet=document.create_sheet('优惠核对明细')
        base(evidence_sheet,heading+' 优惠核对明细',6,7+len(data.get('discount_evidence',[])))
        evidence_sheet._report_reference=view.get('preview_reference',False)
        evidence_sheet['A2']='已核对优惠金额';evidence_sheet['C2']='优惠凭证来源';evidence_sheet['E2']='待核对差额（非优惠）'
        evidence_sheet.merge_cells('A3:B3');evidence_sheet.merge_cells('C3:D3');evidence_sheet.merge_cells('E3:F3')
        put(evidence_sheet,'A3',metric(view,'discount') if data.get('discount_evidence') else bound(data,'discount','discount_amount'))
        put(evidence_sheet,'C3',bound(data,'discount','discount_source'))
        put(evidence_sheet,'E3',metric(view,'unexplained_difference'))
        evidence_sheet.merge_cells('A4:F4');evidence_sheet['A4']='班结主表差额按应收减实收计算；这里只记录有凭证的优惠，不将负差额转为正优惠。'
        for i,evidence in enumerate(data.get('discount_evidence',[])):
            row=6+i
            for col,field in enumerate(('source','evidence_key','group_key','scope','kind','amount'),1):
                put(evidence_sheet,f'{get_column_letter(col)}{row}',bound(data,'discount_evidence',field,index=i))
            evidence_sheet._report_rows[row]={'group':'discount_evidence','index':i,'label':'优惠凭证'}
        for col,label in enumerate(('凭证来源','凭证编号','核对范围编号','明细／汇总','优惠分类','优惠金额'),1):evidence_sheet.cell(5,col,label)
        evidence_sheet._report_rows[5]={'group':'discount_evidence','label':'优惠凭证'}
        refunds=view.get('report_refund_rows') or []
        if not refunds:
            return [ws,evidence_sheet]
        detail=document.create_sheet('充值卡退款明细')
        base(detail,heading+' 充值卡退款明细',7,3+len(refunds))
        detail._report_reference=view.get('preview_reference',False)
        fields=('original_order_no','refunded_at','channel_id','amount','source_event_id','source','manually_confirmed')
        for col,label in enumerate(('原充值订单号','实际退款时间','实际退款渠道','退款金额','退款流水号（无编号可留空）','凭证说明','逐笔核对'),1):detail.cell(2,col,label)
        for i,record in enumerate(refunds):
            for col,field in enumerate(fields,1):
                descriptor=bound({'_refunds':refunds,'confirmed':record.get('status')=='confirmed'},'_refunds',field,index=i)
                put(detail,f'{get_column_letter(col)}{i+3}',descriptor)
                if field=='channel_id':
                    detail.cell(i+3,col).value=next((c['label'] for c in view['channels'] if c['channel_id']==record.get(field)),None)
                if field=='manually_confirmed':
                    detail.cell(i+3,col).value='已逐笔核对' if record.get(field) in (True,'true') else '待核对'
            detail._report_rows[i+3]={'group':'_refunds','index':i,'label':'充值退款明细'}
        detail.merge_cells(start_row=3+len(refunds),start_column=1,end_row=3+len(refunds),end_column=7)
        detail.cell(3+len(refunds),1,'按实际退款业务日扣减资金；资料不全可保存草稿，核对完整后才计入退款合计。')
        detail.page_setup.fitToHeight=0
        return [ws,evidence_sheet,detail]
    from .handover_layout import write_customer_handover
    layout=write_customer_handover(document,workbook,shift_input)
    capacity=layout['total_row']-19
    sheets=[s for s in document if s.title.startswith(('油交接班表','油交接班续页'))]
    # Explicit linked rows carry the same facts as the price tiers, so edits to
    # gross/returns calculate the tier net once. Unlinked historical rows retain
    # their original identities and are never guessed or silently merged.
    tiers=data.get('price_tiers',[]);pumps=data.get('pumps',[])
    linked={r.get('report_row_id'): (i,r) for i,r in enumerate(pumps) if r.get('report_row_id')}
    needed=max(1,(len(tiers)+capacity-1)//capacity)
    while len(sheets)<needed:
        ws=document.copy_worksheet(sheets[0]);ws.title=f'油交接班续页{len(sheets)+1}'
        ws.print_area=f"A1:M{layout['signature_row']+1}"
        ws.oddFooter.right.text=sheets[0].oddFooter.right.text
        sheets.append(ws)
    for page,ws in enumerate(sheets):
        ws._report_cells={};ws._report_rows={}
        ws._report_reference = view.get('preview_reference', False)
        ws.merge_cells('A2:H2')
        ws.oddFooter.center.text=f'第{page+1}/{len(sheets)}页'
        # A copied continuation page must not repeat the first page's readings.
        for row in range(4,17):
            for col in range(1,11):ws.cell(row,col).value=None
        for gi,values in enumerate(model['gun_block']['rows'][page*26:(page+1)*26]):
            row=4+gi%13;col=1+(gi//13)*5
            for offset,index in enumerate((0,1,3,4,5)):
                put(ws,f'{get_column_letter(col+offset)}{row}',values[index])
        tank_rows=[r for r in model['tank_block']['rows'] if r[0].get('key')]
        tank_capacity=layout['signature_row']-layout['tank_header_row']-1
        for row in range(layout['tank_header_row']+1,layout['signature_row']):
            for col in range(1,10):ws.cell(row,col).value=None
        for ti,values in enumerate(tank_rows[page*tank_capacity:(page+1)*tank_capacity],layout['tank_header_row']+1):
            for col,value in enumerate(values[:9],1):put(ws,f'{get_column_letter(col)}{ti}',value)
            ws._report_rows[ti]={'group':'legacy-tank','index':page*tank_capacity+ti-layout['tank_header_row']-1,'label':'实体罐'}
        # The template supplies headings, merged cells, gun/tank/signature slots.
        for row in range(19,layout['total_row']):
            for col in range(1,11):ws.cell(row,col).value=None
        for index,tier in enumerate(tiers[page*capacity:(page+1)*capacity],page*capacity):
            row=19+index%capacity
            for col,field in (('A','oil'),('I','unit_price')):put(ws,f'{col}{row}',bound(data,'price_tiers',field,index=index))
            pair=linked.get(tier.get('report_row_id'))
            if pair:
                pi,pump=pair
                for col,field in (('B','gross_liters'),('C','returned_liters')):put(ws,f'{col}{row}',bound(data,'pumps',field,index=pi))
                put(ws,f'D{row}',cell(tier.get('net_liters'),format='volume',source='本行走字数－回罐；三表共用'))
            else:
                put(ws,f'D{row}',bound(data,'price_tiers','net_liters',index=index))
            for col,key in (('E','cash'),('F','member'),('G','bank'),('H','third_party')):
                put(ws,f'{col}{row}',bound(data,'price_tiers','report_channels.'+key,index=index))
            from .confirmed_report_models import numeric
            price=numeric(tier.get('unit_price'))
            for col,key,label in (('J','cash','现金'),('K','bank','银行卡'),('L','third_party','第三方'),('M','member','IC卡')):
                volume=numeric((tier.get('report_channels') or {}).get(key))
                with localcontext() as context:
                    context.prec=50
                    amount=(volume*price).quantize(Decimal('.01'),rounding=ROUND_HALF_UP) if volume is not None and price is not None else None
                put(ws,f'{col}{row}',cell(str(amount) if amount is not None else None,format='money',source=f'本行{label}升数×单价；分类计算金额，不替代实际收款'))
            ws._report_rows[row]={'group':'price_tiers','index':index,'label':'油品单价行'}
        if not tiers and page==0:ws._report_rows[19]={'group':'price_tiers','index':-1,'label':'油品单价行'}
        for col,key in (('B','gross_liters'),('C','returned_liters')):
            from .confirmed_report_models import total
            page_pumps=[linked[t['report_row_id']][1] for t in tiers[page*capacity:(page+1)*capacity] if t.get('report_row_id') in linked]
            put(ws,f"{col}{layout['total_row']}",cell(total(r.get(key) for r in (pumps if len(sheets)==1 else page_pumps)),format='volume',source='本页走字与回罐合计'))
        page_net=cell(total(t.get('net_liters') for t in tiers[page*capacity:(page+1)*capacity]),format='volume',source='本页净量合计')
        put(ws,f"D{layout['total_row']}",metric(view,'net_liters') if len(sheets)==1 else page_net)
        for col in ('E','F','G','H','J','K','L','M'):
            from .confirmed_report_models import total
            vals=[ws[f'{col}{r}'].value for r in range(19,19+len(tiers[page*capacity:(page+1)*capacity]))]
            put(ws,f"{col}{layout['total_row']}",cell(total(vals),format='money' if col in ('J','K','L','M') else 'volume',source='本页分类合计；缺项不补零'))
        # Preserve unlinked previously saved pump inputs, including duplicate oils.
        unlinked=[(i,r) for i,r in enumerate(pumps) if not r.get('report_row_id')]
        if unlinked and page==0:
            for offset,(index,pump) in enumerate(unlinked,47):
                for col,field in (('A','oil'),('B','gross_liters'),('C','returned_liters')):put(ws,f'{col}{offset}',bound(data,'pumps',field,index=index))
                ws._report_rows[offset]={'group':'pumps','index':index,'label':'原有走字记录'}
            ws.print_area=f'A1:M{46+len(unlinked)}'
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
            if isinstance(value,(date,datetime)):value=value.strftime('%Y年%m月%d日')
            if isinstance(value,Decimal):value=format(value,'f')
            span=merged.get((y,x),(1,1));descriptor=getattr(ws,'_report_cells',{}).get(c.coordinate,{})
            display='' if value is None else str(value)
            if isinstance(c.value,(int,float,Decimal)):
                fmt=descriptor.get('format')
                places={'money':2,'tons':4,'count':0}.get(fmt)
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
            cells.append(dict(address=c.coordinate,value=value,display=display,rowspan=span[0],colspan=span[1],descriptor=descriptor,style=style))
        rows.append(dict(number=y,height=ws.row_dimensions[y].height or 22,cells=cells,action=getattr(ws,'_report_rows',{}).get(y)))
    return dict(name=ws.title,rows=rows,widths=[ws.column_dimensions[get_column_letter(i)].width or 13 for i in range(1,width+1)],print_area=str(ws.print_area),orientation=ws.page_setup.orientation,fit_height=ws.page_setup.fitToHeight)
