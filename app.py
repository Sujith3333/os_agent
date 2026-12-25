
from __future__ import annotations

import asyncio
import atexit
import os
from pathlib import Path
import sys
import uuid
from dotenv import load_dotenv
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
import streamlit as st

load_dotenv()

WORKSPACE_ROOT = os.getenv("AGENT_WORKSPACE_ROOT", os.path.join(os.getcwd(), "workspace"))
Path(WORKSPACE_ROOT).mkdir(parents=True, exist_ok=True)
os.environ["AGENT_WORKSPACE_ROOT"] = WORKSPACE_ROOT

from src.graph.graph import build_graph
from src.graph.nodes import get_planner, get_prompt_updater
from src.logging import get_logger, setup_logging
from src.observability.tracer import get_langfuse_callback, is_langfuse_enabled
from main import format_session_context

setup_logging()
logger = get_logger("ui")


def _cleanup_resources():
    try:
        from src.graph import nodes as _nodes
        if _nodes._prompt_updater is not None:
            _nodes._prompt_updater.vector_store.close()
    except Exception:
        pass


atexit.register(_cleanup_resources)

st.set_page_config(
    page_title="SysPilot - Autonomous OS Agent",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .main-header { font-size: 2.2rem; font-weight: 700; color: #1E3A8A; margin-bottom: 0px; }
    .sub-header { font-size: 1.0rem; color: #4B5563; margin-bottom: 20px; }
    .status-badge { display: inline-block; padding: 2px 10px; border-radius: 12px; font-size: 0.8rem; font-weight: 600; margin-right: 5px; }
    .badge-low { background-color: #DEF7EC; color: #03543F; }
    .badge-medium { background-color: #FEF08A; color: #713F12; }
    .badge-high { background-color: #FDE8E8; color: #9B1C1C; }
    .badge-refuse { background-color: #E5E7EB; color: #1F2937; }
</style>
""", unsafe_allow_html=True)


def run_async(coro):
    """Maintains a single persistent event loop across Streamlit reruns."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


@st.cache_resource
def get_compiled_graph():
    """Builds and caches the compiled LangGraph StateGraph instance with checkpointer."""
    return build_graph(checkpointer=MemorySaver())


async def warmup_engine():
    """Pre-warms Cloudflare connection pools and seeds the gold plan vector store."""
    try:
        planner = get_planner()
        await planner.warmup()
        if planner._prompt_updater:
            vs = planner._prompt_updater.vector_store
            emb = planner._prompt_updater.embeddings
            if vs.count() == 0:
                await vs.seed_if_empty(emb)
    except Exception as exc:
        logger.warning("Warmup notice: %s", exc)


if "warmup_done" not in st.session_state:
    try:
        run_async(warmup_engine())
        st.session_state.warmup_done = True
    except Exception:
        st.session_state.warmup_done = False

if "messages" not in st.session_state:
    st.session_state.messages = []

if "session_history" not in st.session_state:
    st.session_state.session_history = []

if "pending_approval" not in st.session_state:
    st.session_state.pending_approval = None


with st.sidebar:
    st.title("🛡️ SysPilot Diagnostics")
    st.markdown("---")

    st.subheader("System Telemetry")
    st.write(f"**Workspace:** `{WORKSPACE_ROOT}`")
    st.write(f"**Default Model:** `{os.getenv('DEFAULT_MODEL', '@cf/zai-org/glm-4.7-flash')}`")
    st.write(f"**Summarizer:** `{os.getenv('SUMMARIZER_MODEL', '@cf/meta/llama-3.1-8b-instruct-fast')}`")

    langfuse_active = is_langfuse_enabled()
    if langfuse_active:
        st.success("🟢 Langfuse Tracing: Active")
    else:
        st.info("⚪ Langfuse Tracing: Standby (Keys optional in .env)")

    # Vector store state
    try:
        qdrant_count = get_prompt_updater().vector_store.count()
        st.write(f"**Vector Store (Gold Plans):** `{qdrant_count}` entries")
    except Exception:
        st.write("**Vector Store:** Active")

    st.markdown("---")
    st.subheader("Workspace Explorer")
    try:
        files = list(Path(WORKSPACE_ROOT).glob("**/*"))
        if files:
            for f in files[:10]:
                rel = f.relative_to(WORKSPACE_ROOT)
                icon = "📁" if f.is_dir() else "📄"
                st.caption(f"{icon} {rel}")
            if len(files) > 10:
                st.caption(f"...and {len(files) - 10} more items")
        else:
            st.caption("Workspace is currently empty.")
    except Exception as exc:
        st.caption(f"Could not read workspace: {exc}")

    st.markdown("---")
    if st.button("🧹 Clear Chat History", use_container_width=True):
        st.session_state.messages = []
        st.session_state.session_history = []
        st.session_state.pending_approval = None
        st.rerun()


st.markdown('<div class="main-header">SysPilot Agent</div>', unsafe_allow_html=True)


for idx, msg in enumerate(st.session_state.messages):
    role = msg.get("role", "user")
    with st.chat_message(role):
        st.markdown(msg["content"])

        if "risk_tier" in msg and msg["risk_tier"]:
            tier = msg["risk_tier"]
            badge_class = f"badge-{tier}"
            st.markdown(f'<span class="status-badge {badge_class}">Risk Tier: {tier.upper()}</span>', unsafe_allow_html=True)

        if msg.get("details"):
            with st.expander("🔍 View Execution Details & Steps"):
                st.json(msg["details"])


if st.session_state.pending_approval:
    pending = st.session_state.pending_approval
    st.warning("⚠️ **Human Approval Required**: The planner generated a high or medium risk plan that requires manual authorization before tool execution.")
    st.code(pending["preview"], language="text")

    col1, col2 = st.columns([1, 1])
    with col1:
        if st.button("Approve", type="primary", use_container_width=True):
            graph = get_compiled_graph()
            callbacks = []
            cb = get_langfuse_callback()
            if cb:
                callbacks.append(cb)
            config = {"configurable": {"thread_id": pending["thread_id"]}}
            if callbacks:
                config["callbacks"] = callbacks

            with st.spinner("Executing..."):
                result = run_async(graph.ainvoke(Command(resume=True), config=config))

            final_msg = result.get("final_message", "Execution completed.")
            st.session_state.session_history.append({"query": pending["query"], "response": final_msg})
            st.session_state.messages.append({
                "role": "assistant",
                "content": final_msg,
                "risk_tier": result.get("risk_tier"),
                "details": {
                    "route": result.get("route"),
                    "plan": result.get("plan").model_dump() if result.get("plan") else None,
                    "results": result.get("results"),
                    "escalated": result.get("escalated_step_ids"),
                },
            })
            st.session_state.pending_approval = None
            st.rerun()

    with col2:
        if st.button("Reject", type="secondary", use_container_width=True):
            graph = get_compiled_graph()
            callbacks = []
            cb = get_langfuse_callback()
            if cb:
                callbacks.append(cb)
            config = {"configurable": {"thread_id": pending["thread_id"]}}
            if callbacks:
                config["callbacks"] = callbacks

            with st.spinner("Cancelling..."):
                result = run_async(graph.ainvoke(Command(resume=False), config=config))

            final_msg = result.get("final_message", "Execution declined by user.")
            st.session_state.session_history.append({"query": pending["query"], "response": final_msg})
            st.session_state.messages.append({
                "role": "assistant",
                "content": final_msg,
                "risk_tier": "refuse",
            })
            st.session_state.pending_approval = None
            st.rerun()


user_input = st.chat_input("Enter your message...")

if user_input and not st.session_state.pending_approval:
    st.session_state.messages.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    graph = get_compiled_graph()
    callbacks = []
    cb = get_langfuse_callback()
    if cb:
        callbacks.append(cb)
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    if callbacks:
        config["callbacks"] = callbacks

    context = format_session_context(st.session_state.session_history, max_turns=4)

    with st.spinner("Thinking..."):
        result = run_async(graph.ainvoke({
            "query": user_input,
            "context": context,
            "workspace_root": WORKSPACE_ROOT,
            "use_interrupt": True,
            "results": [],
        }, config=config))

    route = result.get("route")
    risk_tier = result.get("risk_tier", "low")
    interrupts = result.get("__interrupt__")

    # If the plan required human confirmation and paused via interrupt, display approval card
    if interrupts:
        payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
        preview = payload.get("preview", "") if isinstance(payload, dict) else str(payload)
        st.session_state.pending_approval = {
            "query": user_input,
            "preview": preview,
            "risk_tier": payload.get("risk_tier", risk_tier) if isinstance(payload, dict) else risk_tier,
            "thread_id": thread_id,
        }
        st.rerun()
    else:
        final_msg = result.get("final_message", "No actions were performed.")
        st.session_state.session_history.append({"query": user_input, "response": final_msg})
        with st.chat_message("assistant"):
            st.markdown(final_msg)
            if risk_tier:
                badge_class = f"badge-{risk_tier}"
                st.markdown(f'<span class="status-badge {badge_class}">Risk Tier: {risk_tier.upper()}</span>', unsafe_allow_html=True)

        st.session_state.messages.append({
            "role": "assistant",
            "content": final_msg,
            "risk_tier": risk_tier,
            "details": {
                "route": route,
                "plan": result.get("plan").model_dump() if result.get("plan") else None,
                "results": result.get("results"),
                "escalated": result.get("escalated_step_ids"),
            },
        })
