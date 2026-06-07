"""
app/services/yahoo_finance.py

Fetches real market data via yfinance:
  - Price, volume, 52-week range
  - SMA-20 / 50 / 200, RSI-14
  - Historical Volatility (30-day)
  - Options chain → IV, Put/Call ratio, Open Interest, Max Pain
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.schemas import MarketSnapshot, Trend

log = get_logger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _calc_rsi(series: pd.Series, period: int = 14) -> float:
    delta = series.diff().dropna()
    gains = delta.clip(lower=0)
    losses = -delta.clip(upper=0)
    avg_gain = gains.rolling(period).mean().iloc[-1]
    avg_loss = losses.rolling(period).mean().iloc[-1]
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(float(100 - (100 / (1 + rs))), 2)


def _calc_hv(series: pd.Series, window: int = 30) -> float:
    """Annualised Historical Volatility (close-to-close log returns)."""
    log_ret = np.log(series / series.shift(1)).dropna()
    if len(log_ret) < window:
        return 0.0
    hv = float(log_ret.tail(window).std() * math.sqrt(252) * 100)
    return round(hv, 2)


def _calc_iv_rank(current_iv: float, hist_iv: pd.Series) -> float:
    """IV Rank: where current IV sits in the past-year IV range (0–100)."""
    if hist_iv.empty or current_iv == 0:
        return 0.0
    low, high = hist_iv.min(), hist_iv.max()
    if high == low:
        return 50.0
    return round((current_iv - low) / (high - low) * 100, 1)


def _derive_trend(
    price: float,
    sma20: float | None,
    sma50: float | None,
    sma200: float | None,
    change_pct: float,
) -> Trend:
    score = 0
    if sma20 and price > sma20:
        score += 1
    if sma50 and price > sma50:
        score += 1
    if sma200 and price > sma200:
        score += 1
    if change_pct > 1:
        score += 1
    elif change_pct < -1:
        score -= 1

    if score >= 4:
        return Trend.STRONG_UP
    if score >= 2:
        return Trend.UP
    if score <= -3:
        return Trend.STRONG_DOWN
    if score <= -1:
        return Trend.DOWN
    return Trend.SIDEWAYS


def _parse_options(ticker_obj: yf.Ticker, price: float) -> dict:
    """
    Pull nearest-expiry options chain to derive:
      - Implied Volatility (avg of ATM options)
      - Put/Call ratio by volume
      - Total Open Interest
      - Max Pain
    Returns empty dict on any failure.
    """
    try:
        exps = ticker_obj.options
        if not exps:
            return {}

        # Use nearest expiration with > 7 days
        from datetime import date, timedelta
        today = date.today()
        target_exp = None
        for e in exps:
            exp_date = datetime.strptime(e, "%Y-%m-%d").date()
            if (exp_date - today).days >= 7:
                target_exp = e
                break

        if target_exp is None:
            target_exp = exps[0]

        chain = ticker_obj.option_chain(target_exp)
        calls = chain.calls
        puts = chain.puts

        # Put/Call ratio by volume
        call_vol = calls["volume"].fillna(0).sum()
        put_vol = puts["volume"].fillna(0).sum()
        pc_ratio = round(put_vol / call_vol, 3) if call_vol > 0 else 1.0

        # Open Interest
        total_oi = int(calls["openInterest"].fillna(0).sum() + puts["openInterest"].fillna(0).sum())

        # IV – average of 4 closest ATM strikes
        calls_sorted = calls.assign(dist=(calls["strike"] - price).abs()).sort_values("dist")
        atm_iv = calls_sorted.head(4)["impliedVolatility"].mean()
        iv_pct = round(float(atm_iv) * 100, 2) if not math.isnan(atm_iv) else 0.0

        # Max Pain – strike with highest combined OI loss for option buyers
        all_strikes = sorted(set(calls["strike"]) | set(puts["strike"]))
        min_pain = float("inf")
        max_pain_strike = price

        for s in all_strikes:
            call_pain = calls[calls["strike"] < s]["openInterest"].fillna(0).sum() * (s - calls[calls["strike"] < s]["strike"]).sum()
            put_pain  = puts[puts["strike"] > s]["openInterest"].fillna(0).sum() * (puts[puts["strike"] > s]["strike"] - s).sum()
            total_pain = call_pain + put_pain
            if total_pain < min_pain:
                min_pain = total_pain
                max_pain_strike = s

        return {
            "implied_volatility": iv_pct,
            "put_call_ratio": pc_ratio,
            "open_interest": total_oi,
            "max_pain": float(max_pain_strike),
        }
    except Exception as exc:
        log.warning("options_parse_error", error=str(exc))
        return {}


# ── Main fetch function ───────────────────────────────────────────────────────

async def fetch_market_snapshot(ticker: str) -> MarketSnapshot:
    """
    Downloads 1 year of daily OHLCV data plus options chain.
    Pure sync yfinance calls wrapped in async – acceptable for FastAPI
    with a thread pool executor if needed, but yfinance is fast enough
    for a 6-ticker MVP.
    """
    log.info("yfinance_fetch", ticker=ticker)
    t = yf.Ticker(ticker)

    # 1 year history for indicators
    hist = t.history(period="1y", auto_adjust=True)
    if hist.empty:
        raise ValueError(f"No price history returned for {ticker}")

    info = t.info or {}
    close = hist["Close"]
    latest = close.iloc[-1]
    prev   = close.iloc[-2] if len(close) > 1 else latest
    change_pct = round((latest - prev) / prev * 100, 3)

    # Volume
    vol = int(hist["Volume"].iloc[-1])
    avg_vol = int(hist["Volume"].tail(20).mean())
    vol_ratio = round(vol / avg_vol, 2) if avg_vol else 1.0

    # SMAs
    sma20  = round(float(close.tail(20).mean()), 2)  if len(close) >= 20  else None
    sma50  = round(float(close.tail(50).mean()), 2)  if len(close) >= 50  else None
    sma200 = round(float(close.tail(200).mean()), 2) if len(close) >= 200 else None

    # RSI
    rsi = _calc_rsi(close)

    # Historical Volatility
    hv = _calc_hv(close)

    # Trend
    trend = _derive_trend(latest, sma20, sma50, sma200, change_pct)

    # Options
    opt = _parse_options(t, latest)

    # IV Rank – approximate using daily close range as proxy
    iv_rank: float | None = None
    if opt.get("implied_volatility"):
        iv_rank = _calc_iv_rank(opt["implied_volatility"], close)  # rough proxy

    return MarketSnapshot(
        ticker=ticker,
        price=round(float(latest), 4),
        change_pct=change_pct,
        volume=vol,
        avg_volume=avg_vol,
        volume_ratio=vol_ratio,
        market_cap=info.get("marketCap"),
        week_52_high=info.get("fiftyTwoWeekHigh"),
        week_52_low=info.get("fiftyTwoWeekLow"),
        rsi_14=rsi,
        sma_20=sma20,
        sma_50=sma50,
        sma_200=sma200,
        trend=trend,
        implied_volatility=opt.get("implied_volatility"),
        iv_rank=iv_rank,
        put_call_ratio=opt.get("put_call_ratio"),
        open_interest=opt.get("open_interest"),
        max_pain=opt.get("max_pain"),
        historical_volatility=hv,
        above_sma20=bool(sma20 and latest > sma20),
        above_sma50=bool(sma50 and latest > sma50),
        above_sma200=bool(sma200 and latest > sma200),
    )
