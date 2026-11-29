#!/usr/bin/env python3
"""Tide radar data job.

Reads funding from Hyperliquid and Binance, writes radar.json (current gaps) and
history.json (every signal and how its gap evolved after 1h, 6h and 24h) into the
folder given as first argument. Standard library only, no API keys.
Run by GitHub Actions every 5 minutes.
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
MIN_APR = 60.0       # % per year, same rule as the Telegram bot
COST = 0.20          # % round trip, assumed
MAX_BE_H = 48.0
MIN_OI = 10_000_000
HORIZONS = (1, 6, 24)
KEEP = 300


def http_json(url, payload=None, timeout=20):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fetch_hl():
    meta, ctxs = http_json(HL_URL, {"type": "metaAndAssetCtxs"})
    out = {}
    for asset, ctx in zip(meta["universe"], ctxs):
        if asset.get("isDelisted"):
            continue
        try:
            mark = float(ctx["markPx"])
            out[asset["name"]] = {"funding": float(ctx["funding"]) * 100,
                                  "oi_usd": float(ctx["openInterest"]) * mark}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def fetch_binance():
    rates = http_json(BN_URL + "/premiumIndex")
    try:
        iv = {i["symbol"]: float(i["fundingIntervalHours"]) for i in http_json(BN_URL + "/fundingInfo")}
    except Exception:
        iv = {}
    out = {}
    for r in rates:
        sym = r.get("symbol", "")
        if sym.endswith("USDT"):
            try:
                out[sym] = float(r["lastFundingRate"]) * 100 / iv.get(sym, 8.0)
            except (KeyError, TypeError, ValueError):
                pass
    return out


def binance_symbol(coin, bn):
    for cand in (coin + "USDT", "1000" + coin[1:] + "USDT" if coin.startswith("k") else None):
        if cand and cand in bn:
            return cand
    return None


def build_rows(hl, bn):
    rows = {}
    for coin, m in hl.items():
        if m["oi_usd"] < MIN_OI:
            continue
        sym = binance_symbol(coin, bn)
        if not sym:
            continue
        gap = m["funding"] - bn[sym]
        apr = abs(gap) * H_YEAR
        be = COST / abs(gap) if gap else None
        rows[coin] = {"coin": coin, "hl": round(m["funding"], 5), "bn": round(bn[sym], 5),
                      "gap": round(gap, 5), "apr": round(apr, 1),
                      "be": None if be is None else round(be, 1),
                      "oi": round(m["oi_usd"]),
                      "signal": bool(be is not None and apr >= MIN_APR and be <= MAX_BE_H)}
    return rows


def update_history(history, rows, now):
    sigs = history.setdefault("signals", [])
    # follow up open signals
    for s in sigs:
        age_h = (now - s["start"]) / 3600
        sign = 1 if s["side"] == "short_hl" else -1
        for h in HORIZONS:
            key = "%dh" % h
            if s["checks"].get(key) is None and age_h >= h:
                r = rows.get(s["coin"])
                s["checks"][key] = round(sign * r["gap"] * H_YEAR, 1) if r else 0.0
    # open new signals
    for coin, r in rows.items():
        if not r["signal"]:
            continue
        side = "short_hl" if r["gap"] > 0 else "long_hl"
        recent = any(s["coin"] == coin and s["side"] == side and now - s["start"] < 24 * 3600 for s in sigs)
        if not recent:
            sigs.append({"start": int(now), "coin": coin, "side": side, "apr0": r["apr"],
                         "checks": {"%dh" % h: None for h in HORIZONS}})
    history["signals"] = sigs[-KEEP:]
    return history


def write(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "out"
    os.makedirs(out, exist_ok=True)
    now = time.time()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    try:
        rows = build_rows(fetch_hl(), fetch_binance())
    except urllib.error.HTTPError as e:
        write(os.path.join(out, "radar.json"),
              {"updated": stamp, "error": "HTTP %s from %s" % (e.code, e.url.split("/")[2]), "rows": []})
        print("HTTP error", e.code, e.url.split("/")[2])
        return
    hist_path = os.path.join(out, "history.json")
    try:
        history = json.load(open(hist_path))
    except Exception:
        history = {"signals": []}
    history = update_history(history, rows, now)
    ranked = sorted(rows.values(), key=lambda r: r["apr"], reverse=True)[:40]
    write(os.path.join(out, "radar.json"), {"updated": stamp, "min_apr": MIN_APR, "cost": COST,
                                           "max_be": MAX_BE_H, "rows": ranked})
    write(hist_path, history)
    print("ok: %d markets, %d signals now, %d tracked" % (
        len(rows), sum(r["signal"] for r in rows.values()), len(history["signals"])))


if __name__ == "__main__":
    main()
