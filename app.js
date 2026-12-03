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
    var sign = n < 0 ? "\u2212" : "";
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
      if (pnl) { pnl.textContent = "\u2014"; pnl.className = "pnl-val mute"; }
      if (sub) sub.textContent = "Starts after the first deposit. Deposits don\u2019t count as profit.";
      if (meter) {
        meter.className = "meter inactive";
        meter.setAttribute("aria-label", "Stop-loss meter, inactive until funded");
      }
      if (fill) fill.style.width = "0";
      if (tick) tick.style.left = (100 - pausePct) + "%";
      if (left) left.textContent = "Inactive until funded";
      if (right) right.textContent = "\u221230% pause";
    } else {
      var diff = bal - deposited;
      var sign = diff > 0 ? "+" : "";
      if (pnl) {
        pnl.textContent = sign + money(diff);
        if (diff > 0.005) pnl.className = "pnl-val up";
        else if (diff < -0.005) pnl.className = "pnl-val dn";
        else pnl.className = "pnl-val mute";
      }
      if (sub) sub.textContent = "Vs " + money(deposited) + " deposited. Deposits don\u2019t count as profit.";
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
