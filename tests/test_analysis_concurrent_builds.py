"""Concurrent requests share builds only for the same complete cache key."""
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from petrol_station_app import analytics_cache
from petrol_station_app.analytics_query_service import AnalyticsQueryService


@pytest.fixture(autouse=True)
def cache(monkeypatch):
    analytics_cache.clear_cache()
    monkeypatch.setattr(analytics_cache, 'revision_signature', lambda station: ('revision', 1))
    yield
    analytics_cache.clear_cache()


def test_same_analysis_build_is_shared_until_complete(monkeypatch):
    entered, release, waiting = threading.Event(), threading.Event(), threading.Event()
    original_result = analytics_cache.Future.result
    def observed_result(self, *args, **kwargs):
        waiting.set()
        return original_result(self, *args, **kwargs)
    monkeypatch.setattr(analytics_cache.Future, 'result', observed_result)
    calls = []
    def build(station, cutoff):
        calls.append((station, cutoff))
        entered.set()
        assert release.wait(3)
        return {'amount':'123.45'}
    with ThreadPoolExecutor(max_workers=5) as pool:
        first = pool.submit(analytics_cache.load_analytics_v2, '甲', '2026-06-25', build)
        assert entered.wait(3)
        following = [pool.submit(analytics_cache.load_analytics_v2, '甲', '2026-06-25', build) for _ in range(4)]
        assert waiting.wait(3)
        release.set()
        assert first.result(timeout=3) == {'amount':'123.45'}
        assert all(item.result(timeout=3) == {'amount':'123.45'} for item in following)
    assert calls == [('甲','2026-06-25')]


def test_other_station_date_namespace_or_revision_never_waits_for_wrong_build(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    def blocked(station, cutoff):
        entered.set()
        assert release.wait(5)
        return {'old':True}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(analytics_cache.load_analytics_v2, '甲', '2026-06-25', blocked)
        assert entered.wait(3)
        try:
            for station, day, namespace in [('乙','2026-06-25','analytics-v2'),
                                            ('甲','2026-06-26','analytics-v2'),
                                            ('甲','2026-06-25','customer-test')]:
                future = pool.submit(analytics_cache.load_analytics_v2, station, day,
                                     lambda station, cutoff: {'station':station,'day':cutoff}, namespace)
                assert future.result(timeout=2) == {'station':station,'day':day}
            monkeypatch.setattr(analytics_cache,'revision_signature',lambda station:('revision',2))
            future = pool.submit(analytics_cache.load_analytics_v2, '甲', '2026-06-25', lambda *_:{'new':True})
            assert future.result(timeout=2) == {'new':True}
        finally:
            release.set()
        assert first.result(timeout=3) == {'old':True}


def test_failed_analysis_releases_waiters_and_can_be_retried(monkeypatch):
    entered, release, waiting = threading.Event(), threading.Event(), threading.Event()
    original_result = analytics_cache.Future.result
    def observed_result(self, *args, **kwargs):
        waiting.set()
        return original_result(self, *args, **kwargs)
    monkeypatch.setattr(analytics_cache.Future, 'result', observed_result)
    def failing(*args):
        entered.set()
        assert release.wait(3)
        raise ValueError('temporary build failure')
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(analytics_cache.load_analytics_v2, '甲', '2026-06-25', failing)
        assert entered.wait(3)
        second = pool.submit(analytics_cache.load_analytics_v2, '甲', '2026-06-25', failing)
        assert waiting.wait(3)
        release.set()
        for future in (first, second):
            with pytest.raises(ValueError,match='temporary build failure'):
                future.result(timeout=3)
    assert analytics_cache.load_analytics_v2('甲','2026-06-25',lambda *_:{'ok':True}) == {'ok':True}


def test_import_prewarm_matches_selected_date_cache_and_mode(monkeypatch):
    calls, completed = [], threading.Event()
    def build(self, station, cutoff, *, selected_business_date=None):
        calls.append((station, cutoff, selected_business_date))
        return {'date':selected_business_date}
    real_load = analytics_cache.load_analytics_v2
    def observed_load(*args, **kwargs):
        try:
            return real_load(*args, **kwargs)
        finally:
            completed.set()
    monkeypatch.setattr(AnalyticsQueryService, 'build_v2', build)
    monkeypatch.setattr(analytics_cache,'load_analytics_v2',observed_load)
    service = AnalyticsQueryService()
    service.warm_v2('甲', '2026-06-25')
    assert completed.wait(3)
    assert service.load_selected_day('甲','2026-06-25') == {'date':'2026-06-25'}
    assert calls == [('甲','2026-06-25','2026-06-25')]
