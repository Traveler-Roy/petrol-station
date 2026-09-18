from pathlib import Path

from petrol_station_app import file_utils, paths


def test_report_archive_is_grouped_by_station_business_day_and_generation_time(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    archive = file_utils.report_output_dir("2026-06-25", "建北加油站")

    assert archive.parent == paths.reports_dir() / "建北加油站" / "2026-06-25"
    assert archive.name.startswith("20260625_")
    assert archive.suffix == ""
