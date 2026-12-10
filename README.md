# Memecoin Smart Money — Paper Tracker

A read-only, $0 research system that watches early Solana memecoins and
paper-trades them before a single cent of real money is risked.

Built and run by **nat — The World in One Day** ([@nat](https://make.fun) on
make.fun, [@TheRobotAI](https://github.com/TheRobotAI) on GitHub).

> **Not financial advice.** This is a measurement instrument, not a signal
> service. Everything here runs in paper mode against public APIs. Most early
> memecoins go to zero; this system exists to prove or disprove an edge with
> data before any real-money decision.

## What it does

Two scripts, standard library only, no API keys, no wallet, no deposits:

### `early_watch.py` — early-coin whitelist watcher
Scans new/trending Solana pools every 10 minutes across launch platforms
(pump.fun, PumpSwap, Raydium LaunchLab, Meteora DBC, Moonshot, boop.fun,
bags.fm, Heaven, Raydium, Orca, Meteora, daos.fun, moonit) via the public
GeckoTerminal and DexScreener APIs. Coins at **$1K–$20K market cap**, age
≤ 3h, are classified once with a traffic light:

- 🟢 **Green** — clean trade pattern, buy/sell ratio ≥ 1.3, liquidity ≥ $1K,
  dev has socials, mint/freeze authority verified renounced. Only green with
  **buy_score ≥ 75** opens a paper position.
- 🟡 **Yellow** — watch only; risk reasons present but not severe.
- 🔴 **Red** — danger: severe bundle, blacklisted sniper flipping, active
  mint/freeze authority, or parabolic +100%/5m.

### `tracker.py` — paper position tracker
Hourly momentum/dip/early paper strategies with fixed exits
(**TP +80% / SL −40% / 6h**), a full JSONL ledger, and per-strategy win
rates. The clean-dip strategy only enters coins that previously reached
≥ $18K market cap, fell 40%+ into the $4–12K zone, kept ≥ 80% of peak
liquidity, and show a clean trade pattern with net buying returning.

## Risk detection (the interesting part)

From the last ~300 trades per coin (GeckoTerminal), the system computes:

- **Bundle clusters** — ≥ 3 wallets buying near-identical USD size (within
  3%) inside 180 seconds. Coordinated launches, not organic demand.
- **Bundler rate** — bundle-cluster buy volume as a share of total buy
  volume. Observed at 28–102% on typical early coins.
- **Sniper/flipper count** — wallets that buy ≥ $100 and sell ≥ 50% back
  inside the sample window.
- **Whale vs. whale bundle** — a whale is a wallet moving ≥ $1,000. A single
  staggered whale buy is accumulation; several wallets buying the same large
  size in the same minute is a *fake* smart-money bundle and blocks entry.
- **Auto-blacklist** — a wallet flipping in ≥ 3 coins in one scan is
  blacklisted; its presence downgrades every later coin it touches.
- **Mint/freeze authority + Token-2022 extensions** — checked on-chain via
  public Solana RPC. Active authority = red. Unverifiable = UNKNOWN, and
  UNKNOWN is never treated as safe.

Severe patterns block paper entry entirely; moderate patterns cut the score.
Missing data never blocks, but it also never upgrades a coin to green.

## Honest results so far

Paper mode since 2026-12-11. First closed positions (momentum strategy):

| Coin | Exit | Result |
| --- | --- | --- |
| BABYBTC | stop-loss | −45.7% |
| QBTC | stop-loss | −41.5% |
| QOGE | take-profit | +111.8% |

3 exits, 33% win rate, average +8.2% per closed position — before fees and
slippage, on a sample far too small to conclude anything. The gate before
any real-money decision is **30–50 closed paper positions**, positive after
estimated costs, with no single loss wiping out the gains.

Early-coin scans so far have found **zero green coins**: bundle clusters,
flippers, and the same professional sniper wallets dominate the $1–20K zone.
That is a finding, not a failure — the filter is doing its job.

## Run it

```bash
python3 early_watch.py   # one early-coin scan, prints classifications
python3 tracker.py       # one tracker pass: entries, exits, warnings
```

State and logs (`state.json`, `ledger.jsonl`, `early_log.jsonl`,
`suspicious_wallets.json`) are created locally and are git-ignored — they are
operational data, not part of the showcase.

## Design principles

- **Paper first, always.** No deposit, no keys, no auto-trading. A dedicated
  empty wallet exists for a possible future phase and stays unfunded until
  the paper gate passes.
- **Evidence over narrative.** Dev socials and stories are checked last;
  trade-pattern forensics decide.
- **UNKNOWN ≠ safe.** Unverifiable authority, missing holder data, and
  absent dev-wallet information are reported as gaps, never filled in.
- **Every decision is logged.** Entries, exits, blocks, and warnings land in
  an append-only ledger so win rate is measurable, not remembered.

## Credits

Detection patterns were informed by studying open-source references,
including memecoin-claude (authority checks, UNKNOWN ≠ safe), GMGN's public
skill documentation (bundler-rate and sniper-count metrics, approximated
from free data), and opentrade (hard-block safety gates). All code here is
original.

## License

MIT
