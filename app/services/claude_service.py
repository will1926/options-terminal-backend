"""
app/services/claude_service.py

The AI Options Probability Engine.

Sends all real data (market snapshot + news + macro) to Claude and
receives a structured JSON response with:
  - bullish / bearish / neutral probabilities
  - CALL / PUT / NO_TRADE recommendation
  - Full trade plan with entry, stop, targets
  - Master checklist evaluation
  - Rationale paragraph
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import anthropic

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.schemas import (
    AIAnalysis, MacroData, MarketSnapshot, NewsData,
    OptionContract, Recommendation, Sentiment,
)

log = get_logger(__name__)


# ── Prompt builder ────────────────────────────────────────────────────────────

def _build_prompt(market: MarketSnapshot, news: NewsData, macro: MacroData) -> str:
    top_headlines = "\n".join(
        f"  - [{n.sentiment_label}] {n.headline}"
        for n in news.items[:6]
    )

    upcoming = "\n".join(
        f"  - {e.name} on {e.date} (impact: {e.impact})"
        for e in macro.upcoming_events[:5]
    )

    return f"""You are an elite quantitative options analyst at a top-tier hedge fund.
Analyze the following REAL market data for {market.ticker} and provide a precise JSON response.

═══════════════════════════════════════════
MARKET DATA (real, fetched live)
═══════════════════════════════════════════
Ticker:            {market.ticker}
Price:             ${market.price}
Change %:          {market.change_pct}%
Volume:            {market.volume:,}
Volume vs Avg:     {market.volume_ratio}x
52W High:          ${market.week_52_high}
52W Low:           ${market.week_52_low}

TECHNICALS
RSI-14:            {market.rsi_14}
SMA-20:            ${market.sma_20}   (price {"ABOVE" if market.above_sma20 else "BELOW"})
SMA-50:            ${market.sma_50}   (price {"ABOVE" if market.above_sma50 else "BELOW"})
SMA-200:           ${market.sma_200}  (price {"ABOVE" if market.above_sma200 else "BELOW"})
Trend:             {market.trend}

OPTIONS DATA
Implied Volatility: {market.implied_volatility}%
Historical Vol:     {market.historical_volatility}%
IV Rank:            {market.iv_rank}%
Put/Call Ratio:     {market.put_call_ratio}
Open Interest:      {f"{market.open_interest:,}" if market.open_interest else "N/A"}
Max Pain:           ${market.max_pain}

═══════════════════════════════════════════
NEWS SENTIMENT (last 7 days – real)
═══════════════════════════════════════════
Overall Sentiment:  {news.overall_sentiment}
Sentiment Score:    {news.sentiment_score} (range -1 to +1)
Top Headlines:
{top_headlines if top_headlines else "  No recent news found."}

═══════════════════════════════════════════
MACRO ENVIRONMENT (FRED – real data)
═══════════════════════════════════════════
Fed Funds Rate:     {macro.fed_funds_rate}%
CPI (YoY):          {macro.cpi_yoy}%
Unemployment:       {macro.unemployment_rate}%
GDP Growth:         {macro.gdp_growth}%
10Y Treasury:       {macro.treasury_10y}%
2Y Treasury:        {macro.treasury_2y}%
Yield Curve (10Y-2Y): {macro.yield_curve_spread}%
VIX:                {macro.vix}
Macro Bias:         {macro.macro_bias}

Upcoming Events:
{upcoming if upcoming else "  None scheduled."}

═══════════════════════════════════════════
MASTER DECISION RULES (all must pass for CALL or PUT)
═══════════════════════════════════════════
1. Institutional flow aligned with direction
2. Trend confirmed (not sideways)
3. Sentiment aligned with trade direction
4. Favorable macro environment (VIX < 25, no inverted curve crisis)
5. Open Interest > 100,000 (liquidity)
6. Volume ratio > 1.2x average
7. IV Rank between 20–70% (not too cheap, not too expensive)
8. Mathematical expectation positive (EV > 0)
9. Probability of success > 60%
10. Risk/Reward minimum 1:2

If ANY of rules 1–10 fails, recommendation MUST be NO_TRADE.

═══════════════════════════════════════════
REQUIRED JSON RESPONSE FORMAT
═══════════════════════════════════════════
Return ONLY a valid JSON object. No markdown, no backticks, no explanation outside JSON.

{{
  "bullish_prob": <integer 0-100>,
  "bearish_prob": <integer 0-100>,
  "neutral_prob": <integer 0-100>,
  "recommendation": "CALL" | "PUT" | "NO_TRADE",
  "confidence": <integer 0-100>,
  "ai_score": <integer 0-100>,
  "best_call": {{
    "strike": <float>,
    "expiry": "YYYY-MM-DD",
    "premium": <float>,
    "delta": <float 0.10-0.90>,
    "gamma": <float>,
    "target_return_pct": <float>
  }},
  "best_put": {{
    "strike": <float>,
    "expiry": "YYYY-MM-DD",
    "premium": <float>,
    "delta": <float -0.10 to -0.90>,
    "gamma": <float>,
    "target_return_pct": <float>
  }},
  "entry_price": <float>,
  "stop_loss": <float>,
  "target_1": <float>,
  "target_2": <float>,
  "risk_reward": <float>,
  "institutional_bias": "BULLISH" | "BEARISH" | "NEUTRAL",
  "market_maker_positioning": "<brief string>",
  "key_risk": "<single most important risk>",
  "rationale": "<2-3 sentence professional explanation of the recommendation>",
  "checklist": {{
    "institutional_flow": true|false,
    "trend_confirmed": true|false,
    "sentiment_aligned": true|false,
    "macro_favorable": true|false,
    "open_interest_ok": true|false,
    "volume_ok": true|false,
    "iv_rank_ok": true|false,
    "positive_ev": true|false,
    "probability_ok": true|false,
    "rr_ok": true|false
  }}
}}"""


# ── Response parser ───────────────────────────────────────────────────────────

def _parse_response(ticker: str, raw: str, price: float) -> AIAnalysis:
    clean = raw.strip().replace("```json", "").replace("```", "").strip()
    data = json.loads(clean)

    checklist: dict[str, bool] = data.get("checklist", {})
    checks_passed = sum(1 for v in checklist.values() if v is True)

    # Enforce master rule: all 10 must pass for CALL/PUT
    rec_raw = data.get("recommendation", "NO_TRADE")
    if checks_passed < 10 and rec_raw in ("CALL", "PUT"):
        rec_raw = "NO_TRADE"

    recommendation = Recommendation(rec_raw)

    def _opt(key: str) -> OptionContract | None:
        d = data.get(key)
        if not d:
            return None
        return OptionContract(
            strike=d.get("strike", price),
            expiry=d.get("expiry", ""),
            premium=d.get("premium"),
            delta=d.get("delta"),
            gamma=d.get("gamma"),
            target_return_pct=d.get("target_return_pct"),
        )

    return AIAnalysis(
        ticker=ticker,
        bullish_prob=data.get("bullish_prob", 33),
        bearish_prob=data.get("bearish_prob", 33),
        neutral_prob=data.get("neutral_prob", 34),
        recommendation=recommendation,
        confidence=data.get("confidence", 50),
        ai_score=data.get("ai_score", 50),
        best_call=_opt("best_call"),
        best_put=_opt("best_put"),
        entry_price=data.get("entry_price", price),
        stop_loss=data.get("stop_loss"),
        target_1=data.get("target_1"),
        target_2=data.get("target_2"),
        risk_reward=data.get("risk_reward"),
        institutional_bias=data.get("institutional_bias", "NEUTRAL"),
        market_maker_positioning=data.get("market_maker_positioning"),
        key_risk=data.get("key_risk"),
        rationale=data.get("rationale", ""),
        checklist=checklist,
        checks_passed=checks_passed,
    )


# ── Main function ─────────────────────────────────────────────────────────────

async def run_ai_analysis(
    market: MarketSnapshot,
    news: NewsData,
    macro: MacroData,
) -> AIAnalysis:
    log.info("claude_analysis_start", ticker=market.ticker)
    settings = get_settings()

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    prompt = _build_prompt(market, news, macro)

    try:
        message = client.messages.create(
            model=settings.claude_model,
            max_tokens=settings.claude_max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = message.content[0].text
        analysis = _parse_response(market.ticker, raw, market.price)
        log.info(
            "claude_analysis_done",
            ticker=market.ticker,
            recommendation=analysis.recommendation,
            confidence=analysis.confidence,
            checks_passed=analysis.checks_passed,
        )
        return analysis

    except json.JSONDecodeError as exc:
        log.error("claude_json_parse_error", ticker=market.ticker, error=str(exc))
        # Return safe fallback
        return AIAnalysis(
            ticker=market.ticker,
            bullish_prob=33, bearish_prob=33, neutral_prob=34,
            recommendation=Recommendation.NO_TRADE,
            confidence=0, ai_score=0,
            rationale="AI analysis failed – JSON parse error. No trade recommended.",
            checks_passed=0,
        )
    except Exception as exc:
        log.error("claude_analysis_error", ticker=market.ticker, error=str(exc))
        return AIAnalysis(
            ticker=market.ticker,
            bullish_prob=33, bearish_prob=33, neutral_prob=34,
            recommendation=Recommendation.NO_TRADE,
            confidence=0, ai_score=0,
            rationale=f"AI analysis unavailable: {exc}",
            checks_passed=0,
        )
