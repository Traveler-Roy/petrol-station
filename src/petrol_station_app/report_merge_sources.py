"""Bounded provenance for explicit report row merges; never an order override."""
def canonical_merge_sources(row):
    from .settlement_calculator import FinancialValidationError, decimal_text
    from .report_order_sources import canonical_order_allocations
    allocations = canonical_order_allocations(row)
    if 'report_merge_sources' not in row:
        return allocations
    sources = row['report_merge_sources']
    if not isinstance(sources, list) or not 1 <= len(sources) <= 1000:
        raise FinancialValidationError('合并来源须为1至1000行。')
    result = []
    for source in sources:
        if not isinstance(source, dict) or len(str(source.get('id', ''))) > 80:
            raise FinancialValidationError('合并来源标识无效。')
        result.append(dict(id=str(source.get('id', '')),
                           unit_price=decimal_text(source.get('unit_price'), '合并来源单价', optional=True),
                           net_liters=decimal_text(source.get('net_liters'), '合并来源销量', optional=True)))
    return {**allocations, 'report_merge_sources': result}
