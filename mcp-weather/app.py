"""MCP server entry point: THIN tool functions over weather_broker.

Rule for this file: every @mcp.tool function validates its inputs, delegates
to weather_broker, and shapes the response. No raw HTTP calls (requests)
belong here -- that's the whole point of the broker/adapter split.
"""
import os

import requests
from fastmcp import FastMCP

import weather_broker as broker

mcp = FastMCP("weather")


def _clean(tool_fn):
    """Return a clean error dict (not an exception) for the two failure modes
    the agent should survive: an unresolvable location (ValueError from the
    broker) and an Open-Meteo outage (requests.RequestException). The agent
    can then tell the user plainly instead of seeing a stack trace."""
    try:
        return tool_fn()
    except ValueError as e:
        return {"error": str(e)}
    except requests.RequestException as e:
        return {"error": f"weather service unavailable: {e}"}


@mcp.tool()
def get_current_weather(location: str) -> dict:
    """Get current weather for a location.

    Args:
        location: A city name, e.g. "Chicago" or "Austin, TX".

    Returns:
        Dict with resolved location, temperature (F), conditions,
        humidity (%), and wind speed (mph).
    """
    return _clean(lambda: broker.fetch_current(location))


@mcp.tool()
def get_forecast(location: str, days: int = 3) -> dict:
    """Get a multi-day weather forecast for a location.

    Args:
        location: A city name, e.g. "Chicago".
        days: Number of days to forecast, 1-7 (default 3).

    Returns:
        Dict with one entry per day: date, high/low (F), precipitation
        probability (%), and conditions.
    """
    if not 1 <= days <= 7:
        return {"error": "days must be between 1 and 7"}
    return _clean(lambda: broker.fetch_forecast(location, days))


@mcp.tool()
def predict_umbrella_needed(location: str, date: str) -> dict:
    """Predict whether an umbrella is needed at a location on a given date.

    Fetches the 7-day forecast, finds the requested date, then applies a
    rule: umbrella recommended if precipitation probability > 40%.
    This is the derived-judgment tool -- note it returns *why*, not just yes/no.

    Args:
        location: A city name, e.g. "Chicago".
        date: Date to predict, in YYYY-MM-DD format.

    Returns:
        Dict with recommendation, reasoning, and the supporting forecast row.
    """
    forecast = _clean(lambda: broker.fetch_forecast(location, 7))
    if "error" in forecast:
        return forecast
    row = next((d for d in forecast["days"] if d["date"] == date), None)
    if row is None:
        available = ", ".join(d["date"] for d in forecast["days"])
        return {"error": f"No forecast for {date}. Available dates: {available}"}

    precip = row["precipitation_probability"]
    umbrella = precip > 40
    return {
        "location": forecast["location"],
        "date": date,
        "recommendation": "bring an umbrella" if umbrella else "no umbrella needed",
        "reasoning": (
            f"Precipitation probability is {precip}% "
            f"({'above' if umbrella else 'at or below'} the 40% threshold); "
            f"conditions: {row['conditions']}, "
            f"high {row['high_f']}F / low {row['low_f']}F."
        ),
        "forecast": row,
    }


# TODO (stretch): add more derived tools, e.g.
#   get_travel_recommendation(location, date)  -- jacket/umbrella/sunscreen call
#   compare_cities(locations, date)            -- best weather of a set


if __name__ == "__main__":
    # Databricks Apps injects DATABRICKS_APP_PORT and expects the server to
    # listen on 0.0.0.0. After deployment the MCP endpoint is <app-url>/mcp.
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=int(os.environ.get("DATABRICKS_APP_PORT", "8000")),
        path="/mcp",
    )
