"""
app/services/analysis_orchestrator.py

Orchestrates the full analysis pipeline:
  1. Fetch market data (Yahoo Finance)      → cached 60s
  2. Fetch news (Finnhub)                   → cached 300s
  3. Fetch macro data (FRED)                → cached 3600s
  4. Run AI analysis (Claude)               → cached 120s
  5. Return FullAnalysis response

Cache keys:
  market:{ticker}
  news:{ticker}
  macro:global
  analysis:{ticker}
  full:{ticker}
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from app.core.cache import cache_get, cache_set
from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.schemas import (
    FullAnalysis, MacroData, MarketSnapshot, NewsData,
)
from app.services.claude_service import run_ai_analysis
from app.services.finnhub_service import fetch_news
from app.services.fred_service import fetch_macro
from app.services.yahoo_finance import fetch_market_snapshot

log = get_logger(__name__)


async def _get_market(ticker: str, settings) -> MarketSnapshot:
    key = f"market:{ticker}"
    cached = await cache_get(key)
    if cached:
        return MarketSnapshot(**cached)
    data = await fetch_market_snapshot(ticker)
    await cache_set(key, data.model_dump(), settings.cache_ttl_prices)
    return data


async def _get_news(ticker: str, settings) -> NewsData:
    key = f"news:{ticker}"
    cached = await cache_get(key)
    if cached:
        return NewsData(**cached)
    data = await fetch_news(ticker)
    await cache_set(key, data.model_dump(), settings.cache_ttl_news)
    return data


async def _get_macro(settings) -> MacroData:
    key = "macro:global"
    cached = await cache_get(key)
    if cached:
        return MacroData(**cached)
    data = await fetch_macro()
    await cache_set(key, data.model_dump(), settings.cache_ttl_macro)
    return data


async def run_full_analysis(ticker: str, force_refresh: bool = False) -> FullAnalysis:
    settings = get_settings()
    ticker = ticker.upper()

    if ticker not in settings.supported_tickers:
        raise ValueError(f"Unsupported ticker: {ticker}. Supported: {settings.supported_tickers}")

    # Return fully cached response if fresh
    full_key = f"full:{ticker}"
    if not force_refresh:
        cached_full = await cache_get(full_key)
        if cached_full:
            log.info("full_analysis_cache_hit", ticker=ticker)
            result = FullAnalysis(**cached_full)
            result.cached = True
            return result

    log.info("full_analysis_start", ticker=ticker)

    # Fetch market + news in parallel; macro is shared across tickers
    market_task = _get_market(ticker, settings)
    news_task   = _get_news(ticker, settings)
    macro_task  = _get_macro(settings)

    market, news, macro = await asyncio.gather(
        market_task, news_task, macro_task,
        return_exceptions=False,
    )

    # AI analysis (depends on above data)
    analysis = await run_ai_analysis(market, news, macro)

    result = FullAnalysis(
        ticker=ticker,
        market=market,
        news=news,
        macro=macro,
        analysis=analysis,
        cached=False,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )

    # Cache the full result for cache_ttl_analysis seconds
    await cache_set(full_key, result.model_dump(), settings.cache_ttl_analysis)

    log.info(
        "full_analysis_complete",
        ticker=ticker,
        recommendation=analysis.recommendation,
        bullish=analysis.bullish_prob,
        bearish=analysis.bearish_prob,
    )
    return result
