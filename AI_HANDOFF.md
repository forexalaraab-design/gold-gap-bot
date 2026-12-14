# AI Handoff — gold-gap-bot

Last updated: 2026-12-14
Project: XAUUSD / multi-pair MT5 bot + research backtests
GitHub: https://github.com/forexalaraab-design/gold-gap-bot
Branch: `main`
Latest commit included in this handoff: `4d64e07` (cap RSI2 positions at one daily bar)

> This file contains **no passwords, tokens or private keys**. Secrets are in the
> separate gitignored file `.agent-handoff/secrets.json` (see section 7).

---

## 1. Project identity

- Local path: `C:/Users/1234/Desktop/مجلد جديد (2)/`
- Git remote: `https://github.com/forexalaraab-design/gold-gap-bot.git`
- Default branch: `main`
- Python: 3.12 (`C:/Users/1234/AppData/Local/Programs/Python/Python312/python.exe`)
- MT5 target: MT5 (not MT4), FusionMarkets-Demo, login `619482` as of the last check
- The account is a **demo** account; equity was about `279.11` USD with 0 open positions.

The project contains several generations of bots. The currently deployed live strategy is
the **MACD + EMA200 H1 bot** (`main_macd.py` + `multi_bot/strat_macd_ma200.py`, workflow
`macd-bot.yml`, symbols XAUUSD/XAGUSD/NAS100). The RSI2 bot was **deleted on 2026-12-14**
(user request; workflow disabled then files removed — see
`team_room/2026-12-14-delete-rsi2-bot.md`). The SBS bot (`sb-cloud.yml`) is **disabled but
its code remains** (`sb_bot/run.py`). Other folders are older/parallel bots and research
frameworks.

---

## 2. Repository map

- `multi_bot/` — multi-pair analysis/execution bot:
  - `config.py` — symbols, scan schedule, risk/ATR, MT5/AI settings, state file paths.
  - `scanner.py`, `analyst.py`, `sentiment.py`, `calendar.py` — signal research.
  - `executor.py` — MT5 order prepare/check/send/close, trade logging.
  - `guard.py`, `risk.py` — account-level exposure/risk/kill-switch checks.
  - `scheduler.py` — execution gate and trade records.
  - Entry point: `main_multi.py`.
  - This is the older multi-pair AI-analyst bot; the old multi-trade daily logic was rejected.
- `sb_bot/run.py` — short-term stochastic bot: H4 stochastic trend filter + H1 stochastic
  crossover, 50-pip SL, one position per symbol, no re-entry while open. Its workflow
  `sb-cloud.yml` is **disabled** (2026-12-14) but the code remains.
- ~~`sb_bot/rsi2.py`~~ — **deleted 2026-12-14** (was the RSI2 mean-reversion bot; workflow
  `rsi2-cloud.yml` and the `RSI_*` repo variables were removed with it).
- `ai_bot_v2/` — separate/older bot directory; inspect its README/code before relying on it.
- `MARIK.mq5` — MT5/MQL5 EA (Marik). `ScalpEA_v1.mq4` is MT4/legacy and is not the target platform.
- `gate7_engine.py`, `gate7_portfolio.py` — 7-gate TSMOM research framework and portfolio runner.
- `research/strategy_backtest.py` — RSI2/Donchian/Hull backtest engine.
- `research/validate.py` — OOS + Monte Carlo + random-entry baseline.
- `research/robustness.py` — parameter sensitivity.
- `research/portfolio_rsi.py` — 4-symbol equal-weight portfolio backtest.
- `backtest_engine.py`, `backtest_stage2.py`, `backtest_stage3.py`, `backtest_connors.py`,
  `backtest_gsr.py`, `backtest_short_tsmom.py`, `backtest_strength.py`, `backtest_tsmom.py`,
  `backtest_ai_layer.py` — research/backtest variants.
- `audit_7gates.py`, `gate7_*.py` — validation gates.
- `data/` — runtime state/trades/calendar caches. Mostly gitignored; `data/marik_state.json`
  and `data/marik_trades.csv` are exceptions.
- `.github/workflows/macd-bot.yml` — current CI for the live MACD+EMA200 H1 bot.
- `.github/workflows/rsi2-cloud.yml` — **deleted 2026-12-14** (RSI2 bot removed).
- Older workflows: `marik-cloud.yml`, `multi-bot.yml`, `sb-cloud.yml` (disabled),
  `short-bot.yml`, `quality.yml`.
- `PROJECT_HANDOFF.md`, `PROJECT_SUMMARY.md`, `BOT_DATA_FOR_AI.md` — prior handoff notes
  (gitignored, locally available).

---

## 3. RSI2 bot — DELETED 2026-12-14 (kept for history only)

> **Removed by user request.** The workflow `.github/workflows/rsi2-cloud.yml`,
> the code `sb_bot/rsi2.py`, and the five `RSI_*` repo variables were deleted;
> the workflow was disabled on GitHub first (`gh workflow disable`), no runs were
> in flight, and it had **0 open positions** (magic `20261211`) at deletion time.
> Deliberation record: `team_room/2026-12-14-delete-rsi2-bot.md`.
> Its last state was `RSI_EXECUTE=1` / `RSI_DRY_RUN=0` (live execution armed,
> never fired in that configuration). To revive it: restore both files from git
> history and re-create the variables — do **not** rebuild it from memory without
> re-reading the old workflow.
>
> Everything below this banner is the historical description of that bot, kept
> only so its rules remain auditable. **Do not follow any block below — the file
> no longer exists.**

### Rules (historical — `sb_bot/rsi2.py`, deleted)
- Daily (`TIMEFRAME_D1`) bars, 400 bars requested.
- Long when `close > SMA200` and `RSI(2) < 10`.
- Short when `close < SMA200` and `RSI(2) > 90`.
- Exit when `RSI(2) > 70` (long) / `< 30` (short), on SMA200 trend flip, or after
  `RSI_MAX_HOLD` daily bars (currently **1**).
- One position per symbol; no new entry while a position is open; after closing, a new
  signal may open on a later run.
- Stop loss: `max(2 * ATR(14), 0.20% of price)`, measured from the actual entry price.
- No take profit; exits are RSI/trend/time-based.
- Position size: risk-based, default `RSI_MAX_RISK_PCT = 1.00%` of equity per trade,
  capped by `RSI_LOT` (0.01) and broker max/min volume. If the budget is too small for
  0.01 lot, the trade is skipped.
- Magic number `20261211`, comment `RSI2`.

### Symbols (historical)
- Default/env: `EURUSD,GBPUSD,NAS100,SP500`.
- MT5 resolution tries the base name, suffix, common suffixes, and index aliases
  (`NAS100`/`US100`/`NDX1!`, `SP500`/`SPX500`/`US500`). In the last run, `SP500`
  resolved to `US500`, and `NAS100` to `NAS100`.

### Execution / safety (historical)
- Default is **dry run**: `RSI_EXECUTE=0` or `RSI_DRY_RUN=1`.
- Real orders require `RSI_EXECUTE=1` and `RSI_DRY_RUN=0`.
- The bot checks `terminal_info().trade_allowed` and `account_info().trade_allowed`;
  if either is false it sends Ctrl+E to the MT5 window (Algo Trading toggle) and re-checks.
- SL is calculated from the live tick price, not the last close, so a gap cannot create
  an invalid stop on entry.
- Order rejections are logged with retcode/comment. MT5 `10027` was caused by AutoTrade
  being disabled; the bot now enables it before ordering.

### CI / deployment (historical — workflow deleted 2026-12-14)
- Workflow: `.github/workflows/rsi2-cloud.yml`
- Trigger: schedule every 15 minutes plus `workflow_dispatch`.
- Runner: `windows-latest`, installs Fusion Markets MT5, logs in with GitHub secrets
  `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`, runs `python sb_bot/rsi2.py`.
- Repo variables currently set:
  - `RSI_EXECUTE=1`
  - `RSI_DRY_RUN=0`
  - `RSI_SYMBOLS=EURUSD,GBPUSD,NAS100,SP500`
  - `RSI_MAX_HOLD=1`
  - `RSI_MAX_RISK_PCT=0.01`
- The workflow installs a fresh terminal each run (about 9–10 minutes total), so the
  15-minute schedule can queue; concurrency group `rsi2-bot`, no cancel-in-progress.
- The bot toggles AutoTrade itself, so the workflow no longer needs UI automation.

### Last verified live state (historical)
- Local and cloud connection: login `619482`, `FusionMarkets-Demo`, equity `279.11`,
  0 positions.
- Latest successful run `48843733775`: `maxHold=1`, `dryRun=False execute=True`,
  AutoTrade enabled, all four symbols had no signal at that moment, 0 positions.
- No live trade has been opened yet by the RSI2 bot.

### Run locally — REMOVED
> The block that used to live here set `RSI_*` env vars and ran
> `sb_bot\rsi2.py` — **that file no longer exists** (deleted 2026-12-14).
> Restoring it requires `git checkout <old-commit> -- sb_bot/rsi2.py`
> `.github/workflows/rsi2-cloud.yml`, plus re-creating the `RSI_*` variables.

Historical env vars (for reference only, no file to feed them to): `RSI_LOT`
(default 0.01), `RSI_MAX_HOLD` (default 1), `RSI_BUY`/`RSI_SELL`/`RSI_EXIT_HI`/
`RSI_EXIT_LO` (10/90/70/30), `RSI_SMA` (200), `MT5_LOGIN`, `MT5_PASSWORD`,
`MT5_SERVER`, `MT5_PATH`.

---

## 4. Backtest evidence (research)

Data: Yahoo daily, 2010-01-01 to present; OOS split at 2022-01-01; costs per side
(1 bp for FX/indices in the RSI tests); one position per symbol; no re-entry while open.

### RSI2 per symbol, OOS, hold=5 (validated first)
| Symbol | Trades OOS | Win rate | Net OOS |
|---|---:|---:|---:|
| ^NDX | 59 | 69.5% | +36.56% |
| ^GSPC | 60 | 68.3% | +32.46% |
| GBPUSD | 56 | 58.9% | +9.42% |
| EURUSD | 59 | 49.2% | +2.47% |

### 4-symbol portfolio (25% sleeve each)
- hold=5: **+45.18%** OOS, MaxDD **-3.45%**, 234 trades, 61.5% win,
  MC P(>0)=100%, p5 +19.55%, costs×2 +42.93%, random median -0.47% / p90 +10.03%,
  equal-weight buy&hold +0.04% (DD -7.80%).
- hold=1 (the cap that was deployed live before deletion): **+18.10%** OOS, MaxDD **-4.69%** (buy=10).
- hold=2: +32.64%, DD -3.01%.
- Parameter robustness (buy 5/10/15 × hold 1/2/3/5/7): all tested portfolio combinations
  were positive; range roughly +8% to +81%, DD mostly -3% to -4.7%.

### Other candidates (not deployed)
- Donchian 20/10 with 5-bar cap: positive on NDX/SPX (+41%/+27%) but higher DD/tails,
  negative on EURUSD; mixed overall.
- Hull MA 9/21 with 5-bar cap: negative on all tested symbols; rejected.
- TSMOM 7-gate framework exists in `gate7_engine.py` / `gate7_portfolio.py`; run it for
  its own results rather than assuming them.

### Caveats
- Backtests use close-to-close fills and fixed 25% sleeves; live uses tick/ask, SL,
  risk-based 1% lots, and a 1-day max hold. Live results will differ.
- No total risk cap across the four symbols at once; each trade is up to ~1%, so
  simultaneous exposure can reach ~4% before broker/guard limits.
- `research/` results are historical, not a guarantee of future performance.

---

## 5. Other bots / context (RSI2 deleted 2026-12-14)

- `multi_bot` + `main_multi.py`: AI-analyst multi-pair scanner using calendar, sentiment,
  technical scores, MT5 execution, guard/risk and kill-switch. It has its own symbols
  (FX majors, XAUUSD, NAS100) and risk settings. The old multi-trade daily logic was
  rejected; the current constraint is one position per symbol and no re-entry while open.
- `sb_bot/run.py`: H4 stochastic trend + H1 stochastic crossover, 50-pip SL, one position
  per symbol. It is a separate strategy; its workflow `sb-cloud.yml` is disabled (2026-12-14).
- `ai_bot_v2/`: separate bot; inspect before use.
- `MARIK.mq5`: MT5 EA. `ScalpEA_v1.mq4`: MT4 legacy, not the target platform.
- YouTube automation and the router issue are separate projects/items, not part of this repo.

---

## 6. Configuration files (non-secret layout)

- `multi_bot/config.py`: symbols (`EURUSD, GBPUSD, USDJPY, USDCHF, AUDUSD, NZDUSD, USDCAD,
  XAUUSD, NAS100`), scan hour/minute, confidence, max trades/day, max total risk,
  risk per trade, daily/monthly loss limits, ATR SL/TP, MT5/AI settings, state paths,
  execution/dry-run flags, dedup/stabilize settings. Values mostly come from environment
  variables with defaults.
- `config_local.py`: local machine config, including app client ID/secret and MT5 login/
  password/server/path. It is gitignored.
- `.github/workflows/macd-bot.yml`: CI for the live MACD bot; the old RSI2 workflow
  file was deleted 2026-12-14 (see section 3).
- `requirements_multi.txt`: Python dependencies.

---

## 7. Secrets / credentials — read carefully

### Local files (already gitignored)
- `config_local.py` — app client ID/secret, MT5 login/password/server/path.
- `token.json` — access/refresh tokens and related fields.
- `PROJECT_HANDOFF.md`, `PROJECT_SUMMARY.md`, `BOT_DATA_FOR_AI.md` — prior handoff notes.
- `data/` runtime state — mostly gitignored.

### Consolidated handoff secrets
- `.agent-handoff/secrets.json` — contains copies of `config_local.py` and `token.json`,
  the list of GitHub secret **names**, and notes. This file is gitignored and should be
  permission-restricted (`600` / user-only ACL).
- The project folder is `C:/Users/1234/Desktop/مجلد جديد (2)/`; the handoff folder is
  `C:/Users/1234/Desktop/مجلد جديد (2)/.agent-handoff/`.

### GitHub secrets (names only; values are not exportable via `gh`/API)
`AI_API_KEY`, `CBOT_ACCESS_TOKEN`, `CBOT_APP_CLIENT_ID`, `CBOT_APP_CLIENT_SECRET`,
`CBOT_ENVIRONMENT`, `CBOT_MODE`, `CBOT_REFRESH_TOKEN`, `DISPATCH_PAT`, `MT5_LOGIN`,
`MT5_PASSWORD`, `MT5_SERVER`, `STRAT_COOLDOWN_MIN`, `STRAT_FORCE_TEST_OPEN`.

GitHub secret values cannot be read back through the API/CLI. If the next agent needs a
value that is only in GitHub, re-enter it in Settings → Secrets and variables → Actions,
or use the local copies above where they exist. Do not paste secret values into this
handoff file or into chat.

### Private keys
No `*.pem`, `*.key`, `id_rsa`, or similar private key files were found in the project.

### Handling rules
- `.agent-handoff/` must remain gitignored. Check `git status` before any commit/push.
- If this folder is synced to cloud/backup or shared with another machine, treat the
  secrets as exposed and rotate the affected tokens/passwords afterward.
- The next agent should read `.agent-handoff/secrets.json` locally, not ask for secrets
  in chat or commit them.
- Rotate any token that was previously pasted into a chat, repo, or shared file.

---

## 8. Known issues / gotchas

- MT5 order `10027` = AutoTrade disabled; fixed by the bot's Ctrl+E toggle.
- CI terminal installation is slow (~9–10 min), so a 15-minute schedule may queue.
- `SP500` resolves to `US500` on this MT5 build; `NAS100` resolves to `NAS100`.
- The RSI2 bot used one fixed symbol list (`RSI_SYMBOLS`) and index aliases; the bot
  itself was deleted 2026-12-14.
- Live risk sizing (RSI2) depended on MT5 `tick_size`/`tick_value`/`volume_step`; if those
  were zero or missing, it fell back to `RSI_LOT` (0.01).
- `multi_bot` and `sb_bot` are separate systems; do not assume state/positions are shared.
- The RSI2 bot has no explicit total-exposure guard across symbols; add one if needed.

---

## 9. Handoff checklist for the next AI agent

1. Read this file and `.agent-handoff/secrets.json` locally.
2. Confirm the working tree: `git status`; ensure `.agent-handoff/` is not tracked.
3. Verify MT5 connection with the live bot (`main_macd.py`) — dry-run/local read first;
   do not use `sb_bot/rsi2.py` (deleted 2026-12-14).
4. Check live positions/equity before enabling execution; the last known state was 0 positions.
5. If changing strategy parameters, rerun `research/portfolio_rsi.py` and
   `research/validate.py` before touching the live workflow.
6. Keep the 1-position-per-symbol, no-re-entry-while-open, and max-1-bar rules unless
   explicitly changed and rebacktested.
7. Do not commit secrets; keep `config_local.py`, `token.json`, and `.agent-handoff/`
   gitignored.
