"""Dashboard: reads the SQLite store only; collection runs through intel.collect."""

import os
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from aiengine import Engine, ProviderStore
from intel import collect, config, db, enrich, scoring
from intel.guard import origin_allowed, password_ok
from intel.provider_ui import enabled_summary, providers_dialog
from intel.provider_ui import engine as visitor_engine
from intel.trends import rising_terms

DB_PATH = str(config.db_path())
SOURCES = ["github", "youtube", "rss", "reddit"]
SOURCE_LABELS = {"github": "GitHub", "youtube": "YouTube", "rss": "Newsletters", "reddit": "Reddit",
                 "ai": "AI summaries"}
BANDS = ["High", "Medium", "Low"]
# Hosted copy: anyone can open it, so nothing may write data, spend quota or touch AI keys.
PUBLIC = os.environ.get("INTEL_PUBLIC") == "1"

st.set_page_config(page_title="AI Radar", page_icon=":material/radar:", layout="wide")
# Streamlit leaves a screen's worth of padding above and beside the page; give that room to the data.
st.html("""<style>
[data-testid="stMainBlockContainer"] { padding: 2rem 2rem 2rem; max-width: 90rem; }
/* No top bar. The header itself stays, see-through: it holds the button that reopens the sidebar. */
[data-testid="stHeader"] { background: transparent; pointer-events: none; }
[data-testid="stHeader"] button { pointer-events: auto; }
[data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], [data-testid="stMainMenu"],
[data-testid="stDecoration"], [data-testid="stStatusWidget"] { display: none; }
@media (max-width: 640px) { [data-testid="stMainBlockContainer"] { padding: 3.5rem 1rem 2rem; } }  /* room for the sidebar button */
</style>""")


def footer():
    """Creator credit. Every way the page can end must call this."""
    st.divider()
    with st.container(horizontal_alignment="center"):
        st.caption("Designed & built by [Ashraful Asif](https://ashrafulasif.vercel.app)",
                   width="content", text_alignment="center")


def stop():
    footer()
    st.stop()


# Before anything renders: only this dashboard's own page may drive it.
if not PUBLIC and not origin_allowed(st.context.headers.get("Origin"), st.get_option("server.port")):
    st.error("Open the dashboard at http://localhost, not through another page.")
    stop()

if (expected := os.environ.get("DASHBOARD_PASSWORD")) and not st.session_state.get("signed_in"):
    given = st.text_input("Dashboard password", type="password", key="password")
    if not password_ok(given, expected):
        stop()
    st.session_state.signed_in = True
    st.rerun()


@st.cache_resource
def get_conn(path: str):
    return db.connect(path)


@st.cache_data(ttl=60, show_spinner=False)
def load(path: str, sources: tuple, categories: tuple, since: str, until: str, search: str) -> pd.DataFrame:
    rows = db.query_items(get_conn(path), sources=list(sources) or None, categories=list(categories) or None,
                          since=since, until=until, search=search or None, limit=100_000)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["published"] = pd.to_datetime(df["published_at"], utc=True, format="ISO8601")
    df["band"] = df["quality_score"].fillna(0).map(scoring.band)
    df["source_label"] = df["source"].map(SOURCE_LABELS).fillna(df["source"])
    return df


@st.cache_data(ttl=60, show_spinner=False)
def all_categories(path: str) -> list[str]:
    return [r[0] for r in get_conn(path).execute(
        "SELECT DISTINCT category FROM items WHERE category IS NOT NULL ORDER BY category")]


conn = get_conn(DB_PATH)

# ---- sidebar: filters + refresh ----
with st.sidebar:
    st.header("Filters")
    search = st.text_input("Search", key="search", placeholder="e.g. mcp, vector, agents")
    sources = st.pills("Source", SOURCES, selection_mode="multi", key="sources",
                       format_func=lambda s: SOURCE_LABELS[s])
    categories = st.multiselect("Category", all_categories(DB_PATH), key="categories")
    today = datetime.now(timezone.utc).date()  # stored dates are UTC
    picked = st.date_input("Published", value=(today - timedelta(days=30), today), key="dates")
    # While a range is half-picked, date_input returns one date: treat it as a single day.
    dates = list(picked) if isinstance(picked, (tuple, list)) else [picked]
    since, until = (dates[0], dates[-1]) if dates else (None, None)

    st.divider()
    if st.button("AI providers", icon=":material/smart_toy:", width="stretch", key="ai_providers"):
        providers_dialog()
    st.caption(f"AI summaries: {enabled_summary()}")
    summarize = PUBLIC and st.button("Summarize 10 newest", icon=":material/auto_awesome:", width="stretch",
                                     key="summarize", disabled=enabled_summary() == "none enabled",
                                     help="Uses your own AI provider. Results are visible only to you.")
    if not PUBLIC:
        if st.button("Refresh data", icon=":material/refresh:", width="stretch", key="refresh"):
            with st.spinner("Collecting… (AI summaries can take a few minutes on local models)"):
                engine = Engine(ProviderStore(config.providers_path()).load())
                # Smaller AI batch here than the daily job, so the page doesn't block for long.
                st.session_state.last_refresh = collect.run(conn, config.load(), os.environ, engine=engine,
                                                            ai_limit=45)
            st.cache_data.clear()
            st.rerun()  # redraw everything, incl. the category list above, from the new data
        if results := st.session_state.get("last_refresh"):
            with st.expander("Last refresh", expanded=True):
                for name, r in results.items():
                    label = SOURCE_LABELS.get(name, name)
                    if r["skipped"]:
                        st.markdown(f":gray[:material/block:] {label}: skipped ({r['error']})")
                    elif r["ok"]:
                        st.markdown(f":green[:material/check:] {label}: {r['items']} items")
                    else:
                        st.markdown(f":red[:material/error:] {label}: {r['error']}")

st.title("AI Radar", anchor=False)

df = load(DB_PATH, tuple(sources or ()), tuple(categories or ()),
          str(since) if since else "", str(until) if until else "", search or "")

if conn.execute("SELECT count(*) FROM items").fetchone()[0] == 0:
    st.info("Data is updated daily." if PUBLIC else
            "Click **Refresh data** in the sidebar, or run `uv run python -m intel.collect`.",
            title="No data yet")
    stop()

if df.empty:
    st.info("No items match these filters. Try clearing the search or widening the dates.",
            title="Nothing found")
    stop()

# Hosted copy: summaries are made with the visitor's key and kept in their session only.
if PUBLIC:
    mine = st.session_state.setdefault("summaries", {})
    if summarize:
        newest = df.sort_values("published", ascending=False)
        todo = newest[~newest["id"].isin(mine)].head(10)[["id", "source", "title", "description"]]
        with st.spinner("Summarizing with your AI provider…"):
            made, error = enrich.preview(todo.to_dict("records"), config.load(), visitor_engine())
        mine.update(made)
        if made:
            st.success(f"Summarized {len(made)} items. See the Items tab.", icon=":material/check:")
        if error:
            st.error(error, icon=":material/error:")
    if mine:
        df["ai_summary"] = df["id"].map(lambda i: mine.get(i, (None, None))[0])
        df["ai_rating"] = df["id"].map(lambda i: mine.get(i, (None, None))[1]).astype("Int64")

# ---- KPI row ----
# Collectors only; skipped = no API key, not a failure.
runs = [r for r in db.last_runs(conn) if not r["skipped"] and r["source"] != "ai"]
week_ago = pd.Timestamp(datetime.now(timezone.utc) - timedelta(days=7))
last_run = max((r["finished_at"] for r in runs), default=None)
with st.container(horizontal=True, gap="medium"):
    st.metric("Items", f"{len(df):,}", width="content")
    st.metric("New this week", f"{int((df['published'] >= week_ago).sum()):,}", width="content")
    st.metric("Sources ok", f"{sum(r['ok'] for r in runs)} / {len(runs)}", width="content",
              help="Result of each source's most recent run")
    st.metric("Last run", pd.Timestamp(last_run).strftime("%b %d, %H:%M UTC") if last_run else "never",
              width="content")

overview, items = st.tabs(["Overview", "Items"])

# ---- overview: what changed over time, what is rising, where it comes from ----
with overview:
    with st.container(border=True):
        st.markdown("**New items per day**")
        daily = (df.assign(day=df["published"].dt.strftime("%Y-%m-%d"))
                 .pivot_table(index="day", columns="source_label", values="id", aggfunc="count", fill_value=0)
                 .sort_index().reset_index())
        st.echarts_chart({
            "legend": {},
            "tooltip": {"trigger": "axis"},
            "dataset": {"source": daily},
            "xAxis": {"type": "category"},
            "yAxis": {},
            "series": [{"type": "line", "name": c, "showSymbol": False, "encode": {"x": "day", "y": c}}
                       for c in daily.columns[1:]],
        }, height=260, alt="Timeline of new items published per day by source")

    left, right = st.columns([3, 2])
    with left, st.container(border=True, height="stretch"):
        st.markdown("**Trending topics**")
        st.caption("Words and phrases in titles: last 7 days vs the 7 days before")
        # GitHub titles are "owner/repo", so its descriptions say more about the topic.
        text = df["description"].where(df["source"].eq("github") & df["description"].notna(), df["title"])
        age = pd.Timestamp(datetime.now(timezone.utc)) - df["published"]
        recent = text[age <= pd.Timedelta(days=7)].tolist()
        prior = text[(age > pd.Timedelta(days=7)) & (age <= pd.Timedelta(days=14))].tolist()
        stopwords = set(config.load().get("trends", {}).get("stopwords", []))
        rising = pd.DataFrame(rising_terms(recent, prior, stopwords)[:10],
                              columns=["term", "this week", "last week"])
        if rising.empty:
            st.info("Not enough recent items yet to spot a trend.")
        else:
            rising = rising.iloc[::-1]  # biggest riser at the top of a horizontal bar chart
            st.echarts_chart({
                "color": ["#e4572e", "#b9d6d9"],  # this week stands out
                "legend": {},
                "grid": {"containLabel": True},
                "tooltip": {"trigger": "axis"},
                "dataset": {"source": rising},
                "yAxis": {"type": "category"},
                "xAxis": {},
                "series": [{"type": "bar", "name": c, "encode": {"y": "term", "x": c}}
                           for c in ("this week", "last week")],
            }, height=360, alt="Terms appearing most more often this week than last week")
    with right, st.container(border=True, height="stretch"):
        st.markdown("**Sources and quality**")
        bands = (df.pivot_table(index="source_label", columns="band", values="id", aggfunc="count", fill_value=0)
                 .reindex(columns=BANDS, fill_value=0).reset_index())
        st.echarts_chart({
            "color": ["#0f6e7a", "#7bb8bd", "#d6e4e5"],  # one hue, strongest = best
            "legend": {},
            "tooltip": {"trigger": "axis"},
            "dataset": {"source": bands},
            "xAxis": {"type": "category"},
            "yAxis": {},
            "series": [{"type": "bar", "stack": "q", "name": b, "encode": {"x": "source_label", "y": b}}
                       for b in BANDS],
        }, height=360, alt="High, medium and low quality items per source")

    with st.container(border=True):
        st.markdown("**Fastest growing**")
        st.caption("Stars, views or upvotes gained in the last 7 days, ranked by % growth")
        week_start = str((datetime.now(timezone.utc) - timedelta(days=7)).date())
        g = pd.DataFrame(db.growth(conn, since=week_start))
        if not g.empty:
            g = g.merge(df[["id", "title", "url", "source_label"]], on="id")  # follow the sidebar filters
            g = g[g["start"] >= 10]  # skip tiny bases where 1 -> 5 reads as +400%
        if g.empty:
            st.info("Growth history is kept only when you run AI Radar yourself." if PUBLIC else
                    "Needs at least two days of collection. The daily schedule fills this in.")
        else:
            g = g.assign(gain=g["end"] - g["start"], pct=(g["end"] - g["start"]) / g["start"])
            st.dataframe(
                g.sort_values("pct", ascending=False).head(15)[
                    ["title", "url", "source_label", "gain", "pct", "since"]
                ].rename(columns={"title": "Title", "url": "Link", "source_label": "Source", "gain": "Gain",
                                  "pct": "Gain %", "since": "Since"}),
                hide_index=True,
                column_config={
                    "Link": st.column_config.LinkColumn(display_text="Open"),
                    "Gain": st.column_config.NumberColumn(format="compact"),
                    "Gain %": st.column_config.NumberColumn(format="percent"),
                },
            )

# ---- items ----
with items:
    columns = {"title": "Title", "source_label": "Source", "category": "Category", "quality_score": "Score",
               "published": "Published", "url": "Link", "ai_rating": "AI rating", "ai_summary": "AI summary"}
    table = df.sort_values("published", ascending=False)[list(columns)].rename(columns=columns)
    # Without an AI provider these two are columns of "None".
    shown = [c for c in table.columns if not (c.startswith("AI ") and table[c].isna().all())]
    st.dataframe(
        table,
        hide_index=True,
        height=600,
        column_order=shown,
        column_config={
            "Title": st.column_config.TextColumn(width="large"),
            "Link": st.column_config.LinkColumn(display_text="Open", width="small"),
            "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f", color="blue"),
            "AI rating": st.column_config.NumberColumn(format="%d / 10"),
            "Published": st.column_config.DatetimeColumn(format="MMM D, YYYY"),
        },
    )

footer()
