# DaevAI — API Keys & External Services

Constraint for this project: **free/open-source APIs only, no paid data vendors.**
This doc lists what's actually needed per phase, and free alternatives for anything
optional.

## Required (Phase 1 onward)

### Binance Futures API
- **What for:** market data (klines, order book, funding rate, open interest) and,
  from Phase 6 onward, order execution.
- **Cost:** free. Rate limits apply (weight-based) but no paid tier is needed for
  market data.
- **Start here:** Binance Futures **Demo Trading** (formerly "Testnet") —
  https://demo.binance.com/en/my/settings/api-management
  Binance renamed and moved this portal in 2026; the old
  `testnet.binancefuture.com` UI and its underlying REST/WebSocket domains
  changed too (see `market/rest_client.py` and `market/websocket.py`
  module docstrings for the current API endpoint values, checked 2026-07-15).
  This generates a separate API key/secret that only works against fake
  funds. Use this for all of Phases 1–6 before ever touching a mainnet key.
- **Two keys, once you're live:**
  - a **read-only** key for market data (used by the Market Service)
  - a **trading-enabled** key, IP-whitelisted, used **only** by the Execution Service
- Add to `.env`:
  ```
  BINANCE_API_KEY=
  BINANCE_API_SECRET=
  BINANCE_TESTNET=true
  ```

## Optional (Phase 7+, sentiment feature only)

These feed a single "sentiment score" feature in the Feature Service. None are
required for the core system to function — if a free tier turns out to be too
restrictive, skip it rather than paying.

### CryptoPanic (free tier)
- News aggregator with a free-tier API for headlines and basic sentiment votes.
- https://cryptopanic.com/developers/api/
- Rate-limited on free tier — fine for periodic polling, not real-time streaming.

### Reddit API (free tier)
- Free developer app registration gives OAuth access to subreddits like r/CryptoCurrency.
- https://www.reddit.com/dev/api/
- Useful as a raw text source for a sentiment-scoring model/LLM prompt.

### Alternative.me Fear & Greed Index (free, no key required)
- Public, free JSON endpoint for the daily Crypto Fear & Greed Index.
- https://alternative.me/crypto/fear-and-greed-index/
- Good as a single free macro-sentiment feature with zero setup cost.

### RSS feeds (free, no key required)
- Most crypto news outlets publish free RSS feeds (CoinDesk, CoinTelegraph, etc.).
- Useful raw input for an LLM-based headline sentiment scorer without any API cost.

## Explicitly Not Used

- Paid market data vendors (e.g. Kaiko, CoinAPI paid tiers, CryptoCompare paid tiers).
- Paid news/sentiment platforms (e.g. LunarCrush paid tiers, Santiment paid tiers).
- Any exchange other than Binance, for now (see `DESIGN.md` §7, Non-Goals).

If a future phase seems to need a paid data source, treat that as a signal to either
find a free alternative or explicitly scope it out — don't silently add a paid
dependency.

## `.env` Template

See [`.env.example`](../.env.example) in the project root for the full list of
environment variables, including database connection settings.