#!/usr/bin/env python3
"""Build the Dawn fresh-start tracker from data.json.

Writes index.html, app.js, and refreshes fallback balances in data.json
when the public RPC and Jupiter price APIs respond.

Usage:
  python3 /workspace/dawn-fresh/build.py

Everything lives in /workspace/dawn-fresh (no dist/ or build/ folder).
Deposits must be recorded in data.json by a human or a later updater —
this script never invents a baseline or a profit figure.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "data.json"
TZ = ZoneInfo("Europe/Madrid")
RPCS = [
    "https://api.mainnet-beta.solana.com",
    "https://solana-rpc.publicnode.com",
    "https://solana.drpc.org",
]
JUPITER = "https://lite-api.jup.ag/price/v3?ids={sol},{usdc}"


def now_madrid() -> datetime:
    return datetime.now(TZ)


def fmt_updated(dt: datetime | None = None) -> str:
    dt = dt or now_madrid()
    return dt.strftime("%-d %b %Y, %H:%M Madrid")


def money(n: float) -> str:
    sign = "−" if n < 0 else ""
    return f"{sign}${abs(n):,.2f}"


def esc(s) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def load() -> dict:
    return json.loads(DATA_PATH.read_text())


def rpc_call(url: str, method: str, params: list, timeout: int = 15) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode())
    if payload.get("error"):
        raise RuntimeError(payload["error"])
    return payload["result"]


def first_rpc(method: str, params: list):
    last = None
    for url in RPCS:
        try:
            return rpc_call(url, method, params)
        except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError, OSError) as exc:
            last = exc
    raise RuntimeError(f"all RPCs failed: {last}")


def refresh_fallback(data: dict) -> dict:
    """Update baked-in USDC + native SOL balances. Leave deposits untouched."""
    wallet = data["wallet"]
    usdc_mint = data["usdc_mint"]
    sol_mint = data["sol_mint"]
    try:
        bal = first_rpc("getBalance", [wallet])
        sol = float(bal.get("value") or 0) / 1e9
        accounts = first_rpc(
            "getTokenAccountsByOwner",
            [wallet, {"mint": usdc_mint}, {"encoding": "jsonParsed"}],
        )
        usdc = 0.0
        for entry in accounts.get("value") or []:
            info = (
                (((entry.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info")
                or {}
            )
            amount = (info.get("tokenAmount") or {}).get("uiAmount")
            if amount is not None:
                usdc += float(amount)
        jup_url = JUPITER.format(sol=sol_mint, usdc=usdc_mint)
        with urllib.request.urlopen(jup_url, timeout=15) as resp:
            prices = json.loads(resp.read().decode())
        sol_price = float(prices[sol_mint]["usdPrice"])
        usdc_price = float(prices[usdc_mint]["usdPrice"])
        balance_usd = sol * sol_price + usdc * usdc_price
        stamp = fmt_updated()
        data["fallback"] = {
            "sol": sol,
            "usdc": usdc,
            "sol_price": sol_price,
            "usdc_price": usdc_price,
            "balance_usd": round(balance_usd, 6),
            "checked_at": stamp,
            "checked_at_iso": now_madrid().isoformat(timespec="seconds"),
            "source": "solana RPC + Jupiter lite v3",
        }
        data["updated"] = stamp
    except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"warning: could not refresh live balances ({exc}); keeping existing fallback")
        data["updated"] = fmt_updated()
    return data


def version_tag(data: dict) -> str:
    dt = now_madrid()
    return dt.strftime("%Y%m%d-%H%M")


CSS = """
:root{
  --bg:#0b0c0e;--card:#15171b;--ink:#f4f5f6;--mute:#8b9098;--mute2:#5c6169;
  --line:#24272d;--up:#3dd68c;--dn:#f07171;--wait:#e8c27a;--track:#26292f;
  --tick:#6b7078;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;height:100%}
body{
  margin:0;background:var(--bg);color:var(--ink);
  font:16px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif;
  -webkit-font-smoothing:antialiased;font-feature-settings:"tnum" 1;
  padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
}
main{max-width:430px;margin:0 auto;padding:28px 20px 40px}
.kicker{font-size:11px;font-weight:650;letter-spacing:.14em;text-transform:uppercase;color:var(--mute);margin:0 0 8px}
.hero{margin-bottom:8px}
.big{font-size:64px;font-weight:750;letter-spacing:-2.2px;line-height:1;margin:0 0 10px}
.status{font-size:16px;font-weight:600;margin:0 0 6px;color:var(--ink)}
.status.wait{color:var(--wait)}
.fresh{font-size:12px;color:var(--mute2);margin:0 0 22px}
.card{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:18px 18px 16px;margin-bottom:14px}
h2{font-size:13px;font-weight:650;color:var(--mute);letter-spacing:.04em;text-transform:uppercase;margin:0 0 8px}
.pnl-val{font-size:32px;font-weight:750;letter-spacing:-.8px;line-height:1.1;margin:4px 0 8px}
.pnl-val.mute{color:var(--mute)}
.up{color:var(--up)}.dn{color:var(--dn)}
.sub{font-size:13px;color:var(--mute);margin:0}
.rules{list-style:none;margin:0;padding:0}
.rules li{
  padding:10px 0;border-top:1px solid var(--line);
  font-size:15px;line-height:1.4;font-weight:500;
}
.rules li:first-child{border-top:0;padding-top:2px}
.trader-row{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.trader-name{font-size:22px;font-weight:750;letter-spacing:-.4px;margin:2px 0 4px}
.badge{
  flex:none;font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;
  color:var(--mute);background:#1e2126;border:1px solid var(--line);
  border-radius:99px;padding:5px 9px;margin-top:4px;
}
.backups{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}
.backups .lbl{font-size:12px;font-weight:600;color:var(--mute);margin:0 0 4px}
.backups p{margin:0;font-size:15px;font-weight:550}
.meter-wrap{margin-top:6px}
.track{position:relative;height:8px;background:var(--track);border-radius:99px;overflow:visible;margin:12px 0 10px}
.track>i{display:block;height:100%;width:0;background:var(--mute2);border-radius:99px;min-width:0}
.meter.inactive .track>i{width:0;background:transparent}
.meter.active .track>i{background:var(--up)}
.meter.danger .track>i{background:var(--dn)}
.tick{
  position:absolute;top:-4px;width:2px;height:16px;background:var(--tick);
  border-radius:2px;transform:translateX(-1px);pointer-events:none;
}
.meter.inactive .tick{opacity:.45}
.meter-labels{display:flex;justify-content:space-between;gap:12px;font-size:12px;color:var(--mute)}
.meter-labels .right{text-align:right;white-space:nowrap}
.foot{text-align:center;color:var(--mute2);font-size:12px;margin:10px 0 0}
@media(min-width:480px){
  main{padding:40px 24px 48px}
  .big{font-size:72px}
  .pnl-val{font-size:36px}
}
""".strip()


def render_html(data: dict, ver: str) -> str:
    fb = data["fallback"]
    balance = float(fb.get("balance_usd") or 0)
    waiting = balance < 1
    status = "Waiting for funds" if waiting else "USDC + SOL"
    status_cls = "status wait" if waiting else "status"
    deposited = float(data.get("deposited_total") or 0)
    has_baseline = deposited > 0 and data.get("baseline_deposit") is not None
    if not has_baseline:
        pnl_txt = "—"
        pnl_cls = "pnl-val mute"
        pnl_sub = "Starts after the first deposit. Deposits don’t count as profit."
        meter_cls = "meter inactive"
        meter_left = "Inactive until funded"
        meter_right = "−30% pause"
        meter_aria = "Stop-loss meter, inactive until funded"
        tick_left = "70%"
        fill_w = "0"
    else:
        pnl = balance - deposited
        pct = (pnl / deposited * 100) if deposited else 0
        sign = "+" if pnl > 0 else ""
        pnl_txt = f"{sign}{money(pnl)}"
        if pnl > 0.005:
            pnl_cls = "pnl-val up"
        elif pnl < -0.005:
            pnl_cls = "pnl-val dn"
        else:
            pnl_cls = "pnl-val mute"
        pnl_sub = f"Vs {money(deposited)} deposited. Deposits don’t count as profit."
        pause_at = deposited * (1 - float(data.get("stop_loss_pct") or 30) / 100)
        ratio = 0 if deposited <= 0 else max(0.0, min(1.0, balance / deposited))
        tick_left = f"{100 - float(data.get('stop_loss_pct') or 30):.0f}%"
        fill_w = f"{ratio * 100:.2f}%"
        if balance <= pause_at + 1e-9:
            meter_cls = "meter active danger"
        else:
            meter_cls = "meter active"
        meter_left = f"Now {money(balance)}"
        meter_right = f"Pause at {money(pause_at)}"
        meter_aria = f"Stop-loss meter. Current {money(balance)}, pause at {money(pause_at)}"

    trader = data["trader"]
    backups = " · ".join(trader.get("backups") or [])
    payload = {
        "wallet": data["wallet"],
        "usdc_mint": data["usdc_mint"],
        "sol_mint": data["sol_mint"],
        "baseline_deposit": data.get("baseline_deposit"),
        "deposited_total": deposited,
        "stop_loss_pct": data.get("stop_loss_pct") or 30,
        "balance_usd": balance,
        "sol": fb.get("sol") or 0,
        "usdc": fb.get("usdc") or 0,
        "sol_price": fb.get("sol_price"),
        "usdc_price": fb.get("usdc_price"),
        "updated": data.get("updated") or fb.get("checked_at") or "",
        "fresh_start_label": data.get("fresh_start_label") or "Fresh start: 3 Dec 2026",
    }
    baked = json.dumps(payload, separators=(",", ":"))

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Fresh start</title>
<meta name="theme-color" content="#0b0c0e">
<meta name="description" content="A simple tracker for a fresh start on 3 Dec 2026.">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%2315171b'/%3E%3Ccircle cx='16' cy='16' r='6' fill='%23f4f5f6'/%3E%3C/svg%3E">
<style>{CSS}</style>
</head>
<body>
<main>
  <p class="kicker">Balance</p>
  <section class="hero">
    <div class="big" id="total">{esc(money(balance))}</div>
    <p class="{status_cls}" id="status">{esc(status)}</p>
    <p class="fresh">{esc(data.get("fresh_start_label") or "Fresh start: 3 Dec 2026")}</p>
  </section>

  <section class="card">
    <h2>Since restart</h2>
    <div class="{pnl_cls}" id="pnl">{esc(pnl_txt)}</div>
    <p class="sub" id="pnl-sub">{esc(pnl_sub)}</p>
  </section>

  <section class="card">
    <h2>The Rules</h2>
    <ul class="rules">
      <li>Trades $20+ so fees stay tiny.</li>
      <li>Copy one careful trader, test small first.</li>
      <li>Max 20% in any one coin.</li>
      <li>No brand-new coins.</li>
      <li>Pause everything at −30%.</li>
      <li>Never chase losses.</li>
      <li>Only money you’re OK losing.</li>
    </ul>
  </section>

  <section class="card">
    <h2>The trader</h2>
    <div class="trader-row">
      <div>
        <div class="trader-name">{esc(trader.get("handle") or "@leo")}</div>
        <p class="sub" id="trader-role">{esc(trader.get("role_text") or "Candidate, not live yet")}</p>
      </div>
      <span class="badge" id="trader-status">{esc(trader.get("status") or "Not started")}</span>
    </div>
    <div class="backups">
      <p class="lbl">Backups</p>
      <p>{esc(backups)}</p>
    </div>
  </section>

  <section class="card">
    <h2>Stop-loss</h2>
    <div class="{meter_cls}" id="meter" role="img" aria-label="{esc(meter_aria)}">
      <div class="track">
        <i id="fill" style="width:{fill_w}"></i>
        <span class="tick" id="tick" style="left:{tick_left}"></span>
      </div>
      <div class="meter-labels">
        <span id="meter-left">{esc(meter_left)}</span>
        <span class="right" id="meter-right">{esc(meter_right)}</span>
      </div>
    </div>
  </section>

  <p class="foot" id="upd">Updated {esc(data.get("updated") or "")}</p>
</main>
<script>window.__DAWN__={baked};</script>
<script src="app.js?v={esc(ver)}"></script>
</body>
</html>
"""


APP_JS = """
(function () {
  "use strict";
  var D = window.__DAWN__ || {};
  var RPCS = [
    "https://api.mainnet-beta.solana.com",
    "https://solana-rpc.publicnode.com",
    "https://solana.drpc.org"
  ];

  function $(id) { return document.getElementById(id); }

  function money(n) {
    var sign = n < 0 ? "\\u2212" : "";
    return sign + "$" + Math.abs(n).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  }

  function nowMadrid() {
    try {
      var parts = new Intl.DateTimeFormat("en-GB", {
        timeZone: "Europe/Madrid",
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false
      }).formatToParts(new Date());
      var get = function (t) {
        var p = parts.find(function (x) { return x.type === t; });
        return p ? p.value : "";
      };
      return get("day") + " " + get("month") + " " + get("year") + ", " + get("hour") + ":" + get("minute") + " Madrid";
    } catch (e) {
      return D.updated || "";
    }
  }

  function render(state) {
    var bal = Number(state.balance_usd) || 0;
    var waiting = bal < 1;
    var total = $("total");
    var status = $("status");
    var pnl = $("pnl");
    var sub = $("pnl-sub");
    var meter = $("meter");
    var fill = $("fill");
    var tick = $("tick");
    var left = $("meter-left");
    var right = $("meter-right");
    var upd = $("upd");

    if (total) total.textContent = money(bal);
    if (status) {
      status.textContent = waiting ? "Waiting for funds" : "USDC + SOL";
      status.className = waiting ? "status wait" : "status";
    }

    var deposited = Number(state.deposited_total) || 0;
    var hasBaseline = deposited > 0 && state.baseline_deposit != null;
    var pausePct = Number(state.stop_loss_pct) || 30;

    if (!hasBaseline) {
      if (pnl) { pnl.textContent = "\\u2014"; pnl.className = "pnl-val mute"; }
      if (sub) sub.textContent = "Starts after the first deposit. Deposits don\\u2019t count as profit.";
      if (meter) {
        meter.className = "meter inactive";
        meter.setAttribute("aria-label", "Stop-loss meter, inactive until funded");
      }
      if (fill) fill.style.width = "0";
      if (tick) tick.style.left = (100 - pausePct) + "%";
      if (left) left.textContent = "Inactive until funded";
      if (right) right.textContent = "\\u221230% pause";
    } else {
      var diff = bal - deposited;
      var sign = diff > 0 ? "+" : "";
      if (pnl) {
        pnl.textContent = sign + money(diff);
        if (diff > 0.005) pnl.className = "pnl-val up";
        else if (diff < -0.005) pnl.className = "pnl-val dn";
        else pnl.className = "pnl-val mute";
      }
      if (sub) sub.textContent = "Vs " + money(deposited) + " deposited. Deposits don\\u2019t count as profit.";
      var pauseAt = deposited * (1 - pausePct / 100);
      var ratio = deposited <= 0 ? 0 : Math.max(0, Math.min(1, bal / deposited));
      var danger = bal <= pauseAt + 1e-9;
      if (meter) {
        meter.className = danger ? "meter active danger" : "meter active";
        meter.setAttribute(
          "aria-label",
          "Stop-loss meter. Current " + money(bal) + ", pause at " + money(pauseAt)
        );
      }
      if (fill) fill.style.width = (ratio * 100).toFixed(2) + "%";
      if (tick) tick.style.left = (100 - pausePct) + "%";
      if (left) left.textContent = "Now " + money(bal);
      if (right) right.textContent = "Pause at " + money(pauseAt);
    }

    if (upd && state.updated) upd.textContent = "Updated " + state.updated;
  }

  function rpc(url, method, params) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: method, params: params })
    }).then(function (res) {
      if (!res.ok) throw new Error("rpc " + res.status);
      return res.json();
    }).then(function (j) {
      if (j.error) throw new Error(j.error.message || "rpc error");
      return j.result;
    });
  }

  function firstRpc(method, params) {
    var chain = Promise.reject(new Error("no rpc"));
    RPCS.forEach(function (url) {
      chain = chain.catch(function () { return rpc(url, method, params); });
    });
    return chain;
  }

  function loadDataJson() {
    return fetch("data.json?v=" + Date.now(), { cache: "no-store" })
      .then(function (res) {
        if (!res.ok) throw new Error("data " + res.status);
        return res.json();
      })
      .then(function (j) {
        if (!j) return;
        if (j.wallet) D.wallet = j.wallet;
        if (j.usdc_mint) D.usdc_mint = j.usdc_mint;
        if (j.sol_mint) D.sol_mint = j.sol_mint;
        if ("baseline_deposit" in j) D.baseline_deposit = j.baseline_deposit;
        if ("deposited_total" in j) D.deposited_total = j.deposited_total;
        if (j.stop_loss_pct) D.stop_loss_pct = j.stop_loss_pct;
        if (j.updated) D.updated = j.updated;
        if (j.fallback && typeof j.fallback.balance_usd === "number" && !D._live) {
          D.balance_usd = j.fallback.balance_usd;
          D.sol = j.fallback.sol;
          D.usdc = j.fallback.usdc;
          D.sol_price = j.fallback.sol_price;
          D.usdc_price = j.fallback.usdc_price;
        }
        render(D);
      })
      .catch(function () { /* baked-in fallback is enough */ });
  }

  function loadLive() {
    var wallet = D.wallet;
    var usdcMint = D.usdc_mint;
    var solMint = D.sol_mint;
    if (!wallet || !usdcMint || !solMint) return Promise.resolve();

    var priceUrl = "https://lite-api.jup.ag/price/v3?ids=" + encodeURIComponent(solMint) + "," + encodeURIComponent(usdcMint);

    return Promise.all([
      firstRpc("getBalance", [wallet]),
      firstRpc("getTokenAccountsByOwner", [wallet, { mint: usdcMint }, { encoding: "jsonParsed" }]),
      fetch(priceUrl, { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("price " + r.status);
        return r.json();
      })
    ]).then(function (parts) {
      var lamports = (parts[0] && parts[0].value) || 0;
      var sol = Number(lamports) / 1e9;
      var usdc = 0;
      var accounts = (parts[1] && parts[1].value) || [];
      accounts.forEach(function (entry) {
        var amt = entry && entry.account && entry.account.data && entry.account.data.parsed
          && entry.account.data.parsed.info && entry.account.data.parsed.info.tokenAmount
          && entry.account.data.parsed.info.tokenAmount.uiAmount;
        if (amt != null) usdc += Number(amt) || 0;
      });
      var prices = parts[2] || {};
      var solPrice = prices[solMint] && prices[solMint].usdPrice;
      var usdcPrice = prices[usdcMint] && prices[usdcMint].usdPrice;
      if (solPrice == null || usdcPrice == null) throw new Error("missing price");
      D.sol = sol;
      D.usdc = usdc;
      D.sol_price = Number(solPrice);
      D.usdc_price = Number(usdcPrice);
      D.balance_usd = sol * D.sol_price + usdc * D.usdc_price;
      D.updated = nowMadrid();
      D._live = true;
      render(D);
    }).catch(function () { /* keep fallback */ });
  }

  render(D);
  loadDataJson().then(loadLive);
})();
""".lstrip()


README = """# Dawn — Fresh start

A simple, one-screen tracker for a clean start on 3 December 2026.

It shows the USDC and SOL in wallet `7BQKwDkic5gjQmFRJwiAr7P4KrYzAmBHUEaCv7yXb4sP`, profit or loss against deposits recorded after that date, the trading rules, and a −30% pause meter.

Live: https://torbarron-rgb.github.io/dawn-fresh-start/

Rebuild after editing `data.json`:

```
python3 build.py
```

Record the first deposit after 3 Dec 2026 in `baseline_deposit` and `deposited_total`. Later deposits go into `deposits` and are added to `deposited_total`. Deposits never count as profit. Old token dust is ignored. This page does not predict returns.
""".lstrip()


def main() -> None:
    data = load()
    data = refresh_fallback(data)
    DATA_PATH.write_text(json.dumps(data, indent=2) + "\n")
    ver = version_tag(data)
    (ROOT / "index.html").write_text(render_html(data, ver))
    (ROOT / "app.js").write_text(APP_JS)
    (ROOT / ".nojekyll").write_text("")
    (ROOT / "README.md").write_text(README)
    (ROOT / ".gitignore").write_text("__pycache__/\n*.pyc\n")
    fb = data["fallback"]
    print(
        f"built {ROOT / 'index.html'}  "
        f"balance={fb.get('balance_usd')}  "
        f"updated={data.get('updated')}  v={ver}"
    )


if __name__ == "__main__":
    main()
