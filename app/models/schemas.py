"""
app/models/schemas.py – all Pydantic response / request models
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# ── Enums ─────────────────────────────────────────────────────────────────────

class Recommendation(str, Enum):
    CALL = "CALL"
    PUT = "PUT"
    NO_TRADE = "NO_TRADE"

class Sentiment(str, Enum):
    VERY_BULLISH = "VERY_BULLISH"
    BULLISH = "BULLISH"
    NEUTRAL = "NEUTRAL"
    BEARISH = "BEARISH"
    VERY_BEARISH = "VERY_BEARISH"

class Trend(str, Enum):
    STRONG_UP = "STRONG_UP"
    UP = "UP"
    SIDEWAYS = "SIDEWAYS"
    DOWN = "DOWN"
    STRONG_DOWN = "STRONG_DOWN"

class MacroImpact(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


# ── Market data ───────────────────────────────────────────────────────────────

class MarketSnapshot(BaseModel):
    ticker: str
    price: float
    change_pct: float
    volume: int
    avg_volume: int
    volume_ratio: float
    market_cap: Optional[float] = None
    week_52_high: Optional[float] = None
    week_52_low: Optional[float] = None
    # Technicals
    rsi_14: Optional[float] = None
    sma_20: Optional[float] = None
    sma_50: Optional[float] = None
    sma_200: Optional[float] = None
    trend: Trend
    # Options data (from yfinance)
    implied_volatility: Optional[float] = None
    iv_rank: Optional[float] = None
    put_call_ratio: Optional[float] = None
    open_interest: Optional[int] = None
    max_pain: Optional[float] = None
    historical_volatility: Optional[float] = None
    # Derived
    above_sma20: bool = False
    above_sma50: bool = False
    above_sma200: bool = False


# ── News ──────────────────────────────────────────────────────────────────────

class NewsItem(BaseModel):
    headline: str
    summary: Optional[str] = None
    source: str
    url: Optional[str] = None
    datetime: Optional[str] = None
    sentiment_score: Optional[float] = None   # -1 … +1
    sentiment_label: Optional[str] = None


class NewsData(BaseModel):
    ticker: str
    items: list[NewsItem]
    overall_sentiment: Sentiment
    sentiment_score: float  # -1 … +1


# ── Macro ─────────────────────────────────────────────────────────────────────

class MacroEvent(BaseModel):
    name: str
    date: str
    impact: MacroImpact
    actual: Optional[str] = None
    forecast: Optional[str] = None
    previous: Optional[str] = None


class MacroData(BaseModel):
    fed_funds_rate: Optional[float] = None
    cpi_yoy: Optional[float] = None
    unemployment_rate: Optional[float] = None
    gdp_growth: Optional[float] = None
    treasury_10y: Optional[float] = None
    treasury_2y: Optional[float] = None
    yield_curve_spread: Optional[float] = None   # 10Y - 2Y
    vix: Optional[float] = None
    upcoming_events: list[MacroEvent] = []
    macro_bias: Sentiment = Sentiment.NEUTRAL


# ── AI analysis ───────────────────────────────────────────────────────────────

class OptionContract(BaseModel):
    strike: float
    expiry: str
    premium: Optional[float] = None
    delta: Optional[float] = None
    gamma: Optional[float] = None
    target_return_pct: Optional[float] = None


class AIAnalysis(BaseModel):
    ticker: str
    # Probabilities
    bullish_prob: float = Field(..., ge=0, le=100)
    bearish_prob: float = Field(..., ge=0, le=100)
    neutral_prob: float = Field(..., ge=0, le=100)
    # Decision
    recommendation: Recommendation
    confidence: float = Field(..., ge=0, le=100)
    ai_score: float = Field(..., ge=0, le=100)
    # Trade plan
    best_call: Optional[OptionContract] = None
    best_put: Optional[OptionContract] = None
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    target_1: Optional[float] = None
    target_2: Optional[float] = None
    risk_reward: Optional[float] = None
    # Context
    institutional_bias: str = "NEUTRAL"
    market_maker_positioning: Optional[str] = None
    key_risk: Optional[str] = None
    rationale: str
    # Checklist (master rule)
    checklist: dict[str, bool] = {}
    checks_passed: int = 0


# ── Full analysis response ────────────────────────────────────────────────────

class FullAnalysis(BaseModel):
    ticker: str
    market: MarketSnapshot
    news: NewsData
    macro: MacroData
    analysis: AIAnalysis
    cached: bool = False
    generated_at: str


# ── Health ────────────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    redis: str
    anthropic: str
    finnhub: str
    fred: str
