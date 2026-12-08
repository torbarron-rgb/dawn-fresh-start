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
    var sign = n < 0 ? "\u2212" : "";
    return sign + "$" + Math.abs(n).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  }

  function fmtChg(n) {
    var sign = n > 0 ? "+" : (n < 0 ? "\u2212" : "");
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

  function costTxt(n) {
    var txt = n.toFixed(3);
    if (txt.charAt(txt.length - 1) === "0") txt = txt.slice(0, -1);
    return "$" + txt;
  }

  function coinCost(state, c) {
    var costs = state.cost_by_mint || {};
    var toks = state.tokens_by_mint || {};
    var cost = Number(costs[c.mint]);
    var bookTok = Number(toks[c.mint]);
    if (!isFinite(cost) || cost <= 0 || !isFinite(bookTok) || bookTok <= 0) return null;
    var held = Number(c.amount);
    var frac = isFinite(held) && held > 0 ? Math.min(1, held / bookTok) : 1;
    return cost * frac;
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
      p.textContent = holdings.empty || state.coins_empty || "No coins yet.";
      list.appendChild(p);
      return;
    }
    coins.forEach(function (c) {
      var a = document.createElement("a");
      a.className = "hold-card";
      a.href = c.url || ("https://dexscreener.com/solana/" + c.mint);
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      if (c.icon) {
        var img = document.createElement("img");
        img.className = "hold-icon";
        img.alt = "";
        img.src = c.icon;
        img.addEventListener("error", function () { img.remove(); });
        a.appendChild(img);
      } else {
        var letter = document.createElement("span");
        letter.className = "hold-icon letter";
        letter.textContent = ((c.symbol || "?").charAt(0) || "?").toUpperCase();
        a.appendChild(letter);
      }
      var mid = document.createElement("div");
      mid.className = "hold-mid";
      var sym = document.createElement("div");
      sym.className = "hold-sym";
      sym.textContent = c.symbol || "Token";
      mid.appendChild(sym);
      if (c.name && String(c.name).toLowerCase() !== String(c.symbol || "").toLowerCase()) {
        var nm = document.createElement("p");
        nm.className = "hold-name";
        nm.textContent = c.name;
        mid.appendChild(nm);
      }
      a.appendChild(mid);

      var right = document.createElement("div");
      right.className = "hold-right";
      var usdEl = document.createElement("div");
      usdEl.className = "hold-usd";
      var usd = Number(c.usd) || 0;
      usdEl.textContent = money(usd);
      right.appendChild(usdEl);
      var cost = coinCost(state, c);
      if (cost != null) {
        var costP = document.createElement("p");
        costP.className = "hold-cost";
        costP.appendChild(document.createTextNode("Cost "));
        var b = document.createElement("b");
        b.textContent = costTxt(cost);
        costP.appendChild(b);
        right.appendChild(costP);
        var diff = usd - cost;
        var pl = document.createElement("p");
        pl.className = "hold-pl" + (diff > 0.005 ? " up" : (diff < -0.005 ? " dn" : ""));
        pl.textContent = signedMoney(diff) + " (" + signedPct(diff / cost * 100) + ")";
        right.appendChild(pl);
      } else {
        var nc = document.createElement("p");
        nc.className = "hold-cost";
        nc.textContent = "Cost not recorded";
        right.appendChild(nc);
      }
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
    return (n > 0 ? "+" : "\u2212") + "$" + Math.abs(n).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  }

  function signedPct(n) {
    if (Math.abs(n) < 0.05) return "0.0%";
    return (n > 0 ? "+" : "\u2212") + Math.abs(n).toFixed(1) + "%";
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
      if (pnl) { pnl.textContent = "\u2014"; pnl.className = "pnl-val mute"; }
      if (sub) sub.textContent = "Starts after the first deposit. Deposits don\u2019t count as profit.";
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
    if (sub) sub.textContent = "Vs " + money(deposited) + " deposited. Deposits don\u2019t count as profit.";
    var heroBadge = $("hero-badge");
    var heroProfit = $("hero-profit");
    var heroPct = $("hero-profit-pct");
    var heroCash = $("hero-cash");
    var heroCoins = $("hero-coins");
    if (heroProfit) heroProfit.textContent = signedMoney(diff);
    if (heroPct) heroPct.textContent = signedPct(pct);
    if (heroBadge) heroBadge.className = "profit-badge " + (diff > 0.005 ? "up" : (diff < -0.005 ? "dn" : "flat"));
    if (heroCash) heroCash.textContent = money(cashBal);
    if (heroCoins) heroCoins.textContent = money(coins);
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

    if (total) total.textContent = money(bal + coinsUsd(state));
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
      if (right) right.textContent = "\u221230% pause";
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
            row.symbol = (meta && meta.symbol) || (row.mint.slice(0, 4) + "\u2026");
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
