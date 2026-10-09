from __future__ import annotations

import json
import locale
import logging
import platform

from .build_info import BUILD_ID
from .models import OrderWorkbook


def _escaped_columns(workbook: OrderWorkbook) -> dict[str, list[str]]:
    return {
        "fuel": [
            str(item).encode("unicode_escape").decode("ascii")
            for item in workbook.fuel.columns
        ],
        "recharge": [
            str(item).encode("unicode_escape").decode("ascii")
            for item in workbook.recharge.columns
        ],
        "store": [
            str(item).encode("unicode_escape").decode("ascii")
            for item in workbook.store.columns
        ],
    }


def log_order_import_diagnostics(
    *,
    file_hash: str,
    byte_count: int,
    suffix: str,
    station_name: str,
    boundary: str,
    business_workbooks: dict[str, OrderWorkbook],
) -> None:
    try:
        days = {}
        for business_date, workbook in sorted(business_workbooks.items()):
            days[business_date] = {
                "rows": {
                    "fuel": int(len(workbook.fuel)),
                    "recharge": int(len(workbook.recharge)),
                    "store": int(len(workbook.store)),
                },
                "columns": _escaped_columns(workbook),
            }

        payload = {
            "build_id": BUILD_ID,
            "file_hash": file_hash,
            "byte_count": int(byte_count),
            "suffix": suffix.lower(),
            "station_name": station_name,
            "business_day_boundary": boundary,
            "platform": platform.platform(),
            "locale": list(locale.getlocale()),
            "preferred_encoding": locale.getpreferredencoding(False),
            "days": days,
        }
        logging.getLogger("uvicorn.error").info(
            "ORDER_IMPORT_DIAGNOSTIC %s",
            json.dumps(payload, ensure_ascii=True, sort_keys=True),
        )
    except Exception:
        # Diagnostics must never prevent a valid workbook from being persisted.
        try:
            logging.getLogger("uvicorn.error").warning(
                "ORDER_IMPORT_DIAGNOSTIC_FAILED"
            )
        except Exception:
            pass
