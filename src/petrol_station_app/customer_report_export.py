"""Customer-facing worksheets only; audit details remain in the saved report data."""
from copy import copy
from decimal import Decimal
from math import ceil
import unicodedata

from openpyxl.cell.cell import MergedCell
from openpyxl.worksheet.pagebreak import Break
from openpyxl.worksheet.page import PageMargins
from openpyxl.utils import get_column_letter


def _line_count(text, width, font_size):
    # Conservatively estimate CJK glyphs in points; explicit newlines count too.
    # Excel does not AutoFit merged cells, so merged heights must be set by us.
    capacity = max(1, width - 12)
    lines = 0
    for line in str(text).replace('\\n', '\n').split('\n'):
        used = 0
        lines += 1
        for char in line:
            units = 1.05 if unicodedata.east_asian_width(char) in ('W','F') else .65
            size = units * font_size
            if used and used + size > capacity:
                lines += 1
                used = 0
            used += size
    return lines


def fit_cell_text(ws):
    """Explicit wrap and sufficient height, including merged titles/signatures."""
    spans = {(m.min_row,m.min_col):m for m in ws.merged_cells.ranges}
    alignments = {}
    for row in ws:
        for cell in row:
            if isinstance(cell, MergedCell) or cell.value is None:
                continue
            merged = spans.get((cell.row,cell.column))
            left,right = (merged.min_col,merged.max_col) if merged else (cell.column,cell.column)
            top,bottom = (merged.min_row,merged.max_row) if merged else (cell.row,cell.row)
            key = (cell._style.alignmentId if cell._style is not None else 0,
                   isinstance(cell.value, str) or '\n' in cell.number_format)
            if key not in alignments:
                alignment = copy(cell.alignment)
                alignment.wrap_text = key[1]
                alignment.shrink_to_fit = False
                alignment.vertical = alignment.vertical or 'center'
                alignments[key] = alignment
            cell.alignment = alignments[key]
            if isinstance(cell.value,str):
                # A literal backslash-n from a source template is a line break.
                cell.value = cell.value.replace('\\n','\n')
                width = sum((ws.column_dimensions[get_column_letter(c)].width or 13)*5.25+3.75 for c in range(left,right+1))
                height = _line_count(cell.value, width, cell.font.sz or 11) * (cell.font.sz or 11) * 1.45 + 10
            else:
                height = (cell.font.sz or 11)*1.45+8
                # Suppress a dangling decimal point on integral quantities.
                if cell.number_format in ('0.############','0.###############'):
                    places = max(0, -Decimal(str(cell.value)).normalize().as_tuple().exponent)
                    cell.number_format = '0' + ('.'+'0'*places if places else '')
                # Numbers do not wrap; widen their own column to hold the digits.
                if not merged and isinstance(cell.value,(int,float,Decimal)):
                    number = format(Decimal(str(cell.value)), 'f')
                    if '.' in number: number = number.rstrip('0').rstrip('.')
                    required = (len(number)*(cell.font.sz or 11)*.65+12)/5.25
                    dimension = ws.column_dimensions[cell.column_letter]
                    dimension.width = max(dimension.width or 13, required)
            available = sum(ws.row_dimensions[r].height or 15 for r in range(top,bottom+1))
            if height > available:
                # Add only the deficit; retain customer row ordering and merges.
                dim = ws.row_dimensions[bottom]
                dim.height = min(409, (dim.height or 15) + ceil(height-available))


def readable_sheet(ws, identifier):
    """The same font and row geometry are used by preview and Excel."""
    handover = identifier == 'shift_handover'
    ws.sheet_view.zoomScale = 125 if handover else 110
    ws.page_margins = PageMargins(left=.2, right=.2, top=.3, bottom=.3, header=.12, footer=.12)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    if handover:
        ws.page_setup.orientation = 'landscape'
        ws.print_title_rows = '1:2'
        # Separate sections so a repeated gun header cannot label litre/stock rows.
        for row in ws:
            first = row[0]
            if first.row > 3 and first.value in ('品种', '罐号'):
                ws.row_breaks.append(Break(id=first.row-1))
        # Meter readings need room for 6 integer digits and decimals at 12 pt.
        # Increasing font size without matching column width clips those values.
        for col in range(1, 14):
            dimension = ws.column_dimensions[get_column_letter(col)]
            dimension.width = max(dimension.width or 13, 10 if col == 1 else 14)
    fonts = {}
    for row in ws:
        for cell in row:
            if isinstance(cell, MergedCell):
                continue
            key = cell._style.fontId if cell._style is not None else 0
            if key not in fonts:
                font = copy(cell.font)
                font.sz = max(font.sz or 11, 12 if handover else 11)
                fonts[key] = font
            cell.font = fonts[key]
        index = row[0].row
        ws.row_dimensions[index].height = max(ws.row_dimensions[index].height or 15, 24 if handover else 22)
    fit_cell_text(ws)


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
            for page_break in source.row_breaks.brk:
                target.row_breaks.append(Break(id=page_break.id+offset))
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
