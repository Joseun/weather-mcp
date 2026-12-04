"""Weather broker: ALL Open-Meteo HTTP calls and parsing live here.

Same role as alpaca_broker.py in Day 3: each function takes simple inputs
(a location string) and returns a clean dict that the thin MCP tool layer
in app.py can pass straight through to the agent.

API choice: Open-Meteo -- free, no signup, no API key needed (~10k calls/day,
non-commercial). If you ever switch to an API that needs a key, read it via
`WorkspaceClient().secrets.get_secret(scope, key).value` -- never hardcode.
"""
import requests

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Open-Meteo returns numeric WMO weather interpretation codes; map them to
# human-readable conditions yourself instead of dumping codes at the agent.
WMO_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "depositing rime fog",
    51: "light drizzle", 53: "drizzle", 55: "dense drizzle",
    56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers",
    85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail",
    99: "thunderstorm with heavy hail",
}


def geocode(location: str) -> dict:
    """Resolve a place name (e.g. 'Austin, TX') to latitude/longitude."""
    resp = requests.get(
        GEOCODE_URL,
        params={"name": location, "count": 1, "language": "en", "format": "json"},
        timeout=10,
    )
    resp.raise_for_status()
    results = resp.json().get("results")
    if not results:
        raise ValueError(f"Could not resolve location: {location!r}")
    top = results[0]
    return {
        "name": top.get("name", location),
        "country": top.get("country"),
        "latitude": top["latitude"],
        "longitude": top["longitude"],
    }


def _call_forecast(coords: dict, params: dict) -> dict:
    """One GET against the forecast API, with shared error handling."""
    query = {
        "latitude": coords["latitude"],
        "longitude": coords["longitude"],
        "timezone": "auto",
        **params,
    }
    resp = requests.get(FORECAST_URL, params=query, timeout=10)
    resp.raise_for_status()
    return resp.json()


def fetch_current(location: str) -> dict:
    """Current conditions as a clean dict (temperature in F, wind in mph)."""
    coords = geocode(location)
    data = _call_forecast(
        coords,
        {
            "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
        },
    )
    cur = data["current"]
    code = cur.get("weather_code")
    return {
        "location": coords["name"],
        "temperature_f": cur["temperature_2m"],
        "humidity_pct": cur["relative_humidity_2m"],
        "wind_mph": cur["wind_speed_10m"],
        "conditions": WMO_CODES.get(code, f"wmo code {code}"),
    }


def fetch_forecast(location: str, days: int) -> dict:
    """Multi-day forecast as a clean dict, one entry per day."""
    coords = geocode(location)
    data = _call_forecast(
        coords,
        {
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "temperature_unit": "fahrenheit",
            "forecast_days": days,
        },
    )
    daily = data["daily"]
    day_rows = []
    for i, date in enumerate(daily["time"]):
        code = daily["weather_code"][i]
        day_rows.append(
            {
                "date": date,
                "high_f": daily["temperature_2m_max"][i],
                "low_f": daily["temperature_2m_min"][i],
                "precipitation_probability": daily["precipitation_probability_max"][i],
                "conditions": WMO_CODES.get(code, f"wmo code {code}"),
            }
        )
    return {"location": coords["name"], "days": day_rows}
