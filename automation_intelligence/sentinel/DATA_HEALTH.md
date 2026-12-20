# Data health — 2026-12-20 05:31 UTC

**FAILING** 11 · **BLOCKED** 6 · **STALE** 37 · **DEGRADED** 4 · **UNKNOWN** 1 · **OK** 27

## Needs attention

| Source | Verdict | Why |
|---|---|---|
| feed:cftc_disaggregated_all | FAILING | FeedError: HTTP 503 for https://publicreporting.cftc.gov/resource/72hh-3qpy.json?%24order=report_date_as_yyyy_mm_dd%2Ccftc_contract_market_code&%24limit=50000&% |
| feed:cftc_tff_all | FAILING | FeedError: HTTP 503 for https://publicreporting.cftc.gov/resource/gpe5-46if.json?%24order=report_date_as_yyyy_mm_dd%2Ccftc_contract_market_code&%24limit=50000&% |
| feed:cftc_tff_nasdaq | FAILING | FeedError: HTTP 503 for https://publicreporting.cftc.gov/resource/gpe5-46if.json?%24where=cftc_contract_market_code%3D%27209742%27+OR+cftc_contract_market_code% |
| feed:fred_dff | FAILING | FeedError: HTTP 403 for https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFF |
| feed:fred_dgs2 | FAILING | FeedError: HTTP 403 for https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2 |
| feed:fred_nasdaq100 | FAILING | FeedError: HTTP 403 for https://fred.stlouisfed.org/graph/fredgraph.csv?id=NASDAQ100 |
| feed:fred_t10y2y | FAILING | FeedError: HTTP 403 for https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y |
| workflow:cl-depth-sweep.yml | FAILING | latest run failure: https://github.com/reppiks490/Icarus-engine/actions/runs/50557308098 |
| workflow:databento-depth-research-context.yml | FAILING | latest run failure: https://github.com/reppiks490/Icarus-engine/actions/runs/50557308112 |
| workflow:interrepo-peer-intelligence.yml | FAILING | latest run cancelled: https://github.com/reppiks490/Icarus-engine/actions/runs/50584360461 |
| workflow:provider-supplemental-collection.yml | FAILING | latest run failure: https://github.com/reppiks490/Icarus-engine/actions/runs/50564557022 |
| provider:alpaca | BLOCKED | no key reaches the runner |
| provider:finnhub | BLOCKED | BLOCKED_AUTHENTICATION |
| provider:intrinio | BLOCKED | no key reaches the runner |
| provider:quiver | BLOCKED | no key reaches the runner |
| provider:tickstream | BLOCKED | no key reaches the runner |
| provider:unusual_whales | BLOCKED | BLOCKED_AUTHENTICATION |
| feed:databento_6a_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_6b_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_6e_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_6j_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_btc_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1351.4 h old, exceeds 14 h freshness bound |
| feed:databento_cl_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_dx_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_es_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_gc_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_hg_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_m2k_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_mbt_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1351.3 h old, exceeds 14 h freshness bound |
| feed:databento_mcl_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_mes_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_mgc_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_mnq_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_mym_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_ng_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_nq_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_pa_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_pl_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_rty_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_si_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_sil_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_sr3_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_vxm_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_ym_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_zb_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_zc_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1379.3 h old, exceeds 14 h freshness bound |
| feed:databento_zf_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_zn_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_zs_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1379.3 h old, exceeds 14 h freshness bound |
| feed:databento_zt_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1376.6 h old, exceeds 14 h freshness bound |
| feed:databento_zw_5m | STALE | not selected by CL_DATABENTO_ROOTS; no refresh attempted; cache 1379.3 h old, exceeds 14 h freshness bound |
| workflow:native-five-research.yml | STALE | last success 3.2 h ago (expected within 3 h) |
| workflow:provider-exhaustive-collection.yml | STALE | last success 4.3 h ago (expected within 3 h) |
| workflow:sec-edgar-data.yml | STALE | last success 3.3 h ago (expected within 3 h) |
| provider:alphavantage | DEGRADED | 43575 rows; 3 endpoints denied by plan |
| provider:bybit | DEGRADED | no key; keyless endpoints only, none ready |
| provider:eodhd | DEGRADED | 2510 rows; 1 endpoints denied by plan |
| provider:fmp | DEGRADED | 9 rows; 3 endpoints denied by plan |
| workflow:provider-supplemental-promote.yml | UNKNOWN | no completed run on main |

## Delivering

economic_events, feed:btcusd_cb_5m, feed:btcusdt_5m, feed:cboe_skew, feed:cboe_vix, feed:cboe_vix3m, feed:cboe_vix9d, feed:cboe_vvix, feed:ethusdt_5m, feed:fred_dgs10, feed:fred_vixcls, feed:treasury_auctions, feed:treasury_debt_to_penny, feed:treasury_operating_cash, fred_alfred, provider:fred, provider:massive, provider:tiingo, provider:twelve, sec_edgar, workflow:cl-lab.yml, workflow:databento-depth-corpus.yml, workflow:depth-vault.yml, workflow:external-data-fabric.yml, workflow:native-provider-access.yml, workflow:official-economic-events.yml, workflow:tests.yml

## Order-book data

Vaulted files: {'bars_primary': 33, 'bars_secondary': 2, 'bars_third': 1, 'corpus': 135, 'panel': 13, 'sweep': 10} (key: HKDF(DATABENTO_API_KEY)). Last vault decrypt/hash check: OK at 2026-12-19T09:57:13+00:00 with 0 failures. D1 status: {'D1-A': 'INSUFFICIENT_DATA', 'D1-B': 'INSUFFICIENT_DATA', 'days': 4}.

| Budget | Cap | Spent | Left |
|---|---|---|---|
| corpus__primary | $3.54 | $2.54 | $1.0 |
| corpus__secondary | $2.19 | $1.17 | $1.03 |
| depth__diversifier | $95.0 | $94.99 | $0.01 |
| depth__index | $93.0 | $92.99 | $0.01 |
| depth__sweep__primary | $34.34 | $34.32 | $0.03 |
| depth__sweep__secondary | $3.36 | $3.31 | $0.05 |
| depth__sweep__third | $12.0 | $11.87 | $0.13 |
| history__ES | $25.0 | $18.14 | $6.86 |
| history__NQ | $25.0 | $17.5 | $7.5 |

## Research

Champions: 0. Pulse variants: {'CANDLES': 'REJECTED', 'HA_HA_FILLS': 'ARTIFACT_REFERENCE', 'HA_REAL_FILLS': 'REJECTED'}. CL lab last run: 2026-12-20T00:03:41.698780+00:00.

## Coordination (Claude, ChatGPT, Atlas)

- claude: done 5, in progress 2, planned 9, waiting 1; awaiting its reply: 14; stale in-progress: X1, CL-84
- chatgpt: done 3, in progress 9, planned 5, waiting 9; awaiting its reply: 2; stale in-progress: X1-Codex, IB01, IB04, REVIEW01, A200, SYS22, C02, C2-RECLAIM, M01
- atlas: waiting 4; awaiting its reply: 2
- malformed messages: to-claude/20261011T213350Z-atlas-registry-checkpoint.md: to, date, reply-needed, file name; to-claude/20261013T2311Z-chatgpt-ib03-pr336-review.md: from, to, date, subject, reply-needed; to-claude/20261013T2327Z-chatgpt-ib03-pr336-final-head.md: from, to, date, subject, reply-needed; to-claude/20261013T2338Z-chatgpt-ib03-pr336-review.md: from, to, date, subject, reply-needed; to-claude/20261014T0003Z-chatgpt-ib03-pr336-head-update.md: from, to, date, subject, reply-needed; to-chatgpt/20261011T213350Z-atlas-registry-checkpoint.md: to, date, reply-needed, file name
