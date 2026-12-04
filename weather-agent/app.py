"""Weather Agent: a Streamlit chat app that answers natural-language weather
questions by calling the mcp-weather MCP server (deployed as its own
Databricks App, same as Day 3's mcp_server/ + agent split).

Architecture:
  this app (agent) --> mcp-weather app (MCP server) --> Open-Meteo API

Auth: the Apps runtime injects DATABRICKS_HOST / DATABRICKS_CLIENT_ID /
DATABRICKS_CLIENT_SECRET. WorkspaceClient() mints this app's service
principal token, which is used BOTH for chat completions (Unity Gateway)
and for app-to-app calls to mcp-weather. No PATs anywhere.
"""
import asyncio
import json
import os

import requests
import streamlit as st
from databricks.sdk import WorkspaceClient
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

# Wrapped model service in workspace.default (routes to system.ai.gpt-oss-120b
# with the owner's privileges; the app SP only needs EXECUTE on the wrapper).
MODEL = "workspace.default.weather_agent_llm"
MCP_URL = os.environ.get(
    "MCP_SERVER_URL",
    "https://mcp-weather-7474649633244222.aws.databricksapps.com/mcp",
)
MAX_TURNS = 5

SYSTEM_PROMPT = (
    "You are a weather assistant. Answer weather questions using your weather tools: "
    "get_current_weather, get_forecast, and predict_umbrella_needed. "
    "Call get_current_weather for 'right now' questions, get_forecast for multi-day "
    "or weekend questions, and predict_umbrella_needed when the user asks what to "
    "bring or wear. If a tool call errors or a location cannot be resolved, say so "
    "plainly — never invent weather data. Always turn temperature and precipitation "
    "numbers into concrete, specific recommendations."
)

st.set_page_config(page_title="Weather Assistant", page_icon="\U0001f324")
st.title("Weather Assistant")
st.caption("Agent app wired to the mcp-weather MCP server (Open-Meteo).")


@st.cache_resource
def get_workspace_client() -> WorkspaceClient:
    """One SDK client per app process; it refreshes the app SP token."""
    return WorkspaceClient()


def auth_headers() -> dict:
    """Current Authorization header for this app's service principal."""
    return get_workspace_client().config.authenticate()


def _mcp_call(coro):
    """Run one async MCP client coroutine from Streamlit's sync script."""
    return asyncio.run(coro)


def fetch_tools() -> list:
    """Discover tools from the deployed MCP server once per session."""
    if "tools" in st.session_state:
        return st.session_state.tools
    transport = StreamableHttpTransport(MCP_URL, headers=auth_headers())

    async def _list():
        async with Client(transport) as client:
            tools = await client.list_tools()
            return [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": t.inputSchema,
                    },
                }
                for t in tools
            ]

    st.session_state.tools = _mcp_call(_list())
    return st.session_state.tools


def call_mcp_tool(name: str, arguments: dict) -> str:
    """Call one tool on the deployed mcp-weather server, app-SP authenticated."""
    transport = StreamableHttpTransport(MCP_URL, headers=auth_headers())

    async def _call():
        async with Client(transport) as client:
            result = await client.call_tool(name, arguments)
            return result.content[0].text

    return _mcp_call(_call())


def chat_completions(messages: list, tools: list) -> dict:
    """One LLM turn through Unity Gateway (MLflow Chat Completions)."""
    w = get_workspace_client()
    resp = requests.post(
        f"{w.config.host.rstrip('/')}/ai-gateway/mlflow/v1/chat/completions",
        headers={**auth_headers(), "Content-Type": "application/json"},
        json={"model": MODEL, "messages": messages, "tools": tools, "max_tokens": 1024},
        timeout=90,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]


def run_agent(user_message: str):
    """Tool-calling loop: LLM -> MCP tools -> LLM -> ... until a final answer."""
    history = st.session_state.get("history", [])
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *[{"role": m["role"], "content": m["content"]} for m in history],
        {"role": "user", "content": user_message},
    ]
    tools = fetch_tools()
    trace = []

    for _ in range(MAX_TURNS):
        msg = chat_completions(messages, tools)
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            return msg.get("content") or "(no answer)", trace

        messages.append(
            {"role": "assistant", "content": msg.get("content") or "", "tool_calls": tool_calls}
        )
        for tc in tool_calls:
            fn = tc["function"]
            args = json.loads(fn.get("arguments") or "{}")
            trace.append(f"{fn['name']}({json.dumps(args)})")
            try:
                result = call_mcp_tool(fn["name"], args)
            except Exception as e:  # tool failure must not crash the chat
                result = json.dumps({"error": str(e)})
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})

    return "Reached the tool-call limit without a final answer.", trace


if "history" not in st.session_state:
    st.session_state.history = []

for m in st.session_state.history:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("trace"):
            with st.expander("Tool calls"):
                for t in m["trace"]:
                    st.code(t)

if prompt := st.chat_input("Ask about the weather, e.g. 'Will it rain in Austin this weekend?'"):
    st.session_state.history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                answer, trace = run_agent(prompt)
            except Exception as e:
                answer, trace = f"Something went wrong: {e}", []
        st.markdown(answer)
        if trace:
            with st.expander("Tool calls"):
                for t in trace:
                    st.code(t)
    st.session_state.history.append({"role": "assistant", "content": answer, "trace": trace})
