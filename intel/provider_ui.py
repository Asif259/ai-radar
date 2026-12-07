"""Dashboard dialog for AI providers: add, test, enable, reorder, pick a model, delete.

Keys never go to the browser: the UI only sees ProviderStore.public(), and the key field always starts empty.
"""

import os

import httpx
import streamlit as st

from aiengine import PRESETS, Engine, NoProviderAvailable, ProviderError, ProviderStore, build, public
from intel import config


# Hosted copy: only these fixed cloud addresses. A visitor-typed URL would let anyone make our server call it.
PUBLIC_PRESETS = ["gemini", "anthropic", "openai", "openrouter", "groq", "deepseek"]


def _public() -> bool:
    return os.environ.get("INTEL_PUBLIC") == "1"


class SessionStore(ProviderStore):
    """Hosted copy: each visitor's providers live in their own session's memory, never on disk."""

    def __init__(self):
        super().__init__("unused")

    def load(self) -> list[dict]:
        return [dict(p) for p in st.session_state.get("providers", [])]

    def save(self, providers: list[dict]) -> None:
        st.session_state.providers = providers


def _store() -> ProviderStore:
    return SessionStore() if _public() else ProviderStore(config.providers_path())


def engine() -> Engine:
    return Engine(_store().load())


def _models(cfg_id: str) -> list[str] | str:
    """Models the provider offers, or an error message."""
    full = next(p for p in _store().load() if p["id"] == cfg_id)
    try:
        with httpx.Client(timeout=30) as http:
            return build(full, http).list_models()
    except ProviderError as exc:
        return str(exc)
    except Exception as exc:  # type only: SDK messages may carry details we don't want on screen
        return f"{full['label']}: could not list models ({type(exc).__name__})"


def _test(cfg_id: str) -> str | None:
    """None if the provider answers, else the reason."""
    full = next(p for p in _store().load() if p["id"] == cfg_id)
    try:
        if not full.get("model"):
            return "Choose a model first."
        # Generous budget: models that think spend output tokens before answering.
        Engine([{**full, "enabled": True}]).complete("Reply with the single word OK.", "ping", max_tokens=1024)
        return None
    except (NoProviderAvailable, Exception) as exc:  # show any failure, never crash the dialog
        return str(exc)


def _provider_row(p: dict, first: bool, last: bool) -> None:
    store, pid = _store(), p["id"]
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f"**{p['label']}** · {p.get('model') or ':orange[no model chosen]'}")
            enabled = st.toggle("On", value=p.get("enabled", False), key=f"on_{pid}")
            if enabled != p.get("enabled", False):
                store.set_enabled(pid, enabled)
            if st.button("", icon=":material/arrow_upward:", key=f"up_{pid}", disabled=first, help="Try earlier"):
                store.move(pid, -1)
                st.rerun(scope="fragment")
            if st.button("", icon=":material/arrow_downward:", key=f"down_{pid}", disabled=last, help="Try later"):
                store.move(pid, 1)
                st.rerun(scope="fragment")
            if st.button("", icon=":material/delete:", key=f"del_{pid}", help="Remove provider"):
                st.session_state[f"confirm_{pid}"] = True

        if st.session_state.get(f"confirm_{pid}"):
            st.warning(f"Remove {p['label']} and its saved key? This cannot be undone.")
            if st.button("Yes, remove it", key=f"yes_{pid}"):
                store.delete(pid)
                del st.session_state[f"confirm_{pid}"]
                st.rerun(scope="fragment")

        models = st.session_state.get(f"models_{pid}")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            if isinstance(models, list) and models:
                current = p.get("model") if p.get("model") in models else None
                model = st.selectbox("Model", models, index=models.index(current) if current else None,
                                     key=f"model_{pid}", placeholder="Choose a model")
            else:
                model = st.text_input("Model", value=p.get("model", ""), key=f"model_{pid}",
                                      placeholder="Load models, or type a model id")
            if st.button("Load models", key=f"load_{pid}"):
                st.session_state[f"models_{pid}"] = _models(pid)
                st.rerun(scope="fragment")
            if model and model != p.get("model") and st.button("Save model", key=f"save_{pid}", type="primary"):
                store.upsert({**next(x for x in store.load() if x["id"] == pid), "model": model})
                st.rerun(scope="fragment")
            if st.button("Test", key=f"test_{pid}"):
                st.session_state[f"result_{pid}"] = _test(pid) or "ok"
        if isinstance(models, str):
            st.error(models, icon=":material/error:")
        if result := st.session_state.get(f"result_{pid}"):
            if result == "ok":
                st.success("Connected.", icon=":material/check:")
            else:
                st.error(result, icon=":material/error:")


def _add_form() -> None:
    choices = PUBLIC_PRESETS if _public() else list(PRESETS)
    preset_id = st.selectbox("Provider", choices, format_func=lambda k: PRESETS[k]["label"], key="new_preset")
    preset = PRESETS[preset_id]
    with st.form("add_provider", clear_on_submit=True, border=False):
        label = st.text_input("Name", value=preset["label"])
        base_url = (st.text_input("Base URL", value=preset.get("base_url", ""))
                    if preset["kind"] == "openai_compat" and not _public() else preset.get("base_url", ""))
        needs_key = preset["needs_key"] or _public()  # never fall back to the server's own credentials
        help_key = (None if _public() else "Optional for Claude: without it, ANTHROPIC_API_KEY or `ant auth login` is used."
                    if preset["kind"] == "anthropic" else None if needs_key else "Local servers need none.")
        api_key = st.text_input("API key", type="password", help=help_key)
        if st.form_submit_button("Add provider", type="primary"):
            if preset["kind"] == "openai_compat" and not base_url:
                st.error("Base URL is required.")
            elif needs_key and not api_key.strip():
                st.error("This provider needs an API key.")
            else:
                _store().upsert({"kind": preset["kind"], "label": label, "base_url": base_url,
                                 "api_key": api_key.strip(), "model": "", "enabled": False})
                st.rerun(scope="fragment")


@st.dialog("AI providers", width="large")
def providers_dialog() -> None:
    where = ("Your key is held in the server's memory for this visit only, is sent only to that provider, "
             "and is forgotten when you close or reload the page." if _public()
             else "Keys stay on this Mac in data/providers.json.")
    st.caption("Tried top to bottom: if one fails (rate limit, bad key, timeout) it pauses for 5 minutes "
               f"and the next one answers. {where}")
    items = _store().public()
    if not items:
        st.info("No providers yet. Add one below with your own API key." if _public() else
                "No providers yet. Add one below: a free local model (Ollama, LM Studio) needs no key.")
    for n, p in enumerate(items):
        _provider_row(p, first=n == 0, last=n == len(items) - 1)
    st.subheader("Add a provider", anchor=False)
    _add_form()
    if st.button("Done", width="stretch"):
        st.rerun()


def enabled_summary() -> str:
    on = [public(p)["label"] for p in _store().load() if p.get("enabled") and p.get("model")]
    return ", ".join(on) if on else "none enabled"
