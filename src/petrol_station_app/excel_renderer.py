"""Small, shared OpenPyXL presentation and file-output helpers.

This module deliberately contains no report facts or calculations.  Report
writers own their sheet layout while using these primitives for the repeated
visual and workbook-safety concerns.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from decimal import Decimal

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.worksheet.pagebreak import Break
from openpyxl.utils import get_column_letter

GREEN = "FF0F6B3D"
DARK_GREEN = "FF0B3F2D"
LIGHT_GREEN = "FFEAF6EF"
PALE_GREEN = "FFF7FBF9"
PALE_YELLOW = "FFFFF5DD"
PEACH = "FFF7C7A8"
WHITE = "FFFFFFFF"
MUTED = "FF66736E"

TITLE_FILL = PatternFill("solid", fgColor=GREEN)
SECTION_FILL = PatternFill("solid", fgColor=DARK_GREEN)
HEADER_FILL = PatternFill("solid", fgColor=LIGHT_GREEN)
CARD_FILL = PatternFill("solid", fgColor=PALE_GREEN)
INPUT_FILL = PatternFill("solid", fgColor=PALE_YELLOW)
TOTAL_FILL = PatternFill("solid", fgColor=PEACH)
NOTE_FILL = PatternFill("solid", fgColor="FFFFF9EB")

TITLE_FONT = Font(name="Microsoft YaHei", color=WHITE, bold=True, size=16)
SECTION_FONT = Font(name="Microsoft YaHei", color=WHITE, bold=True, size=12)
HEADER_FONT = Font(name="Microsoft YaHei", bold=True, size=12)
BODY_FONT = Font(name="Microsoft YaHei", size=12)
SMALL_FONT = Font(name="Microsoft YaHei", color=MUTED, size=11)

MONEY_FORMAT = '#,##0.00'
VOLUME_FORMAT = '#,##0.00'
COUNT_FORMAT = '#,##0'
PERCENT_FORMAT = '0.00%'
TEXT_FORMAT = '@'

_BORDER_SIDE = Side(style="thin", color="C9D7D0")
BORDER = Border(left=_BORDER_SIDE, right=_BORDER_SIDE, top=_BORDER_SIDE, bottom=_BORDER_SIDE)


def title(ws, text: str, width: int) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
    cell = ws.cell(1, 1, text)
    cell.fill, cell.font = TITLE_FILL, TITLE_FONT
    cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 36


def section(ws, row: int, text: str, start_col: int, end_col: int) -> None:
    ws.merge_cells(start_row=row, start_column=start_col, end_row=row, end_column=end_col)
    cell = ws.cell(row, start_col, text)
    cell.fill, cell.font = SECTION_FILL, SECTION_FONT
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[row].height = 28


def header_row(ws, row: int, values: list[str], start_col: int = 1) -> None:
    for offset, value in enumerate(values):
        cell = ws.cell(row, start_col + offset, value)
        cell.fill, cell.font, cell.border = HEADER_FILL, HEADER_FONT, BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 32


def style_table(ws, min_row: int, max_row: int, min_col: int, max_col: int) -> None:
    for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
        for cell in row:
            cell.font, cell.border = BODY_FONT, BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if isinstance(cell.value, (int, float)):
                cell.number_format = MONEY_FORMAT
    for row_index in range(min_row, max_row + 1):
        ws.row_dimensions[row_index].height = 34


def set_widths(ws, widths: dict[str, float]) -> None:
    for column, width in widths.items():
        ws.column_dimensions[column].width = width


def summary_card(ws, row: int, start_col: int, width: int, label: str, value: Any, number_format: str = MONEY_FORMAT) -> None:
    end_col = start_col + width - 1
    ws.merge_cells(start_row=row, start_column=start_col, end_row=row, end_column=end_col)
    ws.merge_cells(start_row=row + 1, start_column=start_col, end_row=row + 2, end_column=end_col)
    label_cell, value_cell = ws.cell(row, start_col, label), ws.cell(row + 1, start_col, value)
    label_cell.fill, label_cell.font = HEADER_FILL, HEADER_FONT
    value_cell.fill = CARD_FILL
    value_cell.font = Font(name="Microsoft YaHei", bold=True, size=18, color=DARK_GREEN)
    value_cell.number_format = number_format
    for row_index in range(row, row + 3):
        ws.row_dimensions[row_index].height = 28 if row_index == row else 34
        for column in range(start_col, end_col + 1):
            ws.cell(row_index, column).border = BORDER
            ws.cell(row_index, column).alignment = Alignment(horizontal="center", vertical="center")


def numeric_value(descriptor: dict) -> Any:
    """Keep missing numeric cells blank and actual zero numeric in Excel."""
    value = descriptor.get('value')
    if descriptor.get('format') not in ('money', 'volume', 'tons', 'price', 'count'):
        return value
    if descriptor.get('missing') or value in (None, '', '待录入', '待导入历史', '无班报', '未补录', '—'):
        return None
    try:
        numeric = Decimal(str(value))
    except Exception:
        return None
    if not numeric.is_finite():
        return None
    significant = len(''.join(str(digit) for digit in numeric.as_tuple().digits).rstrip('0'))
    return 0 if numeric == 0 else numeric if significant <= 15 else str(value)


def model_block(ws, start_row: int, model: dict) -> int:
    """Write supplied cell descriptors without recalculating business values."""
    width = len(model['headers'])
    section(ws, start_row, model['title'], 1, width)
    header_row(ws, start_row + 1, model['headers'])
    rows = model['rows'] + ([model['total_row']] if model.get('total_row') else [])
    for row_index, descriptors in enumerate(rows, start_row + 2):
        for column, descriptor in enumerate(descriptors, 1):
            item = ws.cell(row_index, column, numeric_value(descriptor))
            item.number_format = ('0.0000' if descriptor.get('format') == 'tons' else
                                  COUNT_FORMAT if descriptor.get('format') == 'count' else
                                  MONEY_FORMAT if descriptor.get('format') in ('money', 'volume', 'price') else TEXT_FORMAT)
            item.border, item.font = BORDER, BODY_FONT
            item.alignment = Alignment(wrap_text=True, vertical='center', horizontal='left' if descriptor.get('format') == 'text' else 'right')
            if descriptor.get('missing') or descriptor.get('pending'):
                item.fill = INPUT_FILL
            if descriptor.get('fill') == 'total' or (model.get('total_row') and row_index == start_row + 1 + len(rows)):
                item.fill, item.font = TOTAL_FILL, HEADER_FONT
        ws.row_dimensions[row_index].height = 36
    return start_row + len(rows) + 3


def signature_space(ws, start_row: int, width: int) -> int:
    """Reserve two writable rows per signature, kept together on a fresh page."""
    section(ws, start_row, '签字确认（打印后手写）', 1, width)
    for index, label in enumerate(('交班班长', '接班班长', '收银员', '记账员')):
        first = 1 + index * width // 4
        last = max(first, (index + 1) * width // 4)
        ws.merge_cells(start_row=start_row+1, start_column=first, end_row=start_row+1, end_column=last)
        ws.cell(start_row+1,first,label).font=HEADER_FONT
        ws.merge_cells(start_row=start_row+2,start_column=first,end_row=start_row+3,end_column=last)
        for row in range(start_row+2,start_row+4):
            for column in range(first,last+1):
                ws.cell(row,column).border=BORDER
        ws.row_dimensions[start_row+2].height=32
        ws.row_dimensions[start_row+3].height=32
    ws.row_dimensions[start_row+1].height=28
    # Do not split the section heading from its writing space on long tables.
    if start_row > 22:
        ws.row_breaks.append(Break(id=start_row-1))
    return start_row+3


def finish_sheet(ws, landscape: bool = True) -> None:
    ws.sheet_view.showGridLines = False
    ws.page_margins.left, ws.page_margins.right = 0.25, 0.25
    ws.page_margins.top, ws.page_margins.bottom = 0.45, 0.45
    ws.page_setup.paperSize = Worksheet.PAPERSIZE_A4
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_area = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
    if not ws.print_title_rows:
        ws.print_title_rows = "1:3"


def save_workbook(workbook: Workbook, path: Path, *, financial_rule_version: str | None = None,
                  reference_only: bool = True) -> Path:
    """Label the supplied report model; the enabled global rule is not evidence."""
    from .financial_rules import LEGACY_FINANCIAL_RULE_VERSION, TARGET_FINANCIAL_RULE_VERSION

    version = financial_rule_version or LEGACY_FINANCIAL_RULE_VERSION
    label = ('旧口径（订单）；仅供参考' if version == LEGACY_FINANCIAL_RULE_VERSION else
             '确认泵码财务' + ('（参考预览／数据不完整）' if reference_only else '')
             if version == TARGET_FINANCIAL_RULE_VERSION else '参考口径；仅供参考')
    workbook.properties.subject = f"财务规则版本：{version}；{label}"
    path.parent.mkdir(parents=True, exist_ok=True)
    for ws in workbook.worksheets:
        ws.oddFooter.left.text = f"财务规则：{version} · {label}"
        ws.freeze_panes = None
        ws.auto_filter.ref = None
        for dimension in ws.row_dimensions.values():
            dimension.hidden = False
            dimension.outlineLevel = 0
            dimension.collapsed = False
        for dimension in ws.column_dimensions.values():
            dimension.hidden = False
            dimension.outlineLevel = 0
            dimension.collapsed = False
    workbook.save(path)
    return path


def append_financial_snapshot(path: Path, model: dict) -> None:
    """Render supplied descriptors; never recompute financial facts or totals."""
    workbook = load_workbook(path)
    # A v2 supplemental calculation never changes the original main-sheet rule.
    subject = workbook.properties.subject or ''
    prefix = '财务规则版本：'
    version = subject[len(prefix):].split('；',1)[0] if subject.startswith(prefix) else None
    reference_only = not subject.startswith(prefix) or '仅供参考' in subject or '参考预览' in subject
    ws = workbook.create_sheet('确认财务复算')
    title(ws, f"{model['business_date']} {model['station_name']} · {model['title']}", 8)
    ws.merge_cells('A2:H2')
    ws['A2'] = f"计算版本 {model['calculation_version']}；来源修订 {model['source_revision']}；确认事实修订 {model['financial_revision']}。本页仅作复算参考。"
    header_row(ws,3,model['headers'])
    for row_index, descriptors in enumerate(model['rows'],4):
        for column, descriptor in enumerate(descriptors,1):
            value = descriptor.get('value')
            if descriptor.get('format') in ('money','volume') and value is not None:
                numeric = Decimal(value)
                # Excel can represent only 15 significant digits. Preserve
                # higher-precision volumes as exact text rather than truncate.
                significant = len(''.join(str(digit) for digit in numeric.as_tuple().digits).rstrip('0'))
                value = 0 if numeric == 0 else numeric if significant <= 15 else value
            ws.cell(row_index,column,value)
        ws.cell(row_index,2).number_format = MONEY_FORMAT if descriptors[2]['value']=='元' else '0.############'
    style_table(ws,3,3+len(model['rows']),1,5)
    for row_index, descriptors in enumerate(model['rows'],4):
        ws.cell(row_index,2).number_format = MONEY_FORMAT if descriptors[2]['value']=='元' else '0.############'
    cursor = 5+len(model['rows'])
    for note in model['notes']:
        ws.merge_cells(start_row=cursor,start_column=1,end_row=cursor,end_column=8)
        ws.cell(cursor,1,note).alignment = Alignment(wrap_text=True,vertical='center')
        ws.row_dimensions[cursor].height = 40
        cursor += 1
    cursor += 1
    ws.cell(cursor,1,'复核签字：')
    ws.merge_cells(start_row=cursor,start_column=2,end_row=cursor+1,end_column=4)
    ws.cell(cursor,5,'日期：')
    ws.merge_cells(start_row=cursor,start_column=6,end_row=cursor+1,end_column=8)
    ws.row_dimensions[cursor].height = 32
    ws.row_dimensions[cursor+1].height = 32
    set_widths(ws,{'A':32,'B':24,'C':8,'D':18,'E':44,'F':8,'G':8,'H':8})
    finish_sheet(ws)
    ws.print_title_rows='1:3'
    ws.print_area=f'A1:H{cursor+1}'
    save_workbook(workbook,path,financial_rule_version=version,reference_only=reference_only)
