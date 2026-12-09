import requests, pandas as pd, numpy as np, pytz, time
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
                    bb, ba = float(t.get("bidPx") or p), float(t.get("askPx") or p)
                    bsz, asz = float(t.get("bidSz") or 1), float(t.get("askSz") or 1)
                    okx[base] = {"price": p, "vol": float(t.get("volCcy24h") or 0) * p, "pct": abs((p - op) / op) * 100.0 if op > 0 else 1.0, "bb": bb, "ba": ba, "obi": bsz / max(asz, 1e-9)}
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
        mbar = {"1m": "Min1", "5m": "Min5", "15m": "Min15", "1H": "Min60"}.get(bar, "Min5")
        r = requests.get(f"{MEXC_API}/kline/{base}_USDT", params={"interval": mbar}, headers=HEADERS, timeout=4).json().get("data", {})
        return pd.DataFrame({"open": r.get("open", [])[-limit:], "high": r.get("high", [])[-limit:], "low": r.get("low", [])[-limit:], "close": r.get("close", [])[-limit:], "volume": r.get("vol", [])[-limit:]}, dtype=float)
    except Exception:
        return pd.DataFrame()
def get_btc_regime():
    try:
        btc15 = fetch_candles("BTC", "15m", 40)
        bp, be20 = last_val(btc15["close"]), last_val(btc15["close"].ewm(span=20).mean())
        chg_2h = (bp - float(btc15["close"].iloc[-8])) / float(btc15["close"].iloc[-8])
        allow_l = (bp >= be20 * 0.9985) and (chg_2h > -0.006)
        allow_s = (bp <= be20 * 1.0015) and (chg_2h < 0.006)
        return allow_l, allow_s
    except Exception:
        return True, True

def _eval_trend_scalp(c, bn_px, mexc, okx, allow_l, allow_s):
    try:
        time.sleep(0.04)
        df1, df5, df15, df1h = fetch_candles(c["base"], "1m", 25), fetch_candles(c["base"], "5m", 60), fetch_candles(c["base"], "15m", 100), fetch_candles(c["base"], "1H", 30)
        if len(df1) < 20 or len(df5) < 40 or len(df15) < 96 or len(df1h) < 25: return None
        okx_p, open1, high1, low1 = last_val(df1["close"]), last_val(df1["open"]), last_val(df1["high"]), last_val(df1["low"])
        open5, high5, low5 = last_val(df5["open"]), last_val(df5["high"]), last_val(df5["low"])
        open1h = last_val(df1h["open"])

        od = okx.get(c["base"], {})
        bb, ba, obi = od.get("bb", okx_p), od.get("ba", okx_p), od.get("obi", 1.0)
        mexc_p = mexc.get(c["base"], {}).get("price", 0.0)
        price = bn_px.get(c["sym"]) or (mexc_p if mexc_p > 0 else okx_p)
        if price <= 0: return None

        cvd = float(((df1["close"] - df1["open"]).apply(np.sign) * df1["volume"]).tail(5).sum())

        max_jump = float(((df1["high"].tail(8) - df1["low"].tail(8)) / df1["low"].tail(8)).max())
        if max_jump > 0.0085 or ((ba - bb) / max(okx_p, 1e-9)) > 0.0004: return None
        tr5 = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
        atr_pct = (last_val(tr5.rolling(14).mean()) / price) * 100.0
        g1_vol = 0.22 <= atr_pct <= 1.05

        tp5 = (df5["high"] + df5["low"] + df5["close"]) / 3.0
        vwap = float((tp5 * df5["volume"]).tail(36).sum() / max(df5["volume"].tail(36).sum(), 1e-9))
        e9_5, e21_5 = last_val(df5["close"].ewm(span=9).mean()), last_val(df5["close"].ewm(span=21).mean())
        e20_15 = df15["close"].ewm(span=20).mean()
        e20_val, rsi5 = last_val(e20_15), calc_rsi(df5["close"], 14)

        g2_l = allow_l and (price > open1h) and (price > vwap) and (price > e9_5 > e21_5) and (price > e20_val) and (45.0 <= rsi5 <= 65.0) and ((price - e20_val)/e20_val <= 0.0055)
        g2_s = allow_s and (price < open1h) and (price < vwap) and (price < e9_5 < e21_5) and (price < e20_val) and (35.0 <= rsi5 <= 55.0) and ((e20_val - price)/e20_val <= 0.0055)

        rng1, move_5m = max(high1 - low1, 1e-9), (price - open5) / open5
        brk_l = (price > float(df1["high"].iloc[-6:-1].max())) and ((price - open1)/rng1 >= 0.45)
        brk_s = (price < float(df1["low"].iloc[-6:-1].min())) and ((open1 - price)/rng1 >= 0.45)
        pb_l = (min(low1, float(df1["low"].iloc[-2])) <= e9_5 * 1.0012) and (price > e9_5) and (price > open1) and (okx_p > open1)
        pb_s = (max(high1, float(df1["high"].iloc[-2])) >= e9_5 * 0.9988) and (price < e9_5) and (price < open1) and (okx_p < open1)
        g3_l = (brk_l or pb_l) and (0.0004 <= move_5m <= 0.0042)
        g3_s = (brk_s or pb_s) and (-0.0042 <= move_5m <= -0.0004)

        v1_now, v1_avg = float(df1["volume"].iloc[-2:].mean()), float(df1["volume"].iloc[-18:-2].mean())
        vol_x = v1_now / max(v1_avg, 1e-9)
        room_hi = ((float(df15["high"].tail(96).max()) - price) / price) * 100.0
        room_lo = ((price - float(df15["low"].tail(96).min())) / max(float(df15["low"].tail(96).min()), 1e-9)) * 100.0
        g4_l = (vol_x >= 1.25) and (cvd > 0) and (room_hi >= 0.85)
        g4_s = (vol_x >= 1.25) and (cvd < 0) and (room_lo >= 0.85)

        lh, sh = sum([g1_vol, g2_l, g3_l, g4_l]), sum([g1_vol, g2_s, g3_s, g4_s])
        direction = "LONG" if lh >= sh else "SHORT"
        hits = lh if direction == "LONG" else sh
        safe_ok = (hits == 4)
        mode_tag = ("BREAKOUT" if (brk_l or brk_s) else "EMA9-BOUNCE") if safe_ok else f"Core:{hits}/4"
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
    cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:40]
    if not cands: return pd.DataFrame(), None, 0, "No liquid pairs found"

    allow_l, allow_s = get_btc_regime()
    src = "+".join([k for k, v in [("BN", bn_px), ("MEXC", mexc), ("OKX", okx)] if v]) or "Live"
    with ThreadPoolExecutor(max_workers=8) as ex:
        rows = [res for res in ex.map(lambda c: _eval_trend_scalp(c, bn_px, mexc, okx, allow_l, allow_s), cands) if res is not None]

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
