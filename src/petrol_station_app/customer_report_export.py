"""Customer-facing worksheets only; audit details remain in the saved report data."""
from copy import copy

from openpyxl.cell.cell import MergedCell
from openpyxl.worksheet.pagebreak import Break
from openpyxl.worksheet.page import PageMargins
from openpyxl.utils import get_column_letter


def readable_sheet(ws, identifier):
    """The same font and row geometry are used by preview and Excel."""
    handover = identifier == 'shift_handover'
    ws.sheet_view.zoomScale = 125 if handover else 110
    ws.page_margins = PageMargins(left=.2, right=.2, top=.3, bottom=.3, header=.12, footer=.12)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    if handover:
        ws.page_setup.orientation = 'landscape'
        ws.print_title_rows = '1:3'
        # Meter readings need room for 6 integer digits and decimals at 12 pt.
        # Increasing font size without matching column width clips those values.
        for col in range(1, 14):
            dimension = ws.column_dimensions[get_column_letter(col)]
            dimension.width = max(dimension.width or 13, 10 if col == 1 else 14)
    for row in ws:
        for cell in row:
            if isinstance(cell, MergedCell):
                continue
            font = copy(cell.font)
            font.sz = max(font.sz or 11, 12 if handover else 11)
            cell.font = font
        index = row[0].row
        ws.row_dimensions[index].height = max(ws.row_dimensions[index].height or 15, 24 if handover else 22)


def customer_workbook(document, identifier):
    """Remove editor/support tabs and comments, preserving customer main values."""
    names = {'sales_daily': ('销售快报', '快报明细'), 'payment_detail': ('班结收款明细',)}
    for ws in list(document):
        keep = ws.title in names[identifier] if identifier in names else ws.title.startswith(('油交接班表', '油交接班续页'))
        if not keep:
            document.remove(ws)
    if identifier == 'shift_handover':
        # Additional entered rows must never disappear just to reduce tab count.
        # Retain each continuation layout within the same worksheet.
        target = document.worksheets[0]
        for source in list(document.worksheets[1:]):
            offset = target.max_row + 2
            target.row_breaks.append(Break(id=offset))
            for row in source:
                for cell in row:
                    if isinstance(cell, MergedCell):
                        continue
                    dest = target.cell(cell.row + offset, cell.column)
                    dest.value = cell.value
                    dest.data_type = cell.data_type
                    dest._style = copy(cell._style)
                    dest.alignment = copy(cell.alignment)
            for index, dimension in source.row_dimensions.items():
                target.row_dimensions[index + offset].height = dimension.height
            for merged in source.merged_cells.ranges:
                target.merge_cells(start_row=merged.min_row + offset, end_row=merged.max_row + offset,
                                   start_column=merged.min_col, end_column=merged.max_col)
            document.remove(source)
        target.print_area = f'A1:M{target.max_row}'
        target.oddFooter.center.text = '第 &P 页 / 共 &N 页'
    for ws in document:
        for row in ws:
            for cell in row:
                # Excel shows comment triangles even when the comment is hidden.
                if not isinstance(cell, MergedCell):
                    cell.comment = None
    document.active = 0
    return document
