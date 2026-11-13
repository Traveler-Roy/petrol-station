"""Apply transient physical-reading edits to an isolated preview input only."""
from copy import deepcopy
from .settlement_calculator import decimal_text, FinancialValidationError


def apply_preview_edits(shift_input, edits):
    if not isinstance(edits, dict) or len(edits)>3000:
        raise FinancialValidationError('报表草稿格式不正确。')
    result=deepcopy(shift_input)
    if isinstance(edits.get('tank_rows'), list):
        from .fixed_tank_report import merge_report_tanks
        result['tank_rows']=merge_report_tanks(edits['tank_rows'], [])
    for key,value in edits.items():
        if key=='shift_cash':
            result['cash_actual']=decimal_text(None if value is None else str(value),'交班表现金',optional=True)
            result.setdefault('return_oil_supplement',{})['cash_actual']=result['cash_actual']
            continue
        if key.startswith('signature.'):
            from .manual_supplement_service import SupplementValidationError, _canonicalize_report_signatures_data
            field=key.split('.',1)[1]
            try:
                result[field]=_canonicalize_report_signatures_data({field:value})[field]
            except SupplementValidationError as exc:
                raise FinancialValidationError(str(exc)) from exc
            continue
        parts=key.split('.')
        if len(parts)!=3 or parts[0] not in ('gun','tank'):continue
        group,index,field=parts
        # The complete ordered draft is authoritative after insertion/deletion.
        # Individual keys still identify the original rows in the frontend.
        if group=='tank' and isinstance(edits.get('tank_rows'), list):
            continue
        allowed=('oil','start_meter','end_meter') if group=='gun' else ('opening_total_height','opening_liters','incoming_liters','transfer_liters','closing_total_height','closing_liters')
        if field not in allowed:continue
        rows=result.get('gun_rows' if group=='gun' else 'tank_rows',[])
        row=next((r for r in rows if str(r.get('gun_no'))==index),None) if group=='gun' else rows[int(index)] if index.isdigit() and int(index)<len(rows) else None
        if row is None:continue
        # The established tank API permits signed transfer adjustments.
        if field=='oil':row[field]=str(value).strip()
        elif field=='transfer_liters':
            from decimal import Decimal
            number=Decimal(str(value))
            if not number.is_finite():raise FinancialValidationError('调整升数必须为有限数字。')
            row[field]=float(number)
        else:
            text=decimal_text(None if value is None else str(value),'报表读数',optional=True);row[field]=float(text) if text is not None else None
    return result
