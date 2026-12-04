# mcp-weather — Weather MCP Server (Databricks App)

MCP server that exposes weather-forecast tools, deployed as a Databricks App,
plus the agent app wired to it (same app + MCP-server split as Day 3).

## Repository layout

| Path | What it is |
| --- | --- |
| `mcp-weather/` | MCP server code base (thin `@mcp.tool` layer + broker) |
| `weather-agent/` | Agent app: Streamlit chat UI with an LLM tool-calling loop |
| `agent-config/` | Agent config: system prompt + exact tool schemas the MCP server serves |
| `README.md` | This file: architecture, tools, URLs, setup, security notes |

## Live Databricks App URLs

* MCP server: https://mcp-weather-7474649633244222.aws.databricksapps.com/mcp
* Agent app: https://weather-agent-7474649633244222.aws.databricksapps.com

(Workspace auth required — log in with a Databricks account that has access.)

## Architecture

```
User question -> Agent Bricks agent -> MCP server App (this repo)
                                        -> weather_broker.py -> Open-Meteo API
```

* `app.py` — thin FastMCP tool layer (`@mcp.tool` functions only; no HTTP calls)
* `weather_broker.py` — all Open-Meteo HTTP calls and parsing, returns clean dicts
* `app.yaml` / `requirements.txt` — Databricks App runtime config

## Tools

| Tool | What it does |
| --- | --- |
| `get_current_weather(location)` | Temperature (F), conditions, humidity, wind |
| `get_forecast(location, days)` | High/low, precipitation chance, conditions per day |
| `predict_umbrella_needed(location, date)` | Derived judgment: umbrella if precip probability > 40%, with reasoning |

## API + auth

Open-Meteo (https://open-meteo.com) — free, no signup, **no API key**, so no
secrets management is required for this app.

## Setup steps

1. Deploy this folder as the `mcp-weather` Databricks App:
   `databricks apps deploy mcp-weather --source-code-path <this folder>`
2. MCP endpoint URL: https://mcp-weather-7474649633244222.aws.databricksapps.com/mcp
   (deployed 2026-12-04; the Apps gateway enforces workspace auth on this URL)
3. Register it as an external MCP service in Unity Gateway:
   - Gateway (AI Gateway) > MCPs > + MCP > **Connect an existing MCP server**
   - Catalog `workspace`, schema `default`, MCP name e.g. `weather_tools`
   - Create new connection: Host `mcp-weather-7474649633244222.aws.databricksapps.com`,
     Base path `/mcp`, auth method **Bearer token** (a Databricks PAT — the app
     sits behind Databricks Apps' built-in auth, so the gateway needs a real
     credential; callers of the MCP service never see it).
   - Click Create & load tools; you should see get_current_weather,
     get_forecast, and predict_umbrella_needed.
4. Create an Agent Bricks agent and attach the MCP service as a tool

## The agent: weather-agent (Databricks App)

The Genie Agents API / Agent Bricks CLI are not available in this workspace, so
the agent is deployed as its own Databricks App (same mcp_server/ + app split
as Day 3): source in `../weather-agent/` (`app.py` = Streamlit chat UI with a
tool-calling loop; `smoke.py` = startup health check; `app.yaml`,
`requirements.txt`).

* **URL**: https://weather-agent-7474649633244222.aws.databricksapps.com
* **LLM**: `workspace.default.weather_agent_llm` — a custom Unity Gateway model
  service wrapping `system.ai.gpt-oss-120b` (function calling). It runs with
  the owner's privileges on its destination, so the agent app's service
  principal only needs EXECUTE on the wrapper (workspace admins can't grant on
  the system catalog directly).
* **Auth** (no PATs anywhere): the app authenticates as its own service
  principal via `WorkspaceClient()` (the Apps runtime injects
  DATABRICKS_HOST/CLIENT_ID/CLIENT_SECRET). That token is used for both the LLM
  calls and app-to-app MCP calls to mcp-weather.
* **Grants**: the weather-agent SP holds CAN_USE on the mcp-weather app and
  EXECUTE on `workspace.default.weather_agent_llm`.
* **Verified**: startup smoke test in the app logs proves the SP reaches both
  the MCP server (listed all 3 tools, returned live Chicago weather) and the
  LLM through Unity Gateway.

## System prompt for the agent

> You answer weather questions using your weather tools. Call
> get_current_weather for “right now” questions, get_forecast for multi-day
> or weekend questions, and predict_umbrella_needed when asked what to
> bring or wear. If a tool errors or a location cannot be resolved, say so
> plainly — never invent weather data. Turn temperature and precipitation
> into concrete recommendations.

## Demo (TODO: add screenshots)

- [ ] “What's the weather in Chicago right now?”
- [ ] “Will it rain in Austin this weekend?”
- [ ] “Should I bring a jacket to Denver tomorrow?”
