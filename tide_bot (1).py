#!/usr/bin/env python3
"""Tide carry alert bot.

Compares hourly funding on Hyperliquid with Binance USDT perpetuals and posts to
Telegram only when the gap is large enough to beat trading costs within a short
time (a funding carry / arbitrage setup). Standard library only, no API keys.

Settings (environment variables)
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID  required to send; without them it prints (dry run)
  MIN_NET_APR_PCT       minimum gap, % per year (default 60)
  COST_ROUND_TRIP_PCT   assumed cost to open and close both legs (default 0.20)
  MAX_BREAKEVEN_HOURS   alert only if costs are earned back within this many hours (default 48)
  MIN_OPEN_INTEREST_USD ignore small Hyperliquid markets (default 10000000)
  CONFIRM_CHECKS        gap must hold for this many checks in a row (default 2)
  COOLDOWN_HOURS        wait before alerting the same market and direction again (default 6)
  POLL_SECONDS          seconds between checks (default 120)
  MAX_ALERTS_PER_CYCLE  cap on messages per check (default 3)
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

HL_URL = "https://api.hyperliquid.xyz/info"
BN_URL = "https://fapi.binance.com/fapi/v1"
H_YEAR = 8760

TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
MIN_APR = float(os.environ.get("MIN_NET_APR_PCT", "60"))
COST = float(os.environ.get("COST_ROUND_TRIP_PCT", "0.20"))
MAX_BE_H = float(os.environ.get("MAX_BREAKEVEN_HOURS", "48"))
MIN_OI = float(os.environ.get("MIN_OPEN_INTEREST_USD", "10000000"))
CONFIRM = int(os.environ.get("CONFIRM_CHECKS", "2"))
COOLDOWN_S = float(os.environ.get("COOLDOWN_HOURS", "6")) * 3600
POLL_S = int(os.environ.get("POLL_SECONDS", "120"))
MAX_PER_CYCLE = int(os.environ.get("MAX_ALERTS_PER_CYCLE", "3"))


def http_json(url, payload=None, timeout=15):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fetch_hl():
    """Hyperliquid perps: coin -> funding (% per hour), mark price, open interest in USD."""
    meta, ctxs = http_json(HL_URL, {"type": "metaAndAssetCtxs"})
    out = {}
    for asset, ctx in zip(meta["universe"], ctxs):
        if asset.get("isDelisted"):
            continue
        try:
            mark = float(ctx["markPx"])
            out[asset["name"]] = {
                "funding": float(ctx["funding"]) * 100,
                "mark": mark,
                "oi_usd": float(ctx["openInterest"]) * mark,
            }
        except (KeyError, TypeError, ValueError):
            continue
    return out


def fetch_binance():
    """Binance USDT perps: symbol -> funding converted to % per hour."""
    rates = http_json(BN_URL + "/premiumIndex")
    try:
        intervals = {i["symbol"]: float(i["fundingIntervalHours"]) for i in http_json(BN_URL + "/fundingInfo")}
    except Exception:
        intervals = {}
    out = {}
    for r in rates:
        sym = r.get("symbol", "")
        if not sym.endswith("USDT"):
            continue
        try:
            out[sym] = float(r["lastFundingRate"]) * 100 / intervals.get(sym, 8.0)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def binance_symbol(coin, bn):
    """Match a Hyperliquid coin to a Binance symbol (kPEPE on Hyperliquid is 1000PEPE on Binance)."""
    for cand in (coin + "USDT", "1000" + coin[1:] + "USDT" if coin.startswith("k") else None):
        if cand and cand in bn:
            return cand
    return None


def find_opportunities(hl, bn):
    opps = []
    for coin, m in hl.items():
        if m["oi_usd"] < MIN_OI:
            continue
        sym = binance_symbol(coin, bn)
        if not sym:
            continue
        gap = m["funding"] - bn[sym]  # % per hour, positive: Hyperliquid longs pay more
        if gap == 0:
            continue
        apr = abs(gap) * H_YEAR
        breakeven = COST / abs(gap)
        if apr < MIN_APR or breakeven > MAX_BE_H:
            continue
        opps.append({"coin": coin, "gap": gap, "apr": apr, "be": breakeven,
                     "hl": m["funding"], "bn": bn[sym], "oi": m["oi_usd"], "mark": m["mark"]})
    opps.sort(key=lambda o: o["apr"], reverse=True)
    return opps


def fmt_usd(x):
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if x >= div:
            return "$%.1f%s" % (x / div, unit)
    return "$%.0f" % x


def build_message(o):
    if o["gap"] > 0:
        trade = "Short %s on Hyperliquid, long %s on Binance." % (o["coin"], o["coin"])
    else:
        trade = "Long %s on Hyperliquid, short %s on Binance." % (o["coin"], o["coin"])
    return (
        "Tide carry: %s\n"
        "Hyperliquid %+.4f%%/h, Binance %+.4f%%/h (same hourly basis).\n"
        "Gap %.4f%%/h, about %.0f%% a year.\n"
        "Setup that collects the gap: %s\n"
        "Costs (assumed %.2f%% round trip) are earned back in about %.1f hours.\n"
        "Hyperliquid open interest %s.\n"
        "Risks: funding changes every hour, two margin accounts, price gap between venues, "
        "liquidation on either leg. Not financial advice."
        % (o["coin"], o["hl"], o["bn"], abs(o["gap"]), o["apr"], trade, COST, o["be"], fmt_usd(o["oi"]))
    )


def select_alerts(opps, state, now):
    """state: {'streak': {key: n}, 'sent': {key: t}}. Returns messages to send."""
    keys_now = set()
    out = []
    for o in opps:
        key = (o["coin"], o["gap"] > 0)
        keys_now.add(key)
        state["streak"][key] = state["streak"].get(key, 0) + 1
        if state["streak"][key] < CONFIRM:
            continue
        if key in state["sent"] and now - state["sent"][key] < COOLDOWN_S:
            continue
        if len(out) < MAX_PER_CYCLE:
            state["sent"][key] = now
            out.append(build_message(o))
    for key in list(state["streak"]):
        if key not in keys_now:
            del state["streak"][key]
    return out


def send(text):
    if not TG_TOKEN or not TG_CHAT:
        print("[dry run, no Telegram settings]\n" + text + "\n")
        return
    http_json("https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN,
              {"chat_id": TG_CHAT, "text": text, "disable_web_page_preview": True})


def check_once(state):
    hl, bn = fetch_hl(), fetch_binance()
    opps = find_opportunities(hl, bn)
    print("checked %d Hyperliquid and %d Binance markets, %d above threshold" % (len(hl), len(bn), len(opps)))
    for text in select_alerts(opps, state, time.time()):
        send(text)


def main():
    if "--test" in sys.argv:
        send("Tide bot test: the connection works.")
        return
    state = {"streak": {}, "sent": {}}
    print("Tide carry bot running. Min %.0f%%/yr, break-even within %.0fh, check every %ds."
          % (MIN_APR, MAX_BE_H, POLL_S))
    while True:
        try:
            check_once(state)
        except urllib.error.HTTPError as e:
            print("HTTP error %s from %s, will retry" % (e.code, e.url.split("?")[0].split("/")[2]))
        except Exception as e:
            print("Error, will retry:", type(e).__name__)
        if "--once" in sys.argv:
            return
        time.sleep(POLL_S)


if __name__ == "__main__":
    main()
