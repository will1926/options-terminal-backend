"""
app/services/fred_service.py

Fetches real macro data from FRED (St. Louis Fed):
  - Fed Funds Rate (FEDFUNDS)
  - CPI YoY (CPIAUCSL)
  - Unemployment Rate (UNRATE)
  - Real GDP Growth (A191RL1Q225SBEA)
  - 10Y Treasury (GS10)
  - 2Y Treasury (GS2)
  - VIX proxy via VIXCLS

Upstream rate limit: 120 requests/min on free tier – well within limits here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.schemas import MacroData, MacroEvent, MacroImpact, Sentiment

log = get_logger(__name__)

FRED_BASE = "https://api.stlouisfed.org/fred/series/observations"

# Map of series_id → human name
SERIES = {
    "FEDFUNDS":         "Fed Funds Rate",
    "CPIAUCSL":         "CPI (YoY)",
    "UNRATE":           "Unemployment Rate",
    "A191RL1Q225SBEA":  "Real GDP Growth",
    "GS10":             "10Y Treasury Yield",
    "GS2":              "2Y Treasury Yield",
    "VIXCLS":           "VIX",
}

# Upcoming scheduled events (static calendar – update monthly or pull from a paid source)
UPCOMING_EVENTS: list[dict] = [
    {"name": "FOMC Meeting",       "date": "2026-06-18", "impact": "HIGH"},
    {"name": "CPI Release",        "date": "2026-06-11", "impact": "HIGH"},
    {"name": "NFP Report",         "date": "2026-06-05", "impact": "HIGH"},
    {"name": "PPI Data",           "date": "2026-06-12", "impact": "MEDIUM"},
    {"name": "GDP Final Q1",       "date": "2026-06-26", "impact": "MEDIUM"},
    {"name": "Retail Sales",       "date": "2026-06-16", "impact": "MEDIUM"},
    {"name": "Consumer Sentiment", "date": "2026-06-13", "impact": "LOW"},
]


# ── HTTP helper ───────────────────────────────────────────────────────────────

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
async def _fred_latest(series_id: str, client: httpx.AsyncClient) -> Optional[float]:
    """Fetches the most recent observation for a FRED series."""
    settings = get_settings()
    params = {
        "series_id":      series_id,
        "api_key":        settings.fred_api_key,
        "file_type":      "json",
        "sort_order":     "desc",
        "limit":          "1",
        "observation_start": "2020-01-01",
    }
    try:
        resp = await client.get(FRED_BASE, params=params, timeout=10)
        resp.raise_for_status()
        obs = resp.json().get("observations", [])
        if obs and obs[0].get("value") not in (".", "", None):
            return float(obs[0]["value"])
    except Exception as exc:
        log.warning("fred_fetch_error", series=series_id, error=str(exc))
    return None


def _macro_bias(data: dict[str, Optional[float]]) -> Sentiment:
    """
    Simple rule-based macro regime classification:
      - High CPI + high rates + inverted yield curve → bearish
      - Low unemployment + moderate inflation + positive GDP → bullish
    """
    score = 0

    # Fed Funds Rate – higher rate = tighter = bearish pressure
    ffr = data.get("FEDFUNDS")
    if ffr is not None:
        if ffr > 5.0:
            score -= 2
        elif ffr > 4.0:
            score -= 1
        elif ffr < 2.0:
            score += 1

    # CPI – high inflation = bearish
    cpi = data.get("CPIAUCSL")
    if cpi is not None:
        if cpi > 4.0:
            score -= 2
        elif cpi > 2.5:
            score -= 1
        elif cpi < 2.5:
            score += 1

    # Unemployment
    ur = data.get("UNRATE")
    if ur is not None:
        if ur < 4.5:
            score += 1
        elif ur > 6.0:
            score -= 1

    # GDP growth
    gdp = data.get("A191RL1Q225SBEA")
    if gdp is not None:
        if gdp > 2.5:
            score += 1
        elif gdp < 0:
            score -= 2

    # Yield curve (10Y - 2Y)
    t10 = data.get("GS10")
    t2  = data.get("GS2")
    if t10 is not None and t2 is not None:
        spread = t10 - t2
        if spread < 0:       # inverted
            score -= 2
        elif spread > 1.0:
            score += 1

    # VIX – fear gauge
    vix = data.get("VIXCLS")
    if vix is not None:
        if vix > 30:
            score -= 2
        elif vix > 20:
            score -= 1
        elif vix < 15:
            score += 1

    if score >= 3:
        return Sentiment.VERY_BULLISH
    if score >= 1:
        return Sentiment.BULLISH
    if score <= -4:
        return Sentiment.VERY_BEARISH
    if score <= -2:
        return Sentiment.BEARISH
    return Sentiment.NEUTRAL


# ── Main fetch ────────────────────────────────────────────────────────────────

async def fetch_macro() -> MacroData:
    log.info("fred_macro_fetch")
    raw: dict[str, Optional[float]] = {}

    async with httpx.AsyncClient() as client:
        for sid in SERIES:
            raw[sid] = await _fred_latest(sid, client)

    t10 = raw.get("GS10")
    t2  = raw.get("GS2")
    spread = round(t10 - t2, 3) if (t10 and t2) else None

    # Build upcoming events list
    events: list[MacroEvent] = []
    for ev in UPCOMING_EVENTS:
        events.append(MacroEvent(
            name=ev["name"],
            date=ev["date"],
            impact=MacroImpact(ev["impact"]),
        ))

    bias = _macro_bias(raw)

    return MacroData(
        fed_funds_rate=raw.get("FEDFUNDS"),
        cpi_yoy=raw.get("CPIAUCSL"),
        unemployment_rate=raw.get("UNRATE"),
        gdp_growth=raw.get("A191RL1Q225SBEA"),
        treasury_10y=t10,
        treasury_2y=t2,
        yield_curve_spread=spread,
        vix=raw.get("VIXCLS"),
        upcoming_events=events,
        macro_bias=bias,
    )
