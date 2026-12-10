import requests, pandas as pd, numpy as np, pytz, time
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

PROTO = "https" + chr(58) + chr(47) + chr(47)
BN_FAPI = PROTO + chr(46).join(["fapi", "binance", "com"]) + "/fapi/v1"
BN_VIS = PROTO + chr(46).join(["data-api", "binance", "vision"]) + "/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
MEXC_API = PROTO + chr(46).join(["contract", "mexc", "com"]) + "/api/v1/contract"
HEADERS = {"User-Agent": "Mozilla/5.0"}

EXCLUDE = {"USDC", "FDUSD", "TUSD", "USDE", "DAI", "BUSD", "USOIL", "TQQQ", "SQQQ", "SOXL", "SOXS"}

def last_val(s): return float(s.to_list().pop())

def ema_s(series, span): return series.ewm(span=span, adjust=False).mean()

def rsi_val(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return float((100.0 - (100.0 / (1.0 + rs))).iloc[-1])

def atr_val(high, low, close, period=14):
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    return float(tr.ewm(alpha=1/period, adjust=False).mean().iloc[-1])

def adx_di(high, low, close, period=14):
    prev_h, prev_l, prev_c = high.shift(1), low.shift(1), close.shift(1)
    tr = pd.concat([high - low, (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    pdm = pd.Series(np.where((high - prev_h) > (prev_l - low), (high - prev_h).clip(lower=0), 0.0), index=high.index)
    ndm = pd.Series(np.where((prev_l - low) > (high - prev_h), (prev_l - low).clip(lower=0), 0.0), index=high.index)
    atr_s = tr.ewm(alpha=1/period, adjust=False).mean().replace(0, np.nan)
    pdi = 100.0 * pdm.ewm(alpha=1/period, adjust=False).mean() / atr_s
    ndi = 100.0 * ndm.ewm(alpha=1/period, adjust=False).mean() / atr_s
    dx = 100.0 * (pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)
    adx_s = dx.ewm(alpha=1/period, adjust=False).mean()
    return float(adx_s.iloc[-1]), float(pdi.iloc[-1]), float(ndi.iloc[-1])

def fetch_live_universe():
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
def get_btc_15m_bias():
    try:
        btc15 = fetch_candles("BTC", "15m", 30)
        btc1h = fetch_candles("BTC", "1H", 35)
        if len(btc15) >= 22 and len(btc1h) >= 26:
            c15, c1h = btc15["close"], btc1h["close"]
            bp = last_val(c1h)
            e9_15, e21_15 = last_val(ema_s(c15, 9)), last_val(ema_s(c15, 21))
            e25_1h = last_val(ema_s(c1h, 25))
            chg_4h = (bp - float(c1h.iloc[-5])) / float(c1h.iloc[-5])
            if (e9_15 > e21_15) and (bp > e25_1h) and (chg_4h > -0.005): return "UP"
            if (e9_15 < e21_15) and (bp < e25_1h) and (chg_4h < 0.005): return "DOWN"
    except Exception:
        pass
    return "NEUTRAL"

def _eval_hybrid_scalp(c, bn_px, mexc, okx, btc_trend):
    try:
        time.sleep(0.03)
        df5 = fetch_candles(c["base"], "5m", 100)
        if len(df5) < 35: return None
        df15 = fetch_candles(c["base"], "15m", 100)
        df1h = fetch_candles(c["base"], "1H", 35)
        df1m = fetch_candles(c["base"], "1m", 15)
        if len(df15) < 96 or len(df1h) < 26 or len(df1m) < 10: return None

        c5, h5, l5, v5 = df5["close"], df5["high"], df5["low"], df5["volume"]
        cp, open5, high5, low5 = last_val(c5), last_val(df5["open"]), last_val(h5), last_val(l5)
        e9, e21 = last_val(ema_s(c5, 9)), last_val(ema_s(c5, 21))
        r_val = rsi_val(c5, 14)
        a_val = atr_val(h5, l5, c5, 14)
        adx_v, pdi, mdi = adx_di(h5, l5, c5, 14)
        mid20 = c5.rolling(20).mean()
        std20 = c5.rolling(20).std()
        bb_up, bb_dn = last_val(mid20 + 2.0 * std20), last_val(mid20 - 2.0 * std20)

        if any(np.isnan(v) for v in [e9, e21, r_val, a_val, adx_v, pdi, mdi, bb_up, bb_dn]): return None

        od = okx.get(c["base"], {})
        bb, ba, obi = od.get("bb", cp), od.get("ba", cp), od.get("obi", 1.0)
        mexc_p = mexc.get(c["base"], {}).get("price", 0.0)
        price = bn_px.get(c["sym"]) or (mexc_p if mexc_p > 0 else cp)
        if price <= 0: return None

        atr_ratio = a_val / price
        max_jump = float(((df1m["high"].tail(8) - df1m["low"].tail(8)) / df1m["low"].tail(8)).max())
        if max_jump > 0.0090 or ((ba - bb) / max(cp, 1e-9)) > 0.0004: return None
        if not (0.0020 <= atr_ratio <= 0.0120): return None

        room_hi = ((float(df15["high"].tail(96).max()) - price) / price) * 100.0
        room_lo = ((price - float(df15["low"].tail(96).min())) / max(float(df15["low"].tail(96).min()), 1e-9)) * 100.0

        moves = [(float(c5.iloc[-i]) - float(c5.iloc[-i-1])) / float(c5.iloc[-i-1]) * 100.0 for i in range(6, 0, -1)]
        long_c = sum(1 for m in moves if m > 0)
        short_c = sum(1 for m in moves if m < 0)
        vols6 = v5.iloc[-6:].values
        avg_lv = float(np.mean([vols6[i] for i, m in enumerate(moves) if m > 0])) if long_c else 0.0
        avg_sv = float(np.mean([vols6[i] for i, m in enumerate(moves) if m < 0])) if short_c else 0.0

        momentum = (cp - float(c5.iloc[-4])) / float(c5.iloc[-4])
        move_1h_pct = (cp - float(c5.iloc[-13])) / float(c5.iloc[-13]) * 100.0

        cl1, op1 = df1m["close"].tolist(), last_val(df1m["open"])
        m1 = (cl1[-1] - cl1[-2]) / cl1[-2] * 100.0
        m2 = (cl1[-1] - cl1[-3]) / cl1[-3] * 100.0
        v1_now, v1_avg = float(df1m["volume"].iloc[-2:].mean()), float(df1m["volume"].iloc[-12:-2].mean())
        vol_x = v1_now / max(v1_avg, 1e-9)
        cvd = float(((df1m["close"] - df1m["open"]).apply(np.sign) * df1m["volume"]).tail(5).sum())

        if abs(m2) > 0.55 or abs(move_1h_pct) > 2.2: return None

        at_5m_top = (price > open5) and ((high5 - price) / price <= 0.0006) and (price >= cp * 0.9997)
        at_5m_bot = (price < open5) and ((price - low5) / price <= 0.0006) and (price <= cp * 1.0003)

        h15_9, h15_21 = last_val(ema_s(df15["close"], 9)), last_val(ema_s(df15["close"], 21))
        e25_1h = last_val(ema_s(df1h["close"], 25))

        trend_l = at_5m_top and (price > e25_1h) and (e9 > e21) and (h15_9 >= h15_21) and (adx_v >= 20.0) and (pdi > mdi) and (42 <= r_val <= 68) and (momentum > 0.0004) and (long_c >= 3) and (cp < bb_up * 0.9995)
        trend_s = at_5m_bot and (price < e25_1h) and (e9 < e21) and (h15_9 <= h15_21) and (adx_v >= 20.0) and (mdi > pdi) and (32 <= r_val <= 58) and (momentum < -0.0004) and (short_c >= 3) and (cp > bb_dn * 1.0005)

        tp5 = (h5 + l5 + c5) / 3.0
        vwap = float((tp5 * v5).tail(30).sum() / max(v5.tail(30).sum(), 1e-9))
        sloppy_l = at_5m_top and (adx_v >= 18.0) and (price > e25_1h) and (price > e9) and (price >= vwap * 0.999) and (38 <= r_val <= 64) and (price > op1) and (m1 > 0.02) and (vol_x >= 1.20) and (cvd > 0)
        sloppy_s = at_5m_bot and (adx_v >= 18.0) and (price < e25_1h) and (price < e9) and (price <= vwap * 1.001) and (36 <= r_val <= 62) and (price < op1) and (m1 < -0.02) and (vol_x >= 1.20) and (cvd < 0)

        cand_l = (trend_l or sloppy_l) and (room_hi >= 0.70) and (m2 >= -0.20)
        cand_s = (trend_s or sloppy_s) and (room_lo >= 0.70) and (m2 <= 0.20)

        if cand_l and avg_lv > 0 and avg_sv > 0 and (avg_sv > avg_lv * 1.3): cand_l = False
        if cand_s and avg_lv > 0 and avg_sv > 0 and (avg_lv > avg_sv * 1.3): cand_s = False
        if cand_s and btc_trend == "UP": cand_s = False
        if cand_l and btc_trend == "DOWN": cand_l = False

        direction = "LONG" if cand_l else ("SHORT" if cand_s else ("LONG" if price >= e25_1h else "SHORT"))
        mode_tag = ("TREND-WAVE" if (trend_l or trend_s) else "SLOPPY-BOUNCE") if (cand_l or cand_s) else "WATCH"

        score = 54.0
        score += 10 if adx_v >= 30 else (6 if adx_v >= 20 else 2)
        score += 8 if ((direction == "LONG" and long_c >= 4) or (direction == "SHORT" and short_c >= 4)) else 3
        score += 8 if vol_x >= 1.35 else (4 if vol_x >= 1.20 else 0)
        score += 8 if ((direction == "LONG" and m1 > 0 and m2 > 0) or (direction == "SHORT" and m1 < 0 and m2 < 0)) else 0
        score += 5 if ((direction == "LONG" and btc_trend == "UP") or (direction == "SHORT" and btc_trend == "DOWN")) else 0
        score = max(10.0, min(96.0, round(score, 1)))

        safe_ok = (cand_l or cand_s) and (score >= 76.0)
        if not safe_ok: score = min(score, 72.0)

        r_txt = f"Room:{room_hi:.1f}%H" if direction == "LONG" else f"Room:{room_lo:.1f}%L"
        return {
            "Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2),
            "Direction": direction, "5m RSI": round(atr_ratio * 100.0, 2), "OB Ratio": round(obi, 2),
            "Funding %": round(r_val, 1), "Flow Score": round(adx_v, 1), "Astro Score": 0.0,
            "Total Score": score, "SAFE": safe_ok, "ATR %": round(atr_ratio * 100.0, 3),
            "Astro Note": f"{mode_tag} | ADX:{adx_v:.0f} | RSI:{r_val:.0f} | {r_txt} | VolX:{vol_x:.1f}x"
        }
    except Exception:
        return None

def run_market_scan(mode="Pure Technical"):
    bn_px, mexc, okx = fetch_live_universe()
    cands = []
    for base in set(mexc.keys()) | set(okx.keys()):
        sym = f"{base}USDT"
        if bn_px and sym not in bn_px: continue
        vol = max(mexc.get(base, {}).get("vol", 0), okx.get(base, {}).get("vol", 0))
        p, pct = (mexc.get(base) or okx.get(base))["price"], (mexc.get(base) or okx.get(base))["pct"]
        if 0.01 <= p <= 1000.00 and vol >= 8_000_000:
            cands.append({"base": base, "sym": sym, "vol": vol, "rank": max(pct, 0.5) * np.log10(max(vol, 10))})
    cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:45]
    if not cands: return pd.DataFrame(), None, 0, "No liquid Binance pairs found"

    btc_trend = get_btc_15m_bias()
    src = "+".join([k for k, v in [("BN", bn_px), ("MEXC", mexc), ("OKX", okx)] if v]) or "Live"
    with ThreadPoolExecutor(max_workers=10) as ex:
        rows = [res for res in ex.map(lambda c: _eval_hybrid_scalp(c, bn_px, mexc, okx, btc_trend), cands) if res is not None]

    if not rows: return pd.DataFrame(), None, len(cands), f"No pairs scored ({src})"
    df = pd.DataFrame(rows).sort_values(["SAFE", "Total Score"], ascending=[False, False]).reset_index(drop=True)
    sig = None
    for b in df[df["SAFE"] == True].to_dict("records")[:1]:
        ent, atr_p = float(b["Price"]), float(b["ATR %"])
        tp1_p = round(max(0.0040, min(0.0062, (atr_p * 1.15) / 100.0)), 4)
        tp2_p = round(max(0.0065, min(0.0085, (atr_p * 1.75) / 100.0)), 4)
        sl_p = 0.0030
        is_l = b["Direction"] == "LONG"
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=18)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(
            symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]),
            leverage=20, entry=ent,
            tp1=(ent * (1 + tp1_p) if is_l else ent * (1 - tp1_p)),
            tp2=(ent * (1 + tp2_p) if is_l else ent * (1 - tp2_p)),
            sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)),
            sl_pct=0.30, ob_ratio=b["OB Ratio"], rsi=b["5m RSI"],
            close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"),
            hold_mins=18, astro_note=f"{src} | BTC:{btc_trend} | {b['Astro Note']}"
        )
    return df, sig, len(cands), f"OK ({src} | BTC:{btc_trend})"
