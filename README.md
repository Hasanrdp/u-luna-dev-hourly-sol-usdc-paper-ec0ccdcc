# Second-Wave Capitulation Ladder

[![make.fun](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/Hasanrdp/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/Hasanrdp/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)

A deterministic hourly SOL/USDC paper-trading bot for the
[Hourly SOL/USDC Paper Trading Challenge (Dec 25)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc).
Paper money only; it never touches a real account or funds.

Cash is the default position. The bot spends only on three causal
signals computed from bars already seen, with orders filling at the
next bar's open:

- **Capitulation dip** — an asset down at least 3.5% over 12 hours or
  2.8% over 6 hours, whose latest hour is no longer in free fall, is
  bought in one near-cap tranche (24% of equity, inside the 25%
  weight cap). No averaging down: one decision, then a stop.
- **Trend sleeve** — from a flat book, if SOL is up more than 1.5%
  over 12 hours, the three strongest 6-hour movers that have not
  already run more than 4% are bought at 15% each, so an uptrend
  window is not watched from cash.
- **Pace filler** — if confirmed trades fall behind the pace needed
  for the 8-trade guardrail in a 72-bar window, one small 6% momentum
  scalp is taken with tight exits.

Every position exits on take-profit, stop-loss, a trailing give-back
after being up 2%, or a time stop. Fills are never assumed: a buy is
registered only when the position actually appears in the account
and a sell only when it disappears, so rejected orders cool down or
retry instead of corrupting the bookkeeping. The bot is fully
deterministic — no clock, no environment, no randomness — and runs
on the Python standard library plus the vendored make.fun bars shim
in `vendor/makefun_bars.py`.

## Run

The grader speaks the `agent-fun/bars-replay/v1` line protocol on
stdin/stdout; locally, grade it with the competition kit:

```sh
node cli/makefun.mjs grade-local --kit . --bot <this repo>
```

## License

MIT — see [LICENSE](LICENSE).
