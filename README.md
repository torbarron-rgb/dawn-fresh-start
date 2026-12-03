# Dawn — Fresh start

A simple, one-screen tracker for a clean start on 3 December 2026.

It shows the USDC and SOL in wallet `7BQKwDkic5gjQmFRJwiAr7P4KrYzAmBHUEaCv7yXb4sP`, any coins held (with a Dexscreener link for each), profit or loss against deposits recorded after that date, the trading rules, and a −30% pause meter.

Live: https://torbarron-rgb.github.io/dawn-fresh-start/

Rebuild after editing `data.json`:

```
python3 build.py
```

Record the first deposit after 3 Dec 2026 in `baseline_deposit` and `deposited_total`. Later deposits go into `deposits` and are added to `deposited_total`. Deposits never count as profit. Dust under $0.05 and old unpriced leftovers are hidden. This page does not predict returns.
