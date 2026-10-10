"""Store exports repeat order facts on each product line; amounts are per order."""
from __future__ import annotations

import json
import pandas as pd

ITEM_FIELDS = frozenset({"商品类型", "商品条码", "商品名称", "商品规格", "商品单价", "数量"})
ITEMS = "商品明细"


def normalize_store_record(record):
    row = dict(record)
    barcode = row.get("商品条码")
    if barcode is not None:
        if isinstance(barcode, float) and barcode.is_integer():
            barcode = int(barcode)
        row["商品条码"] = str(barcode).strip()
    if isinstance(row.get(ITEMS), list):
        row[ITEMS] = [normalize_store_record(item) for item in row[ITEMS]]
    return row


def store_order_records(records):
    groups = {}
    for index, row in enumerate(records):
        row = normalize_store_record(row)
        key = str(row.get("订单号") or "").strip() or ("missing", index)
        groups.setdefault(key, []).append(row)
    result = []
    for rows in groups.values():
        # Exact repeated lines are an idempotent export, not additional sales.
        unique = {json.dumps(row, sort_keys=True, ensure_ascii=False): row for row in rows}
        rows = list(unique.values())
        if len(rows) == 1:
            result.extend(rows)
            continue
        facts = [{k: v for k, v in row.items() if k not in ITEM_FIELDS} for row in rows]
        identities = [tuple(str(row.get(k) or "") for k in ("商品条码", "商品名称", "商品规格")) for row in rows]
        if (any(fact != facts[0] for fact in facts[1:]) or ITEMS in facts[0]
                or len(set(identities)) != len(identities) or any(not any(key) for key in identities)):
            # Retain contradictory rows for the existing same-file conflict guard.
            result.extend(rows)
            continue
        items = [{k: v for k, v in row.items() if k in ITEM_FIELDS} for row in rows]
        items.sort(key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False))
        result.append({**facts[0], ITEMS: items})
    return result


def store_order_frame(frame):
    if frame.empty:
        return frame.copy()
    records = json.loads(frame.to_json(orient="records", force_ascii=False, date_format="iso"))
    return pd.DataFrame(store_order_records(records))


def store_order_conflict_messages(frame):
    """Use the persistence canonicalization before declaring an upload ready.

    The current export contract repeats order totals. Different amounts might
    be item allocations or contradictory totals; neither can be inferred from
    the amounts alone. Keep the whole file out of the import selection.
    """
    if frame.empty:
        return []
    records = json.loads(frame.to_json(orient="records", force_ascii=False, date_format="iso"))
    groups = {}
    for row in store_order_records(records):
        key = str(row.get("订单号") or "").strip()
        if key:
            groups.setdefault(key, []).append(row)
    messages = []
    for order_no, rows in groups.items():
        if len(rows) < 2:
            continue
        fields = sorted({key for row in rows[1:] for key in (row.keys() | rows[0].keys())
                         if row.get(key) != rows[0].get(key)})
        messages.append(
            f"便利店订单 {order_no} 的多行记录无法合并（差异字段：{'、'.join(fields)}）。"
            "当前模板要求同一订单各商品行重复列示相同的整单金额；"
            "不支持仅凭分行金额推断整单合计。请核对源文件的金额口径及商品明细，"
            "提供符合模板的整单金额；不要删去商品行或直接改成相同金额。"
            "本文件不可导入，未保存任何订单。"
        )
    return messages


def store_item_records(frame):
    for order in store_order_frame(frame).to_dict("records"):
        items = order.get(ITEMS)
        if not isinstance(items, list):
            yield order
            continue
        for index, item in enumerate(items):
            # The order total belongs to the first displayed line only; never
            # fabricate a per-product allocation from an order-level payment.
            yield {**order, **item, "实付金额": order.get("实付金额") if index == 0 else None,
                   "订单金额口径": "整单金额（仅首行列示）"}
