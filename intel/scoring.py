"""Quality score 0-100 = 0.7 * popularity (percentile within source) + 0.3 * freshness.
With an AI rating (1-10): 0.5 * popularity + 0.2 * freshness + 0.3 * rating * 10."""

from collections import defaultdict
from datetime import datetime, timedelta

WINDOW_DAYS = 30
DEFAULT_FEED_WEIGHT = 60


def percentile(value: int, peers: list[int]) -> float:
    if not peers:
        return 100.0
    return 100.0 * sum(p <= value for p in peers) / len(peers)


def freshness(published_at: str, now: datetime) -> float:
    age_days = max((now - datetime.fromisoformat(published_at)).total_seconds() / 86400, 0)
    return 100.0 * 0.5 ** (age_days / 7)


def quality(popularity: float, fresh: float) -> float:
    return round(0.7 * popularity + 0.3 * fresh, 1)


def band(score: float) -> str:
    return "High" if score >= 70 else "Medium" if score >= 40 else "Low"


def score_all(items: list[dict], now: datetime) -> dict[int, float]:
    cutoff = now - timedelta(days=WINDOW_DAYS)
    peers: dict[str, list[int]] = defaultdict(list)
    for i in items:
        if i["engagement"] is not None and datetime.fromisoformat(i["published_at"]) >= cutoff:
            peers[i["source"]].append(i["engagement"])
    scores = {}
    for i in items:
        if i["source"] == "rss":  # RSS has no likes/views: use the feed's configured weight
            pop = float((i.get("extra") or {}).get("weight", DEFAULT_FEED_WEIGHT))
        elif i["engagement"] is None:  # e.g. YouTube video with hidden stats
            pop = 0.0
        else:
            pop = percentile(i["engagement"], peers[i["source"]])
        fresh = freshness(i["published_at"], now)
        rating = i.get("ai_rating")
        scores[i["id"]] = (quality(pop, fresh) if rating is None
                           else round(0.5 * pop + 0.2 * fresh + 0.3 * rating * 10, 1))
    return scores
