"""Read explicitly selected customer quick reports into a detached sales draft."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
import re

import pandas as pd

OILS = ('92#', '95#', '0#')
FIELDS = {'92#': '92', '95#': '95', '0#': '0'}


def _text(value):
    return '' if value is None or pd.isna(value) else str(value).strip()


def _number(value, label, *, optional=True):
    text = _text(value)
    if not text and optional:
        return None
    try:
        number = Decimal(text)
        if not number.is_finite() or number < 0 or number.adjusted() > 12:
            raise InvalidOperation
        # XLS cached formula values can contain binary float tails. Preserve
        # source precision to the same 12-place boundary as the report editor.
        return number.quantize(Decimal('0.000000000001'), rounding=ROUND_HALF_UP).normalize()
    except (ValueError, InvalidOperation):
        raise ValueError(f'{label}须为非负数字，空白请保留为空。') from None


def _date(value):
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y-%m-%d')
    match = re.search(r'(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})', _text(value))
    if match:
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return None


def _same_display(left, right):
    return left.quantize(Decimal('.01'), rounding=ROUND_HALF_UP) == right.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def read_customer_quick(content, filename, business_date, density):
    """Parsing performs no database writes and never evaluates Excel formulas."""
    if len(content) > 10 * 1024 * 1024:
        raise ValueError('客户快报文件不能超过10MB。')
    if not filename.lower().endswith(('.xls', '.xlsx')):
        raise ValueError('请选择客户销售日报的XLS或XLSX文件。')
    try:
        book = pd.ExcelFile(BytesIO(content))
        frames = {name: book.parse(name, header=None, nrows=1100, dtype=object) for name in book.sheet_names}
        book.close()
    except Exception as exc:
        raise ValueError('无法读取客户快报，请检查文件是否完整、加密或损坏。') from exc
    candidates = []
    for name, frame in frames.items():
        for index, raw in frame.iloc[:15].iterrows():
            values = [_text(v).replace(' ', '') for v in raw]
            if len(values) >= 8 and values[0] == '项目' and '今日销量' in values[2] and '前日销量' in values[4]:
                candidates.append((name, frame, index))
    if len(candidates) != 1:
        raise ValueError('需要一张含“项目、单价、今日销量、前日销量”的快报明细；请上传完整客户销售日报。')
    name, frame, header = candidates[0]
    dates = {_date(v) for v in frame.iloc[:header].to_numpy().ravel()} - {None}
    if dates != {business_date}:
        raise ValueError(f'客户快报日期为{", ".join(sorted(dates)) or "未识别"}，与当前业务日{business_date}不符。')
    rows, traffic, seen = [], {}, set()
    summary_row = None
    for index in range(header + 1, len(frame)):
        raw = list(frame.iloc[index]); raw += [None] * max(0, 8 - len(raw))
        oil = _text(raw[0])
        if oil in OILS:
            price = _number(raw[1], f'第{index+1}行单价', optional=False)
            if not 0 < price < 1000:
                raise ValueError('快报单价必须大于0且小于1000。')
            key = (oil, price)
            if key in seen:
                raise ValueError('同一油品和单价存在重复行，请先核对客户快报。')
            seen.add(key)
            quantity = _number(raw[2], f'第{index+1}行今日销量')
            previous = _number(raw[4], f'第{index+1}行前日销量')
            source_tons = _number(raw[3], f'第{index+1}行吨数')
            if source_tons is not None and quantity is not None:
                den = Decimal(str(density.get(oil))) if density.get(oil) is not None else None
                if den is None or not den.is_finite() or den <= 0 or not _same_display(quantity * den / 1000, source_tons):
                    raise ValueError(f'{oil}客户吨数与当前密度不符，请先核对当日密度。')
            rows.append(dict(oil=oil, unit_price=format(price, 'f'),
                net_liters=format(quantity, 'f') if quantity is not None else None,
                report_previous_volume=format(previous, 'f') if previous is not None else None,
                report_tier_id=f'customer-sales-{oil[:-1]}-{format(price,"f")}'))
            count = _number(raw[6], f'{oil}车流量')
            if count is not None:
                if count != count.to_integral_value() or oil in traffic and traffic[oil] != count:
                    raise ValueError(f'{oil}车流量重复不一致或不是整数。')
                traffic[oil] = count
        elif rows and (oil == '合计' or not oil and _text(raw[2]) and not _text(raw[1])):
            summary_row = raw
            break
    if not rows or len(rows) > 1000:
        raise ValueError('快报明细须为1至1000行。')
    if summary_row is None:
        raise ValueError('客户快报明细缺少合计行，无法核对是否读取完整。')
    for column, field, label in ((2, 'net_liters', '今日销量'), (4, 'report_previous_volume', '前日销量')):
        values = [Decimal(r[field]) for r in rows if r[field] is not None]
        expected = _number(summary_row[column], label+'合计')
        if expected is not None and (len(values) != len(rows) or not _same_display(sum(values, Decimal(0)), expected)):
            raise ValueError(f'客户快报{label}合计与明细不符，请先核对原表。')
    traffic_total = _number(summary_row[6], '车流量合计')
    if traffic_total is not None and (set(traffic) != {r['oil'] for r in rows} or sum(traffic.values(), Decimal(0)) != traffic_total):
        raise ValueError('客户快报车流量合计与各油品不符，请先核对原表。')
    source_hash = sha256(content).hexdigest()
    patch = {'sales_price_rows': rows,
             'sales_reference': {'kind': 'customer_quick', 'business_date': business_date,
                                 'filename': filename[:255], 'sha256': source_hash}}
    for oil, count in traffic.items():
        patch['traffic_' + FIELDS[oil]] = format(count, 'f')
    # Recover per-oil cumulative bases only from an explicit summary on the
    # selected workbook. Never infer a missing base from the grand total.
    for frame in frames.values():
        if frame.shape[1] < 7:
            continue
        headers = [i for i, r in frame.iloc[:15].iterrows() if _text(r.iloc[0]) == '品名' and '销量' in _text(r.iloc[1])]
        if not headers:
            continue
        for index in range(headers[0]+1, len(frame)):
            raw = frame.iloc[index]; oil = _text(raw.iloc[0])
            if oil not in OILS:
                continue
            today = _number(raw.iloc[1], oil+'主表销量')
            cumulative = _number(raw.iloc[6], oil+'累计吨数')
            if cumulative is None:
                continue
            oil_rows = [r for r in rows if r['oil'] == oil]
            if today is None or not oil_rows or any(r['net_liters'] is None for r in oil_rows) or not _same_display(sum((Decimal(r['net_liters']) for r in oil_rows), Decimal(0)), today):
                raise ValueError(f'{oil}客户主表与快报明细销量不一致，不能采用累计基数。')
            den = Decimal(str(density.get(oil))) if density.get(oil) is not None else None
            if den is None or not den.is_finite() or den <= 0:
                raise ValueError(f'{oil}缺少当日有效密度，无法还原累计基数。')
            with localcontext() as context:
                context.prec = 50
                base = cumulative - today * den / 1000
            if base < 0:
                raise ValueError(f'{oil}累计吨数小于今日吨数，请核对原表或密度。')
            patch['cumulative_before_' + FIELDS[oil]] = format(base.quantize(Decimal('0.000000000001')), 'f')
    return {'business_date': business_date, 'filename': filename, 'sheet': name, 'patch': patch,
            'row_count': len(rows), 'current_liters': format(sum((Decimal(r['net_liters']) for r in rows), Decimal(0)), 'f') if all(r['net_liters'] is not None for r in rows) else None,
            'previous_liters': format(sum((Decimal(r['report_previous_volume']) for r in rows), Decimal(0)), 'f') if all(r['report_previous_volume'] is not None for r in rows) else None}
