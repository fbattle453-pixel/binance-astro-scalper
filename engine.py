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

def fetch_live_orderflow(base):
    depth_obi, tape_ratio = 1.0, 1.0
    try:
        r = requests.get(f"{OKX_API}/market/books", params={"instId": f"{base}-USDT-SWAP", "sz": "5"}, headers=HEADERS, timeout=2.0).json()
        data = r.get("data", [])
        if data:
            d0 = next(iter(data))
            bids = sum(float(x[1]) for x in d0.get("bids", []))
            asks = sum(float(x[1]) for x in d0.get("asks", []))
            depth_obi = bids / max(asks, 1e-9)
    except Exception: pass
    try:
        r = requests.get(f"{OKX_API}/market/trades", params={"instId": f"{base}-USDT-SWAP", "limit": "40"}, headers=HEADERS, timeout=2.0).json()
        buy_v, sell_v = 0.0, 0.0
        for t in r.get("data", []):
            sz = float(t.get("sz") or 0)
            if t.get("side") == "buy": buy_v += sz
            else: sell_v += sz
        tape_ratio = buy_v / max(sell_v, 1e-9)
    except Exception: pass
    return depth_obi, tape_ratio
def analyze_all_market_data(df1, df5, df15, df1h, live_px):
    c1, o1, v1 = df1["close"], df1["open"], df1["volume"]
    c5, o5, h5, l5 = df5["close"], df5["open"], df5["high"], df5["low"]
    c15, o15, h15, l15 = df15["close"], df15["open"], df15["high"], df15["low"]
    c1h, o1h, h1h, l1h = df1h["close"], df1h["open"], df1h["high"], df1h["low"]

    # 1. Real-Time 1m Impulse Velocity (Detects imminent 0.30%-0.60% burst)
    c1_last, o1_last = float(c1.iloc[-2]), float(o1.iloc[-2])
    rvol_1m = float(v1.iloc[-2]) / max(float(v1.iloc[-12:-2].mean()), 1e-9)
    live_1m_pct = ((live_px - float(o1.iloc[-1])) / max(float(o1.iloc[-1]), 1e-9)) * 100.0
    imp_1m_l = (live_px > c1_last) and (c1_last >= o1_last) and (live_1m_pct >= 0.02) and (rvol_1m >= 1.0)
    imp_1m_s = (live_px < c1_last) and (c1_last <= o1_last) and (live_1m_pct <= -0.02) and (rvol_1m >= 1.0)

    # 2. Live Forming 5m & 15m Candle Direction
    live_5m_bull = live_px > float(o5.iloc[-1]) * 1.0002
    live_5m_bear = live_px < float(o5.iloc[-1]) * 0.9998
    live_15m_bull = live_px > float(o15.iloc[-1]) * 1.0004
    live_15m_bear = live_px < float(o15.iloc[-1]) * 0.9996

    # 3. Closed 5m & 15m Reversal Patterns (Hammer, Star, Engulfing)
    c5_1, o5_1, h5_1, l5_1 = float(c5.iloc[-2]), float(o5.iloc[-2]), float(h5.iloc[-2]), float(l5.iloc[-2])
    c5_2, o5_2 = float(c5.iloc[-3]), float(o5.iloc[-3])
    body5 = max(abs(c5_1 - o5_1), 1e-9)
    lwick5, uwick5 = min(c5_1, o5_1) - l5_1, h5_1 - max(c5_1, o5_1)
    hammer_5m = (lwick5 >= 1.6 * body5) and (c5_1 > o5_1)
    star_5m = (uwick5 >= 1.6 * body5) and (c5_1 < o5_1)
    bull_eng_5m = (c5_2 < o5_2) and (c5_1 > o5_1) and (c5_1 > o5_2)
    bear_eng_5m = (c5_2 > o5_2) and (c5_1 < o5_1) and (c5_1 < o5_2)

    c15_1, o15_1, h15_1, l15_1 = float(c15.iloc[-2]), float(o15.iloc[-2]), float(h15.iloc[-2]), float(l15.iloc[-2])
    c15_2, o15_2 = float(c15.iloc[-3]), float(o15.iloc[-3])
    body15 = max(abs(c15_1 - o15_1), 1e-9)
    lwick15, uwick15 = min(c15_1, o15_1) - l15_1, h15_1 - max(c15_1, o15_1)
    bull_rev_15m = ((lwick15 >= 1.6 * body15) and (c15_1 > o15_1)) or ((c15_2 < o15_2) and (c15_1 > o15_1) and (c15_1 > o15_2))
    bear_rev_15m = ((uwick15 >= 1.6 * body15) and (c15_1 < o15_1)) or ((c15_2 > o15_2) and (c15_1 < o15_1) and (c15_1 < o15_2))

    # 4. 4h Swing Floor/Ceiling Clearance (>= 0.55% unobstructed room for 0.30%-0.60% scalp)
    swing_low_4h, swing_high_4h = float(l15.tail(16).min()), float(h15.tail(16).max())
    near_floor = ((live_px - swing_low_4h) / live_px * 100.0) < 0.55
    near_ceiling = ((swing_high_4h - live_px) / live_px * 100.0) < 0.55

    # 5. 1H Structure Rollover / Bounce Check
    rolling_over_1h = (live_px < float(h1h.iloc[-4:-1].max()) * 0.985) and (float(c1h.iloc[-2]) < float(o1h.iloc[-2]))
    bouncing_up_1h = (live_px > float(l1h.iloc[-4:-1].min()) * 1.015) and (float(c1h.iloc[-2]) > float(o1h.iloc[-2]))

    bull_rev = hammer_5m or bull_eng_5m or bull_rev_15m or bouncing_up_1h
    bear_rev = star_5m or bear_eng_5m or bear_rev_15m or rolling_over_1h
    return (bear_rev or near_ceiling), (bull_rev or near_floor), imp_1m_l, imp_1m_s, live_5m_bull, live_5m_bear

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
                    mexc[base] = {"price": p, "vol": float(t.get("amount24") or 0), "fund": float(t.get("fundingRate") or 0), "h24": float(t.get("high24Price") or p), "l24": float(t.get("lower24Price") or p)}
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
                    okx[base] = {"price": p, "vol": float(t.get("volCcy24h") or 0) * p, "bb": bb, "ba": ba, "obi": bsz / max(asz, 1e-9), "h24": float(t.get("high24h") or p), "l24": float(t.get("low24h") or p)}
    except Exception: pass
    return bn_fapi_px, bn_list, mexc, okx

def fetch_candles(base, bar="5m", limit=80):
    try:
        r = requests.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=3.5).json()
        rows = []
        for x in reversed(r.get("data", [])):
            it = iter(x); next(it)
            rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
        if len(rows) >= 15: return pd.DataFrame(rows)
    except Exception: pass
    try:
        mbar = {"1m": "Min1", "5m": "Min5", "15m": "Min15", "1H": "Min60"}.get(bar, "Min5")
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
            c15, c1h = btc15["close"], btc1h["close"]
            bp = last_val(c5)
            e21_15, e21_1h = last_val(ema_s(c15, 21)), last_val(ema_s(c1h, 21))
            chg_15m = ((bp - float(c15.iloc[-2])) / float(c15.iloc[-2])) * 100.0
            chg_5m = ((float(c5.iloc[-2]) - float(o5.iloc[-2])) / float(o5.iloc[-2])) * 100.0
            is_flat = (-0.22 <= chg_15m <= 0.22) and (-0.18 <= chg_5m <= 0.18)
            allow_l = is_flat or ((bp >= e21_15 * 0.995) and (chg_15m >= -0.25) and (chg_5m >= -0.20))
            allow_s = is_flat or ((bp <= e21_15 * 1.005) and (chg_15m <= 0.25) and (chg_5m <= 0.20))
            if is_flat:
                bias = "FLAT"
            elif bp > e21_1h and allow_l:
                bias = "BULL"
            elif bp < e21_1h and allow_s:
                bias = "BEAR"
            else:
                bias = "MIXED"
            return allow_l, allow_s, f"BTC:{bias}({chg_15m:+.2f}%)"
    except Exception:
        pass
    return True, True, "BTC:OK"

def fetch_5m_oi_delta(base):
    try:
        r = requests.get(f"{OKX_API}/rubik/stat/contracts/open-interest-volume", params={"ccy": base, "period": "5m"}, headers=HEADERS, timeout=2.5).json()
        data = r.get("data", [])
        if len(data) >= 2:
            oi_now = float(data[0][1])
            oi_prev = float(data[1][1])
            if oi_prev > 0:
                return ((oi_now - oi_prev) / oi_prev) * 100.0
    except Exception:
        pass
    return 0.0

def evaluate_coin(item, allow_l, allow_s):
    base, m, o, bn_px = item["base"], item["m"], item["o"], item["bn_px"]
    vol = max(m.get("vol", 0), o.get("vol", 0))
    if vol < 8_000_000: return None

    px = bn_px if bn_px > 0 else (o.get("price") or m.get("price") or 0)
    if px <= 0: return None

    bb, ba = o.get("bb", px), o.get("ba", px)
    spread_pct = ((ba - bb) / px * 100.0) if (bb > 0 and ba >= bb) else 0.02
    if spread_pct > 0.08: return None

    df1 = fetch_candles(base, "1m", 25)
    df5 = fetch_candles(base, "5m", 65)
    df15 = fetch_candles(base, "15m", 55)
    df1h = fetch_candles(base, "1H", 105)
    if len(df1) < 15 or len(df5) < 55 or len(df15) < 40 or len(df1h) < 35: return None

    veto_l, veto_s, imp_1m_l, imp_1m_s, live_5m_bull, live_5m_bear = analyze_all_market_data(df1, df5, df15, df1h, px)

    depth_obi, tape_ratio = fetch_live_orderflow(base)
    obi = (o.get("obi", 1.0) * 0.4) + (depth_obi * 0.6)

    c5, h5, l5, o5, v5 = df5["close"], df5["high"], df5["low"], df5["open"], df5["volume"]
    c15, h15, l15 = df15["close"], df15["high"], df15["low"]
    c1h = df1h["close"]

    e9_5, e21_5, e50_5 = last_val(ema_s(c5, 9)), last_val(ema_s(c5, 21)), last_val(ema_s(c5, 50))
    e21_15, e50_15 = last_val(ema_s(c15, 21)), last_val(ema_s(c15, 50))
    e21_1h = last_val(ema_s(c1h, 21))

    rsi_5 = rsi_val(c5, 14)
    rsi_15 = rsi_val(c15, 14)
    adx_5, pdi_5, ndi_5 = adx_di(h5, l5, c5, 14)
    adx_15, _, _ = adx_di(h15, l15, c15, 14)
    atr_pct = (atr_val(h5, l5, c5, 14) / px) * 100.0
    if atr_pct < 0.12 or atr_pct > 1.50: return None
    tp_v = (h5 + l5 + c5) / 3.0
    vwap = float((tp_v * v5).tail(28).sum() / max(float(v5.tail(28).sum()), 1e-9))

    v_closed = float(v5.iloc[-2])
    v_avg = float(v5.iloc[-22:-2].mean())
    rvol = v_closed / max(v_avg, 1e-9)

    c_prev, o_prev = float(c5.iloc[-2]), float(o5.iloc[-2])
    bar_body_pct = ((c_prev - o_prev) / max(o_prev, 1e-9)) * 100.0
    taker_delta = (c_prev - float(l5.iloc[-2])) / max(float(h5.iloc[-2]) - float(l5.iloc[-2]), 1e-9)

    fund = m.get("fund", 0.0)
    oi_delta = fetch_5m_oi_delta(base)

    # 5m + 15m Momentum & VWAP Alignment (1H acts as +8 score boost instead of hard block)
    long_trend = (
        allow_l and (not veto_l) and (imp_1m_l or live_5m_bull) and
        (px > e21_15) and (px > e9_5 > e21_5) and (px > vwap) and
        (adx_5 >= 15.0) and (pdi_5 > ndi_5) and
        (50.0 <= rsi_5 <= 72.0) and (48.0 <= rsi_15 <= 70.0) and
        (rvol >= 0.90) and (bar_body_pct >= 0.02) and (taker_delta >= 0.52) and
        (tape_ratio >= 0.98) and (obi >= 0.78) and (fund <= 0.0008)
    )
    short_trend = (
        allow_s and (not veto_s) and (imp_1m_s or live_5m_bear) and
        (px < e21_15) and (px < e9_5 < e21_5) and (px < vwap) and
        (adx_5 >= 15.0) and (ndi_5 > pdi_5) and
        (28.0 <= rsi_5 <= 50.0) and (30.0 <= rsi_15 <= 52.0) and
        (rvol >= 0.90) and (bar_body_pct <= -0.02) and (taker_delta <= 0.48) and
        (tape_ratio <= 1.02) and (obi <= 1.28) and (fund >= -0.0008)
    )

    if not long_trend and not short_trend:
        return None

    direction = "LONG" if long_trend else "SHORT"
    dist_e9 = abs(px - e9_5) / px * 100.0
    if dist_e9 > 0.75:
        return None

    score = 56
    if (direction == "LONG" and px > e21_1h) or (direction == "SHORT" and px < e21_1h): score += 8
    if (direction == "LONG" and imp_1m_l) or (direction == "SHORT" and imp_1m_s): score += 8
    if (direction == "LONG" and tape_ratio >= 1.18) or (direction == "SHORT" and tape_ratio <= 0.85): score += 6
    if adx_15 >= 20.0: score += 5
    if adx_5 >= 22.0: score += 5
    if rvol >= 1.30: score += 5
    if oi_delta >= 0.10: score += 4
    if (direction == "LONG" and obi >= 1.10) or (direction == "SHORT" and obi <= 0.90): score += 3

    if score < 72:
        return None

    sl_pct = round(min(max(atr_pct * 1.15, 0.40), 0.58), 2)
    tp_pct = round(min(max(atr_pct * 1.35, 0.45), 0.65), 2)
    if direction == "LONG":
        tp = px * (1.0 + tp_pct / 100.0)
        sl = px * (1.0 - sl_pct / 100.0)
    else:
        tp = px * (1.0 - tp_pct / 100.0)
        sl = px * (1.0 + sl_pct / 100.0)

    rr = round(tp_pct / sl_pct, 2)
    tier = "SAFE" if score >= 82 else "MODERATE"
    return {
        "Symbol": f"{base}USDT", "Side": direction, "Score": score, "Tier": tier,
        "Entry": px, "TP": tp, "TP_Pct": tp_pct, "SL": sl, "SL_Pct": sl_pct, "RR": rr,
        "ADX": round(adx_5, 1), "RVOL": round(rvol, 2), "OI_Delta": round(oi_delta, 2),
        "Funding": round(fund * 100, 4), "OBI": round(obi, 2), "Spread": round(spread_pct, 3),
        "Vol24h_M": round(vol / 1_000_000, 1)
    }

def run_market_scan(max_workers=12):
    bn_fapi_px, bn_list, mexc, okx = fetch_binance_futures_universe()
    allow_l, allow_s, btc_status = get_btc_15m_guard()

    candidates = []
    all_bases = set(mexc.keys()) | set(okx.keys())
    for base in all_bases:
        sym = f"{base}USDT"
        if bn_fapi_px and sym not in bn_fapi_px:
            continue
        if not bn_fapi_px and bn_list and sym not in bn_list:
            continue
        m = mexc.get(base, {})
        o = okx.get(base, {})
        vol = max(m.get("vol", 0), o.get("vol", 0))
        if vol >= 8_000_000:
            candidates.append({"base": base, "m": m, "o": o, "vol": vol, "bn_px": bn_fapi_px.get(sym, 0.0)})

    candidates.sort(key=lambda x: x["vol"], reverse=True)
    candidates = candidates[:60]

    signals = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(evaluate_coin, c, allow_l, allow_s) for c in candidates]
        for f in futures:
            res = f.result()
            if res:
                signals.append(res)

    signals.sort(key=lambda x: (x["Score"], x["Vol24h_M"]), reverse=True)
    return signals, len(candidates), btc_status

def get_session_astro_timing():
    pkt = pytz.timezone("Asia/Karachi")
    now = datetime.now(pkt)
    hm = now.hour * 60 + now.minute
    minute = now.minute

    w_asia = (11 * 60 + 5) <= hm <= (12 * 60 + 30)
    w_london = (14 * 60 + 5) <= hm <= (15 * 60 + 15)
    w_eu_day = (16 * 60 + 5) <= hm <= (18 * 60 + 45)
    w_us_peak = (20 * 60 + 5) <= hm <= (21 * 60 + 30)
    rollover_pause = (minute >= 58) or (minute <= 4)

    if rollover_pause:
        status = "WAIT — 1H Candle Close Rollover (:58–:04)"
    elif w_us_peak:
        status = "OPTIMAL — US Post-Open Peak (08:05–09:30 PM PKT)"
    elif w_london:
        status = "ACTIVE — London Afternoon Window (02:05–03:15 PM PKT)"
    elif w_eu_day:
        status = "ACTIVE — EU Daytime Window (04:05–06:45 PM PKT)"
    elif w_asia:
        status = "ACTIVE — Late Asia Window (11:05 AM–12:30 PM PKT)"
    else:
        status = "STANDBY — Outside Safe PKT Windows (London/US Open Blocked)"

    return {
        "pkt_time": now.strftime("%I:%M:%S %p PKT"),
        "status": status,
        "can_trade": (w_asia or w_london or w_eu_day or w_us_peak) and (not rollover_pause)
    }
