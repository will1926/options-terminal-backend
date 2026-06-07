# AI Options Terminal — Backend API

FastAPI backend for the AI Options Terminal Pro platform.

## Architecture

```
Client (React) → FastAPI → Yahoo Finance (prices + options)
                        → Finnhub       (news + sentiment)
                        → FRED API      (macro indicators)
                        → Claude AI     (probability engine)
                        ↕
                      Redis  (response cache)
```

## API Keys Required (all free tier)

| Service | Free Tier | Sign-up URL |
|---------|-----------|-------------|
| **Anthropic** | Pay-per-use | https://console.anthropic.com |
| **Finnhub** | 60 calls/min | https://finnhub.io/register |
| **FRED** | Unlimited | https://fred.stlouisfed.org/docs/api/api_key.html |
| **Yahoo Finance** | No key needed | Built-in via yfinance |

## Quick Start

### 1. Clone & configure

```bash
git clone <repo>
cd options-terminal
make env           # copies .env.example → .env
nano .env          # add your 3 API keys
```

### 2. Run with Docker (recommended)

```bash
make build
make up
# API available at http://localhost:8000
# Docs at http://localhost:8000/docs
```

### 3. Run locally (dev)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Start Redis separately or use Docker for Redis only:
docker run -d -p 6379:6379 redis:7-alpine
make dev
```

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Dependency health check |
| GET | `/api/v1/analysis/{ticker}` | Full AI analysis |
| GET | `/api/v1/analysis/{ticker}?refresh=true` | Force fresh analysis |
| GET | `/api/v1/analysis/scan/all` | Scan all 6 tickers |
| GET | `/api/v1/analysis/{ticker}/market` | Market data only |
| GET | `/api/v1/analysis/{ticker}/news` | News + sentiment only |
| GET | `/api/v1/macro` | FRED macro data |

### Example: Full analysis

```bash
curl http://localhost:8000/api/v1/analysis/SPY | python -m json.tool
```

### Example response structure

```json
{
  "ticker": "SPY",
  "market": {
    "price": 548.21,
    "change_pct": 0.43,
    "rsi_14": 58.3,
    "trend": "UP",
    "implied_volatility": 14.2,
    "put_call_ratio": 0.87,
    ...
  },
  "news": {
    "overall_sentiment": "BULLISH",
    "sentiment_score": 0.28,
    "items": [...]
  },
  "macro": {
    "fed_funds_rate": 5.25,
    "cpi_yoy": 3.1,
    "vix": 16.4,
    "macro_bias": "NEUTRAL",
    "upcoming_events": [...]
  },
  "analysis": {
    "recommendation": "CALL",
    "bullish_prob": 67,
    "bearish_prob": 18,
    "neutral_prob": 15,
    "confidence": 74,
    "ai_score": 78,
    "checks_passed": 10,
    "best_call": {
      "strike": 550.0,
      "expiry": "2026-06-20",
      "premium": 4.20,
      "delta": 0.45,
      "target_return_pct": 85.0
    },
    "entry_price": 548.21,
    "stop_loss": 540.0,
    "target_1": 558.0,
    "target_2": 565.0,
    "risk_reward": 2.4,
    "rationale": "SPY shows bullish momentum above all key SMAs...",
    "checklist": {
      "institutional_flow": true,
      "trend_confirmed": true,
      ...
    }
  }
}
```

## Cache Strategy

| Data Type | TTL | Rationale |
|-----------|-----|-----------|
| Market prices | 60s | Balance freshness vs rate limits |
| News | 300s | News doesn't change by the minute |
| Macro (FRED) | 3600s | FRED updates daily/monthly |
| AI analysis | 120s | Avoids redundant Claude API calls |

## Project Structure

```
options-terminal/
├── app/
│   ├── main.py                    # FastAPI app factory
│   ├── core/
│   │   ├── config.py              # Settings (pydantic-settings)
│   │   ├── cache.py               # Redis async client
│   │   └── logging.py             # Structured JSON logging
│   ├── models/
│   │   └── schemas.py             # All Pydantic models
│   ├── services/
│   │   ├── yahoo_finance.py       # Prices, technicals, options
│   │   ├── finnhub_service.py     # News + sentiment
│   │   ├── fred_service.py        # Macro indicators
│   │   ├── claude_service.py      # AI Probability Engine
│   │   └── analysis_orchestrator.py  # Pipeline coordinator
│   └── routers/
│       ├── analysis.py            # Main API endpoints
│       └── health.py              # Health checks
├── tests/
│   └── test_endpoints.py
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── Makefile
└── .env.example
```

## Running Tests

```bash
# Requires real API keys in .env
make test

# With coverage report
make test-cov
```

## Production Notes

- Set `ENVIRONMENT=production` in `.env`
- Set `ALLOWED_ORIGINS` to your frontend domain
- Scale `api` service replicas in docker-compose for horizontal scaling
- Monitor Redis memory usage – configured for 256MB max
- All API calls have retry logic (tenacity) with exponential backoff
- Structured JSON logging for easy ingestion into Datadog / CloudWatch
