"""文件名安全化与上传/报表目录布局。

只做纯路径推导，不触数据库。所有运行时目录都经由 paths 模块动态解析，
测试隔离通过 monkeypatch paths.runtime_dir 实现。
"""
from __future__ import annotations

from datetime import date, datetime
import re
from pathlib import Path

from . import paths


def _date_parts(value: str | date | datetime | None) -> tuple[str, str, str]:
    if isinstance(value, datetime):
        current = value.date()
    elif isinstance(value, date):
        current = value
    elif value:
        text = str(value).strip()
        try:
            match = re.search(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", text)
            if match:
                current = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            else:
                current = datetime.fromisoformat(text[:10]).date()
        except ValueError:
            raise ValueError(f"无法解析日期：{value!r}") from None
    else:
        current = datetime.now().date()
    return f"{current.year:04d}", f"{current.month:02d}", f"{current.day:02d}"


def business_date_text(value: str | date | datetime | None) -> str:
    year, month, day = _date_parts(value)
    return f"{year}-{month}-{day}"


def strict_business_date(value: str) -> str:
    """Validate an HTTP/archive date before any filesystem side effect."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("业务日必须为 YYYY-MM-DD 格式的有效日期。")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError("业务日必须为 YYYY-MM-DD 格式的有效日期。") from None


def contained_path(root: Path, *parts: str) -> Path:
    """Reject archive paths escaping the trusted root, including symlinks."""
    root = root.resolve()
    candidate = root.joinpath(*parts).resolve()
    if root not in candidate.parents:
        raise ValueError("归档路径超出允许目录。")
    return candidate


def order_upload_dir(value: str | date | datetime | None) -> Path:
    year, month, _ = _date_parts(value)
    return paths.uploads_dir() / "orders" / year / month


def rejected_upload_dir(value: str | date | datetime | None = None) -> Path:
    year, month, _ = _date_parts(value)
    return paths.uploads_dir() / "rejected" / year / month


def safe_dirname(name: str | None, fallback: str = "folder") -> str:
    return safe_filename(name, fallback).rstrip(" .") or fallback


def report_output_dir(value: str | date | datetime | None, station_name: str | None = None) -> Path:
    year, month, day = _date_parts(value)
    business_date = f"{year}-{month}-{day}"
    station = safe_dirname(station_name or "盈曦建北加油站", "加油站")
    base_dir = paths.reports_dir() / station / business_date
    base_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{year}{month}{day}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
    index = 0
    while True:
        suffix = "" if index == 0 else f"_{index:02d}"
        candidate = base_dir / f"{prefix}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def safe_filename(name: str | None, fallback: str = "file.xlsx") -> str:
    source = (name or fallback).strip() or fallback
    source = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source)
    return source[:160]


def relative_path(path: Path | str) -> str:
    try:
        return str(Path(path).resolve().relative_to(paths.application_root().resolve()))
    except ValueError:
        return str(path)
