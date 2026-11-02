"""Application queries shared by the analytics and customer HTTP domains."""
from __future__ import annotations

from datetime import date, datetime
from copy import copy

from .customer_identity_repository import identity_text
import re
from typing import Any

from .analytics import build_analytics_v2
from .analytics_cache import load_analytics_v2, warm_async
from .business_day_query_service import BusinessDayQueryService
from .customer_intelligence import build_customer_intelligence
from .customer_metrics_service import CustomerMetricsService
from .order_record_query_service import OrderRecordQueryService
from .financial_analytics_service import FinancialAnalyticsService


V2_SEGMENTS = {
    "core",
    "important_keep",
    "important_develop",
    "potential",
    "dormant",
    "low_frequency_low_value",
    "general",
}
V2_SORT_KEYS = {
    "rfm_score",
    "r",
    "f",
    "m",
    "amount",
    "orders",
    "active_days",
    "last_business_date",
    "average_ticket",
}


class AnalyticsQueryService:
    """Expose cached analytics reads and cache warming outside HTTP routers."""

    def normalize_cutoff(self, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError("cutoff 必须是 YYYY-MM-DD 格式的有效日期。")
        try:
            return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
        except ValueError as exc:
            raise ValueError("cutoff 必须是 YYYY-MM-DD 格式的有效日期。") from exc

    def load_v2(self, station: str, requested_cutoff: str | None) -> dict:
        return load_analytics_v2(station, requested_cutoff, self.build_v2)

    def load_selected_day(self, station: str, business_date: str) -> dict:
        return load_analytics_v2(station, business_date,
            lambda name, day: self.build_v2(name, day, selected_business_date=day),
            namespace="analytics-selected-day-v1")

    def load_customer_intelligence(self, station: str, requested_cutoff: str | None) -> dict:
        return load_analytics_v2(
            station,
            requested_cutoff,
            self.build_customer_intelligence,
            namespace="customer-intelligence-v5-actions",
        )

    def warm_v2(self, station: str, business_date: str | None = None) -> None:
        """Precompute the same date/namespace the imported day will display."""
        if business_date is None:
            warm_async(station, self.build_v2)
        else:
            warm_async(station,
                lambda name, day: self.build_v2(name, day, selected_business_date=day),
                requested_cutoff=business_date, namespace='analytics-selected-day-v1')

    def build_customer_intelligence(self, station: str, requested_cutoff: str | None) -> dict:
        return build_customer_intelligence(
            CustomerMetricsService().daily_metrics(station, cutoff=requested_cutoff),
            requested_cutoff,
        )

    def build_v2(self, station: str, requested_cutoff: str | None, *, selected_business_date: str | None = None) -> dict:
        """Build the V2 analytic model from structured order facts."""
        days = BusinessDayQueryService().analytics_days(station, cutoff=requested_cutoff)
        usable_meta = list(days)
        if requested_cutoff is None:
            latest = max((item["business_date"] for item in usable_meta), default=None)
            requested_cutoff = latest or date.today().isoformat()
        latest_available = max((item["business_date"] for item in usable_meta), default=None)
        effective_cutoff = selected_business_date or (min(requested_cutoff, latest_available) if latest_available else requested_cutoff)

        metrics = CustomerMetricsService().daily_metrics(station, cutoff=requested_cutoff)
        identities = {(row['latest_phone'], row['customer_id']): row for row in metrics}
        def identity_key(row):
            identity = identities.get((identity_text(row.get('手机号')), identity_text(row.get('客户子编号'))))
            if not identity or identity['identity_status'] != 'identified' or identity['manually_excluded']:
                return ''
            return identity['customer_key']
        order_days: list[tuple[str, Any]] = []
        for item in usable_meta:
            if item["business_date"] > requested_cutoff:
                continue
            workbook = OrderRecordQueryService().load_business_day_workbook(station, item["business_date"])
            if workbook is not None:
                workbook = copy(workbook)
                for name in ('fuel', 'recharge'):
                    frame = getattr(workbook, name).copy()
                    frame['customer_key'] = [identity_key(row) for row in frame.to_dict('records')]
                    setattr(workbook, name, frame)
                order_days.append((item["business_date"], workbook))
        payload = build_analytics_v2(order_days, [], effective_cutoff, requested_cutoff=requested_cutoff,
                                     selected_business_date=selected_business_date)
        return FinancialAnalyticsService().apply(station, payload)
