"""Run collectors: each source isolated, results upserted, every run logged.

CLI:  python -m intel.collect [source ...]
"""

import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Mapping

import httpx

from aiengine import Engine, ProviderStore
from intel import config, db, enrich, scoring
from intel.categorize import categorize
from intel.text import no_control_chars
from intel.sources import SourceSkipped, github, reddit, rss, youtube

SOURCES = {m.NAME: m for m in (rss, github, youtube, reddit)}
WINDOW_DAYS = 30


def _recent(item: dict, cutoff: datetime) -> bool:
    """In the collection window; an unreadable date drops only that item, not the whole source."""
    try:
        return datetime.fromisoformat(item["published_at"]) >= cutoff
    except (TypeError, ValueError):
        logging.getLogger(__name__).warning("bad date %r on %s", item.get("published_at"), item.get("url"))
        return False


def recompute(conn, cfg: dict) -> None:
    """Recompute category and quality for every item; percentiles shift as new items arrive."""
    items = db.all_items(conn)
    scores = scoring.score_all(items, datetime.now(timezone.utc))
    rules = cfg.get("categories", {})
    valid = set(rules) | {"other"}
    db.set_derived(conn, [
        # AI category wins, unless config.toml no longer has it (renamed or removed).
        (i["id"], i["ai_category"] if i.get("ai_category") in valid
         else categorize(f"{i['title']} {i['description'] or ''}", rules), scores[i["id"]])
        for i in items
    ])


def run(conn, cfg: dict, env: Mapping[str, str], names: list[str] | None = None,
        client: httpx.Client | None = None, engine: Engine | None = None, ai_limit: int = 200) -> dict[str, dict]:
    """Collect, then (with an engine) summarize and rate new items, then recompute scores."""
    own = client is None
    client = client or httpx.Client(timeout=20, headers={"User-Agent": "intel-dashboard/0.1"})
    cutoff = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    results = {}
    try:
        for name, mod in SOURCES.items():
            if names and name not in names:
                continue
            started = db.now_iso()
            res = {"ok": False, "items": 0, "error": None, "skipped": False}
            try:
                items = [i for i in mod.fetch(cfg, env, client) if _recent(i, cutoff)]
                res["items"] = db.upsert_items(conn, items)
                res["ok"] = True
            except SourceSkipped as exc:
                res.update(skipped=True, error=str(exc))
            except Exception as exc:  # isolate: one source failing never stops the rest
                res["error"] = no_control_chars(f"{type(exc).__name__}: {exc}")
            db.log_run(conn, name, started, db.now_iso(), res["ok"], res["items"], res["error"], res["skipped"])
            results[name] = res
        if engine is not None:
            started = db.now_iso()
            try:
                res = enrich.enrich(conn, cfg, engine, limit=ai_limit)
            except Exception as exc:  # the AI step must never fail the collection
                res = {"ok": False, "items": 0, "error": f"{type(exc).__name__}: {exc}", "skipped": False}
            db.log_run(conn, "ai", started, db.now_iso(), res["ok"], res["items"], res["error"], res["skipped"])
            results["ai"] = res
        recompute(conn, cfg)
    finally:
        if own:
            client.close()
    return results


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    unknown = [a for a in argv if a not in SOURCES]
    if unknown:
        print(f"unknown source(s): {', '.join(unknown)}; choose from {', '.join(SOURCES)}")
        return 2
    conn = db.connect(config.db_path())
    engine = Engine(ProviderStore(config.providers_path()).load())
    results = run(conn, config.load(), os.environ, argv or None, engine=engine)
    for name, r in results.items():
        status = "skipped" if r["skipped"] else ("ok" if r["ok"] else "FAILED")
        print(f"{name}: {status} {r['items']} items" + (f" ({r['error']})" if r["error"] else ""))
    return 0 if all(r["ok"] or r["skipped"] for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
