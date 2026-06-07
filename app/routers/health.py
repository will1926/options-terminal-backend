"""
app/routers/health.py – liveness + dependency health checks
"""
from __future__ import annotations

import httpx
import anthropic
import finnhub

from fastapi import APIRouter

from app.core.cache import cache_get, cache_set, get_redis
from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.schemas import HealthResponse

log = get_logger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check():
    settings = get_settings()
    results: dict[str, str] = {}

    # Redis
    try:
        r = await get_redis()
        await r.ping()
        results["redis"] = "ok"
    except Exception as exc:
        results["redis"] = f"error: {exc}"

    # Anthropic (just instantiate – no credits consumed)
    try:
        anthropic.Anthropic(api_key=settings.anthropic_api_key)
        results["anthropic"] = "ok"
    except Exception as exc:
        results["anthropic"] = f"error: {exc}"

    # Finnhub
    try:
        client = finnhub.Client(api_key=settings.finnhub_api_key)
        client.stock_symbols("US")  # lightweight call
        results["finnhub"] = "ok"
    except Exception as exc:
        results["finnhub"] = f"error: {exc}"

    # FRED
    try:
        async with httpx.AsyncClient() as http:
            resp = await http.get(
                "https://api.stlouisfed.org/fred/series",
                params={"series_id": "GS10", "api_key": settings.fred_api_key, "file_type": "json"},
                timeout=5,
            )
            results["fred"] = "ok" if resp.status_code == 200 else f"http_{resp.status_code}"
    except Exception as exc:
        results["fred"] = f"error: {exc}"

    overall = "healthy" if all(v == "ok" for v in results.values()) else "degraded"

    return HealthResponse(status=overall, **results)


@router.get("/", include_in_schema=False)
async def root():
    return {"service": "AI Options Terminal API", "version": "1.0.0", "docs": "/docs"}
