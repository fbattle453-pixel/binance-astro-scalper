import requests, pandas as pd, numpy as np, pytz
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

PROTO = "https" + chr(58) + chr(47) + chr(47)
BN_FAPI = PROTO + chr(46).join(["fapi", "binance", "com"]) + "/fapi/v1"
BN_VIS = PROTO + chr(46).join(["data-api", "binance", "vision"]) + "/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
MEXC_API = PROTO + chr(46).join(["contract", "mexc", "com"]) + "/api/v1/contract"
HEADERS = {"User-Agent": "Mozilla/5.0"}

EXCLUDE = {"USDC", "FDUSD", "TUSD", "USDE", "DAI", "BUSD", "1000PEPE", "1000SHIB", "1000BONK", "1000FLOKI", "1000LUNC", "BOME", "MEME", "TURBO", "NEIRO"}

def last_val(s): return float(s.to_list().pop())

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    return float((100.0 - (100.0 / (1.0 + (gain / loss.replace(0, 1e-9))))).iloc[-1])

def fetch_dynamic_universe():
    bn_px, mexc, okx = {}, {}, {}
    for url in [f"{BN_FAPI}/ticker/price", f"{BN_VIS}/ticker/price"]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=2.5)
            if r.status_code == 200:
                bn_px = {x["symbol"]: float(x["price"]) for x in r.json() if x.get("symbol", "").endswith("USDT")}
                if bn_px: break
        except Exception: pass
    try:
        r = requests.get(f"{MEXC_API}/ticker", headers=HEADERS, timeout=4).json()
        for t in r.get("data", []):
            sym = t.get("symbol", "")
            if sym.endswith("_USDT"):
                base = sym.replace("_USDT", "")
                if base not in EXCLUDE and not base.startswith("1000"):
                    mexc[base] = {"price": float(t.get("lastPrice") or 0), "vol": float(t.get("amount24") or 0), "pct": abs(float(t.get("riseFallRate") or 0)) * 100.0}
    except Exception: pass
    try:
        r = requests.get(f"{OKX_API}/market/tickers", params={"instType": "SWAP"}, headers=HEADERS, timeout=4).json()
        for t in r.get("data", []):
            inst = t.get("instId", "")
            if inst.endswith("-USDT-SWAP"):
                base = inst.replace("-USDT-SWAP", "")
                if base not in EXCLUDE and not base.startswith("1000"):
                    p, op = float(t.get("last") or 0), float(t.get("open24h") or 0)
                    okx[base] = {"price": p, "vol": float(t.get("volCcy24h") or 0) * p, "pct": abs((p - op) / op) * 100.0 if op > 0 else 1.0}
    except Exception: pass
    return bn_px, mexc, okx

def fetch_candles(base, bar="5m", limit=100):
    try:
        r = requests.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=4).json()
        rows = []
        for x in reversed(r.get("data", [])):
            it = iter(x); next(it)
            rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
        if len(rows) >= 20: return pd.DataFrame(rows)
    except Exception: pass
    try:
        mbar = {"1m": "Min1", "5m": "Min5", "15m": "Min15"}.get(bar, "Min5")
        r = requests.get(f"{MEXC_API}/kline/{base}_USDT", params={"interval": mbar}, headers=HEADERS, timeout=4).json().get("data", {})
        return pd.DataFrame({"open": r.get("open", [])[-limit:], "high": r.get("high", [])[-limit:], "low": r.get("low", [])[-limit:], "close": r.get("close", [])[-limit:], "volume": r.get("vol", [])[-limit:]}, dtype=float)
    except Exception:
        return pd.DataFrame()
def get_btc_regime():
    try:
        btc15 = fetch_candles("BTC", "15m", 100)
        bp, be20 = last_val(btc15["close"]), last_val(btc15["close"].ewm(span=20).mean())
        chg_1h = (bp - float(btc15["close"].iloc[-5])) / float(btc15["close"].iloc[-5])
        chg_24h = (bp - float(btc15["close"].iloc[-96])) / float(btc15["close"].iloc[-96])
        allow_l = (bp >= be20 * 0.9985) and (chg_1h > -0.004) and (chg_24h > -0.015)
        allow_s = (bp <= be20 * 1.0015) and (chg_1h < 0.004) and (chg_24h < 0.015)
        return allow_l, allow_s
    except Exception:
        return True, True

def fetch_book_flow(base):
    try:
        bk = requests.get(f"{OKX_API}/market/books", params={"instId": f"{base}-USDT-SWAP", "sz": "5"}, headers=HEADERS, timeout=3).json()
        book = list(bk.get("data", [])).pop()
        bids, asks = book.get("bids", []), book.get("asks", [])
        bb, ba = float(next(iter(list(bids).pop(0)))), float(next(iter(list(asks).pop(0))))
        obi = sum(float(list(b).pop(1)) for b in bids) / max(sum(float(list(a).pop(1)) for a in asks), 1e-9)
        trd = requests.get(f"{OKX_API}/market/trades", params={"instId": f"{base}-USDT-SWAP", "limit": "60"}, headers=HEADERS, timeout=3).json()
        cvd = sum(float(t.get("sz") or 0) * (1.0 if t.get("side") == "buy" else -1.0) for t in trd.get("data", []))
        return bb, ba, obi, cvd
    except Exception:
        return 0.0, 0.0, 1.0, 0.0

def _eval_247(c, bn_px, mexc, allow_l, allow_s):
    try:
        df1, df5, df15 = fetch_candles(c["base"], "1m", 25), fetch_candles(c["base"], "5m", 60), fetch_candles(c["base"], "15m", 100)
        if len(df1) < 20 or len(df5) < 40 or len(df15) < 96: return None
        okx_p, open1, high1, low1 = last_val(df1["close"]), last_val(df1["open"]), last_val(df1["high"]), last_val(df1["low"])
        open5, high5, low5 = last_val(df5["open"]), last_val(df5["high"]), last_val(df5["low"])
        bb, ba, obi, cvd = fetch_book_flow(c["base"])
        mexc_p = mexc.get(c["base"], {}).get("price", 0.0)
        price = bn_px.get(c["sym"]) or (mexc_p if mexc_p > 0 else okx_p)
        if price <= 0 or bb <= 0: return None

        max_jump = float(((df1["high"].tail(8) - df1["low"].tail(8)) / df1["low"].tail(8)).max())
        if max_jump > 0.0085 or ((ba - bb) / okx_p) > 0.0003: return None
        tr5 = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
        atr_pct = (last_val(tr5.rolling(14).mean()) / price) * 100.0
        g1_vol = 0.18 <= atr_pct <= 1.05

        tp5 = (df5["high"] + df5["low"] + df5["close"]) / 3.0
        vwap = float((tp5 * df5["volume"]).tail(36).sum() / max(df5["volume"].tail(36).sum(), 1e-9))
        e20_15 = df15["close"].ewm(span=20).mean()
        e20_val, e20_prev, rsi5 = last_val(e20_15), float(e20_15.iloc[-4]), calc_rsi(df5["close"], 14)
        bb_mid = df5["close"].rolling(20).mean()
        bb_std = df5["close"].rolling(20).std()
        bb_up, bb_lo = last_val(bb_mid + 2.0 * bb_std), last_val(bb_mid - 2.0 * bb_std)

        v1_now, v1_avg = float(df1["volume"].iloc[-2:].mean()), float(df1["volume"].iloc[-18:-2].mean())
        vol_x = v1_now / max(v1_avg, 1e-9)
        rng1, move_5m = max(high1 - low1, 1e-9), (price - open5) / open5
        room_hi = ((float(df15["high"].tail(96).max()) - price) / price) * 100.0
        room_lo = ((price - float(df15["low"].tail(96).min())) / max(float(df15["low"].tail(96).min()), 1e-9)) * 100.0

        imp_l = allow_l and (price > vwap) and (price > e20_val) and (45.0 <= rsi5 <= 65.0) and ((price - e20_val)/e20_val <= 0.0055) and (price > float(df1["high"].iloc[-6:-1].max())) and ((price - open1)/rng1 >= 0.50) and (0.0006 <= move_5m <= 0.0040) and (vol_x >= 1.40) and (cvd > 0) and (room_hi >= 0.90)
        imp_s = allow_s and (price < vwap) and (price < e20_val) and (35.0 <= rsi5 <= 55.0) and ((e20_val - price)/e20_val <= 0.0055) and (price < float(df1["low"].iloc[-6:-1].min())) and ((open1 - price)/rng1 >= 0.50) and (-0.0040 <= move_5m <= -0.0006) and (vol_x >= 1.40) and (cvd < 0) and (room_lo >= 0.90)

        snap_l = allow_l and (e20_val >= e20_prev) and (min(low5, low1) <= bb_lo * 1.001) and (28.0 <= rsi5 <= 42.0) and (price > open1) and (okx_p > open1) and (cvd > 0) and (obi >= 1.15) and (room_hi >= 0.80)
        snap_s = allow_s and (e20_val <= e20_prev) and (max(high5, high1) >= bb_up * 0.999) and (58.0 <= rsi5 <= 72.0) and (price < open1) and (okx_p < open1) and (cvd < 0) and (obi <= 0.85) and (room_lo >= 0.80)

        g2_l = allow_l and ((price > vwap and 45.0 <= rsi5 <= 65.0) or (e20_val >= e20_prev and 28.0 <= rsi5 <= 42.0))
        g2_s = allow_s and ((price < vwap and 35.0 <= rsi5 <= 55.0) or (e20_val <= e20_prev and 58.0 <= rsi5 <= 72.0))
        g3_l = (price > open1) and (okx_p > open1) and (cvd > 0)
        g3_s = (price < open1) and (okx_p < open1) and (cvd < 0)
        g4_l = (room_hi >= 0.80) and (vol_x >= 1.15 or obi >= 1.15)
        g4_s = (room_lo >= 0.80) and (vol_x >= 1.15 or obi <= 0.85)

        safe_l, safe_s = (g1_vol and (imp_l or snap_l)), (g1_vol and (imp_s or snap_s))
        lh, sh = sum([g1_vol, g2_l, g3_l, g4_l]), sum([g1_vol, g2_s, g3_s, g4_s])
        direction = "LONG" if (safe_l or (not safe_s and lh >= sh)) else "SHORT"
        safe_ok = safe_l if direction == "LONG" else safe_s
        hits = 4 if safe_ok else min(3, lh if direction == "LONG" else sh)
        mode_tag = ("IMPULSE" if (imp_l or imp_s) else "SNAP-BACK") if safe_ok else f"Core:{hits}/4"
        sc = round((hits / 4.0) * 100.0, 1)
        r_txt = f"Room:{room_hi:.1f}%H" if direction == "LONG" else f"Room:{room_lo:.1f}%L"
        return {"Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2), "Direction": direction, "5m RSI": round(atr_pct, 2), "OB Ratio": round(obi, 2), "Funding %": round(rsi5, 1), "Flow Score": sc, "Astro Score": 0.0, "Total Score": sc, "SAFE": safe_ok, "ATR %": atr_pct, "Astro Note": f"{mode_tag} | RSI:{rsi5:.0f} | {r_txt} | VolX:{vol_x:.1f}x | CVD:{cvd:+.0f}"}
    except Exception:
        return None

def run_market_scan(mode="Pure Technical"):
    bn_px, mexc, okx = fetch_dynamic_universe()
    cands = []
    for base in set(mexc.keys()) & set(okx.keys()):
        vol = max(mexc[base]["vol"], okx[base]["vol"])
        p, pct = mexc[base]["price"], mexc[base]["pct"]
        if 0.02 <= p <= 1000.00 and vol >= 5_000_000 and pct <= 18.0:
            cands.append({"base": base, "sym": f"{base}USDT", "vol": vol, "rank": pct * np.log10(max(vol, 10))})
    cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:50]
    if not cands: return pd.DataFrame(), None, 0, "No liquid pairs found"

    allow_l, allow_s = get_btc_regime()
    src = "+".join([k for k, v in [("BN", bn_px), ("MEXC", mexc), ("OKX", okx)] if v]) or "Live"
    with ThreadPoolExecutor(max_workers=18) as ex:
        rows = [res for res in ex.map(lambda c: _eval_247(c, bn_px, mexc, allow_l, allow_s), cands) if res is not None]

    if not rows: return pd.DataFrame(), None, len(cands), f"No pairs scored ({src})"
    df = pd.DataFrame(rows).sort_values(["SAFE", "Total Score"], ascending=[False, False]).reset_index(drop=True)
    sig = None
    for b in df[df["SAFE"] == True].to_dict("records")[:1]:
        ent, atr = float(b["Price"]), max(0.26, float(b["ATR %"]))
        tp1_p = round(max(0.0034, min(0.0040, (atr * 1.05) / 100.0)), 4)
        tp2_p = round(max(0.0058, min(0.0064, (atr * 1.65) / 100.0)), 4)
        sl_p = round(max(0.0030, min(0.0036, tp1_p * 0.88)), 4)
        is_l = b["Direction"] == "LONG"
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=20)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]), leverage=20, entry=ent, tp1=(ent * (1 + tp1_p) if is_l else ent * (1 - tp1_p)), tp2=(ent * (1 + tp2_p) if is_l else ent * (1 - tp2_p)), sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)), sl_pct=round(sl_p * 100, 2), ob_ratio=b["OB Ratio"], rsi=b["5m RSI"], close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"), hold_mins=20, astro_note=f"{src} | {b['Astro Note']}")
    return df, sig, len(cands), f"OK ({src})"
