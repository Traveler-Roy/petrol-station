"""Customer handover table with daily row counts and flowing signature slots."""
from __future__ import annotations

from copy import deepcopy, copy
from datetime import date
from pathlib import Path
from math import ceil

from openpyxl.styles import Font, Alignment, Border, Side
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter

from .handover_template import LAYOUT
from .tank_report_arithmetic import tank_outflow
from . import report_calculations as calculations


def layout_for_reference(path=None):
    layout = deepcopy(LAYOUT)
    if not path:
        return layout
    # References supply section markers and formatting. The daily record counts
    # are applied later, independently of the reference's reserved rows.
    import pandas as pd
    frame = pd.read_excel(path, sheet_name=0, header=None).fillna('')
    signatures = [i+1 for i, row in frame.iterrows() if str(row.iloc[0]).strip().startswith('交班班长：')]
    tanks = [i+1 for i, row in frame.iterrows() if str(row.iloc[0]).strip() == '罐号']
    totals = [i+1 for i, row in frame.iterrows() if str(row.iloc[0]).strip() == '合计']
    if not signatures or not tanks or not totals or tanks[0] - totals[0] != 1 or signatures[0] - tanks[0] < 2:
        raise ValueError('上传交接班原表的签字／库存位置无法识别，请核对原表；未擅自改版。')
    signature, tank, total = signatures[0], tanks[0], totals[0]
    if total < 20:
        raise ValueError('上传交接班原表分类区无法识别。')
    # All supplied customer variants share the A:J two-column gun/header format.
    expected = ['品种','枪号','接班字码','交班字码','走字数'] * 2
    if [str(v).strip() for v in frame.iloc[2,:10]] != expected:
        raise ValueError('上传交接班原表油枪布局不受支持，请核对原表；未擅自改版。')
    def original_row(row):
        if row <= 18: return row
        if row < total: return 19
        if row == total: return 37
        if row == tank: return 38
        if row < signature: return min(43, 39 + row-tank-1)
        return 44
    layout['cell_styles'] = [LAYOUT['cell_styles'][original_row(row)-1] for row in range(1,signature+1)]
    layout['heights'] = [LAYOUT['heights'][original_row(row)-1] for row in range(1,signature+1)]
    layout['labels'] = {f'{i+1},{j+1}':str(frame.iloc[i,j]) for i in [0,2,16,17,total-1,tank-1,signature-1]
                        for j in range(10) if isinstance(frame.iloc[i,j],str) and frame.iloc[i,j]}
    layout.update(signature_row=signature,tank_header_row=tank,total_row=total)
    if Path(path).suffix.lower()=='.xls':
        import xlrd
        sheet=xlrd.open_workbook(str(path),formatting_info=True).sheet_by_index(0)
        layout['widths']=[sheet.colinfo_map[j].width/256 if j in sheet.colinfo_map else LAYOUT['widths'][j] for j in range(10)]
        layout['heights']=[sheet.rowinfo_map[i].height/20 if i in sheet.rowinfo_map else layout['heights'][i] for i in range(signature)]
        layout['merges']=[list(m) for m in sheet.merged_cells if m[1]<=signature and m[3]<=10]
    else:
        from openpyxl import load_workbook
        sheet=load_workbook(path).worksheets[0]
        layout['widths']=[sheet.column_dimensions[get_column_letter(j+1)].width for j in range(10)]
        layout['heights']=[sheet.row_dimensions[i+1].height or layout['heights'][i] for i in range(signature)]
        layout['merges']=[[r.min_row-1,r.max_row,r.min_col-1,r.max_col] for r in sheet.merged_cells.ranges if r.max_row<=signature and r.max_col<=10]
    return layout


def resize_layout(layout, price_count, tank_count, gun_count):
    """Retain reference formatting, but size each section to today's records.

    An empty section has one insertion slot. Printing may span paper pages;
    it never creates another editable copy of the handover form.
    """
    result = deepcopy(layout)
    gun_height = max(13, ceil(gun_count / 2))
    total, tank, signature = (layout[key] for key in ('total_row', 'tank_header_row', 'signature_row'))
    source_rows = (list(range(1, 4)) + [min(16, 4+i) for i in range(gun_height)]
                   + [17, 18] + [min(total-1, 19+i) for i in range(max(1, price_count))]
                   + [total, tank] + [min(signature-1, tank+1+i) for i in range(max(1, tank_count))]
                   + [signature])
    positions = {}
    for new, old in enumerate(source_rows, 1):
        positions.setdefault(old, new)
    result['cell_styles'] = [deepcopy(layout['cell_styles'][old-1]) for old in source_rows]
    result['heights'] = [layout['heights'][old-1] for old in source_rows]
    result['labels'] = {}
    for key, value in layout['labels'].items():
        row, col = map(int, key.split(','))
        if row in positions:
            result['labels'][f'{positions[row]},{col}'] = value
    result['merges'] = [[positions[r0+1]-1, positions[r1], c0, c1]
                        for r0, r1, c0, c1 in layout['merges']
                        if r0+1 in positions and r1 in positions]
    result.update(total_row=positions[total], tank_header_row=positions[tank],
                  signature_row=positions[signature], price_start_row=positions[18]+1,
                  price_header_row=positions[17], gun_height=gun_height)
    return result


def write_customer_handover(document, workbook, shift_input, *, row_counts=None):
    layout=layout_for_reference(shift_input.get('handover_reference_path'))
    data=calculations.classified_report_data(workbook,shift_input)
    rows=data['rows'] if data['confirmed'] else []
    guns,_=calculations.handover_gun_rows(shift_input)
    from .fixed_tank_report import fixed_tank_rows
    tanks=fixed_tank_rows(shift_input.get('tank_rows'))
    counts = (row_counts[0], len(tanks), row_counts[2]) if row_counts else (len(rows), len(tanks), len(guns))
    layout = resize_layout(layout, *counts)
    start = layout['price_start_row']
    # One logical worksheet. Excel handles vertical pagination at print time.
    ws=document.create_sheet('油交接班表',0)
    styles = {}
    for r, indexes in enumerate(layout['cell_styles'],1):
        ws.row_dimensions[r].height=layout['heights'][r-1]
        for c,index in enumerate(indexes,1):
            cell=ws.cell(r,c)
            if index not in styles:
                spec=layout['styles'][str(index)]
                cell.font=Font(**spec['font']);cell.alignment=Alignment(**spec['alignment'])
                cell.border=Border(**{k:Side(style='thin' if value else None) for k,value in spec['border'].items()})
                cell.number_format=spec['number_format'] or 'General'
                styles[index] = copy(cell._style)
            else:
                cell._style = copy(styles[index])
    for c,width in enumerate(layout['widths'],1):ws.column_dimensions[get_column_letter(c)].width=width
    for key,value in layout['labels'].items():
        r,c=map(int,key.split(','));ws.cell(r,c,value)
    for r0,r1,c0,c1 in layout['merges']:ws.merge_cells(start_row=r0+1,end_row=r1,start_column=c0+1,end_column=c1)
    ws['A2']=f"站名：{shift_input.get('station_name','')}"
    ws['I2']=date.fromisoformat(shift_input['business_date']);ws['I2'].number_format='yyyy年m月d日'
    for index,item in enumerate(guns):
        row=4+index%layout['gun_height'];col=1+(index//layout['gun_height'])*5
        for offset,key in enumerate(['oil','gun_no','start_meter','end_meter','walk_liters']):
            ws.cell(row,col+offset,item.get(key))
    page_rows=rows[:counts[0]]
    for r,item in enumerate(page_rows,start):
        values=[item['oil'],item['walk_volume'],item['returned'],item['net_volume']]
        values += [item['channels'][key]['volume'] for key in ['现金','IC卡','银行卡','第三方']]
        values += [item['unit_price'],round(item['channels']['现金']['volume']*item['unit_price'],2)]
        values += [round(item['channels'][key]['volume']*item['unit_price'],2) for key in ('银行卡','第三方','IC卡')]
        for c,value in enumerate(values,1):ws.cell(r,c,value)
    for c in [2,3,4,5,6,7,8,10,11,12,13]:
        if page_rows:ws.cell(layout['total_row'],c,sum(ws.cell(r,c).value or 0 for r in range(start,start+len(page_rows))))
    ws.cell(layout['price_header_row'],10).comment=Comment('沿用客户原表：J列为现金升数×单价；整单及渠道结算见确认财务附表，不能作为全部销售金额。','系统')
    if not data['confirmed'] and row_counts is None:
        ws.cell(start,4,'分类明细待确认')
    keys=['tank_no','oil','opening_total_height','opening_water_height','opening_liters','incoming_liters','transfer_liters','closing_total_height','closing_liters']
    for index,item in enumerate(tanks[:counts[1]],layout['tank_header_row']+1):
        for c,key in enumerate(keys,1):ws.cell(index,c,item.get(key))
        ws.cell(index,10,tank_outflow(item.get('opening_liters'),item.get('incoming_liters'),item.get('closing_liters')))
    for col,label,key in [(1,'交班班长：','handover_leader'),(4,'接班班长：','takeover_leader'),(7,'收银员：','cashier'),(9,'记账员：','bookkeeper')]:
        ws.cell(layout['signature_row'],col,label+str(shift_input.get(key) or ''))
    # Give each signature its own area; never spill a name into a neighbour.
    ws.cell(layout['tank_header_row'],9,'交班净\n油升数')
    ws.cell(layout['tank_header_row'],10,'本班出油\n升数')
    outflow_header=ws.cell(layout['tank_header_row'],10)
    outflow_header._style=copy(ws.cell(layout['tank_header_row'],9)._style)
    outflow_header.border=Border(**{side:Side(style='thin') for side in ('left','right','top','bottom')})
    signature = layout['signature_row']
    for merged in list(ws.merged_cells.ranges):
        if merged.min_row == signature and merged.max_row == signature:
            ws.unmerge_cells(str(merged))
    for left,right in ((1,3),(4,6),(7,8),(9,13)):
        ws.merge_cells(start_row=signature,end_row=signature,start_column=left,end_column=right)
    # Original workbook has bank/third-party/member amount columns K:M.
    # Preserve the customer columns while allowing section rows to move.
    for col,label in ((10,'现金金额'),(11,'银行卡金额'),(12,'第三方金额'),(13,'IC卡金额')):
        ws.cell(layout['price_header_row'],col,label)
        ws.column_dimensions[get_column_letter(col)].width=15
        for row in range(layout['price_header_row'],layout['total_row']+1):
            ws.cell(row,col)._style=copy(ws.cell(row,10)._style)
    ws.print_area=f"A1:M{layout['signature_row']+1}"
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.orientation='portrait';ws.page_setup.paperSize=ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0
    ws.oddFooter.center.text='第&P/&N页'
    ws.oddFooter.left.size=7
    ws.oddFooter.center.size=8
    ws.oddFooter.right.text='正式' if shift_input.get('report_mode') == 'formal' else '参考预览（非正式）'
    ws.oddFooter.right.size=8
    return layout
