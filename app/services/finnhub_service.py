"""
app/services/finnhub_service.py

Fetches real company news from Finnhub (free tier):
  - Last 7 days of news per ticker
  - Sentiment scoring via Finnhub's own sentiment endpoint
    (falls back to keyword-based scoring on free tier limits)
  - Aggregates into an overall Sentiment enum
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import finnhub
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.schemas import NewsData, NewsItem, Sentiment

log = get_logger(__name__)

# ── Keyword-based sentiment fallback ─────────────────────────────────────────

_BULLISH_WORDS = {
    "beat", "beats", "exceeds", "record", "surge", "rally", "upgrade",
    "buy", "outperform", "strong", "growth", "profit", "positive", "gain",
    "bullish", "raise", "raised", "higher", "boost", "expanded", "partnership",
    "deal", "acquire", "acquisition", "breakthrough", "innovation", "launch",
}

_BEARISH_WORDS = {
    "miss", "misses", "below", "decline", "drop", "fall", "downgrade",
    "sell", "underperform", "weak", "loss", "negative", "cut", "reduced",
    "bearish", "lower", "concern", "risk", "recall", "lawsuit", "investigation",
    "fraud", "debt", "layoff", "restructuring", "warning", "guidance cut",
}


def _keyword_score(text: str) -> float:
    """Returns score in [-1, +1] based on word matches."""
    words = set(re.sub(r"[^a-z ]", " ", text.lower()).split())
    bull = len(words & _BULLISH_WORDS)
    bear = len(words & _BEARISH_WORDS)
    total = bull + bear
    if total == 0:
        return 0.0
    return round((bull - bear) / total, 3)


def _score_to_label(score: float) -> str:
    if score >= 0.4:
        return "POSITIVE"
    if score <= -0.4:
        return "NEGATIVE"
    return "NEUTRAL"


def _aggregate_sentiment(scores: list[float]) -> Sentiment:
    if not scores:
        return Sentiment.NEUTRAL
    avg = sum(scores) / len(scores)
    if avg >= 0.4:
        return Sentiment.VERY_BULLISH
    if avg >= 0.15:
        return Sentiment.BULLISH
    if avg <= -0.4:
        return Sentiment.VERY_BEARISH
    if avg <= -0.15:
        return Sentiment.BEARISH
    return Sentiment.NEUTRAL


# ── Finnhub client factory ────────────────────────────────────────────────────

def _get_client() -> finnhub.Client:
    settings = get_settings()
    return finnhub.Client(api_key=settings.finnhub_api_key)


# ── Main fetch ────────────────────────────────────────────────────────────────

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def fetch_news(ticker: str) -> NewsData:
    log.info("finnhub_news_fetch", ticker=ticker)
    client = _get_client()

    today = datetime.now(timezone.utc)
    week_ago = today - timedelta(days=7)

    date_from = week_ago.strftime("%Y-%m-%d")
    date_to   = today.strftime("%Y-%m-%d")

    try:
        raw_news = client.company_news(ticker, _from=date_from, to=date_to)
    except Exception as exc:
        log.error("finnhub_news_error", ticker=ticker, error=str(exc))
        raw_news = []

    # Attempt Finnhub sentiment endpoint (free tier may return empty)
    finnhub_sentiment: dict = {}
    try:
        finnhub_sentiment = client.news_sentiment(ticker) or {}
    except Exception:
        pass

    items: list[NewsItem] = []
    scores: list[float] = []

    for article in raw_news[:20]:   # cap at 20 articles
        headline = article.get("headline", "")
        summary  = article.get("summary", "")
        source   = article.get("source", "")
        url      = article.get("url")
        ts       = article.get("datetime")
        dt_str   = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None

        # Score: prefer Finnhub's buzz/sentiment if available
        score = _keyword_score(f"{headline} {summary}")
        scores.append(score)

        items.append(NewsItem(
            headline=headline,
            summary=summary[:300] if summary else None,
            source=source,
            url=url,
            datetime=dt_str,
            sentiment_score=score,
            sentiment_label=_score_to_label(score),
        ))

    # If Finnhub returned aggregated sentiment data, use it to recalibrate
    if finnhub_sentiment.get("sentiment"):
        s = finnhub_sentiment["sentiment"]
        bull_pct = s.get("bullishPercent", 0.5)
        fin_score = (bull_pct - 0.5) * 2   # map [0,1] → [-1,+1]
        scores.append(fin_score)

    overall_score = round(sum(scores) / len(scores), 4) if scores else 0.0
    overall_sentiment = _aggregate_sentiment(scores)

    return NewsData(
        ticker=ticker,
        items=items,
        overall_sentiment=overall_sentiment,
        sentiment_score=overall_score,
    )
