"""
app/main.py – FastAPI application factory
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.core.cache import close_redis
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.routers import analysis, health


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    log = get_logger("lifespan")
    log.info("startup", environment=get_settings().environment)
    yield
    await close_redis()
    log.info("shutdown")


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="AI Options Terminal API",
        description=(
            "Institutional-grade options analysis engine. "
            "Combines Yahoo Finance, Finnhub, FRED and Claude AI "
            "to deliver CALL / PUT / NO_TRADE recommendations with "
            "real probability estimates."
        ),
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # ── CORS ──────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    # ── Routers ───────────────────────────────────────────────────────────────
    app.include_router(health.router)
    app.include_router(analysis.router)

    return app


app = create_app()
