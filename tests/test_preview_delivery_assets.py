"""Check source delivery includes every local preview asset (without packaging)."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "petrol_station_app" / "static"


def test_preview_assets_referenced_by_index_are_local_and_present():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    paths = re.findall(r'(?:src|href)="(/report-preview\.(?:js|css))(?:\?[^" ]*)?"', html)
    assert set(paths) == {"/report-preview.js", "/report-preview.css"}
    for path in paths:
        asset = STATIC / path.lstrip("/")
        assert asset.is_file()
        assert asset.stat().st_size > 1000


def test_tabulator_license_is_included_with_preview_assets():
    license_text = (STATIC / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    assert "Tabulator 6.3.1" in license_text
    assert "Permission is hereby granted, free of charge" in license_text
    assert "Oli Folkerd" in license_text


def test_preview_does_not_depend_on_removed_handsontable_assets():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "handsontable" not in html.lower()
    source = (ROOT / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    assert 'from "tabulator-tables"' in source or "from 'tabulator-tables'" in source
    assert "new Handsontable" not in source
