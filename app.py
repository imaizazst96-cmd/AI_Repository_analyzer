"""RepoPilot AI Streamlit application — Python 3.12."""
from __future__ import annotations

import hashlib
import re

import altair as alt
import pandas as pd
import streamlit as st

from agent import GeminiError, RepositoryAnalystAgent, discover_models
from github_client import GitHubError, parse_repo_url
from memory_store import MemoryError, MemoryStore
from tools import AnalysisContext, collect_repository

st.set_page_config(page_title="RepoPilot AI", page_icon="◈", layout="wide", initial_sidebar_state="expanded")

# Static styling only. Never insert repository/user/LLM text into HTML.
st.markdown("""
<style>
[data-testid="stAppViewContainer"] {background: linear-gradient(180deg, rgba(73,120,124,.055), transparent 270px);}
.block-container {max-width: 1250px; padding-top: 2.4rem; padding-bottom: 3rem;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(128,145,160,.22);}
[data-testid="stMetric"] {border: 1px solid rgba(128,145,160,.27); border-radius: 13px; padding: 14px 16px; background: rgba(110,140,160,.045);}
[data-testid="stMetricLabel"] {font-size: .8rem;}
[data-testid="stMetricValue"] {font-size: 1.75rem; font-weight: 650;}
[data-testid="stChatMessage"] {border: 1px solid rgba(128,145,160,.18); border-radius: 13px; padding: .85rem 1rem;}
.stButton button {border-radius: 9px; font-weight: 550;}
.st-key-analyze_repo button {background: #176b60; color: white; border: 1px solid #176b60;}
.st-key-analyze_repo button:hover {background: #11584e; color: white; border-color: #11584e;}
[data-testid="stExpander"] {border-radius: 10px;}
.rp-brand {letter-spacing: .12em; font-size: .74rem; color: #408d85; font-weight: 700;}
@media (max-width: 680px) {.block-container {padding: 1.3rem 1rem 2rem;} [data-testid="stMetric"] {padding: 10px 12px;}}
</style>
""", unsafe_allow_html=True)

state = st.session_state
defaults = {
    "context": None, "summary": "", "summary_model": "", "analysis_error": "",
    "chat": [], "models": [], "validated_fingerprint": "", "key_message": "",
    "gemini_key": "", "repo_url": "", "preferences": "",
    "memory_store": None, "memory_history": [], "memory_message": "",
}
for name, value in defaults.items():
    if name not in state:
        state[name] = value


def fingerprint(key: str) -> str:
    return hashlib.sha256(key.strip().encode()).hexdigest()


def is_validated() -> bool:
    return bool(state.models and state.validated_fingerprint == fingerprint(state.gemini_key))


def analyst() -> RepositoryAnalystAgent:
    if not is_validated():
        raise GeminiError("Validate your Gemini API key in the sidebar first.")
    return RepositoryAnalystAgent(
        state.gemini_key.strip(), state.models,
        state.get("selected_model", state.models[0]), state.context,
    )


def display_markdown(text: str) -> None:
    # Do not auto-load README/model-generated remote images.
    text = re.sub(r"!\[([^\]]*)\]\([^\n)]*\)", r"[Image: \1]", text)
    st.markdown(text, unsafe_allow_html=False)


def new_chat() -> None:
    state.chat = []


def clear_analysis() -> None:
    state.context = None
    state.summary = ""
    state.summary_model = ""
    state.analysis_error = ""
    state.chat = []
    state.repo_url = ""


def invalidate_key() -> None:
    state.validated_fingerprint = ""
    state.models = []
    state.key_message = ""
    state.pop("selected_model", None)


def save_history(info: dict) -> None:
    if state.memory_store is not None:
        try:
            state.memory_store.remember_repository(info)
            state.memory_history = state.memory_store.load()["repositories"]
        except MemoryError as exc:
            state.memory_message = str(exc)


def generate_summary() -> None:
    state.summary = ""
    state.summary_model = ""
    state.analysis_error = ""
    try:
        with st.spinner("RepositoryAnalystAgent is reviewing the retrieved documentation…"):
            reply = analyst().answer("Analyze this repository comprehensively.", preferences=state.preferences, previous_repositories=state.memory_history, analysis=True)
        state.summary, state.summary_model = reply.text, reply.model
    except GeminiError as exc:
        state.analysis_error = str(exc)


def show_error(data: dict) -> bool:
    if data.get("error"):
        st.warning(data["error"])
        return True
    return False


with st.sidebar:
    st.markdown("### ◈ RepoPilot AI")
    st.caption("Public repository intelligence")
    st.divider()
    st.subheader("Gemini connection")
    st.text_input("Gemini API key", type="password", key="gemini_key", on_change=invalidate_key,
                  help="Your key is used only for this session and is never saved to MongoDB.")
    if st.button("Validate API key", width='stretch'):
        try:
            with st.spinner("Checking Gemini model access…"):
                state.models = discover_models(state.gemini_key.strip())
                state.validated_fingerprint = fingerprint(state.gemini_key)
            state.key_message = "Key accepted. Models discovered."
            if state.get("selected_model") not in state.models:
                state.pop("selected_model", None)
        except GeminiError as exc:
            state.models = []
            state.validated_fingerprint = ""
            state.key_message = str(exc)
    if is_validated():
        st.success("Key accepted · model catalog accessible")
        st.selectbox("Gemini model", state.models, key="selected_model",
                     help="Models are discovered from your key's catalog. Quota, pricing and generation access may vary.")
    elif state.key_message:
        st.error(state.key_message)
    else:
        st.info("Add a key to enable AI analysis and chat.")
    st.caption("Get a key: [Google AI Studio](https://aistudio.google.com/apikey). No GitHub token is needed.")
    st.divider()
    st.subheader("Memory")
    st.caption("Session memory is always active.")
    with st.expander("Optional MongoDB Atlas", expanded=False):
        st.caption("Opt in to save only preferences and recent repositories. No chat messages or API keys are saved.")
        if state.memory_store is None:
            uri = st.text_input("MongoDB connection URI", type="password", key="mongo_uri")
            profile_key = st.text_input("Private memory profile key", type="password", key="profile_key",
                                        help="Use a random private secret of at least 20 characters; reuse it on your next visit.")
            if st.button("Connect memory", width='stretch'):
                try:
                    with st.spinner("Connecting to MongoDB…"):
                        store = MemoryStore(uri.strip(), profile_key)
                        saved = store.load()
                    state.memory_store = store
                    state.preferences = saved["preferences"]
                    state.memory_history = saved["repositories"]
                    state.memory_message = ""
                    st.rerun()
                except MemoryError as exc:
                    state.memory_message = str(exc)
        else:
            st.success("Long-term memory connected")
            if st.button("Disconnect memory", width='stretch'):
                state.memory_store.close()
                state.memory_store = None
                state.memory_history = []
                state.memory_message = ""
                st.rerun()
        if state.memory_message:
            st.warning(state.memory_message)
        if state.memory_history:
            st.caption("Previously analyzed repositories")
            for item in state.memory_history[:8]:
                st.write(item.get("name", "Repository"), "—", item.get("url", ""))
    st.text_area("Analysis preferences", key="preferences", max_chars=800,
                 placeholder="e.g. Beginner-friendly explanations, Python examples…")
    if state.memory_store is not None and st.button("Save preferences", width='stretch'):
        try:
            state.memory_store.save_preferences(state.preferences)
            st.success("Preferences saved.")
        except MemoryError as exc:
            st.warning(str(exc))
    st.divider()
    st.caption("Read-only analysis · Public GitHub repositories")

st.markdown('<div class="rp-brand">REPOSITORY INTELLIGENCE</div>', unsafe_allow_html=True)
st.title("RepoPilot AI")
st.caption("Understand a GitHub repository, its technologies and its documentation — then ask anything grounded in the available evidence.")

control, clear = st.columns([1, 1])
with control:
    st.button("＋ New Chat", key="new_chat", on_click=new_chat, width='stretch', disabled=state.context is None)
with clear:
    st.button("Clear Analysis", key="clear_analysis", on_click=clear_analysis, width='stretch',
              disabled=state.context is None and not state.repo_url)

url_col, analyze_col = st.columns([5, 2], vertical_alignment="bottom")
with url_col:
    repo_url = st.text_input("GitHub repository URL", key="repo_url", placeholder="https://github.com/owner/repository")
with analyze_col:
    clicked = st.button("Analyze Repository", key="analyze_repo", type="primary", width='stretch')

if clicked:
    try:
        ref = parse_repo_url(repo_url)
        state.context = AnalysisContext(ref)
        state.summary = ""
        state.summary_model = ""
        state.chat = []
        state.analysis_error = ""
        with st.spinner("Running three GitHub repository tools…"):
            collect_repository(state.context)
        info = state.context.results.get("info", {})
        if not info.get("error"):
            save_history(info)
            if is_validated():
                generate_summary()
        else:
            state.analysis_error = "Repository information could not be verified."
    except GitHubError as exc:
        st.error(str(exc))
        if state.context is not None:
            st.caption("The previous repository analysis remains displayed below.")

ctx = state.context
if ctx is None:
    st.divider()
    st.subheader("Start with a public repository")
    st.write("Paste its GitHub URL, validate your Gemini key, and select Analyze Repository.")
    columns = st.columns(3)
    for col, title, detail in zip(columns, ["Repository overview", "Language composition", "Documentation & chat"],
                                  ["Stars, forks, owner, open issues and default branch.", "Real GitHub language bytes and calculated percentages.", "README evidence, technical explanation and follow-up questions."]):
        with col:
            with st.container(border=True):
                st.markdown(f"**{title}**")
                st.write(detail)
    st.caption("Try a repository you already know, for example https://github.com/streamlit/streamlit.")
    st.stop()

info = ctx.results.get("info", {})
if info.get("error"):
    st.error(info["error"])
    st.caption("Correct the URL or retry after the GitHub rate limit resets.")

overview_tab, readme_tab, chat_tab, activity_tab = st.tabs(["Overview", "README & technical analysis", "Ask RepoPilot", f"Agent Activity ({len(ctx.activity)})"])

with overview_tab:
    if not info.get("error"):
        st.subheader(info.get("full_name", ctx.ref.full_name))
        st.write(info.get("description", ""))
        st.link_button("Open on GitHub ↗", ctx.ref.url)
        cols = st.columns(4)
        for col, label, key in zip(cols, ["Stars", "Forks", "Open issues + PRs", "Owner"],
                                   ["stars", "forks", "open_issues_and_prs", "owner"]):
            value = info.get(key)
            col.metric(label, f"{value:,}" if isinstance(value, int) else str(value) if value is not None else "Unknown")
        st.caption("GitHub's open issues count includes open pull requests. Values reflect the time of analysis.")
        st.write("**Default branch:**", info.get("default_branch") or "Unknown",
                 " · **License:**", info.get("license") or "Not reported", " · **Archived:**", "Yes" if info.get("archived") else "No")
        if info.get("updated_at"):
            st.caption("Repository last updated: " + str(info["updated_at"]))
        st.divider()
        st.subheader("Programming languages")
        lang_data = ctx.results.get("languages", {})
        if not show_error(lang_data):
            rows = lang_data.get("languages", [])
            if rows:
                df = pd.DataFrame(rows)
                st.caption("Share of bytes detected by GitHub Linguist, not lines of code or number of files.")
                chart = alt.Chart(df).mark_bar(color="#248f84", cornerRadiusEnd=5).encode(
                    x=alt.X("percent:Q", title="Code share (%)", scale=alt.Scale(domain=[0, 100])),
                    y=alt.Y("language:N", sort="-x", title=None),
                    tooltip=[alt.Tooltip("language:N", title="Language"),
                             alt.Tooltip("bytes:Q", title="Bytes", format=","),
                             alt.Tooltip("percent:Q", title="Share (%)", format=".2f")],
                ).properties(height=max(150, min(560, 36 * len(rows))))
                st.altair_chart(chart, width='stretch')
                st.dataframe(df.rename(columns={"language": "Language", "bytes": "Bytes", "percent": "Share (%)"}),
                             hide_index=True, width='stretch')
            else:
                st.info("GitHub reported no detected programming languages.")
        st.caption("Live API sources:")
        st.markdown(f"[Repository metadata]({ctx.ref.endpoint}) · [Languages]({ctx.ref.endpoint}/languages)")

with readme_tab:
    st.subheader("README & technical analysis")
    readme = ctx.results.get("readme", {})
    if not show_error(readme):
        if readme.get("available"):
            st.caption(f"GitHub documentation · {readme.get('path', 'README')}")
            if readme.get("truncated") or len(readme.get("text", "")) > 12_000:
                st.info("The README is long. The tool captures up to 24,000 characters; Gemini receives up to 12,000. Analysis may be incomplete.")
        else:
            st.info(readme.get("reason", "README data was not retrieved."))
    if state.summary:
        st.caption(f"AI analysis generated with {state.summary_model}")
        display_markdown(state.summary)
    else:
        if state.analysis_error:
            st.warning(state.analysis_error)
        elif not is_validated():
            st.info("Validate Gemini in the sidebar to generate the AI summary. Retrieved documentation is available below.")
        if not info.get("error") and is_validated() and st.button("Generate AI analysis", key="generate_summary", type="primary"):
            generate_summary()
            st.rerun()
    if readme.get("available"):
        with st.expander("Extractive README preview (from the actual document)", expanded=not bool(state.summary)):
            st.write(readme.get("extractive_preview") or "No introductory prose extracted.")
            if readme.get("headings"):
                st.markdown("**Documentation headings**")
                for heading in readme["headings"]:
                    st.write("•", heading)
        with st.expander("Captured decoded README (plain text)"):
            st.code(readme.get("text", ""), language="markdown")
        st.markdown(f"[GitHub README API source]({ctx.ref.endpoint}/readme)")
    st.caption("Scope: metadata, language statistics and README only. Source files, tests, dependency manifests and issues are not inspected.")

with chat_tab:
    st.subheader("Ask RepositoryAnalystAgent")
    st.caption("Ask about the repository you analyzed. The agent receives recent chat context and can choose its GitHub tools.")
    if not state.chat:
        st.write("Try: What does this project do? How can a beginner get started? Which languages are used most? What can the README tell us about its architecture?")
    for msg in state.chat:
        with st.chat_message(msg["role"]):
            display_markdown(msg["content"])
            if msg.get("model"):
                st.caption(msg["model"])
    question = st.chat_input("Ask a technical question about this repository…", key="repo_question",
                             disabled=not is_validated() or bool(info.get("error")), max_chars=4000)
    if not is_validated():
        st.info("Validate a Gemini API key to enable chat.")
    if question:
        history = state.chat.copy()
        state.chat.append({"role": "user", "content": question})
        with st.chat_message("user"):
            display_markdown(question)
        with st.chat_message("assistant"):
            try:
                with st.spinner("RepositoryAnalystAgent is working…"):
                    reply = analyst().answer(question, history=history, preferences=state.preferences, previous_repositories=state.memory_history)
                state.chat.append({"role": "assistant", "content": reply.text, "model": reply.model})
                display_markdown(reply.text)
                st.caption(reply.model + (" · text fallback using retrieved evidence" if reply.used_text_fallback else ""))
            except GeminiError as exc:
                st.warning(str(exc))
                state.chat.append({"role": "assistant", "content": str(exc)})
        state.chat = state.chat[-40:]
        st.rerun()

with activity_tab:
    st.subheader("Agent Activity")
    st.caption("Actual tool executions and Gemini attempts, newest first. App-directed = guaranteed initial retrieval; agent-selected = a tool called by CrewAI. Cache means a real earlier result was reused.")
    if not ctx.activity:
        st.info("No activity recorded yet.")
    for event in reversed(ctx.activity):
        status = event["status"]
        with st.container(border=True):
            left, right = st.columns([3, 1])
            left.markdown(f"**{event['name']}**")
            right.caption(f"{status.upper()} · {event['elapsed_ms']} ms")
            st.caption(f"{event['time']} · {event['origin']} · {event['source']}")
            if event.get("endpoint"):
                st.code(event["endpoint"], language=None)
            st.write(event["detail"])
