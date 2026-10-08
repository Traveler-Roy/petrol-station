from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .analytics import normalize_oil_name
from .models import OrderWorkbook
from .shift import calculate_tank_rows
from .report_models import build_payment_model, build_sales_model, build_handover_model
from . import report_calculations as calculations
from . import excel_renderer
from .excel_renderer import (
    BORDER, CARD_FILL, COUNT_FORMAT, HEADER_FILL, HEADER_FONT, INPUT_FILL,
    MONEY_FORMAT, MUTED, NOTE_FILL, SECTION_FILL, SECTION_FONT, SMALL_FONT,
    TEXT_FORMAT, TOTAL_FILL, VOLUME_FORMAT, finish_sheet as _finish_sheet,
    header_row as _header_row, save_workbook as _save, section as _section,
    set_widths as _set_widths, style_table as _style_table,
    summary_card as _summary_card, title as _title,
)
from .report_calculations import (
    CLASSIFIED_PAYMENT_CHANNELS, date_text as _date_text,
    number as _num,
)


def _write_confirmed_report(kind, order_workbook, shift_input, output_dir):
    """Original report sheets consume the same models as the preview."""
    builders = {'sales_daily': build_sales_model, 'payment_detail': build_payment_model, 'shift_handover': build_handover_model}
    names = {'sales_daily': ('销售快报', '销售日报'), 'payment_detail': ('客户收款对照', '收款明细'), 'shift_handover': ('油交接班表', '油交接班表')}
    model = builders[kind](order_workbook, shift_input)
    sheet_name, file_name = names[kind]
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    date = _date_text(order_workbook, shift_input.get('business_date'))
    main = model['customer_block'] if kind == 'payment_detail' else model['summary_block'] if kind == 'sales_daily' else model['pump_block']
    width = max(len(main['headers']), 8)
    _title(ws, f"{date} {shift_input.get('station_name', '')} {file_name}", width)
    ws.merge_cells(start_row=2,start_column=1,end_row=2,end_column=width)
    rule_label = '参考预览（确认数据不完整）' if model['meta'].get('reference_only', True) else '确认泵码财务'
    ws.cell(2,1,rule_label+'；财务规则：'+model['meta']['financial_rule_version']+'；缺失数值留空，真实零值保留0。')
    cursor = excel_renderer.model_block(ws, 3, main)
    ws.print_title_rows='1:4'
    for note in model.get('notes',[]):
        ws.merge_cells(start_row=cursor,start_column=1,end_row=cursor,end_column=width)
        ws.cell(cursor,1,note).alignment=Alignment(wrap_text=True,vertical='center')
        ws.row_dimensions[cursor].height=38
        cursor+=1
    last=excel_renderer.signature_space(ws,cursor+1,width)
    _set_widths(ws,{get_column_letter(column):18 if column>1 else 26 for column in range(1,max(width,ws.max_column)+1)})
    if kind=='payment_detail':
        ws.column_dimensions[get_column_letter(len(main['headers']))].width=48
    _finish_sheet(ws)
    ws.print_area=f'A1:{get_column_letter(ws.max_column)}{last}'
    supporting = [('tier_block','确认挂牌价档'),('financial_block','收款明细' if kind=='payment_detail' else '确认财务汇总')]
    supporting += [('comparison_block','销量对照'),('price_block','快报明细')] if kind=='sales_daily' else [('split_block','确认渠道明细')] if kind=='payment_detail' else [('gun_block','油枪走字'),('classified_block','分类收款辅助资料'),('tank_block','现场实体油罐库存')]
    supporting += [(key, name) for key,name in [('order_reference_block','订单参考（非正式指标）'),('order_split_reference_block','订单渠道参考'),('price_reference_block','订单价档参考')]]
    for key,name in supporting:
        item=model.get(key)
        if not item:
            continue
        sheet=wb.create_sheet(name)
        item_width=max(8,len(item['headers']))
        _title(sheet,f"{date} {shift_input.get('station_name','')} {item['title']}",item_width)
        excel_renderer.model_block(sheet,3,item)
        if not item['rows']:
            sheet.cell(5,1,'待录入；缺失不以参考值替代。')
        _set_widths(sheet,{get_column_letter(i):22 for i in range(1,item_width+1)})
        _finish_sheet(sheet)
        sheet.print_title_rows='1:4'
    return _save(wb,output_dir/calculations.report_filename(file_name,order_workbook,shift_input),
                 financial_rule_version=model["meta"]["financial_rule_version"], reference_only=model["meta"].get("reference_only", True))

def _write_sales_report(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: Path) -> Path:
    if "confirmed_financial" in shift_input:
        return _write_confirmed_report("sales_daily", order_workbook, shift_input, output_dir)
    model = build_sales_model(order_workbook, shift_input)
    date = _date_text(order_workbook, shift_input.get("business_date"))
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站")
    density = shift_input.get("density") or {"92#": 0.75, "95#": 0.75, "0#": 0.835}
    shift_report = calculations.shift_report_data(shift_input)
    comparison_values = [[cell["value"] for cell in row] for row in model["comparison_block"]["rows"]] if shift_report else []

    wb = Workbook()
    ws = wb.active
    ws.title = "销售快报"
    _title(ws, f"{date} {station_name}销售日报", 8)

    for index, card in enumerate(model["summary_cards"]):
        label = "订单销量(L)" if index == 0 else card["label"]
        number_format = VOLUME_FORMAT if index == 0 else COUNT_FORMAT if index == 3 else MONEY_FORMAT
        _summary_card(ws, 3, 1 + index * 2, 2, label, card["value"], number_format)

    _section(ws, 7, "订单口径销售明细", 1, 8)
    block = model["summary_block"]
    # Workbook keeps its established column order; values come from the shared model.
    column_order = (0, 1, 2, 3, 4, 6, 5, 7)
    _header_row(ws, 8, [block["headers"][index] for index in column_order])
    for row in block["rows"] + [block["total_row"]]:
        ws.append([excel_renderer.numeric_value(row[index]) for index in column_order])
    row_idx = 9 + len(block["rows"])
    _style_table(ws, 8, row_idx, 1, 8)
    for row in range(9, row_idx + 1):
        ws.cell(row, 2).number_format = VOLUME_FORMAT
        ws.cell(row, 3).number_format = "0.0000"
        ws.cell(row, 7).number_format = COUNT_FORMAT
        for col in [4, 5, 6]:
            ws.cell(row, col).fill = INPUT_FILL
            ws.cell(row, col).font = Font(name="Microsoft YaHei", size=12, color=MUTED)
    for cell in ws[row_idx]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT
    # 口径说明列文本较长：加宽 H 列、强制换行，并按内容行数给足行高，避免截断/跨行重叠
    for row in range(9, row_idx + 1):
        note_cell = ws.cell(row, 8)
        note_cell.alignment = Alignment(wrap_text=True, vertical="center")
        note_width = sum(2 if ord(ch) > 127 else 1 for ch in str(note_cell.value or ""))
        note_lines = max(1, -(-note_width // 36))  # H 列宽 40，扣除边距后每行约 36 字符宽
        ws.row_dimensions[row].height = max(ws.row_dimensions[row].height or 0, note_lines * 16 + 6)

    ws["A15"] = "说明"
    ws["A15"].fill = SECTION_FILL
    ws["A15"].font = SECTION_FONT
    ws.merge_cells("A15:H15")
    if comparison_values:
        total_comparison = comparison_values[-1]
        returned_text = f"{_num(total_comparison[2]):,.2f} L" if total_comparison[2] != "未补录" else "未补录"
        net_text = f"{_num(total_comparison[3]):,.2f} L" if total_comparison[2] != "未补录" else "待回罐确认"
        delta_text = f"{_num(total_comparison[6]):+,.2f} L" if total_comparison[2] != "未补录" else "待回罐确认"
        caliber_text = (
            f"班报泵码毛走字 {_num(total_comparison[1]):,.2f} L，回罐修订 {returned_text}，"
            f"泵码净销量 {net_text}，净差异 {delta_text}；差异仅用于核对，不改写订单销量和销售额。"
        )
    else:
        caliber_text = "未导入综合班报，泵码毛走字和净销量暂不可核对。"
    ws["A16"] = f"销售日报主表固定使用订单销量。{caliber_text}前日销量、增减和累计吨数也使用订单口径；累计吨数自本地最早业务日起算，非开站累计。"
    ws.merge_cells("A16:H16")
    ws["A16"].fill = NOTE_FILL
    ws["A16"].font = SMALL_FONT
    ws["A16"].alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[16].height = 60

    if shift_report:
        # 双口径并列：油机毛走字 + 净销量（毛-回罐补录）+ 订单口径，三口径差异并列可见
        _section(ws, 18, "销量口径对照（订单销量 / 泵码毛走字 / 泵码净销量）", 1, 8)
        _header_row(ws, 19, ["油品", "泵码毛走字/L", "回罐修订/L", "泵码净销量/L", "订单销量/L", "差异(毛-订单)/L", "差异(净-订单)/L", "口径说明"])
        compare_row = 20
        for row_values in comparison_values:
            for col, value in enumerate(row_values, 1):
                ws.cell(compare_row, col, value)
            compare_row += 1
        _style_table(ws, 19, compare_row - 1, 1, 8)
        for row in range(20, compare_row):
            for col in range(2, 8):
                ws.cell(row, col).number_format = VOLUME_FORMAT
        for cell in ws[compare_row - 1]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT

    detail = wb.create_sheet("快报明细")
    _title(detail, "快报明细", 9)
    # 过滤未启用油品（销量和应收都为 0 的行，如 -10#）
    oil_sales_rows = [
        row
        for row in (shift_report or {}).get("oils") or []
        if _num(row.get("volume")) or _num(row.get("receivable_amount"))
    ]
    price_block = model["price_block"]
    active_tier_rows = price_block["rows"]
    if active_tier_rows:
        _header_row(detail, 3, ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明"])
        sources = {"人工快报明细": "人工补录", "分类收款明细联动": "分类收款明细联动", "订单单价档": "订单明细·相近单价归并（≤0.02元）"}
        for row in active_tier_rows:
            detail.append([excel_renderer.numeric_value(cell) for cell in row] + [sources.get(row[0].get("source"), "")])
        if price_block["total_row"]:
            detail.append([excel_renderer.numeric_value(cell) for cell in price_block["total_row"]] + ["前日与累计按已导入历史计算"])
    else:
        _header_row(detail, 3, ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明"])
        detail.append(["待录入", None, None, None, None, None, None, None, "人工快报尚未保存确认；订单价档仅供参考。"])
    _style_table(detail, 3, detail.max_row, 1, 9)
    if active_tier_rows:
        traffic_start = 4
        traffic_end = 3 + len(active_tier_rows)
        traffic_row = traffic_start
        while traffic_row <= traffic_end:
            oil = str(detail.cell(traffic_row, 1).value or "")
            group_end = traffic_row
            while group_end < traffic_end and str(detail.cell(group_end + 1, 1).value or "") == oil:
                group_end += 1
            detail.cell(traffic_row, 7).alignment = Alignment(horizontal="center", vertical="center")
            if group_end > traffic_row:
                detail.merge_cells(start_row=traffic_row, start_column=7, end_row=group_end, end_column=7)
            traffic_row = group_end + 1
    uses_shift_oil_rows = bool(oil_sales_rows) and not active_tier_rows
    if uses_shift_oil_rows and shift_report.get("oil_total"):
        for cell in detail[detail.max_row]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT
    elif active_tier_rows:
        # 所有快报明细路径统一包含末行合计；累计吨数按全站合计展示一次。
        for row in range(4, detail.max_row + 1):
            detail.cell(row, 2).number_format = "0.00"
            detail.cell(row, 3).number_format = VOLUME_FORMAT
            detail.cell(row, 4).number_format = "0.0000"
            if isinstance(detail.cell(row, 5).value, (int, float)):
                detail.cell(row, 5).number_format = VOLUME_FORMAT
            if isinstance(detail.cell(row, 6).value, (int, float)):
                detail.cell(row, 6).number_format = VOLUME_FORMAT
            detail.cell(row, 8).number_format = "0.0000"
        for cell in detail[detail.max_row]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT
    else:
        for row in range(4, detail.max_row + 1):
            for col in [5, 6, 8]:
                detail.cell(row, col).fill = INPUT_FILL

    _set_widths(ws, {"A": 14, "B": 15, "C": 14, "D": 16, "E": 17, "F": 16, "G": 14, "H": 40})
    _set_widths(detail, {get_column_letter(i): width for i, width in enumerate([14, 12, 16, 13, 16, 16, 14, 17, 22], 1)})
    freshness = calculations.price_detail_freshness(order_workbook, shift_input)
    for text in freshness["warnings"] + calculations.report_business_notes(shift_input):
        ws.append([text])
    _finish_sheet(ws)
    _finish_sheet(detail)
    reference = wb.create_sheet('订单价档参考')
    block = model['price_reference_block']
    _title(reference, block['title'], 8)
    # Keep reference layout separate from the missing manual quick report.
    excel_renderer.header_row(reference, 3, block['headers'])
    for index,row in enumerate(block['rows'] + ([block['total_row']] if block.get('total_row') else []),4):
        for column,descriptor in enumerate(row,1):
            reference.cell(index,column,excel_renderer.numeric_value(descriptor))
    _style_table(reference,3,reference.max_row,1,8)
    start = 4
    while start <= 3 + len(block['rows']):
        end = start
        while end < 3 + len(block['rows']) and reference.cell(end+1,1).value == reference.cell(start,1).value:
            end += 1
        if end > start:
            reference.merge_cells(start_row=start,start_column=7,end_row=end,end_column=7)
        start=end+1
    _set_widths(reference,{get_column_letter(i):20 for i in range(1,9)})
    _finish_sheet(reference)
    return _save(wb, output_dir / calculations.report_filename("销售日报", order_workbook, shift_input),
                 financial_rule_version=model["meta"]["financial_rule_version"], reference_only=model["meta"].get("reference_only", True))

def _write_payment_report(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: Path) -> Path:
    if "confirmed_financial" in shift_input:
        return _write_confirmed_report("payment_detail", order_workbook, shift_input, output_dir)
    model = build_payment_model(order_workbook, shift_input)
    summary_cards = model["summary_cards"]
    summary_block = model["summary_block"]
    split_block = model["split_block"]
    store_block = model["store_block"]
    pending_block = model["pending_block"]
    date = _date_text(order_workbook, shift_input.get("business_date"))

    wb = Workbook()
    ws = wb.active
    ws.title = "客户收款对照"
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站")
    customer_block = model["customer_block"]
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=20)
    ws.cell(1, 1, f"{date}{station_name}班结收款明细")
    ws.cell(1, 1).fill = SECTION_FILL
    ws.cell(1, 1).font = SECTION_FONT
    ws.row_dimensions[1].height = 32
    for col in (1, 2, 3):
        ws.merge_cells(start_row=2, start_column=col, end_row=3, end_column=col)
        ws.cell(2, col, customer_block["headers"][col - 1])
    ws.merge_cells(start_row=2, start_column=4, end_row=2, end_column=18)
    ws.cell(2, 4, "实收金额")
    for col in range(4, 21):
        ws.cell(3, col, customer_block["headers"][col - 1])
    _style_table(ws, 2, 8, 1, 20)
    for row_index, cells in enumerate(customer_block["rows"] + [customer_block["total_row"]], 4):
        for col, cell in enumerate(cells, 1):
            ws.cell(row_index, col, excel_renderer.numeric_value(cell))
            if col == 2:
                ws.cell(row_index, col).number_format = VOLUME_FORMAT
            elif 3 <= col <= 19:
                ws.cell(row_index, col).number_format = MONEY_FORMAT
            if cell.get("editable"):
                ws.cell(row_index, col).fill = INPUT_FILL
    for cell in ws[7]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT
    ws.merge_cells(start_row=9, start_column=1, end_row=9, end_column=20)
    ws.cell(9, 1, "销售数量采用班报泵码净销量；应收金额采用订单口径。现金等渠道可在报表工作台修订，差额=应收金额−实收金额。")
    ws.cell(9, 1).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[9].height = 32
    _set_widths(ws, {"A": 16, "B": 14, "C": 15, "D": 13, "E": 18, "F": 13, "G": 13, "H": 13, "I": 13, "J": 20, "K": 12, "L": 12, "M": 12, "N": 12, "O": 12, "P": 15, "Q": 19, "R": 14, "S": 16, "T": 40})
    _finish_sheet(ws)

    ws = wb.create_sheet("收款明细")
    table_width = len(split_block["headers"])
    _title(ws, f"{date} {station_name}班结收款明细", table_width)

    _summary_card(ws, 3, 1, 2, summary_cards[0]["label"], summary_cards[0]["value"])
    _summary_card(ws, 3, 3, 2, summary_cards[1]["label"], summary_cards[1]["value"])
    _summary_card(ws, 3, 5, 2, summary_cards[2]["label"], summary_cards[2]["value"])
    _summary_card(ws, 3, 7, 2, summary_cards[3]["label"], summary_cards[3]["value"], COUNT_FORMAT)

    _section(ws, 7, summary_block["title"], 1, table_width)
    _header_row(ws, 8, summary_block["headers"])
    for row_cells in summary_block["rows"] + [summary_block["total_row"]]:
        ws.append([excel_renderer.numeric_value(cell) for cell in row_cells])
    _style_table(ws, 8, 12, 1, 11)
    for row in range(9, 13):
        for col in [2, 3, 4]:
            ws.cell(row, col).number_format = VOLUME_FORMAT
        for col in [5, 6, 7, 9, 10]:
            ws.cell(row, col).number_format = MONEY_FORMAT
        for col in [8, 10, 11]:
            ws.cell(row, col).fill = INPUT_FILL
    for cell in ws[12]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT

    _section(ws, 14, split_block["title"], 1, table_width)
    _header_row(ws, 15, split_block["headers"])
    for row_cells in split_block["rows"]:
        ws.append([excel_renderer.numeric_value(cell) for cell in row_cells])
    if split_block.get("total_row"):
        ws.append([excel_renderer.numeric_value(cell) for cell in split_block["total_row"]])
    split_total_row = 15 + len(split_block["rows"]) + (1 if split_block.get("total_row") else 0)
    _style_table(ws, 15, split_total_row, 1, table_width)
    for row in range(16, split_total_row + 1):
        for col in range(2, table_width + 1):
            ws.cell(row, col).number_format = MONEY_FORMAT
    if split_block.get("total_row"):
        for cell in ws[split_total_row]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT

    _section(ws, 22, store_block["title"], 1, table_width)
    _header_row(ws, 23, store_block["headers"])
    detail_row = 24
    for row_cells in store_block["rows"]:
        ws.append([excel_renderer.numeric_value(cell) for cell in row_cells])
        detail_row += 1
    _style_table(ws, 23, detail_row - 1, 1, 8)
    for row in range(24, detail_row):
        ws.cell(row, 1).number_format = TEXT_FORMAT
        ws.cell(row, 3).number_format = COUNT_FORMAT
        ws.cell(row, 7).number_format = MONEY_FORMAT
        ws.cell(row, 4).fill = INPUT_FILL
        ws.cell(row, 8).fill = INPUT_FILL
        ws.row_dimensions[row].height = 42

    pending_start = detail_row + 2
    _section(ws, pending_start, pending_block["title"], 1, table_width)
    ws.cell(pending_start + 1, 1, pending_block["headers"][0])
    ws.cell(pending_start + 1, 2, pending_block["headers"][1])
    ws.cell(pending_start + 1, 3, pending_block["headers"][2])
    for row_cells in pending_block["rows"]:
        ws.append([excel_renderer.numeric_value(cell) for cell in row_cells])
    pending_end = pending_start + 1 + len(pending_block["rows"])
    _style_table(ws, pending_start + 1, pending_end, 1, 3)
    impact_header_row = pending_start + 1
    ws.merge_cells(start_row=impact_header_row, start_column=3, end_row=impact_header_row, end_column=table_width)
    impact_header = ws.cell(impact_header_row, 3)
    impact_header.fill = HEADER_FILL
    impact_header.font = HEADER_FONT
    impact_header.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in range(pending_start + 2, pending_end + 1):
        for col in range(3, table_width + 1):
            ws.cell(row, col).border = BORDER
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=table_width)
        ws.cell(row, 1).fill = INPUT_FILL
        impact_cell = ws.cell(row, 3)
        impact_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        display_width = sum(2 if ord(char) > 127 else 1 for char in str(impact_cell.value or ""))
        lines = max(1, -(-display_width // 72))
        ws.row_dimensions[row].height = max(32, lines * 18 + 10)

    for text in model.get("notes", []):
        ws.append([text])
    _set_widths(ws, {"A": 20, "B": 14, "C": 13, "D": 12, "E": 13, "F": 13, "G": 12, "H": 13, "I": 13, "J": 24, "K": 11, "L": 12, "M": 13, "N": 11})
    _finish_sheet(ws)
    return _save(wb, output_dir / calculations.report_filename("收款明细", order_workbook, shift_input),
                 financial_rule_version=model["meta"]["financial_rule_version"], reference_only=model["meta"].get("reference_only", True))

def _write_shift_report(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: Path) -> Path:
    if "confirmed_financial" in shift_input:
        return _write_confirmed_report("shift_handover", order_workbook, shift_input, output_dir)
    model = build_handover_model(order_workbook, shift_input)
    wb = Workbook()
    ws = wb.active
    ws.title = "油交接班表"
    table_width = 15
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站")
    _title(ws, f"{station_name} 交接班表", table_width)
    shift_report = calculations.shift_report_data(shift_input)
    shift_start = (shift_report or {}).get("shift_start") or shift_input.get("shift_start", "")
    shift_end = (shift_report or {}).get("shift_end") or shift_input.get("shift_end", "")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=7)
    ws["A2"] = f"站名：{station_name}"
    ws.merge_cells(start_row=2, start_column=8, end_row=2, end_column=15)
    ws["H2"] = f"班次：{shift_start} 至 {shift_end}"
    for cell in (ws["A2"], ws["H2"]):
        cell.font = HEADER_FONT
        cell.fill = CARD_FILL
        cell.alignment = Alignment(vertical="center")
    ws.row_dimensions[2].height = 30

    cursor = 4
    gun_headers = (["品种", "枪号", "油价", "接班字码", "交班字码", "走字数"]
                   if shift_report else ["品种", "枪号", "接班字码", "交班字码", "走字数"])
    gun_rows, gun_warnings = calculations.handover_gun_rows(shift_input)
    block_width = len(gun_headers)
    gun_blocks = [gun_rows[index:index + 11] for index in range(0, max(len(gun_rows), 1), 11)]
    _section(ws, cursor, "油枪走字", 1, table_width)
    header_row = cursor + 1
    for block_index in range(len(gun_blocks)):
        _header_row(ws, header_row, gun_headers, 1 + block_index * block_width)
    for block_index, source in enumerate(gun_blocks):
        start_col = 1 + block_index * block_width
        for offset, item in enumerate(source):
            values = ([item.get("oil"), item.get("gun_no"), item.get("price"), item.get("start_meter"), item.get("end_meter"), item.get("walk_liters")]
                      if shift_report else [item.get("oil"), item.get("gun_no"), item.get("start_meter") if item.get("start_meter") not in (None, "") else "待录入", item.get("end_meter") if item.get("end_meter") not in (None, "") else "待录入", item.get("walk_liters") if item.get("start_meter") not in (None, "") and item.get("end_meter") not in (None, "") else "待录入"])
            for col_offset, value in enumerate(values):
                ws.cell(header_row + 1 + offset, start_col + col_offset, value)
    gun_last_row = header_row + max(11, max((len(block) for block in gun_blocks), default=0))
    gun_last_col = max(table_width, block_width * len(gun_blocks))
    _style_table(ws, header_row, gun_last_row, 1, gun_last_col)
    for block_index, source in enumerate(gun_blocks):
        start_col = 1 + block_index * block_width
        for offset in range(len(source)):
            row = header_row + 1 + offset
            if shift_report:
                ws.cell(row, start_col + 2).number_format = "0.00"
                for col_offset in (3, 4, 5):
                    ws.cell(row, start_col + col_offset).number_format = VOLUME_FORMAT
            else:
                for col_offset in (2, 3, 4):
                    ws.cell(row, start_col + col_offset).number_format = VOLUME_FORMAT
    gun_totals = calculations.handover_gun_totals([row.get("walk_liters") for row in gun_rows], shift_input)
    original_total, revised_total = gun_totals["original_volume"], gun_totals["revised_volume"]
    ws.cell(gun_last_row + 1, 1, f"原始班报毛走字 {original_total:.2f} L；修订后油枪合计 {revised_total:.2f} L；修订差异 {revised_total - original_total:+.2f} L（不改写原始订单）")
    cursor = gun_last_row + 3

    classified = calculations.classified_report_data(order_workbook, shift_input)
    classified_rows, classified_totals = classified["rows"], classified["totals"]
    customer_classified_rows = classified["customer"]
    classified_confirmed, classified_draft = classified["confirmed"], classified["draft"]
    classified_warnings = classified["warnings"]
    classified_section_title = (
        "分类收款明细（客户口径已人工确认；金额=渠道升数×单价）"
        if classified_confirmed
        else "分类收款明细（人工草稿未确认；金额=渠道升数×单价）" if classified_draft
        else "分类收款明细（订单推导预填待核对；金额按订单实付）"
    )
    _section(ws, cursor, classified_section_title, 1, table_width)
    level_one = cursor + 1
    level_two = cursor + 2
    for col, value in enumerate(["品种", "走字数", "回罐", "净销量"], 1):
        ws.merge_cells(start_row=level_one, start_column=col, end_row=level_two, end_column=col)
        ws.cell(level_one, col, value)
    ws.merge_cells(start_row=level_one, start_column=5, end_row=level_one, end_column=9)
    ws.cell(level_one, 5, "分类升数/L")
    ws.merge_cells(start_row=level_one, start_column=10, end_row=level_two, end_column=10)
    ws.cell(level_one, 10, "代表单价")
    ws.merge_cells(start_row=level_one, start_column=11, end_row=level_one, end_column=15)
    ws.cell(level_one, 11, "分类金额/元（人工确认按渠道升数×单价；订单预填按实付金额）")
    for index, channel in enumerate(CLASSIFIED_PAYMENT_CHANNELS):
        ws.cell(level_two, 5 + index, channel)
        ws.cell(level_two, 11 + index, channel)
    for row in range(level_one, level_two + 1):
        for col in range(1, table_width + 1):
            cell = ws.cell(row, col)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    data_row = level_two + 1
    for item in classified_rows:
        values: list[Any] = [item["oil"], item["walk_volume"], item["returned"], item["net_volume"]]
        values.extend(item["channels"][name]["volume"] for name in CLASSIFIED_PAYMENT_CHANNELS)
        values.append(item["unit_price"] if item["unit_price"] is not None else "待录入")
        values.extend(item["channels"][name]["amount"] for name in CLASSIFIED_PAYMENT_CHANNELS)
        for col, value in enumerate(values, 1):
            ws.cell(data_row, col, value)
        data_row += 1
    channel_volume_totals, channel_amount_totals = calculations.classified_channel_totals(
        classified_rows, derive_amounts=classified_confirmed or classified_draft,
    )
    total_values: list[Any] = ["合计", classified_totals["walk_volume"], classified_totals["returned"], classified_totals["net_volume"], *channel_volume_totals, "", *channel_amount_totals]
    for col, value in enumerate(total_values, 1):
        ws.cell(data_row, col, value)
    classified_total_row = data_row
    _style_table(ws, level_one, classified_total_row, 1, table_width)
    for row in range(level_two + 1, classified_total_row + 1):
        for col in list(range(2, 10)) + list(range(11, 16)):
            ws.cell(row, col).number_format = VOLUME_FORMAT if col < 10 else MONEY_FORMAT
    for cell in ws[classified_total_row]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT
    data_row += 1
    meter_text = (
        f"班报泵码毛走字 {classified_totals['meter_volume']:.2f} L；分类表推导走字 {classified_totals['walk_volume']:.2f} L；差异 {classified_totals['meter_delta']:.2f} L。差异仅说明，不分摊到单价或渠道。"
        if shift_report else "未导入综合班报，分类收款明细按订单净销量生成。"
    )
    ws.merge_cells(start_row=data_row, start_column=1, end_row=data_row, end_column=table_width)
    ws.cell(data_row, 1, meter_text).fill = NOTE_FILL
    ws.cell(data_row, 1).font = SMALL_FONT
    ws.cell(data_row, 1).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[data_row].height = 34
    data_row += 1
    review = shift_input.get("payment_review_supplement") or {}
    if review:
        reference_columns = calculations.payment_columns_from_orders(order_workbook, shift_input.get("payment_mapping"))["油品销售"]
        cash = reference_columns["现金"] if review.get("fuel_cash") in (None, "") else _num(review.get("fuel_cash"))
        fuyou = reference_columns["富友收款"] if review.get("fuel_fuyou") in (None, "") else _num(review.get("fuel_fuyou"))
        review_text = f"现金·富友人工对账：油品现金 {cash:.2f} 元，富友 {fuyou:.2f} 元。逐档分类按订单原始支付方式，人工对账调整未摊入具体单价行。"
    else:
        review_text = "现金·富友尚未人工对账；逐档现金数据仅按订单原始支付方式展示。"
    ws.merge_cells(start_row=data_row, start_column=1, end_row=data_row, end_column=table_width)
    ws.cell(data_row, 1, review_text).fill = NOTE_FILL
    ws.cell(data_row, 1).font = SMALL_FONT
    ws.cell(data_row, 1).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[data_row].height = 34
    data_row += 2
    cursor = data_row

    _section(ws, cursor, "现场实体油罐库存（罐号与品种以站点设置为准）", 1, table_width)
    tank_header = cursor + 1
    tank_headers = ["罐号", "品种", "接班油水总高", "接班水高", "接班净油升数", "原发进油升数", "库存调整/移库", "交班油水总高", "交班净油升数", "预计交班合计", "差异"]
    _header_row(ws, tank_header, tank_headers)
    tank_rows, tank_warnings = calculate_tank_rows(shift_input.get("tank_rows", []), calculations.sales_by_oil(order_workbook), _num(shift_input.get("tank_difference_threshold")) or 100.0)
    row_no = tank_header + 1
    for item in tank_rows:
        if item.get("aggregate"):
            values = ["品种合计", item.get("oil"), "", "", item.get("opening_liters"), item.get("incoming_liters"), item.get("transfer_liters"), "", item.get("closing_liters"), item.get("expected_closing_liters"), item.get("difference_liters")]
        elif item.get("pending"):
            values = [item.get("tank_no"), item.get("oil"), item.get("opening_total_height") or "待录入", item.get("opening_water_height") or "待录入", item.get("opening_liters") if item.get("opening_liters") not in (None, "") else "待录入", item.get("incoming_liters") if item.get("incoming_liters") not in (None, "") else "待录入", item.get("transfer_liters") if item.get("transfer_liters") not in (None, "") else "待录入", item.get("closing_total_height") or "待录入", item.get("closing_liters") if item.get("closing_liters") not in (None, "") else "待录入", "按品种汇总", "待录入"]
        else:
            values = [item.get("tank_no"), item.get("oil"), item.get("opening_total_height") or "现场实测（可选）", item.get("opening_water_height") or "现场实测（可选）", item.get("opening_liters"), item.get("incoming_liters"), item.get("transfer_liters"), item.get("closing_total_height") or "现场实测（可选）", item.get("closing_liters"), item.get("expected_closing_liters"), item.get("difference_liters")]
        for col, value in enumerate(values, 1):
            ws.cell(row_no, col, value)
        if item.get("aggregate"):
            for col in range(1, len(tank_headers) + 1):
                ws.cell(row_no, col).fill = TOTAL_FILL
                ws.cell(row_no, col).font = HEADER_FONT
        row_no += 1
    _style_table(ws, tank_header, max(tank_header + 1, row_no - 1), 1, len(tank_headers))
    cursor = row_no + 1

    _section(ws, cursor, "异常提示", 1, table_width)
    warning_row = cursor + 1
    warnings = gun_warnings + classified_warnings + tank_warnings + calculations.classified_balance_warnings(customer_classified_rows) + calculations.report_business_notes(shift_input)
    warning_text = "；".join(warnings) if warnings else "暂无阻断异常。"
    ws.merge_cells(start_row=warning_row, start_column=1, end_row=warning_row, end_column=table_width)
    ws.cell(warning_row, 1, warning_text).fill = NOTE_FILL
    ws.cell(warning_row, 1).font = SMALL_FONT
    ws.cell(warning_row, 1).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[warning_row].height = max(34, 18 * max(1, -(-len(warning_text) // 70)))

    _section(ws, warning_row + 1, "签字确认", 1, table_width)
    sign_row = warning_row + 2
    labels = ["交班班长", "接班班长", "收银员", "记账员"]
    values = [shift_input.get("handover_leader", ""), shift_input.get("takeover_leader", ""), shift_input.get("cashier", ""), shift_input.get("bookkeeper", "")]
    for index, (label, value) in enumerate(zip(labels, values)):
        col = 1 + index * 2
        ws.cell(sign_row, col, label)
        ws.cell(sign_row, col + 1, value or "待签字").fill = INPUT_FILL
    _style_table(ws, sign_row, sign_row, 1, 8)

    # D/E and J/K contain gun meters; C:F also carry large negative inventory
    # values in the reference section. Width 18 fits values such as -6,035,872.72.
    widths = {"A": 12, "B": 13, "C": 18, "D": 18, "E": 18, "F": 18, "G": 13, "H": 13, "I": 15, "J": 18, "K": 18, "L": 13, "M": 13, "N": 13, "O": 15}
    _set_widths(ws, widths)
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = None
    _finish_sheet(ws)
    return _save(wb, output_dir / calculations.report_filename("油交接班表", order_workbook, shift_input),
                 financial_rule_version=model["meta"]["financial_rule_version"], reference_only=model["meta"].get("reference_only", True))


def generate_reports(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: str | Path) -> dict[str, Path]:
    target_dir = Path(output_dir)
    generated = {
        "sales_daily": _write_sales_report(order_workbook, shift_input, target_dir),
        "payment_detail": _write_payment_report(order_workbook, shift_input, target_dir),
        "shift_handover": _write_shift_report(order_workbook, shift_input, target_dir),
    }
    if shift_input.get('financial_snapshot'):
        for path in generated.values():
            excel_renderer.append_financial_snapshot(path, shift_input['financial_snapshot'])
    return generated
