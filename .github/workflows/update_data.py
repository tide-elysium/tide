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
