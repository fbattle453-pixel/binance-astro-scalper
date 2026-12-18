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

def fetch_binance_futures_universe():
    bn_fapi_px, bn_list, mexc, okx = {}, set(), {}, {}
    try:
        r = requests.get(f"{BN_FAPI}/ticker/price", headers=HEADERS, timeout=3.0)
        if r.status_code == 200:
            bn_fapi_px = {x["symbol"]: float(x["price"]) for x in r.json() if x.get("symbol", "").endswith("USDT")}
    except Exception: pass
    try:
        r = requests.get(f"{BN_VIS}/ticker/price", headers=HEADERS, timeout=2.5)
        if r.status_code == 200:
            bn_list = {x["symbol"] for x in r.json() if x.get("symbol", "").endswith("USDT")}
    except Exception: pass
    try:
        r = requests.get(f"{MEXC_API}/ticker", headers=HEADERS, timeout=4).json()
        for t in r.get("data", []):
            sym = t.get("symbol", "")
            if sym.endswith("_USDT"):
                base = sym.replace("_USDT", "")
                if base not in EXCLUDE and not base.startswith("1000"):
                    p = float(t.get("lastPrice") or 0)
                    mexc[base] = {
                        "price": p,
                        "vol": float(t.get("amount24") or 0),
                        "fund": float(t.get("fundingRate") or 0),
                        "h24": float(t.get("high24Price") or p),
                        "l24": float(t.get("lower24Price") or p)
                    }
    except Exception: pass
    try:
        r = requests.get(f"{OKX_API}/market/tickers", params={"instType": "SWAP"}, headers=HEADERS, timeout=4).json()
        for t in r.get("data", []):
            inst = t.get("instId", "")
            if inst.endswith("-USDT-SWAP"):
                base = inst.replace("-USDT-SWAP", "")
                if base not in EXCLUDE and not base.startswith("1000"):
                    p = float(t.get("last") or 0)
                    bb, ba = float(t.get("bidPx") or p), float(t.get("askPx") or p)
                    bsz, asz = float(t.get("bidSz") or 1), float(t.get("askSz") or 1)
                    okx[base] = {
                        "price": p,
                        "vol": float(t.get("volCcy24h") or 0) * p,
                        "bb": bb, "ba": ba,
                        "obi": bsz / max(asz, 1e-9),
                        "h24": float(t.get("high24h") or p),
                        "l24": float(t.get("low24h") or p)
                    }
    except Exception: pass
    return bn_fapi_px, bn_list, mexc, okx

def fetch_candles(base, bar="5m", limit=80):
    try:
        r = requests.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=3.5).json()
        rows = []
        for x in reversed(r.get("data", [])):
            it = iter(x); next(it)
            rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
        if len(rows) >= 25: return pd.DataFrame(rows)
    except Exception: pass
    try:
        mbar = {"5m": "Min5", "15m": "Min15", "1H": "Min60"}.get(bar, "Min5")
        r = requests.get(f"{MEXC_API}/kline/{base}_USDT", params={"interval": mbar}, headers=HEADERS, timeout=3.5).json().get("data", {})
        return pd.DataFrame({"open": r.get("open", [])[-limit:], "high": r.get("high", [])[-limit:], "low": r.get("low", [])[-limit:], "close": r.get("close", [])[-limit:], "volume": r.get("vol", [])[-limit:]}, dtype=float)
    except Exception:
        return pd.DataFrame()

def get_btc_15m_guard():
    try:
        btc5 = fetch_candles("BTC", "5m", 30)
        btc15 = fetch_candles("BTC", "15m", 35)
        btc1h = fetch_candles("BTC", "1H", 35)
        if len(btc5) >= 25 and len(btc15) >= 25 and len(btc1h) >= 25:
            c5, o5 = btc5["close"], btc5["open"]
            c15 = btc15["close"]
            c1h = btc1h["close"]
            bp = last_val(c5)
            e21_15 = last_val(ema_s(c15, 21))
            e21_1h = last_val(ema_s(c1h, 21))
            chg_15m = ((bp - float(c15.iloc[-2])) / float(c15.iloc[-2])) * 100.0
            chg_5m = ((float(c5.iloc[-2]) - float(o5.iloc[-2])) / float(o5.iloc[-2])) * 100.0
            allow_l = (bp > e21_1h) and (bp >= e21_15 * 0.996) and (chg_15m >= -0.35) and (chg_5m >= -0.25)
            allow_s = (bp < e21_1h) and (bp <= e21_15 * 1.004) and (chg_15m <= 0.35) and (chg_5m <= 0.25)
            bias = "BULL" if allow_l else ("BEAR" if allow_s else "MIXED")
            return allow_l, allow_s, f"BTC:{bias}({chg_15m:+.2f}%)"
    except Exception:
        pass
    return True, True, "BTC:OK"
def fetch_5m_oi_delta(base):
    try:
        r = requests.get(f"{OKX_API}/rubik/stat/contracts/open-interest-history", params={"instId": f"{base}-USDT-SWAP", "period": "5m"}, headers=HEADERS, timeout=2.5).json().get("data", [])
        if len(r) >= 4:
            it = iter(r)
            row0 = next(it); next(it); next(it); row3 = next(it)
            it0, it3 = iter(row0), iter(row3)
            next(it0); oi_now = float(next(it0))
            next(it3); oi_15m = float(next(it3))
            return ((oi_now - oi_15m) / max(oi_15m, 1e-9)) * 100.0
    except Exception:
        pass
    return 0.0

def _eval_quant_scalp(c, bn_fapi_px, mexc, okx, allow_l, allow_s, is_off_peak=False):
    try:
        time.sleep(0.01)
        df5 = fetch_candles(c["base"], "5m", 70)
        df15 = fetch_candles(c["base"], "15m", 70)
        df1h = fetch_candles(c["base"], "1H", 60)
        if len(df5) < 40 or len(df15) < 60 or len(df1h) < 52: return None

        od = okx.get(c["base"], {})
        mexc_d = mexc.get(c["base"], {})
        fund = mexc_d.get("fund", 0.0)

        okx_perp = last_val(df5["close"])
        mexc_perp = mexc_d.get("price", 0.0) or okx_perp
        live_px = bn_fapi_px.get(c["sym"]) or okx_perp
        if live_px <= 0: return None

        bb = od.get("bb", 0.0)
        ba = od.get("ba", 0.0)
        obi = od.get("obi", 1.0)
        if bb > 0 and ba >= bb:
            spread_pct = ((ba - bb) / bb) * 100.0
        else:
            bb, ba = min(live_px, mexc_perp), max(live_px, mexc_perp)
            spread_pct = ((ba - bb) / max(bb, 1e-9)) * 100.0

        # Guard 1: 24h Room-to-Target Check (Requires >= 1.20% clearance to 24h High/Low)
        h24_candidates = [x for x in (od.get("h24", 0.0), mexc_d.get("h24", 0.0), float(df1h["high"].tail(24).max())) if x > 0]
        l24_candidates = [x for x in (od.get("l24", 0.0), mexc_d.get("l24", 0.0), float(df1h["low"].tail(24).min())) if x > 0]
        h24 = max(h24_candidates) if h24_candidates else live_px
        l24 = min(l24_candidates) if l24_candidates else live_px
        room_up_pct = ((h24 - live_px) / live_px) * 100.0
        room_dn_pct = ((live_px - l24) / live_px) * 100.0
        room_ok_l = room_up_pct >= 1.20
        room_ok_s = room_dn_pct >= 1.20

        # 1H & 15m Multi-Timeframe Trend Alignment + Anti-Rollover Check (Price above/below 1H EMA21 & 15m EMA21)
        e21_1h = last_val(ema_s(df1h["close"], 21))
        e50_1h = last_val(ema_s(df1h["close"], 50))
        c15, h15, l15, v15 = df15["close"], df15["high"], df15["low"], df15["volume"]
        e21_15, e55_15 = last_val(ema_s(c15, 21)), last_val(ema_s(c15, 55))
        tp15 = (h15 + l15 + c15) / 3.0
        vwap15 = float((tp15 * v15).tail(24).sum() / max(v15.tail(24).sum(), 1e-9))
        adx15, pdi15, mdi15 = adx_di(h15, l15, c15, 14)

        htf_bull = (live_px > e21_1h) and (live_px > e50_1h) and (live_px > e21_15) and (live_px >= vwap15)
        htf_bear = (live_px < e21_1h) and (live_px < e50_1h) and (live_px < e21_15) and (live_px <= vwap15)
        htf_l = allow_l and room_ok_l and htf_bull and (e21_15 > e55_15)
        htf_s = allow_s and room_ok_s and htf_bear and (e21_15 < e55_15)

        # Closed 5m Candle Confirmation
        c5, h5, l5, o5, v5 = df5["close"], df5["high"], df5["low"], df5["open"], df5["volume"]
        closed_c, closed_o = float(c5.iloc[-2]), float(o5.iloc[-2])
        closed_h, closed_l = float(h5.iloc[-2]), float(l5.iloc[-2])
        prev_h, prev_l = float(h5.iloc[-3]), float(l5.iloc[-3])
        closed_v = float(v5.iloc[-2])
        avg_v20 = float(v5.iloc[-22:-2].mean())
        rvol = closed_v / max(avg_v20, 1e-9)

        # Guard 2: Strict Spread & Price-Sync Guard
        slip_ok = (spread_pct <= 0.06) and (abs(live_px - closed_c) / closed_c <= 0.0018)

        atr5 = atr_val(h5, l5, c5, 14)
        atr5_pct = (atr5 / live_px) * 100.0
        if not (0.14 <= atr5_pct <= 1.45): return None

        rsi5 = rsi_val(c5, 14)
        e9_5 = float(ema_s(c5, 9).iloc[-2])
        e21_5 = float(ema_s(c5, 21).iloc[-2])
        tp5 = (h5 + l5 + c5) / 3.0
        vwap5 = float((tp5 * v5).iloc[-25:-1].sum() / max(v5.iloc[-25:-1].sum(), 1e-9))
        mid_bb5 = c5.rolling(20).mean()
        std_bb5 = c5.rolling(20).std()
        bb_up5, bb_dn5 = float((mid_bb5 + 2.0 * std_bb5).iloc[-2]), float((mid_bb5 - 2.0 * std_bb5).iloc[-2])

        # Guard 3: Anti-Chase Extension Cap
        not_chasing = abs(closed_c - e9_5) <= (1.80 * atr5)

        oi_delta = fetch_5m_oi_delta(c["base"])
        taker_delta = float(((c5 - o5).apply(np.sign) * v5).iloc[-4:-1].sum())
        fund_ok_l = fund <= 0.00035
        fund_ok_s = fund >= -0.00035

        # Session-Adaptive Thresholds (Strict during 01:00 AM - 01:00 PM PKT Off-Peak)
        min_adx = 25.0 if is_off_peak else 18.0
        min_rvol = 1.50 if is_off_peak else 1.05
        min_oi = 0.05 if is_off_peak else 0.01

        # REGIME A: Trending Breakout, EMA9 Retest, EMA21 Pullback, 5m VWAP Bounce, OR 5m Momentum Continuation
        brk_l = not_chasing and (closed_c > float(h5.iloc[-8:-2].max())) and (closed_c > closed_o)
        brk_s = not_chasing and (closed_c < float(l5.iloc[-8:-2].min())) and (closed_c < closed_o)
        ret_l = (closed_l <= e9_5 * 1.0028) and (closed_c > e9_5) and (closed_c > closed_o) and (closed_l > prev_l)
        ret_s = (closed_h >= e9_5 * 0.9972) and (closed_c < e9_5) and (closed_c < closed_o) and (closed_h < prev_h)
        pb_l = (adx15 > 21.0) and (e9_5 > e21_5) and (closed_l <= e21_5 * 1.0028) and (closed_c > e21_5) and (closed_c > closed_o) and (closed_l > prev_l)
        pb_s = (adx15 > 21.0) and (e9_5 < e21_5) and (closed_h >= e21_5 * 0.9972) and (closed_c < e21_5) and (closed_c < closed_o) and (closed_h < prev_h)
        vwap_l = (closed_l <= vwap5 * 1.0025) and (closed_c > vwap5) and (closed_c > closed_o) and (closed_l > prev_l)
        vwap_s = (closed_h >= vwap5 * 0.9975) and (closed_c < vwap5) and (closed_c < closed_o) and (closed_h < prev_h)
        mom_l = not_chasing and (adx15 >= 24.0) and (e9_5 > e21_5) and (closed_c > e9_5) and (closed_c > vwap5) and (closed_c > closed_o) and (rvol >= 1.25) and (oi_delta >= 0.03)
        mom_s = not_chasing and (adx15 >= 24.0) and (e9_5 < e21_5) and (closed_c < e9_5) and (closed_c < vwap5) and (closed_c < closed_o) and (rvol >= 1.25) and (oi_delta >= 0.03)

        trend_mode_l = (adx15 > min_adx) and htf_l and (brk_l or ret_l or pb_l or vwap_l or mom_l) and (rvol >= min_rvol) and (oi_delta > min_oi) and (taker_delta > 0) and fund_ok_l and (42.0 <= rsi5 <= 68.0)
        trend_mode_s = (adx15 > min_adx) and htf_s and (brk_s or ret_s or pb_s or vwap_s or mom_s) and (rvol >= min_rvol) and (oi_delta > min_oi) and (taker_delta < 0) and fund_ok_s and (32.0 <= rsi5 <= 58.0)

        # REGIME B: Low-ADX Mean Reversion (Disabled during Off-Peak Asian Chop)
        mr_l = (not is_off_peak) and (adx15 < 19.5) and allow_l and room_ok_l and (live_px > e21_1h) and (live_px > e50_1h) and (closed_l <= bb_dn5) and (closed_c > closed_o) and (rsi5 <= 39.5) and (rvol >= 1.08) and (oi_delta > 0.0) and (taker_delta > 0) and fund_ok_l
        mr_s = (not is_off_peak) and (adx15 < 19.5) and allow_s and room_ok_s and (live_px < e21_1h) and (live_px < e50_1h) and (closed_h >= bb_up5) and (closed_c < closed_o) and (rsi5 >= 60.5) and (rvol >= 1.08) and (oi_delta > 0.0) and (taker_delta < 0) and fund_ok_s
        is_long = trend_mode_l or mr_l
        is_short = trend_mode_s or mr_s
        direction = "LONG" if is_long else ("SHORT" if is_short else ("LONG" if htf_l else "SHORT"))

        if trend_mode_l or trend_mode_s:
            regime = "5M-BREAKOUT" if (brk_l or brk_s) else ("5M-RETEST" if (ret_l or ret_s) else ("5M-PULLBACK" if (pb_l or pb_s) else ("5M-VWAP" if (vwap_l or vwap_s) else "5M-MOMENTUM")))
        elif mr_l or mr_s:
            regime = "BB-REVERT"
        else:
            regime = f"WAIT({c['btc_note']})"

        # 6-Gate Quantitative Scoring
        g1 = 100 if (htf_l or htf_s or mr_l or mr_s) else 45
        g2 = 100 if (trend_mode_l or trend_mode_s or mr_l or mr_s) else 50
        g3 = 100 if (rvol >= 1.15 and oi_delta > 0.02) else (80 if rvol >= 1.05 else 45)
        g4 = 100 if ((direction == "LONG" and taker_delta > 0 and obi >= 1.0) or (direction == "SHORT" and taker_delta < 0 and obi <= 1.0)) else 60
        g5 = 100 if slip_ok else 35
        g6 = 100 if ((direction == "LONG" and fund_ok_l) or (direction == "SHORT" and fund_ok_s)) else 40

        score = round(g1 * 0.22 + g2 * 0.25 + g3 * 0.18 + g4 * 0.15 + g5 * 0.12 + g6 * 0.08, 1)
        safe = bool((is_long or is_short) and slip_ok and score >= 82.0)

        return {
            "Symbol": c["sym"], "Price": live_px, "Vol 24h ($M)": round(c["vol"] / 1e6, 1),
            "15m ADX": round(adx15, 1), "ATR %": round(atr5_pct, 2),
            "5m RVOL": round(rvol, 2), "OI 15m%": round(oi_delta, 2),
            "Spread%": round(spread_pct, 3), "OB Ratio": round(obi, 2),
            "5m RSI": round(rsi5, 1), "Regime": regime,
            "Direction": direction, "Total Score": score, "SAFE": safe,
            "_htf_bull": htf_bull, "_htf_bear": htf_bear,
            "Astro Note": f"{regime} | ADX:{adx15:.1f} | RVOL:{rvol:.2f}x | OI:{oi_delta:+.2f}%"
        }
    except Exception:
        return None

def run_market_scan():
    now_utc = datetime.now(pytz.UTC)
    now_pkt = now_utc.astimezone(pytz.timezone("Asia/Karachi"))
    is_off_peak = 1 <= now_pkt.hour < 13
    sess_tag = "OFF-PEAK" if is_off_peak else "PRIME"
    allow_l, allow_s, btc_note = get_btc_15m_guard()

    bn_fapi_px, bn_list, mexc, okx = fetch_binance_futures_universe()
    if not mexc and not okx:
        return pd.DataFrame(), None, 0, f"OFFLINE ({now_pkt.strftime('%H:%M:%S')} PKT)"

    cands = []
    for base in (set(mexc.keys()) | set(okx.keys())):
        sym = f"{base}USDT"
        if (bn_fapi_px and sym not in bn_fapi_px) or (not bn_fapi_px and bn_list and sym not in bn_list):
            continue
        vol = max(mexc.get(base, {}).get("vol", 0), okx.get(base, {}).get("vol", 0))
        if vol >= 1_000_000:
            cands.append({"base": base, "sym": sym, "vol": vol, "btc_note": btc_note})

    cands.sort(key=lambda x: x["vol"], reverse=True)
    cands = cands[:180]
    if not cands:
        return pd.DataFrame(), None, 0, "NO LIQUID FUTURES"

    with ThreadPoolExecutor(max_workers=16) as ex:
        rows = [r for r in ex.map(lambda c: _eval_quant_scalp(c, bn_fapi_px, mexc, okx, allow_l, allow_s, is_off_peak), cands) if r is not None]

    if not rows:
        return pd.DataFrame(), None, len(cands), "SCANNING..."

    # Guard 7: Market-Wide Breadth Filter (Blocks counter-trend signals when >= 65% of market trends opposite)
    total_live = max(len(rows), 1)
    bull_pct = sum(1 for r in rows if r.get("_htf_bull")) / total_live
    bear_pct = sum(1 for r in rows if r.get("_htf_bear")) / total_live

    for r in rows:
        if r["SAFE"]:
            if r["Direction"] == "LONG" and bear_pct >= 0.65:
                r["SAFE"] = False
                r["Regime"] = f"BLOCKED(MKT {int(bear_pct*100)}% BEAR)"
            elif r["Direction"] == "SHORT" and bull_pct >= 0.65:
                r["SAFE"] = False
                r["Regime"] = f"BLOCKED(MKT {int(bull_pct*100)}% BULL)"
        r.pop("_htf_bull", None)
        r.pop("_htf_bear", None)

    df = pd.DataFrame(rows).sort_values(by=["SAFE", "Total Score", "5m RVOL"], ascending=[False, False, False]).reset_index(drop=True)
    safe_df = df[df["SAFE"] == True]
    sig = None
    if not safe_df.empty:
        b = safe_df.iloc[0]
        ent, atr_p = float(b["Price"]), float(b["ATR %"])
        sl_p = round(max(0.0055, min(0.0090, (atr_p * 1.65) / 100.0)), 4)
        tp1_p = round(max(0.0085, min(0.0145, (atr_p * 2.45) / 100.0)), 4)
        tp2_p = round(max(0.0120, min(0.0200, (atr_p * 3.30) / 100.0)), 4)
        is_l = b["Direction"] == "LONG"
        c_utc = now_utc + timedelta(minutes=15)
        c_pkt = now_pkt + timedelta(minutes=15)
        sig = dict(
            symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]),
            leverage=20, entry=ent,
            tp1=(ent * (1 + tp1_p) if is_l else ent * (1 - tp1_p)),
            tp2=(ent * (1 + tp2_p) if is_l else ent * (1 - tp2_p)),
            sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)),
            sl_pct=round(sl_p * 100, 2), ob_ratio=b["OB Ratio"], rsi=b["5m RSI"],
            close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"),
            astro_note=f"{sess_tag} | {btc_note} | {b['Astro Note']}"
        )
    mkt_tag = f"MKT:{int(bull_pct*100)}%B/{int(bear_pct*100)}%S"
    return df, sig, len(cands), f"OK ({sess_tag} | {btc_note} | {mkt_tag} | {len(rows)}/{len(cands)} Live)"
