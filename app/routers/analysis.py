"""
app/routers/analysis.py

Endpoints:
  GET  /api/v1/analysis/{ticker}         – full analysis for one ticker
  GET  /api/v1/analysis/{ticker}/refresh – force-refresh bypass cache
  GET  /api/v1/analysis/scan/all         – scan all 6 tickers in parallel
  GET  /api/v1/analysis/{ticker}/market  – market snapshot only
  GET  /api/v1/analysis/{ticker}/news    – news only
  GET  /api/v1/macro                     – macro data only
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.schemas import FullAnalysis, MacroData, MarketSnapshot, NewsData
from app.services.analysis_orchestrator import run_full_analysis
from app.services.finnhub_service import fetch_news
from app.services.fred_service import fetch_macro
from app.services.yahoo_finance import fetch_market_snapshot

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", tags=["analysis"])


@router.get("/analysis/{ticker}", response_model=FullAnalysis)
async def get_analysis(
    ticker: str,
    refresh: bool = Query(False, description="Force bypass cache"),
):
    """
    Full AI analysis for a single ticker.
    Returns recommendation (CALL / PUT / NO_TRADE) with probabilities,
    trade plan, checklist, news sentiment and macro context.
    """
    ticker = ticker.upper()
    settings = get_settings()
    if ticker not in settings.supported_tickers:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported ticker '{ticker}'. Choose from: {settings.supported_tickers}",
        )
    try:
        return await run_full_analysis(ticker, force_refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        log.error("analysis_endpoint_error", ticker=ticker, error=str(exc))
        raise HTTPException(status_code=500, detail="Analysis failed. Check logs.")


@router.get("/analysis/scan/all")
async def scan_all_tickers():
    """
    Runs full analysis on all supported tickers in parallel.
    Returns a summary list sorted by AI score descending.
    """
    settings = get_settings()

    async def _safe_analyze(ticker: str):
        try:
            return await run_full_analysis(ticker)
        except Exception as exc:
            log.error("scan_ticker_error", ticker=ticker, error=str(exc))
            return None

    results = await asyncio.gather(*[_safe_analyze(t) for t in settings.supported_tickers])

    summaries = []
    for r in results:
        if r is None:
            continue
        summaries.append({
            "ticker": r.ticker,
            "price": r.market.price,
            "change_pct": r.market.change_pct,
            "trend": r.market.trend,
            "recommendation": r.analysis.recommendation,
            "bullish_prob": r.analysis.bullish_prob,
            "bearish_prob": r.analysis.bearish_prob,
            "neutral_prob": r.analysis.neutral_prob,
            "confidence": r.analysis.confidence,
            "ai_score": r.analysis.ai_score,
            "checks_passed": r.analysis.checks_passed,
            "sentiment": r.news.overall_sentiment,
            "key_risk": r.analysis.key_risk,
            "cached": r.cached,
            "generated_at": r.generated_at,
        })

    # Sort by AI score descending
    summaries.sort(key=lambda x: x["ai_score"], reverse=True)

    return {
        "scan_count": len(summaries),
        "tickers": summaries,
        "top_call": next((s for s in summaries if s["recommendation"] == "CALL"), None),
        "top_put":  next((s for s in summaries if s["recommendation"] == "PUT"), None),
    }


@router.get("/analysis/{ticker}/market", response_model=MarketSnapshot)
async def get_market_snapshot(ticker: str):
    """Market data only – price, technicals, options greeks."""
    try:
        return await fetch_market_snapshot(ticker.upper())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/analysis/{ticker}/news", response_model=NewsData)
async def get_ticker_news(ticker: str):
    """News + sentiment for a single ticker."""
    try:
        return await fetch_news(ticker.upper())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/macro", response_model=MacroData)
async def get_macro_data():
    """Latest FRED macro indicators + upcoming economic events."""
    try:
        return await fetch_macro()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
