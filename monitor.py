#!/usr/bin/env python3
"""Dawn fresh-start monitor. Usage: python3 monitor.py <base64 state json>. Prints one JSON line."""
import sys, json, base64, time, subprocess, contextlib, io
from datetime import datetime
from zoneinfo import ZoneInfo
sys.path.insert(0, "/workspace/dawn-fresh")
import build
TZ = ZoneInfo("Europe/Madrid")
ROOT = "/workspace/dawn-fresh"
W = "7BQKwDkic5gjQmFRJwiAr7P4KrYzAmBHUEaCv7yXb4sP"
LEADER = "AjkTR1m5Uw6NiqZNBNgu4L3rQGZq365f7RR1xjokm4qi"  # @GerardGamba live 28 Dec 06:03 Madrid
BUY_SIZE = 5.00
TARGET = 21.02
MOONBAGS = {"3WYmcE3JC61otswaiD1nJw9zg8etxtrYWHRqsxm8ETCH", "BKGYsKkJ8f3CkvYWYRaP6imVg5tM2yLZHMKcDctq6x7T"}
STATE_FILE = "/workspace/dawn-monitor-state.json"
WSOL = "So11111111111111111111111111111111111111112"
STABLE = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB", "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB"}
BASE = 21.02
st = json.loads(base64.b64decode(sys.argv[1]).decode()) if len(sys.argv) > 1 else {}
if not st:
    try: st = json.load(open(STATE_FILE))
    except Exception: st = {}
if st.get("leader") != LEADER:
    for k in ("leader_sig", "leader_last_tx_ts", "idle_flag_ts", "two_loss_flag_ts", "burst_flag_ts", "resize_flag_ts"):
        st.pop(k, None)
    st["leader"] = LEADER
    st["leader_real_ts"] = time.time()
    st["closes"] = []
ev, errs = [], []
now = time.time()
def mad(ts): return datetime.fromtimestamp(ts, TZ).strftime("%-d %b %H:%M")
def rpc(m, p):
    last = None
    for url in build.RPCS[:2]:
        for _ in range(2):
            try: return build.rpc_call(url, m, p, timeout=10)
            except Exception as e: last = e; time.sleep(1.2)
    raise RuntimeError(f"{m}: {last}")
def gettx(sig): return rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
def deltas(tx, owner):
    m = tx.get("meta") or {}
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in tx["transaction"]["message"]["accountKeys"]]
    sol = 0.0
    if owner in keys:
        i = keys.index(owner); sol = (m["postBalances"][i] - m["preBalances"][i]) / 1e9
    tok = {}
    for side, sgn in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        for b in m.get(side) or []:
            if b.get("owner") != owner: continue
            tok[b["mint"]] = tok.get(b["mint"], 0.0) + sgn * float(b["uiTokenAmount"].get("uiAmount") or 0)
    sol += tok.pop(WSOL, 0.0)
    stab = sum(tok.pop(s) for s in list(tok) if s in STABLE)
    return sol, stab, {k: v for k, v in tok.items() if abs(v) > 0}
data = build.load()
initial_data = json.loads(json.dumps(data))

def refresh_snapshot(d):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        d = build.refresh_token_accounts(d); d = build.refresh_fallback(d); d = build.refresh_holdings(d)
    warnings = []
    for w in buf.getvalue().splitlines():
        if w.startswith("warning: could not refresh "):
            warnings.append(w)
        elif w.strip():
            print(w)
    return d, warnings

data, refresh_warnings = refresh_snapshot(data)
if refresh_warnings:
    time.sleep(3)
    data, refresh_warnings = refresh_snapshot(initial_data)
data.pop("_token_balances", None)
fb = data["fallback"]; solp = float(fb.get("sol_price") or 0)
coins = (data.get("holdings") or {}).get("coins") or []
coins_usd = sum(float(c.get("usd") or 0) for c in coins)
value = float(fb.get("balance_usd") or 0) + coins_usd
pl = value - BASE; plpct = pl / BASE * 100
data["pl"] = pl
fills = st.get("fills") or []
try:
    sigs = rpc("getSignaturesForAddress", [W, {"limit": 50}]) or []
    new = []
    for s in sigs:
        if s["signature"] == st.get("sig"): break
        new.append(s)
    for s in reversed(new[-12:]):
        if time.time() - now > 40: errs.append("wallet scan cut short (time budget)"); break
        if s.get("err"): continue
        tx = gettx(s["signature"])
        if not tx: continue
        sol, stab, tok = deltas(tx, W)
        usd = abs(sol * solp) + abs(stab)
        for mint, amt in tok.items():
            side = "buy" if amt > 0 else "sell"
            ts = s.get("blockTime") or now
            sym = next((c["symbol"] for c in coins if c["mint"] == mint), None) or (build.token_meta(mint).get("symbol") or mint[:6])
            f = {"ts": ts, "mint": mint, "side": side, "amt": abs(amt), "usd": round(usd, 4), "sig": s["signature"][:20], "sym": sym}
            fills.append(f)
            ev.append(f"NEW_FILL {side} {sym} ~${usd:.2f} at {mad(ts)} Madrid (sig {f['sig']}...)")
            if side == "sell" and not any(c["mint"] == mint for c in coins):
                cost = sum(x["usd"] for x in fills if x["mint"] == mint and x["side"] == "buy" and not x.get("closed"))
                got = sum(x["usd"] for x in fills if x["mint"] == mint and x["side"] == "sell" and not x.get("closed"))
                for x in fills:
                    if x["mint"] == mint: x["closed"] = True
                res = got - cost
                closes = (st.get("closes") or []) + [{"sym": sym, "pnl": round(res, 4), "ts": ts}]
                st["closes"] = closes[-20:]
                ev.append(f"CLOSED {sym} follower P/L ~${res:+.2f} (cost ${cost:.2f}, got ${got:.2f})")
                if len(closes) >= 2 and closes[-1]["pnl"] < 0 and closes[-2]["pnl"] < 0 and closes[-2]["ts"] > (st.get("two_loss_flag_ts") or 0):
                    st["two_loss_flag_ts"] = ts
                    ev.append("SWITCH_RULE two consecutive losing closes -> vet a replacement before switching")
            data["last_fill"] = {"time": mad(ts) + " Madrid", "side": side, "symbol": sym, "usd": round(usd, 2)}
    if sigs: st["sig"] = sigs[0]["signature"]
except Exception as e:
    errs.append(f"wallet sigs: {e}")
st["fills"] = fills[-60:]
recent_buys = [x for x in fills if x["side"] == "buy" and now - x["ts"] <= 1800]
if len(recent_buys) > 3 and now - (st.get("burst_flag_ts") or 0) > 1800:
    st["burst_flag_ts"] = now
    ev.append(f"SWITCH_RULE burst: {len(recent_buys)} copied buys in 30 min")
try:
    if not LEADER: raise StopIteration
    ls = rpc("getSignaturesForAddress", [LEADER, {"limit": 15}]) or []
    if ls: st["leader_last_tx_ts"] = ls[0].get("blockTime")
    checked = 0; t0 = time.time()
    for s in ls:
        if s["signature"] == st.get("leader_sig") or checked >= 6 or time.time() - t0 > 25: break
        if s.get("err"): continue
        checked += 1
        try: tx = build.rpc_call(build.RPCS[0], "getTransaction", [s["signature"], {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}], timeout=8)
        except Exception: tx = None
        time.sleep(0.3)
        if not tx: continue
        sol, stab, tok = deltas(tx, LEADER)
        if tok and max(abs(sol * solp), abs(stab)) >= 100:
            st["leader_real_ts"] = max(st.get("leader_real_ts") or 0, s.get("blockTime") or 0)
            break
    if ls: st["leader_sig"] = ls[0]["signature"]
except StopIteration:
    pass
except Exception as e:
    errs.append(f"leader sigs: {e}")
lr = st.get("leader_real_ts")
idle_h = (now - lr) / 3600 if (lr and LEADER) else None
if idle_h is not None and idle_h >= 24 and now - (st.get("idle_flag_ts") or 0) > 24 * 3600:
    st["idle_flag_ts"] = now
    ev.append(f"SWITCH_RULE leader idle: no $100+ swap for {idle_h:.0f}h (last {mad(lr)} Madrid) -> vet replacement or pause")
if value >= TARGET and not st.get("target_hit"):
    st["target_hit"] = True
    ev.append(f"TARGET_HIT value ${value:.2f} >= ${TARGET:.2f} -> message Tor once")
cash = float(fb.get("balance_usd") or 0)
open_copies = [c for c in coins if c.get("mint") not in MOONBAGS and float(c.get("usd") or 0) >= 0.5]
if LEADER and not open_copies and not st.get("target_hit") and now - (st.get("resize_flag_ts") or 0) > 12 * 3600:
    if cash < BUY_SIZE + 0.5:
        st["resize_flag_ts"] = now
        ev.append(f"RESIZE cash ${cash:.2f} can't fund a ${BUY_SIZE:.2f} buy -> lower the fixed buy size")
    elif cash >= BUY_SIZE * 2 + 1:
        st["resize_flag_ts"] = now
        ev.append(f"RESIZE cash ${cash:.2f} is well above the ${BUY_SIZE:.2f} buy -> raise the fixed buy size to compound")
stamp = build.fmt_updated()
data["last_check"] = stamp
data["updated"] = stamp
build.DATA_PATH.write_text(json.dumps(data, indent=2) + "\n")
r = subprocess.run(["python3", f"{ROOT}/build.py"], capture_output=True, text=True)
if r.returncode: errs.append("build: " + r.stderr[-300:])
if refresh_warnings:
    build_warnings = [w for w in (r.stdout or "").splitlines() + (r.stderr or "").splitlines() if w.startswith("warning: could not refresh ")]
    if not build_warnings and r.returncode == 0:
        # The dashboard build recovered; base value-dependent events on its fresh balances.
        fresh = build.load()
        fb = fresh.get("fallback") or fb
        coins = (fresh.get("holdings") or {}).get("coins") or []
        cash = float(fb.get("balance_usd") or 0)
        coins_usd = sum(float(c.get("usd") or 0) for c in coins)
        value = cash + coins_usd
        pl = value - BASE; plpct = pl / BASE * 100
        if value >= TARGET and not st.get("target_hit"):
            st["target_hit"] = True
            ev.append(f"TARGET_HIT value ${value:.2f} >= ${TARGET:.2f} -> message Tor once")
        cash = float(fb.get("balance_usd") or 0)
        open_copies = [c for c in coins if c.get("mint") not in MOONBAGS and float(c.get("usd") or 0) >= 0.5]
        if LEADER and not open_copies and not st.get("target_hit") and now - (st.get("resize_flag_ts") or 0) > 12 * 3600:
            if cash < BUY_SIZE + 0.5:
                st["resize_flag_ts"] = now
                ev.append(f"RESIZE cash ${cash:.2f} can't fund a ${BUY_SIZE:.2f} buy -> lower the fixed buy size")
            elif cash >= BUY_SIZE * 2 + 1:
                st["resize_flag_ts"] = now
                ev.append(f"RESIZE cash ${cash:.2f} is well above the ${BUY_SIZE:.2f} buy -> raise the fixed buy size to compound")
        fresh["pl"] = pl
        build.DATA_PATH.write_text(json.dumps(fresh, indent=2) + "\n")
    else:
        errs.extend("balance refresh: " + w for w in (build_warnings or refresh_warnings))
lt = st.get("leader_last_tx_ts")
if not LEADER:
    leader_txt = "Leader: none (copying paused)"
else:
    lt_txt = f"{(now - lt) / 60:.0f}m ago" if lt else "unknown"
    lr_txt = (mad(lr) + " Madrid") if lr else "none seen in scan"
    leader_txt = f"Leader {LEADER[:6]} last tx {lt_txt}, last $100+ swap {lr_txt}"
nf = sum(1 for e in ev if e.startswith("NEW_FILL"))
line = (f"- {stamp}: cash ${float(fb.get('balance_usd') or 0):.2f}, coins {len(coins)} (${coins_usd:.2f}), value ${value:.2f}, "
        f"P/L {pl:+.2f} ({plpct:+.1f}%). New fills: {nf}. {leader_txt}. Scripted run."
        + (f" Errors: {'; '.join(errs)}" if errs else "")
        + "".join(f" [{e}]" for e in ev if not e.startswith("NEW_FILL")))
with open(STATE_FILE, "w") as fh: json.dump(st, fh)
with open(f"{ROOT}/challenge-log.md", "a") as fh: fh.write(line + "\n")
def g(*a):
    try: return subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired: return subprocess.CompletedProcess(a, 1, "", "git timeout")
g("pull", "--rebase", "--autostash", "-q")
g("add", "-A")
g("-c", "user.name=torbarron-rgb", "-c", "user.email=torbarron-rgb@users.noreply.github.com", "commit", "-qm", f"Monitor update {stamp}")
pu = g("-c", "credential.helper=", "-c", "credential.helper=!/usr/local/bin/gh auth git-credential", "push", "-q")
if pu.returncode: errs.append("push: " + pu.stderr[-300:])
print(json.dumps({"state": st, "events": ev, "errors": errs, "line": line}))
