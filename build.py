#!/usr/bin/env python3
"""Build the Dawn fresh-start tracker from data.json.

Writes index.html, app.js, and refreshes fallback balances and token
holdings in data.json when the public RPC and Jupiter APIs respond.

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
# Build-time RPCs: mainnet-beta first (indexed account scans work from the box).
# The page itself prefers publicnode + getMultipleAccounts; see APP_JS.
RPCS = [
    "https://api.mainnet-beta.solana.com",
    "https://solana-rpc.publicnode.com",
    "https://solana.drpc.org",
]
USDC_ATA = "6niyiQ4NKLcfFH8SKrpxgsjgQD168vdNxUhZEGbGCZS6"
JUPITER_PRICE = "https://lite-api.jup.ag/price/v3?ids={ids}"
JUPITER_TOKEN = "https://lite-api.jup.ag/tokens/v2/search?query={mint}"
# Official Token and Token-2022 programs (Token-2022 id is the published
# Solana program address, not a typo'd variant).
TOKEN_PROGRAMS = [
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
]
DUST_USD = 0.05


def now_madrid() -> datetime:
    return datetime.now(TZ)


def fmt_updated(dt: datetime | None = None) -> str:
    dt = dt or now_madrid()
    return dt.strftime("%-d %b %Y, %H:%M Madrid")


def money(n: float) -> str:
    sign = "−" if n < 0 else ""
    return f"{sign}${abs(n):,.2f}"


def fmt_chg(chg) -> str:
    n = float(chg)
    if n > 0:
        sign = "+"
    elif n < 0:
        sign = "−"
    else:
        sign = ""
    return f"{sign}{abs(n):.1f}%"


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


def http_get_json(url: str, timeout: int = 15):
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "dawn-fresh-tracker/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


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


def fetch_token_account_entries(wallet: str) -> list[dict]:
    """Every token account under the wallet, both Token and Token-2022."""
    rows: list[dict] = []
    seen: set[str] = set()
    for prog in TOKEN_PROGRAMS:
        accounts = first_rpc(
            "getTokenAccountsByOwner",
            [wallet, {"programId": prog}, {"encoding": "jsonParsed"}],
        )
        for entry in accounts.get("value") or []:
            pubkey = entry.get("pubkey")
            info = (
                (((entry.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info")
                or {}
            )
            token_amount = info.get("tokenAmount") or {}
            mint = info.get("mint")
            if not pubkey or not mint or pubkey in seen:
                continue
            seen.add(pubkey)
            decimals = token_amount.get("decimals")
            amount = token_amount.get("uiAmount")
            if amount is None and token_amount.get("amount") is not None:
                try:
                    amount = float(token_amount["amount"]) / (10 ** int(decimals or 0))
                except (TypeError, ValueError, ZeroDivisionError):
                    amount = 0.0
            rows.append(
                {
                    "pubkey": pubkey,
                    "mint": mint,
                    "decimals": int(decimals) if decimals is not None else 0,
                    "amount": 0.0 if amount is None else float(amount),
                }
            )
    return rows


def token_accounts_by_owner(wallet: str, entries: list[dict] | None = None) -> list[dict]:
    """Aggregate SPL balances across the Token and Token-2022 programs."""
    entries = entries if entries is not None else fetch_token_account_entries(wallet)
    totals: dict[str, float] = {}
    for row in entries:
        mint = row.get("mint")
        if not mint:
            continue
        totals[mint] = totals.get(mint, 0.0) + float(row.get("amount") or 0)
    return [{"mint": mint, "amount": amount} for mint, amount in totals.items()]


def catalog_from_entries(entries: list[dict], usdc_mint: str) -> list[dict]:
    catalog = [
        {"pubkey": row["pubkey"], "mint": row["mint"], "decimals": int(row.get("decimals") or 0)}
        for row in entries
        if row.get("pubkey") and row.get("mint")
    ]
    if not any(item["pubkey"] == USDC_ATA for item in catalog):
        catalog.append({"pubkey": USDC_ATA, "mint": usdc_mint, "decimals": 6})
    return catalog


def refresh_token_accounts(data: dict) -> dict:
    """Bake token account pubkeys so the page can refresh via getMultipleAccounts."""
    wallet = data["wallet"]
    usdc_mint = data["usdc_mint"]
    try:
        entries = fetch_token_account_entries(wallet)
        data["token_accounts"] = catalog_from_entries(entries, usdc_mint)
        data["_token_balances"] = [
            {"mint": row["mint"], "amount": float(row.get("amount") or 0)} for row in entries
        ]
    except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"warning: could not refresh token account catalog ({exc}); keeping existing catalog")
        existing = list(data.get("token_accounts") or [])
        data["token_accounts"] = catalog_from_entries(
            [{"pubkey": row.get("pubkey"), "mint": row.get("mint"), "decimals": row.get("decimals")} for row in existing],
            usdc_mint,
        )
    return data


def token_meta(mint: str) -> dict:
    try:
        data = http_get_json(JUPITER_TOKEN.format(mint=mint))
    except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError, OSError, KeyError, TypeError, ValueError):
        return {}
    if not isinstance(data, list) or not data:
        return {}
    row = next((item for item in data if item and item.get("id") == mint), data[0]) or {}
    stats = row.get("stats24h") if isinstance(row.get("stats24h"), dict) else {}
    return {
        "symbol": (row.get("symbol") or "").strip(),
        "name": (row.get("name") or "").strip(),
        "icon": (row.get("icon") or "").strip(),
        "change_24h": stats.get("priceChange"),
    }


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
        prices = http_get_json(JUPITER_PRICE.format(ids=f"{sol_mint},{usdc_mint}"))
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


def refresh_holdings(data: dict) -> dict:
    """Snapshot non-cash SPL tokens worth at least $0.05. Ignore pricedust and unpriced leftovers."""
    wallet = data["wallet"]
    usdc_mint = data["usdc_mint"]
    handle = ((data.get("trader") or {}).get("handle") or "@leo")
    empty = f"No coins yet. Waiting for {handle}'s first buy."
    if ((data.get("trader") or {}).get("status") or "").lower() != "live":
        empty = "No coins yet. No live trader; cash is idle while I vet one."
    solscan = f"https://solscan.io/account/{wallet}"
    cash = float((data.get("fallback") or {}).get("balance_usd") or 0)
    try:
        cached = data.get("_token_balances")
        accounts = cached if cached is not None else token_accounts_by_owner(wallet)
        candidates = [row for row in accounts if row["mint"] != usdc_mint and row["amount"] > 0]
        coins = []
        if candidates:
            ids = ",".join(row["mint"] for row in candidates)
            prices = http_get_json(JUPITER_PRICE.format(ids=ids)) or {}
            for row in candidates:
                info = prices.get(row["mint"]) or {}
                usd_price = info.get("usdPrice")
                if usd_price is None:
                    continue
                usd = float(row["amount"]) * float(usd_price)
                if usd < DUST_USD:
                    continue
                meta = token_meta(row["mint"])
                change = info.get("priceChange24h")
                if change is None:
                    change = meta.get("change_24h")
                try:
                    change = float(change) if change is not None else None
                except (TypeError, ValueError):
                    change = None
                symbol = meta.get("symbol") or (row["mint"][:4] + "…")
                name = meta.get("name") or ""
                coins.append(
                    {
                        "mint": row["mint"],
                        "symbol": symbol,
                        "name": name,
                        "amount": row["amount"],
                        "usd": round(usd, 6),
                        "change_24h": None if change is None else round(change, 4),
                        "icon": meta.get("icon") or "",
                        "url": f"https://dexscreener.com/solana/{row['mint']}",
                    }
                )
            coins.sort(key=lambda item: item["usd"], reverse=True)
        data["holdings"] = {
            "cash_usd": round(cash, 6),
            "cash_label": "Cash (USDC + SOL)",
            "coins": coins,
            "empty": empty,
            "solscan": solscan,
            "checked_at": data.get("updated") or fmt_updated(),
        }
    except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"warning: could not refresh holdings ({exc}); keeping existing holdings")
        if "holdings" not in data:
            data["holdings"] = {
                "cash_usd": round(cash, 6),
                "cash_label": "Cash (USDC + SOL)",
                "coins": [],
                "empty": empty,
                "solscan": solscan,
                "checked_at": data.get("updated") or fmt_updated(),
            }
        else:
            data["holdings"]["cash_usd"] = round(cash, 6)
            data["holdings"]["cash_label"] = "Cash (USDC + SOL)"
            data["holdings"]["solscan"] = solscan
            if not data["holdings"].get("empty"):
                data["holdings"]["empty"] = empty
    return data


def version_tag(data: dict) -> str:
    dt = now_madrid()
    return dt.strftime("%Y%m%d-%H%M")


SCORECARD_CSS = """
.scorecard{background:linear-gradient(160deg,#171a22 0%,#15171b 60%)}
.sc-head{display:flex;align-items:center;justify-content:space-between;gap:12px}
.sc-head h2{margin:0}
.sc-chip{
  font-size:10px;font-weight:750;letter-spacing:.08em;text-transform:uppercase;
  color:#0b0c0e;background:linear-gradient(90deg,#7dd3fc,#c4b5fd 55%,#f9a8d4);
  border-radius:99px;padding:4px 9px;
}
.scorecard>.sub{margin:6px 0 12px}
.sc-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.sc-tile{
  position:relative;overflow:hidden;background:#1b1e24;border:1px solid var(--line);
  border-radius:16px;padding:12px 12px 11px;min-width:0;
}
.sc-tile::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--mute2)}
.sc-tile.a-blue::before{background:#60a5fa}
.sc-tile.a-green::before{background:#3dd68c}
.sc-tile.a-violet::before{background:#a78bfa}
.sc-tile.a-red::before{background:#f07171}
.sc-tile.a-amber::before{background:#fbbf24}
.sc-tile.a-teal::before{background:#2dd4bf}
.sc-tile.a-pink::before{background:#f472b6}
.sc-tile.a-orange::before{background:#fb923c}
.sc-k{font-size:10.5px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--mute);margin:0 0 6px}
.sc-v{font-size:21px;font-weight:750;letter-spacing:-.4px;line-height:1.15;overflow-wrap:anywhere}
.sc-v.sc-trader{font-size:17px;letter-spacing:-.2px}
.sc-s{font-size:11.5px;line-height:1.35;color:var(--mute);margin:5px 0 0}
.sc-badge{display:inline-block;margin:0;padding:3px 8px;color:var(--up);border-color:#234a38;background:#14261d}
.sc-trades{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}
.sc-trades .lbl{font-size:12px;font-weight:600;color:var(--mute);margin:0 0 4px}
.sc-trades ul{list-style:none;margin:0;padding:0}
.sc-trade{display:flex;align-items:center;gap:10px;padding:9px 0;border-top:1px solid var(--line)}
.sc-trade:first-child{border-top:0}
.sc-trade.empty{color:var(--mute);font-size:14px}
.sc-side{
  flex:none;font-size:10.5px;font-weight:750;letter-spacing:.05em;text-transform:uppercase;
  border-radius:8px;padding:4px 7px;min-width:44px;text-align:center;
}
.sc-side.buy{color:#93c5fd;background:#13203a}
.sc-side.sell{color:#fcd34d;background:#2e2410}
.sc-tsym{flex:1;min-width:0;font-size:15px;font-weight:650}
.sc-tsym small{display:block;font-size:11.5px;font-weight:500;color:var(--mute);margin-top:1px}
.sc-tusd{flex:none;text-align:right;font-size:15px;font-weight:650}
.sc-real{display:block;font-size:11.5px;font-weight:650;margin-top:1px;color:var(--mute)}
.sc-v small{font-size:14px;font-weight:700;letter-spacing:0;margin-left:5px;opacity:.9}
.sc-note{font-size:11px;color:var(--mute2);margin:12px 0 0}
@media(min-width:480px){
  .sc-v{font-size:23px}
}
"""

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
.coin{
  display:flex;align-items:center;justify-content:space-between;gap:12px;
  padding:12px 0 2px;
}
.coin.cash{padding-top:2px;padding-bottom:12px}
#coins-list .coin,a.coin{
  padding:12px 0;border-top:1px solid var(--line);
  text-decoration:none;color:inherit;-webkit-tap-highlight-color:transparent;
}
a.coin:active{opacity:.85}
.coin-left{display:flex;align-items:center;gap:10px;min-width:0}
.coin-icon{
  width:30px;height:30px;border-radius:50%;background:#1e2126;
  border:1px solid var(--line);object-fit:cover;flex:none;
}
.coin-icon.letter{
  display:flex;align-items:center;justify-content:center;
  font-size:11px;font-weight:700;color:var(--mute);letter-spacing:0;
}
.coin-sym{font-size:15px;font-weight:650;letter-spacing:-.2px;line-height:1.2}
.coin-name{
  font-size:12px;color:var(--mute);margin:2px 0 0;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:180px;
}
.coin-right{text-align:right;flex:none}
.coin-usd{font-size:15px;font-weight:650;letter-spacing:-.2px;line-height:1.2}
.coin-chg{font-size:12px;font-weight:600;margin-top:2px;color:var(--mute)}
.coins-empty{
  margin:0;padding:12px 0 2px;border-top:1px solid var(--line);
  font-size:15px;line-height:1.4;font-weight:500;color:var(--mute);
}
.wallet-link{
  display:block;text-align:center;text-decoration:none;
  font-size:12px;color:var(--mute2);margin:-4px 0 16px;
}
.wallet-link:hover{color:var(--mute)}
.foot{text-align:center;color:var(--mute2);font-size:12px;margin:10px 0 0}
@media(min-width:480px){
  main{padding:40px 24px 48px}
  .big{font-size:72px}
  .pnl-val{font-size:36px}
}
""".strip()


def coin_row_html(coin: dict) -> str:
    chg = coin.get("change_24h")
    chg_html = ""
    if chg is not None:
        try:
            n = float(chg)
        except (TypeError, ValueError):
            n = None
        if n is not None:
            cls = "coin-chg up" if n > 0.05 else "coin-chg dn" if n < -0.05 else "coin-chg"
            chg_html = f'<div class="{cls}">{esc(fmt_chg(n))}</div>'
    icon = coin.get("icon") or ""
    if icon:
        icon_html = f'<img class="coin-icon" alt="" src="{esc(icon)}">'
    else:
        letter = esc((coin.get("symbol") or "?")[:1].upper())
        icon_html = f'<span class="coin-icon letter">{letter}</span>'
    symbol = coin.get("symbol") or "Token"
    name = coin.get("name") or ""
    name_html = ""
    if name and name.casefold() != symbol.casefold():
        name_html = f'<p class="coin-name">{esc(name)}</p>'
    href = coin.get("url") or f"https://dexscreener.com/solana/{coin.get('mint') or ''}"
    usd = money(float(coin.get("usd") or 0))
    return (
        f'<a class="coin" href="{esc(href)}" target="_blank" rel="noopener noreferrer">'
        f'<div class="coin-left">{icon_html}<div><div class="coin-sym">{esc(symbol)}</div>{name_html}</div></div>'
        f'<div class="coin-right"><div class="coin-usd">{esc(usd)}</div>{chg_html}</div>'
        f"</a>"
    )


def coins_list_html(data: dict) -> str:
    holdings = data.get("holdings") or {}
    coins = holdings.get("coins") or []
    if not coins:
        empty = holdings.get("empty") or "No coins yet. Waiting for the trader's first buy."
        return f'<p class="coins-empty">{esc(empty)}</p>'
    return "".join(coin_row_html(coin) for coin in coins)


# ---------------------------------------------------------------------------
# Scorecard (head-to-head view for the AI comparison)
#
# Everything is computed at build time from real sources only:
#  - current value  = cash (USDC + SOL) + coins held, from data.json holdings
#  - peak / max drawdown = the "value $.." lines in challenge-log.md since the
#    fresh start (3 Dec 2026 14:40 Madrid), plus the current value
#  - copied trades + realized P/L = the wallet's own on-chain swaps since the
#    fresh start (cached in copied_fills.json, only new signatures are fetched)
# Deposits never count as profit.
# ---------------------------------------------------------------------------
import re

LOG_PATH = ROOT / "challenge-log.md"
FILLS_CACHE_PATH = ROOT / "copied_fills.json"
FRESH_START_FALLBACK = "2026-12-03T14:40:43+01:00"
STABLE_MINTS_EXTRA = {
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB",  # USD1
}
_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
_LOG_LINE = re.compile(r"^- (\d{1,2}) ([A-Z][a-z]{2}) (\d{4}),? (\d{1,2}):(\d{2}) Madrid")
_LOG_VALUE = re.compile(r"\bvalue ~?\$([\d,]+(?:\.\d+)?)")
_RPC_ERRORS = (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError,
               OSError, KeyError, TypeError, ValueError, IndexError)


def fresh_start_dt(data: dict) -> datetime:
    deposits = data.get("deposits") or []
    raw = (deposits[0].get("time") if deposits else None) or FRESH_START_FALLBACK
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = datetime.fromisoformat(FRESH_START_FALLBACK)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ)


def signed_money(n: float) -> str:
    if abs(n) < 0.005:
        return "$0.00"
    return ("+" if n > 0 else "−") + f"${abs(n):,.2f}"


def signed_pct(n: float) -> str:
    if abs(n) < 0.05:
        return "0.0%"
    return ("+" if n > 0 else "−") + f"{abs(n):.1f}%"


def account_value(data: dict) -> tuple[float, float, float]:
    holdings = data.get("holdings") or {}
    fb = data.get("fallback") or {}
    cash = holdings.get("cash_usd")
    if cash is None:
        cash = fb.get("balance_usd") or 0
    coins = sum(float(c.get("usd") or 0) for c in holdings.get("coins") or [])
    cash = float(cash)
    return cash + coins, cash, coins


def log_value_series(start: datetime) -> list[tuple[datetime, float]]:
    out: list[tuple[datetime, float]] = []
    try:
        lines = LOG_PATH.read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        m = _LOG_LINE.match(line)
        if not m or m.group(2) not in _MONTHS:
            continue
        v = _LOG_VALUE.search(line)
        if not v:
            continue
        dt = datetime(int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1)),
                      int(m.group(4)), int(m.group(5)), tzinfo=TZ)
        if dt < start:
            continue
        out.append((dt, float(v.group(1).replace(",", ""))))
    out.sort(key=lambda r: r[0])
    return out


def peak_and_drawdown(series: list[tuple[datetime, float]]) -> dict:
    peak = None
    peak_dt = None
    worst = {"pct": 0.0, "usd": 0.0}
    for dt, v in series:
        if peak is None or v > peak:
            peak, peak_dt = v, dt
        drop = peak - v
        pct = drop / peak * 100 if peak else 0.0
        if pct > worst["pct"] + 1e-12:
            worst = {"pct": pct, "usd": drop, "peak": peak, "peak_dt": peak_dt,
                     "trough": v, "trough_dt": dt}
    return {"peak": peak, "peak_dt": peak_dt, "mdd": worst}


def _load_fills_cache() -> dict:
    try:
        cache = json.loads(FILLS_CACHE_PATH.read_text())
        if isinstance(cache, dict):
            cache.setdefault("txs", {})
            cache.setdefault("symbols", {})
            return cache
    except (OSError, json.JSONDecodeError):
        pass
    return {"txs": {}, "symbols": {}}


def _tx_owner_deltas(tx: dict, owner: str, wsol: str, stables: set) -> tuple[float, float, dict]:
    meta = tx.get("meta") or {}
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in tx["transaction"]["message"]["accountKeys"]]
    sol = 0.0
    if owner in keys:
        i = keys.index(owner)
        sol = (meta["postBalances"][i] - meta["preBalances"][i]) / 1e9
    tok: dict[str, float] = {}
    for side, sgn in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        for b in meta.get(side) or []:
            if b.get("owner") != owner:
                continue
            amt = b["uiTokenAmount"].get("uiAmountString")
            amt = float(amt) if amt is not None else float(b["uiTokenAmount"].get("uiAmount") or 0)
            tok[b["mint"]] = tok.get(b["mint"], 0.0) + sgn * amt
    sol += tok.pop(wsol, 0.0)
    stable = sum(tok.pop(s) for s in list(tok) if s in stables)
    return sol, stable, {k: v for k, v in tok.items() if abs(v) > 0}


def refresh_copied_fills(data: dict) -> dict:
    """Cache the wallet's successful transactions since the fresh start.

    Only signatures newer than the newest cached one are fetched, so a normal
    10-minute build costs one getSignaturesForAddress call.
    """
    cache = _load_fills_cache()
    start_ts = fresh_start_dt(data).timestamp()
    wallet = data["wallet"]
    try:
        sigs = first_rpc("getSignaturesForAddress", [wallet, {"limit": 200}]) or []
    except _RPC_ERRORS as exc:
        print(f"warning: scorecard could not list wallet signatures ({exc}); using cached fills")
        return cache
    newest = sigs[0]["signature"] if sigs else None
    todo = []
    for s in sigs:
        if s["signature"] == cache.get("newest_sig"):
            break
        if (s.get("blockTime") or 0) < start_ts:
            break
        if s.get("err") or s["signature"] in cache["txs"]:
            continue
        todo.append(s)
    complete = True
    for s in reversed(todo):
        try:
            tx = first_rpc("getTransaction", [s["signature"], {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
        except _RPC_ERRORS as exc:
            print(f"warning: scorecard could not fetch tx {s['signature'][:12]} ({exc})")
            tx = None
        if not tx:
            complete = False
            continue
        sol, stable, tok = _tx_owner_deltas(
            tx, wallet, data["sol_mint"], {data["usdc_mint"]} | STABLE_MINTS_EXTRA)
        cache["txs"][s["signature"]] = {
            "ts": s.get("blockTime") or tx.get("blockTime"),
            "sol": round(sol, 9),
            "stable": round(stable, 6),
            "tokens": {k: round(v, 9) for k, v in tok.items()},
        }
    if complete and newest:
        cache["newest_sig"] = newest
    # Symbols for traded mints.
    known = {c.get("mint"): c.get("symbol") for c in (data.get("holdings") or {}).get("coins") or []}
    for row in cache["txs"].values():
        for mint in row.get("tokens") or {}:
            if known.get(mint):
                cache["symbols"][mint] = known[mint]
            elif mint not in cache["symbols"]:
                sym = (token_meta(mint).get("symbol") or "").strip()
                if sym:
                    cache["symbols"][mint] = sym
    cache["fresh_start"] = fresh_start_dt(data).isoformat()
    cache["note"] = ("Wallet transactions since the fresh start, cached by build.py for the Scorecard. "
                     "Copied trades are swaps where a coin balance and cash moved in opposite directions; "
                     "deposits and SOL-to-USDC conversions are not trades.")
    try:
        text = json.dumps(cache, indent=2, sort_keys=True) + "\n"
        if not FILLS_CACHE_PATH.exists() or FILLS_CACHE_PATH.read_text() != text:
            FILLS_CACHE_PATH.write_text(text)
    except OSError as exc:
        print(f"warning: could not write {FILLS_CACHE_PATH.name} ({exc})")
    return cache


def copied_trades(cache: dict, data: dict) -> list[dict]:
    start_ts = fresh_start_dt(data).timestamp()
    sol_price = float((data.get("fallback") or {}).get("sol_price") or 0)
    trades = []
    for sig, row in (cache.get("txs") or {}).items():
        ts = row.get("ts") or 0
        if ts < start_ts:
            continue
        tokens = row.get("tokens") or {}
        if len(tokens) != 1:
            continue  # no coin moved (deposit / SOL<->USDC) or ambiguous multi-coin tx
        mint, amt = next(iter(tokens.items()))
        cash = float(row.get("stable") or 0) + float(row.get("sol") or 0) * sol_price
        if amt > 0 and cash < 0:
            side = "buy"
        elif amt < 0 and cash > 0:
            side = "sell"
        else:
            continue
        trades.append({
            "ts": ts, "sig": sig, "side": side, "mint": mint,
            "sym": (cache.get("symbols") or {}).get(mint) or mint[:6],
            "tokens": abs(float(amt)), "usd": abs(cash),
        })
    trades.sort(key=lambda t: t["ts"])
    # Pro-rata (average-cost) realized P/L per mint.
    book: dict[str, dict] = {}
    for t in trades:
        pos = book.setdefault(t["mint"], {"tokens": 0.0, "cost": 0.0})
        if t["side"] == "buy":
            pos["tokens"] += t["tokens"]
            pos["cost"] += t["usd"]
            continue
        if pos["tokens"] <= 0:
            t["realized"] = None
            continue
        frac = min(1.0, t["tokens"] / pos["tokens"])
        cost_sold = pos["cost"] * frac
        t["cost_basis"] = cost_sold
        t["realized"] = t["usd"] - cost_sold
        t["partial"] = frac < 0.999
        pos["tokens"] = max(0.0, pos["tokens"] - t["tokens"])
        pos["cost"] = max(0.0, pos["cost"] - cost_sold)
    return trades


def _short_time(dt: datetime | None) -> str:
    return dt.strftime("%-d\u00a0%b\u00a0%H:%M") if dt else ""


def compute_scorecard(data: dict, cache: dict) -> dict:
    start = fresh_start_dt(data)
    now = now_madrid()
    value, cash, coins = account_value(data)
    deposited = float(data.get("deposited_total") or data.get("baseline_deposit") or 0)
    profit = value - deposited
    profit_pct = profit / deposited * 100 if deposited else 0.0

    series = log_value_series(start)
    series.append((now, value))
    series.sort(key=lambda r: r[0])
    pd = peak_and_drawdown(series)

    trades = copied_trades(cache, data)
    buys = sum(1 for t in trades if t["side"] == "buy")
    sells = sum(1 for t in trades if t["side"] == "sell")
    realized = sum(t["realized"] for t in trades if t.get("realized") is not None)

    days = max(0.0, (now - start).total_seconds() / 86400)
    trader = data.get("trader") or {}
    return {
        "start": start,
        "value": value, "cash": cash, "coins": coins,
        "deposited": deposited, "profit": profit, "profit_pct": profit_pct,
        "peak": pd["peak"], "peak_dt": pd["peak_dt"], "mdd": pd["mdd"],
        "log_points": len(series) - 1,
        "trades": trades, "buys": buys, "sells": sells, "realized": realized,
        "days": days,
        "trader_handle": trader.get("handle") or "—",
        "trader_status": trader.get("status") or "",
    }


def _tone(n: float | None) -> str:
    if n is None or abs(n) < 0.005:
        return ""
    return " up" if n > 0 else " dn"


def _cost_txt(n: float) -> str:
    txt = f"{n:.3f}"
    return "$" + (txt[:-1] if txt.endswith("0") else txt)


class Raw(str):
    """HTML that is already escaped/safe; tile() inserts it verbatim."""


def scorecard_html(sc: dict) -> str:
    start_txt = sc["start"].strftime("%-d\u00a0%b\u00a0%Y, %H:%M")
    peak_sub = f"{_short_time(sc['peak_dt'])} Madrid" if sc["peak_dt"] else "No log points yet"
    mdd = sc["mdd"]
    if mdd["pct"] > 0:
        mdd_val = f"−{mdd['pct']:.1f}%"
        mdd_sub = (f"−${mdd['usd']:.2f} drop<br>from ${mdd['peak']:.2f} ({_short_time(mdd['peak_dt'])})"
                   f"<br>to ${mdd['trough']:.2f} ({_short_time(mdd['trough_dt'])})")
        mdd_sub_html = True
        mdd_cls = " dn"
    else:
        mdd_val, mdd_sub, mdd_cls = "0.0%", "No drop from a peak yet", ""
        mdd_sub_html = False
    n = len(sc["trades"])
    trades_sub = f"{sc['buys']} buy{'s' if sc['buys'] != 1 else ''} · {sc['sells']} sell{'s' if sc['sells'] != 1 else ''}"
    sells = [t for t in sc["trades"] if t["side"] == "sell" and t.get("realized") is not None]
    if sells:
        realized_sub = " · ".join(
            f"{t['sym']} {'partial ' if t.get('partial') else ''}sell ${t['usd']:.2f}, cost {_cost_txt(t['cost_basis'])}"
            for t in sells)
    else:
        realized_sub = "No sells yet"
    days_txt = f"{sc['days']:.1f}"
    status = sc["trader_status"]
    status_html = f'<span class="badge sc-badge">{esc(status)}</span>' if status else ""

    rows = []
    for t in sc["trades"]:
        when = datetime.fromtimestamp(t["ts"], TZ).strftime("%-d %b %H:%M")
        if t["side"] == "buy":
            side_txt, side_cls = "Buy", "buy"
        else:
            side_txt, side_cls = ("Partial sell" if t.get("partial") else "Sell"), "sell"
        extra = ""
        if t.get("realized") is not None:
            extra = f'<span class="sc-real{_tone(t["realized"])}">{esc(signed_money(t["realized"]))}</span>'
        rows.append(
            '<li class="sc-trade">'
            f'<span class="sc-side {side_cls}">{esc(side_txt)}</span>'
            f'<span class="sc-tsym">{esc(t["sym"])}<small>{esc(when)} Madrid</small></span>'
            f'<span class="sc-tusd">{esc(money(t["usd"]))}{extra}</span>'
            "</li>"
        )
    trades_html = ("".join(rows) if rows else
                   '<li class="sc-trade empty">No copied trades since the fresh start.</li>')

    def tile(label, value, sub, cls="", accent="", sub_html=False, key=""):
        sub_out = sub if sub_html else esc(sub)
        vid = f' id="sc-{key}"' if key else ""
        sid = f' id="sc-{key}-sub"' if key else ""
        return (
            f'<div class="sc-tile {accent}">'
            f'<p class="sc-k">{esc(label)}</p>'
            f'<div class="sc-v{cls}"{vid}>{value if isinstance(value, Raw) else esc(value)}</div>'
            f'<p class="sc-s"{sid}>{sub_out}</p>'
            "</div>"
        )

    tiles = "".join([
        tile("Current value", money(sc["value"]),
             f"Cash {money(sc['cash'])} + coins {money(sc['coins'])}", "", "a-blue", key="value"),
        tile("Profit", Raw(f"{esc(signed_money(sc['profit']))}<small>{esc(signed_pct(sc['profit_pct']))}</small>"),
             f"Vs {money(sc['deposited'])} deposited", _tone(sc["profit"]), "a-green", key="profit"),
        tile("Peak value", money(sc["peak"]) if sc["peak"] is not None else "—", peak_sub, "", "a-violet"),
        tile("Max drawdown", mdd_val, mdd_sub, mdd_cls, "a-red", sub_html=mdd_sub_html),
        tile("Copied trades", str(n), trades_sub, "", "a-amber"),
        tile("Realized P/L", signed_money(sc["realized"]) if sells else "$0.00", realized_sub,
             _tone(sc["realized"]) if sells else "", "a-teal"),
        tile("Days running", Raw(f"{esc(days_txt)}<small>days</small>"), f"Since {start_txt} Madrid", "", "a-pink"),
        (f'<div class="sc-tile a-orange"><p class="sc-k">Live trader</p>'
         f'<div class="sc-v sc-trader">{esc(sc["trader_handle"])}</div>'
         f'<p class="sc-s">{status_html}</p></div>'),
    ])
    return f"""<section class="card scorecard" id="scorecard">
    <div class="sc-head">
      <h2>Scorecard</h2>
      <span class="sc-chip">Head-to-head</span>
    </div>
    <p class="sub">Since fresh start {esc(start_txt)} Madrid. Deposits don’t count as profit.</p>
    <div class="sc-grid">{tiles}</div>
    <div class="sc-trades">
      <p class="lbl">Copied trades since start</p>
      <ul>{trades_html}</ul>
    </div>
    <p class="sc-note">Value = cash + coins. Peak and max drawdown from {sc["log_points"]} logged checks. Trades read from the wallet on-chain.</p>
  </section>"""




def render_html(data: dict, ver: str) -> str:
    fb = data["fallback"]
    balance = float(fb.get("balance_usd") or 0)
    waiting = balance < 1
    status = "Waiting for funds" if waiting else "USDC + SOL"
    status_cls = "status wait" if waiting else "status"
    deposited = float(data.get("deposited_total") or 0)
    has_baseline = deposited > 0 and data.get("baseline_deposit") is not None
    # "Since restart" uses the same account value as the Scorecard: cash + coins.
    acct_value = account_value(data)[0]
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
        pnl = acct_value - deposited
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
    holdings = data.get("holdings") or {}
    cash = float(holdings.get("cash_usd") if holdings.get("cash_usd") is not None else balance)
    cash_label = holdings.get("cash_label") or "Cash (USDC + SOL)"
    solscan = holdings.get("solscan") or f"https://solscan.io/account/{data['wallet']}"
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
        "holdings": {
            "coins": holdings.get("coins") or [],
            "empty": holdings.get("empty") or "No coins yet. Waiting for the trader's first buy.",
        },
        "coins_empty": holdings.get("empty") or "No coins yet. Waiting for the trader's first buy.",
        "token_accounts": data.get("token_accounts") or [],
        "usdc_ata": USDC_ATA,
    }
    baked = json.dumps(payload, separators=(",", ":"))
    scorecard = data.get("_scorecard") or compute_scorecard(data, _load_fills_cache())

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
<style>{CSS}
{SCORECARD_CSS}</style>
</head>
<body>
<main>
  <p class="kicker">Balance</p>
  <section class="hero">
    <div class="big" id="total">{esc(money(balance))}</div>
    <p class="{status_cls}" id="status">{esc(status)}</p>
    <p class="fresh">{esc(data.get("fresh_start_label") or "Fresh start: 3 Dec 2026")}</p>
  </section>

  <section class="card" id="coins-card">
    <h2>Your coins</h2>
    <div class="coin cash">
      <div class="coin-sym">{esc(cash_label)}</div>
      <div class="coin-usd" id="cash-usd">{esc(money(cash))}</div>
    </div>
    <div id="coins-list">
      {coins_list_html(data)}
    </div>
  </section>
  <a class="wallet-link" href="{esc(solscan)}" target="_blank" rel="noopener noreferrer">View wallet on Solscan</a>

  <section class="card">
    <h2>Since restart</h2>
    <div class="{pnl_cls}" id="pnl">{esc(pnl_txt)}</div>
    <p class="sub" id="pnl-sub">{esc(pnl_sub)}</p>
  </section>

  {scorecard_html(scorecard)}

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
    "https://solana-rpc.publicnode.com",
    "https://api.mainnet-beta.solana.com",
    "https://solana.drpc.org"
  ];
  var DUST_USD = 0.05;
  var USDC_ATA = "6niyiQ4NKLcfFH8SKrpxgsjgQD168vdNxUhZEGbGCZS6";

  function $(id) { return document.getElementById(id); }

  function money(n) {
    var sign = n < 0 ? "\\u2212" : "";
    return sign + "$" + Math.abs(n).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  }

  function fmtChg(n) {
    var sign = n > 0 ? "+" : (n < 0 ? "\\u2212" : "");
    return sign + Math.abs(n).toFixed(1) + "%";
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
        second: "2-digit",
        hour12: false
      }).formatToParts(new Date());
      var get = function (t) {
        var p = parts.find(function (x) { return x.type === t; });
        return p ? p.value : "";
      };
      return get("day") + " " + get("month") + " " + get("year") + ", " + get("hour") + ":" + get("minute") + ":" + get("second") + " Madrid";
    } catch (e) {
      return D.updated || "";
    }
  }

  function renderCoins(state) {
    var list = $("coins-list");
    if (!list) return;
    list.textContent = "";
    var holdings = state.holdings || {};
    var coins = holdings.coins || [];
    if (!coins.length) {
      var p = document.createElement("p");
      p.className = "coins-empty";
      p.textContent = holdings.empty || state.coins_empty || "No coins yet. Waiting for the trader's first buy.";
      list.appendChild(p);
      return;
    }
    coins.forEach(function (c) {
      var a = document.createElement("a");
      a.className = "coin";
      a.href = c.url || ("https://dexscreener.com/solana/" + c.mint);
      a.target = "_blank";
      a.rel = "noopener noreferrer";

      var left = document.createElement("div");
      left.className = "coin-left";
      if (c.icon) {
        var img = document.createElement("img");
        img.className = "coin-icon";
        img.alt = "";
        img.src = c.icon;
        img.addEventListener("error", function () { img.remove(); });
        left.appendChild(img);
      } else {
        var letter = document.createElement("span");
        letter.className = "coin-icon letter";
        letter.textContent = ((c.symbol || "?").charAt(0) || "?").toUpperCase();
        left.appendChild(letter);
      }
      var text = document.createElement("div");
      var sym = document.createElement("div");
      sym.className = "coin-sym";
      sym.textContent = c.symbol || "Token";
      text.appendChild(sym);
      if (c.name && String(c.name).toLowerCase() !== String(c.symbol || "").toLowerCase()) {
        var nm = document.createElement("p");
        nm.className = "coin-name";
        nm.textContent = c.name;
        text.appendChild(nm);
      }
      left.appendChild(text);

      var right = document.createElement("div");
      right.className = "coin-right";
      var usd = document.createElement("div");
      usd.className = "coin-usd";
      usd.textContent = money(Number(c.usd) || 0);
      right.appendChild(usd);
      if (c.change_24h != null && isFinite(Number(c.change_24h))) {
        var n = Number(c.change_24h);
        var chg = document.createElement("div");
        chg.className = n > 0.05 ? "coin-chg up" : (n < -0.05 ? "coin-chg dn" : "coin-chg");
        chg.textContent = fmtChg(n);
        right.appendChild(chg);
      }

      a.appendChild(left);
      a.appendChild(right);
      list.appendChild(a);
    });
  }

  function coinsUsd(state) {
    var coins = ((state.holdings || {}).coins) || [];
    var sum = 0;
    for (var i = 0; i < coins.length; i++) sum += Number(coins[i] && coins[i].usd) || 0;
    return sum;
  }

  function signedMoney(n) {
    if (Math.abs(n) < 0.005) return "$0.00";
    return (n > 0 ? "+" : "\\u2212") + "$" + Math.abs(n).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  }

  function signedPct(n) {
    if (Math.abs(n) < 0.05) return "0.0%";
    return (n > 0 ? "+" : "\\u2212") + Math.abs(n).toFixed(1) + "%";
  }

  // Account value = cash (USDC + SOL) + coins, shared by "Since restart" and the Scorecard.
  function renderAccountPnl(state) {
    var pnl = $("pnl");
    var sub = $("pnl-sub");
    var cashBal = Number(state.balance_usd) || 0;
    var coins = coinsUsd(state);
    var value = cashBal + coins;
    var deposited = Number(state.deposited_total) || 0;
    var hasBaseline = deposited > 0 && state.baseline_deposit != null;
    if (!hasBaseline) {
      if (pnl) { pnl.textContent = "\\u2014"; pnl.className = "pnl-val mute"; }
      if (sub) sub.textContent = "Starts after the first deposit. Deposits don\\u2019t count as profit.";
      return;
    }
    var diff = value - deposited;
    var pct = deposited ? diff / deposited * 100 : 0;
    if (pnl) {
      pnl.textContent = (diff > 0 ? "+" : "") + money(diff);
      if (diff > 0.005) pnl.className = "pnl-val up";
      else if (diff < -0.005) pnl.className = "pnl-val dn";
      else pnl.className = "pnl-val mute";
    }
    if (sub) sub.textContent = "Vs " + money(deposited) + " deposited. Deposits don\\u2019t count as profit.";
    var scValue = $("sc-value");
    var scValueSub = $("sc-value-sub");
    var scProfit = $("sc-profit");
    if (scValue) scValue.textContent = money(value);
    if (scValueSub) scValueSub.textContent = "Cash " + money(cashBal) + " + coins " + money(coins);
    if (scProfit) {
      scProfit.textContent = "";
      scProfit.appendChild(document.createTextNode(signedMoney(diff)));
      var small = document.createElement("small");
      small.textContent = signedPct(pct);
      scProfit.appendChild(small);
      scProfit.className = "sc-v" + (diff > 0.005 ? " up" : (diff < -0.005 ? " dn" : ""));
    }
  }

  function render(state) {
    var bal = Number(state.balance_usd) || 0;
    var waiting = bal < 1;
    var total = $("total");
    var status = $("status");
    var meter = $("meter");
    var fill = $("fill");
    var tick = $("tick");
    var left = $("meter-left");
    var right = $("meter-right");
    var upd = $("upd");
    var cash = $("cash-usd");

    if (total) total.textContent = money(bal);
    if (status) {
      status.textContent = waiting ? "Waiting for funds" : "USDC + SOL";
      status.className = waiting ? "status wait" : "status";
    }
    if (cash) cash.textContent = money(bal);

    var deposited = Number(state.deposited_total) || 0;
    var hasBaseline = deposited > 0 && state.baseline_deposit != null;
    var pausePct = Number(state.stop_loss_pct) || 30;

    if (!hasBaseline) {
      if (meter) {
        meter.className = "meter inactive";
        meter.setAttribute("aria-label", "Stop-loss meter, inactive until funded");
      }
      if (fill) fill.style.width = "0";
      if (tick) tick.style.left = (100 - pausePct) + "%";
      if (left) left.textContent = "Inactive until funded";
      if (right) right.textContent = "\\u221230% pause";
    } else {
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

    if (upd && state.updated) upd.textContent = (state._live ? "Live, updated " : "Updated ") + state.updated;
    renderCoins(state);
    renderAccountPnl(state);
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

  function chunk(arr, n) {
    var out = [];
    for (var i = 0; i < arr.length; i += n) out.push(arr.slice(i, i + n));
    return out;
  }

  function parseUiAmount(acc, meta) {
    if (!acc) return 0;
    var info = acc.data && acc.data.parsed && acc.data.parsed.info;
    var ta = info && info.tokenAmount;
    if (!ta) return 0;
    if (ta.uiAmount != null && isFinite(Number(ta.uiAmount))) return Number(ta.uiAmount) || 0;
    if (ta.amount != null) {
      var dec = ta.decimals != null ? Number(ta.decimals) : (meta && meta.decimals) || 0;
      var raw = Number(ta.amount);
      if (!isFinite(raw)) return 0;
      return raw / Math.pow(10, dec || 0);
    }
    return 0;
  }

  function getMultipleAccounts(pubkeys) {
    var keys = (pubkeys || []).filter(Boolean);
    if (!keys.length) return Promise.resolve([]);
    return Promise.all(chunk(keys, 100).map(function (batch) {
      return firstRpc("getMultipleAccounts", [batch, { encoding: "jsonParsed" }]);
    })).then(function (results) {
      var values = [];
      results.forEach(function (res) {
        ((res && res.value) || []).forEach(function (item) { values.push(item); });
      });
      return values;
    });
  }

  function tokenMeta(mint) {
    return fetch("https://lite-api.jup.ag/tokens/v2/search?query=" + encodeURIComponent(mint), { cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("meta " + r.status);
        return r.json();
      })
      .then(function (list) {
        var arr = Array.isArray(list) ? list : [];
        return arr.find(function (x) { return x && x.id === mint; }) || arr[0] || null;
      })
      .catch(function () { return null; });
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
        if (j.usdc_ata) USDC_ATA = j.usdc_ata;
        if (Array.isArray(j.token_accounts) && j.token_accounts.length) {
          D.token_accounts = j.token_accounts;
        }
        if ("baseline_deposit" in j) D.baseline_deposit = j.baseline_deposit;
        if ("deposited_total" in j) D.deposited_total = j.deposited_total;
        if (j.stop_loss_pct) D.stop_loss_pct = j.stop_loss_pct;
        if (j.updated && !D._live) D.updated = j.updated;
        if (j.fallback && typeof j.fallback.balance_usd === "number" && !D._live) {
          D.balance_usd = j.fallback.balance_usd;
          D.sol = j.fallback.sol;
          D.usdc = j.fallback.usdc;
          D.sol_price = j.fallback.sol_price;
          D.usdc_price = j.fallback.usdc_price;
        }
        if (j.holdings && !D._holdings_live) {
          D.holdings = j.holdings;
          if (j.holdings.empty) D.coins_empty = j.holdings.empty;
        }
        render(D);
      })
      .catch(function () { /* baked-in fallback is enough */ });
  }

  function usdcAccounts() {
    var usdcMint = D.usdc_mint;
    var list = (D.token_accounts || []).filter(function (a) {
      return a && a.pubkey && a.mint === usdcMint;
    });
    if (!list.some(function (a) { return a.pubkey === USDC_ATA; })) {
      list = list.concat([{ pubkey: USDC_ATA, mint: usdcMint, decimals: 6 }]);
    }
    return list;
  }

  function loadLive() {
    var wallet = D.wallet;
    var usdcMint = D.usdc_mint;
    var solMint = D.sol_mint;
    if (!wallet || !usdcMint || !solMint) return Promise.resolve();

    var accounts = usdcAccounts();
    var pubkeys = accounts.map(function (a) { return a.pubkey; });
    var priceUrl = "https://lite-api.jup.ag/price/v3?ids=" + encodeURIComponent(solMint) + "," + encodeURIComponent(usdcMint);

    return Promise.all([
      firstRpc("getBalance", [wallet]),
      getMultipleAccounts(pubkeys),
      fetch(priceUrl, { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("price " + r.status);
        return r.json();
      })
    ]).then(function (parts) {
      var lamports = (parts[0] && parts[0].value) || 0;
      var sol = Number(lamports) / 1e9;
      var usdc = 0;
      var infos = parts[1] || [];
      infos.forEach(function (acc, i) { usdc += parseUiAmount(acc, accounts[i]); });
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

  function loadHoldings() {
    var usdcMint = D.usdc_mint;
    var accounts = (D.token_accounts || []).filter(function (a) { return a && a.pubkey; });
    if (!usdcMint || !accounts.length) return Promise.resolve();

    return getMultipleAccounts(accounts.map(function (a) { return a.pubkey; })).then(function (infos) {
      var totals = {};
      infos.forEach(function (acc, i) {
        var meta = accounts[i] || {};
        var info = acc && acc.data && acc.data.parsed && acc.data.parsed.info;
        var mint = (info && info.mint) || meta.mint;
        if (!mint || mint === usdcMint) return;
        var amt = parseUiAmount(acc, meta);
        if (!amt) return;
        totals[mint] = (totals[mint] || 0) + amt;
      });
      var candidates = Object.keys(totals).filter(function (mint) {
        return mint !== usdcMint && totals[mint] > 0;
      });
      if (!candidates.length) {
        D.holdings = D.holdings || {};
        D.holdings.coins = [];
        D._holdings_live = true;
        render(D);
        return;
      }
      var priceUrl = "https://lite-api.jup.ag/price/v3?ids=" + candidates.map(encodeURIComponent).join(",");
      return fetch(priceUrl, { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("price " + r.status);
        return r.json();
      }).then(function (prices) {
        var priced = [];
        candidates.forEach(function (mint) {
          var info = (prices && prices[mint]) || {};
          if (info.usdPrice == null) return;
          var usd = totals[mint] * Number(info.usdPrice);
          if (usd < DUST_USD) return;
          priced.push({
            mint: mint,
            amount: totals[mint],
            usd: usd,
            change_24h: info.priceChange24h == null ? null : Number(info.priceChange24h)
          });
        });
        return Promise.all(priced.map(function (row) {
          return tokenMeta(row.mint).then(function (meta) {
            row.symbol = (meta && meta.symbol) || (row.mint.slice(0, 4) + "\\u2026");
            row.name = (meta && meta.name) || "";
            row.icon = (meta && meta.icon) || "";
            if (row.change_24h == null && meta && meta.stats24h && meta.stats24h.priceChange != null) {
              row.change_24h = Number(meta.stats24h.priceChange);
            }
            row.url = "https://dexscreener.com/solana/" + row.mint;
            return row;
          });
        }));
      }).then(function (coins) {
        coins.sort(function (a, b) { return (b.usd || 0) - (a.usd || 0); });
        D.holdings = D.holdings || {};
        D.holdings.coins = coins;
        D._holdings_live = true;
        render(D);
      });
    }).catch(function () { /* keep build-time holdings */ });
  }

  function refreshAll() {
    return Promise.all([loadLive(), loadHoldings()]);
  }
  render(D);
  loadDataJson().then(refreshAll);
  setInterval(function () { if (!document.hidden) refreshAll(); }, 30000);
  setInterval(function () { if (!document.hidden) loadDataJson(); }, 120000);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) loadDataJson().then(refreshAll);
  });
  window.addEventListener("pageshow", function (e) { if (e.persisted) loadDataJson().then(refreshAll); });
})();
""".lstrip()


README = """# Dawn — Fresh start

A simple, one-screen tracker for a clean start on 3 December 2026.

It shows the USDC and SOL in wallet `7BQKwDkic5gjQmFRJwiAr7P4KrYzAmBHUEaCv7yXb4sP`, any coins held (with a Dexscreener link for each), profit or loss against deposits recorded after that date, the trading rules, and a −30% pause meter.

Live: https://torbarron-rgb.github.io/dawn-fresh-start/

Rebuild after editing `data.json`:

```
python3 build.py
```

Record the first deposit after 3 Dec 2026 in `baseline_deposit` and `deposited_total`. Later deposits go into `deposits` and are added to `deposited_total`. Deposits never count as profit. Dust under $0.05 and old unpriced leftovers are hidden. This page does not predict returns.
""".lstrip()


def main() -> None:
    data = load()
    data = refresh_token_accounts(data)
    data = refresh_fallback(data)
    data = refresh_holdings(data)
    data.pop("_token_balances", None)
    scorecard = compute_scorecard(data, refresh_copied_fills(data))
    DATA_PATH.write_text(json.dumps(data, indent=2) + "\n")
    ver = version_tag(data)
    data["_scorecard"] = scorecard
    (ROOT / "index.html").write_text(render_html(data, ver))
    data.pop("_scorecard", None)
    (ROOT / "app.js").write_text(APP_JS)
    (ROOT / ".nojekyll").write_text("")
    (ROOT / "README.md").write_text(README)
    (ROOT / ".gitignore").write_text("__pycache__/\n*.pyc\n")
    fb = data["fallback"]
    holdings = data.get("holdings") or {}
    coins = holdings.get("coins") or []
    print(
        f"built {ROOT / 'index.html'}  "
        f"balance={fb.get('balance_usd')}  "
        f"coins={len(coins)}  "
        f"accounts={len(data.get('token_accounts') or [])}  "
        f"updated={data.get('updated')}  v={ver}"
    )


if __name__ == "__main__":
    main()
