import os

import streamlit as st

from intel import db

st.set_page_config(page_title="AI tools intelligence", layout="wide")
st.title("AI tools intelligence")

conn = db.connect(os.environ.get("INTEL_DB", "data/intel.db"))
items = db.query_items(conn)

if not items:
    st.info("No data yet. Run `uv run python -m intel.collect` to collect items.", title="Empty database")
else:
    st.dataframe(
        [{k: i[k] for k in ("title", "source", "published_at", "url")} for i in items],
        column_config={"url": st.column_config.LinkColumn("Link", display_text="Open")},
        hide_index=True,
    )
