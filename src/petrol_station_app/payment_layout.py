"""Apply the customer's blank payment-sheet layout to shared preview/export cells."""
from copy import copy
from openpyxl.styles import Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from .payment_template import LAYOUT


def prepare_payment_sheet(ws, title, width):
    ws._report_cells = {}
    ws._report_rows = {}
    ws['A1'] = title
    styles = {}
    for row, height in enumerate(LAYOUT['heights'], 1):
        ws.row_dimensions[row].height = height
        for col in range(1, width + 1):
            # Additional channels append after the customer's original columns.
            index = LAYOUT['cell_styles'][row - 1][col - 1 if col <= 20 else 3]
            c = ws.cell(row, col)
            if index not in styles:
                spec = LAYOUT['styles'][str(index)]
                c.font = Font(**spec['font'])
                c.alignment = Alignment(**spec['alignment'])
                c.border = Border(**{side: Side(**value) for side, value in spec['border'].items()})
                c.number_format = spec['number_format']
                styles[index] = copy(c._style)
            else:
                c._style = copy(styles[index])
    for col in range(1, width + 1):
        ws.column_dimensions[get_column_letter(col)].width = LAYOUT['widths'][col - 1] if col <= 21 else 12
    for r0, r1, c0, c1 in LAYOUT['merges']:
        ws.merge_cells(start_row=r0 + 1, end_row=r1, start_column=c0 + 1, end_column=c1)
    ws.print_area = f'A1:{get_column_letter(width)}11'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_options.horizontalCentered = True


def restore_payment_number_formats(ws):
    for row in range(1, 12):
        for col in range(1, 22):
            index = LAYOUT['cell_styles'][row - 1][col - 1]
            ws.cell(row, col).number_format = LAYOUT['styles'][str(index)]['number_format']
