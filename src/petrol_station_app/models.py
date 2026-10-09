from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sheet_names: list[str] = field(default_factory=list)
    row_errors: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class OrderWorkbook:
    path: str
    fuel: pd.DataFrame
    recharge: pd.DataFrame
    store: pd.DataFrame
    sheet_names: list[str]


@dataclass(frozen=True)
class DashboardSummary:
    raw_fuel_orders: int
    total_fuel_orders: int
    excluded_fuel_orders: int
    recharge_orders: int
    store_orders: int
    total_volume_liters: float
    gross_amount: float
    paid_amount: float
    fuel_receivable_amount: float
    fuel_paid_amount: float
    discount_amount: float
    recharge_amount: float
    store_amount: float
    oil_breakdown: list[dict[str, Any]]
    payment_breakdown: list[dict[str, Any]]
    category_breakdown: list[dict[str, Any]]
    warnings: list[str] = field(default_factory=list)
