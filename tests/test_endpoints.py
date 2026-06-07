"""
tests/test_endpoints.py

Run with:  pytest tests/ -v
Requires:  pip install pytest pytest-asyncio httpx
Env vars must be set (or use a .env file).
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient, ASGITransport

from app.main import app


@pytest.mark.asyncio
async def test_health():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "status" in data


@pytest.mark.asyncio
async def test_unsupported_ticker():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/analysis/INVALID_TICKER_XYZ")
    assert resp.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("ticker", ["SPY", "AAPL"])
async def test_analysis_structure(ticker: str):
    """Validates that the response schema matches FullAnalysis."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(f"/api/v1/analysis/{ticker}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["ticker"] == ticker
    assert "market" in data
    assert "news" in data
    assert "macro" in data
    assert "analysis" in data

    analysis = data["analysis"]
    assert "recommendation" in analysis
    assert analysis["recommendation"] in ("CALL", "PUT", "NO_TRADE")
    assert 0 <= analysis["bullish_prob"] <= 100
    assert 0 <= analysis["bearish_prob"] <= 100
    assert 0 <= analysis["neutral_prob"] <= 100

    # Probabilities must sum to ~100
    total = analysis["bullish_prob"] + analysis["bearish_prob"] + analysis["neutral_prob"]
    assert 95 <= total <= 105, f"Probabilities don't sum to 100: {total}"


@pytest.mark.asyncio
async def test_scan_all():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/analysis/scan/all")
    assert resp.status_code == 200
    data = resp.json()
    assert "tickers" in data
    assert data["scan_count"] >= 1


@pytest.mark.asyncio
async def test_macro_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/macro")
    assert resp.status_code == 200
    data = resp.json()
    assert "macro_bias" in data
    assert "upcoming_events" in data
