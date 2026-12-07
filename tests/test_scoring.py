from datetime import datetime, timedelta, timezone

import pytest

from intel.scoring import band, freshness, percentile, quality, score_all

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


def ago(days):
    return (NOW - timedelta(days=days)).isoformat()


def it(id_, source, engagement, days=0, extra=None):
    return {"id": id_, "source": source, "engagement": engagement, "published_at": ago(days), "extra": extra or {}}


def test_percentile_within_source():
    items = [it(1, "github", 10), it(2, "github", 500), it(3, "github", 5000),
             it(4, "youtube", 100), it(5, "youtube", 50000)]
    s = score_all(items, NOW)
    assert s[3] == s[5] == 100.0  # top of each source equal despite 10x raw gap
    assert s[1] < s[2] < s[3]


def test_percentile_edges():
    assert percentile(5, []) == 100
    assert percentile(5, [5]) == 100
    assert percentile(1, [1, 2, 3, 4]) == 25


def test_freshness_halves_weekly():
    assert freshness(ago(0), NOW) == pytest.approx(100, abs=0.01)
    assert freshness(ago(7), NOW) == pytest.approx(50, abs=0.01)
    assert freshness(ago(14), NOW) == pytest.approx(25, abs=0.01)
    assert freshness((NOW + timedelta(days=2)).isoformat(), NOW) == 100


def test_rss_uses_feed_weight():
    assert score_all([it(1, "rss", None, 0, {"weight": 60})], NOW)[1] == 72.0
    assert score_all([it(2, "rss", None, 0)], NOW)[2] == 72.0  # default weight 60


def test_peers_only_last_30_days():
    items = [it(1, "github", 10, 1), it(2, "github", 99999, 40)]
    assert score_all(items, NOW)[1] == quality(100, freshness(ago(1), NOW))


def test_band_edges():
    assert band(70) == "High"
    assert band(69.9) == "Medium"
    assert band(40) == "Medium"
    assert band(39.9) == "Low"


def test_non_rss_missing_engagement_gets_zero_popularity():
    items = [it(1, "youtube", None, 0, {"weight": 99}), it(2, "youtube", 500, 0)]
    assert score_all(items, NOW)[1] == quality(0, 100)
