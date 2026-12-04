"""Startup smoke test for the weather-agent app.

Runs at process start (before Streamlit takes over) to prove this app's
service principal can reach BOTH the mcp-weather MCP server and the LLM
through Unity Gateway. Results land in the app logs, so a deployment
double as an end-to-end health check. Then hands off to Streamlit.
"""
import asyncio
import os

import requests
from databricks.sdk import WorkspaceClient
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

MCP_URL = os.environ.get(
    "MCP_SERVER_URL",
    "https://mcp-weather-7474649633244222.aws.databricksapps.com/mcp",
)
MODEL = "workspace.default.weather_agent_llm"

w = WorkspaceClient()  # uses the app SP's DATABRICKS_CLIENT_ID/SECRET
auth = w.config.authenticate()

# 1) App-to-app MCP: list tools + call get_current_weather through the
#    deployed mcp-weather server (exercises the CAN_USE grant).
try:

    async def _mcp():
        async with Client(StreamableHttpTransport(MCP_URL, headers=auth)) as client:
            tools = await client.list_tools()
            r = await client.call_tool("get_current_weather", {"location": "Chicago"})
            return [t.name for t in tools], r.content[0].text

    names, current = asyncio.run(_mcp())
    print(f"[SMOKE] MCP OK: tools={names} current={current[:140]}", flush=True)
except Exception as e:
    print(f"[SMOKE] MCP FAILED: {e}", flush=True)

# 2) LLM through the wrapped model service (exercises the EXECUTE grant).
try:
    resp = requests.post(
        f"{w.config.host.rstrip('/')}/ai-gateway/mlflow/v1/chat/completions",
        headers={**auth, "Content-Type": "application/json"},
        json={
            "model": MODEL,
            "messages": [{"role": "user", "content": "Reply with exactly: MODEL OK"}],
            "max_tokens": 20,
        },
        timeout=90,
    )
    resp.raise_for_status()
    print(
        f"[SMOKE] LLM OK: {resp.json()['choices'][0]['message']['content'][:60]}",
        flush=True,
    )
except Exception as e:
    print(f"[SMOKE] LLM FAILED: {e}", flush=True)

# 3) Hand off to the Streamlit UI.
os.execvp("streamlit", ["streamlit", "run", "app.py"])
