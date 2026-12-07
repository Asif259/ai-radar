"""Trending topics: words and two-word phrases rising in titles, this week vs last week."""

import re
from collections import Counter

TOKEN = re.compile(r"[a-z0-9+#.-]+")


def _terms(title: str, stopwords: set[str]) -> set[str]:
    words = [w.strip(".-") for w in TOKEN.findall(title.lower())]
    keep = [w if len(w) >= 3 and w not in stopwords else None for w in words]
    bigrams = {f"{a} {b}" for a, b in zip(keep, keep[1:]) if a and b}
    return {w for w in keep if w} | bigrams  # a set: each term counts once per title


def _count(titles: list[str], stopwords: set[str]) -> Counter:
    c = Counter()
    for t in titles:
        c.update(_terms(t, stopwords))
    return c


def rising_terms(recent: list[str], prior: list[str], stopwords: set[str],
                 top: int = 15) -> list[tuple[str, int, int]]:
    now, before = _count(recent, stopwords), _count(prior, stopwords)
    rows = [(t, n, before[t]) for t, n in now.items() if n >= 2]
    rows.sort(key=lambda r: (-(r[1] - r[2]), -r[1], r[0]))
    return rows[:top]
