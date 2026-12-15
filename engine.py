import requests, pandas as pd, numpy as np, pytz, time, math
from datetime import datetime
from operator import itemgetter
from concurrent.futures import ThreadPoolExecutor
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PROTO = "https" + chr(58) + chr(47) + chr(47)
BN_FAPI = PROTO + chr(46).join(["fapi", "binance", "com"]) + "/fapi/v1"
BN_VIS = PROTO + chr(46).join(["data-api", "binance", "vision"]) + "/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
MEXC_API = PROTO + chr(46).join(["contract", "mexc", "com"]) + "/api/v1/contract"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0"})
_adapter = HTTPAdapter(pool_connections=35, pool_maxsize=35, max_retries=Retry(total=1, backoff_factor=0.1))
SESSION.mount("https://", _adapter)

EXCLUDE = {
    "USDC", "FDUSD", "TUSD", "USDE", "DAI", "BUSD", "USOIL",
    "1000PEPE", "1000SHIB", "1000BONK", "1000FLOKI", "1000LUNC",
    "BOME", "MEME", "TURBO", "NEIRO", "TQQQ", "SQQQ", "SOXL", "SOXS",
    "ANTHROPIC", "OPENAI", "SPACEX", "NVDA", "TSLA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "XAU", "XAG"
}

MAX_VENUE_BASIS_PCT = 0.25

def get_min_vol_usdt():
    return 35_000_000.0

def last_val(s): return float(s.iloc[-1])
def closed_val(s): return float(s.iloc[-2])
def ema_s(series, span): return series.ewm(span=span, adjust=False).mean()

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    return float((100.0 - (100.0 / (1.0 + (gain / loss.replace(0, 1e-9))))).iloc[-2])

def calc_atr(df, period=14):
    high, low, close = df["high"], df["low"], df["close"]
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    return float(tr.ewm(alpha=1/period, adjust=False).mean().iloc[-2])

def calc_adx(df, period=14):
    high, low, close = df["high"], df["low"], df["close"]
    up, down = high.diff(), -low.diff()
    pdm = up.where((up > down) & (up > 0), 0.0)
    ndm = down.where((down > up) & (down > 0), 0.0)
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/period, adjust=False).mean().replace(0, 1e-9)
    pdi = 100.0 * (pdm.ewm(alpha=1/period, adjust=False).mean() / atr)
    ndi = 100.0 * (ndm.ewm(alpha=1/period, adjust=False).mean() / atr)
    dx = 100.0 * ((pdi - ndi).abs() / (pdi + ndi).replace(0, 1e-9))
    return float(dx.ewm(alpha=1/period, adjust=False).mean().iloc[-2])

def calc_vwap_zscore(df, window=24):
    sub = df.iloc[-window-1:-1].copy()
    tp = (sub["high"] + sub["low"] + sub["close"]) / 3.0
    vol = sub["volume"].replace(0, 1e-9)
    vwap = (tp * vol).sum() / vol.sum()
    std = float(tp.std()) if len(tp) > 1 else 0.0
    return 0.0 if std <= 1e-9 else round((float(tp.iloc[-1]) - float(vwap)) / std, 2)

def fmt_duration(mins):
    if mins < 60: return f"{mins} mins"
    hrs = mins / 60.0
    return f"{int(hrs)} hrs" if mins % 60 == 0 else f"{hrs:.1f} hrs"

def get_session_astro_timing():
    now_utc = datetime.now(pytz.UTC)
    pkt_now = now_utc.astimezone(pytz.timezone("Asia/Karachi"))
    hr_pkt = pkt_now.hour + pkt_now.minute / 60.0
    if 19.25 <= hr_pkt < 19.83:
        return "US-OPEN-PAUSE", 0
    if 19.83 <= hr_pkt <= 22.50: sess, bonus = "NY-PRIME", 8
    elif 13.00 <= hr_pkt <= 15.50: sess, bonus = "LONDON-OPEN", 6
    elif 4.83 <= hr_pkt <= 6.00: sess, bonus = "DAILY-CLOSE", 5
    else: sess, bonus = "OFF-PEAK", 0
    days_ref = (now_utc - datetime(2025, 1, 29, 12, 36, tzinfo=pytz.UTC)).total_seconds() / 86400.0
    lunar_angle = ((days_ref % 29.53059) / 29.53059) * 360.0
    astro_pts = 4 if (abs(lunar_angle - 120) < 20 or abs(lunar_angle - 240) < 20 or abs(lunar_angle - 60) < 15) else 2
    return sess, bonus + astro_pts
def fetch_universe():
    bn_fapi, bn_spot_px, mexc, okx, okx_oi = dict(), dict(), dict(), dict(), dict()
    min_vol = get_min_vol_usdt()

    try:
        r = SESSION.get(f"{BN_VIS}/ticker/24hr", timeout=4.0)
        if r.status_code == 200:
            for x in r.json():
                sym = x.get("symbol", "")
                if sym.endswith("USDT"):
                    base = sym[:-4]
                    px, qvol = float(x.get("lastPrice") or 0), float(x.get("quoteVolume") or 0)
                    if base not in EXCLUDE and not base.startswith("1000") and px > 0:
                        bn_spot_px[sym] = px
                        if qvol >= min_vol:
                            bn_fapi[sym] = {"base": base, "price": px, "vol": qvol}
    except Exception: pass

    try:
        r = SESSION.get(f"{BN_FAPI}/ticker/price", timeout=2.0)
        if r.status_code == 200 and isinstance(r.json(), list):
            for x in r.json():
                sym, px = x.get("symbol", ""), float(x.get("price") or 0)
                if sym in bn_fapi and px > 0:
                    bn_fapi[sym]["price"] = px
    except Exception: pass

    try:
        r = SESSION.get(f"{MEXC_API}/ticker", timeout=4.0).json()
        for t in r.get("data", list()):
            sym = t.get("symbol", "")
            if sym.endswith("_USDT"):
                base = sym.replace("_USDT", "")
                if base not in EXCLUDE and not base.startswith("1000"):
                    mexc[base] = {"price": float(t.get("lastPrice") or 0), "vol": float(t.get("amount24") or 0), "fund": float(t.get("fundingRate") or 0)}
    except Exception: pass

    try:
        r = SESSION.get(f"{OKX_API}/market/tickers", params={"instType": "SWAP"}, timeout=4.0).json()
        for t in r.get("data", list()):
            inst = t.get("instId", "")
            if inst.endswith("-USDT-SWAP"):
                base = inst.replace("-USDT-SWAP", "")
                p = float(t.get("last") or 0)
                if base not in EXCLUDE and not base.startswith("1000") and p > 0:
                    bb, ba = float(t.get("bidPx") or 0) or p, float(t.get("askPx") or 0) or p
                    okx[base] = {"price": p, "vol": float(t.get("volCcy24h") or 0) * p, "spread_pct": ((ba - bb) / p) * 100.0}
    except Exception: pass

    bn_fapi = {sym: d for sym, d in bn_fapi.items() if d["base"] in okx or d["base"] in mexc}

    try:
        r = SESSION.get(f"{OKX_API}/public/open-interest", params={"instType": "SWAP"}, timeout=4.0).json()
        for item in r.get("data", list()):
            inst = item.get("instId", "")
            if inst.endswith("-USDT-SWAP"):
                okx_oi[inst.replace("-USDT-SWAP", "")] = float(item.get("oiCcy") or 0)
    except Exception: pass

    for base, d in okx.items():
        d["oi_usdt"] = okx_oi.get(base, 0.0) * d["price"]
    return bn_fapi, bn_spot_px, mexc, okx

def fetch_binance_book_obi(sym, levels=20):
    get_pair = itemgetter(0, 1)
    for url in (f"{BN_FAPI}/depth", f"{BN_VIS}/depth"):
        try:
            r = SESSION.get(url, params={"symbol": sym, "limit": levels}, timeout=2.5)
            if r.status_code == 200:
                data = r.json()
                bids, asks = data.get("bids", list()), data.get("asks", list())
                if bids and asks:
                    b_usd = sum(float(p) * float(q) for p, q in map(get_pair, bids))
                    a_usd = sum(float(p) * float(q) for p, q in map(get_pair, asks))
                    return b_usd / max(a_usd, 1e-9)
        except Exception: pass
    try:
        base = sym.replace("USDT", "")
        r = SESSION.get(f"{OKX_API}/market/books", params={"instId": f"{base}-USDT-SWAP", "sz": str(levels)}, timeout=3.0).json()
        data = r.get("data", list())
        if data:
            top_book = next(iter(data))
            bids, asks = top_book.get("bids", list()), top_book.get("asks", list())
            b_usd = sum(float(p) * float(q) for p, q in map(get_pair, bids))
            a_usd = sum(float(p) * float(q) for p, q in map(get_pair, asks))
            return b_usd / max(a_usd, 1e-9)
    except Exception: pass
    return 1.0

def _parse_ohlcv_rows(raw_rows):
    pick = itemgetter(1, 2, 3, 4, 5)
    parsed = [pick(x) for x in raw_rows if len(x) >= 6]
    return pd.DataFrame() if len(parsed) < 35 else pd.DataFrame(parsed, columns=["open", "high", "low", "close", "volume"], dtype=float)

def fetch_candles(base, bar="15m", limit=80):
    sym = f"{base}USDT"
    bn_bar = {"5m": "5m", "15m": "15m", "1H": "1h", "4H": "4h"}.get(bar, "15m")
    for url in (f"{BN_FAPI}/klines", f"{BN_VIS}/klines"):
        try:
            r = SESSION.get(url, params={"symbol": sym, "interval": bn_bar, "limit": limit}, timeout=3.0)
            if r.status_code == 200 and isinstance(r.json(), list):
                df = _parse_ohlcv_rows(r.json())
                if not df.empty: return df
        except Exception: pass
    try:
        r = SESSION.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, timeout=3.5).json()
        df = _parse_ohlcv_rows(list(reversed(r.get("data", list()))))
        if not df.empty: return df
    except Exception: pass
    return pd.DataFrame()

def get_btc_regime_context():
    try:
        btc15, btc1h = fetch_candles("BTC", "15m", 35), fetch_candles("BTC", "1H", 55)
        if len(btc15) >= 20 and len(btc1h) >= 50:
            bp = closed_val(btc1h["close"])
            e20, e50 = float(ema_s(btc1h["close"], 20).iloc[-2]), float(ema_s(btc1h["close"], 50).iloc[-2])
            adx_btc = calc_adx(btc15, 14)
            chg_1h = ((bp - float(btc1h["close"].iloc[-3])) / float(btc1h["close"].iloc[-3])) * 100.0
            bias = "BULL" if (bp > e20 and e20 >= e50) else ("BEAR" if (bp < e20 and e20 <= e50) else "RANGE")
            return bias, round(adx_btc, 1), abs(chg_1h) >= 1.50
    except Exception: pass
    return "UNKNOWN", 0.0, True
def _eval_liquidity_sweep(c, bn_fapi, bn_spot_px, mexc, okx, btc_bias, timing_bonus, sess):
    try:
        if btc_bias not in ("BULL", "BEAR"): return None
        sym, base = c["sym"], c["base"]
        bn_d = bn_fapi.get(sym)
        if not bn_d or bn_d["price"] <= 0: return None
        bn_px = bn_d["price"]
        vol_m = round(bn_d["vol"] / 1_000_000, 1)
        if vol_m < 35.0: return None

        od, mexc_d = okx.get(base, dict()), mexc.get(base, dict())
        ref_px = od.get("price") or bn_spot_px.get(sym) or bn_px
        if abs(bn_px - ref_px) / bn_px * 100.0 > MAX_VENUE_BASIS_PCT: return None
        if od and od.get("spread_pct", 0.0) > 0.16: return None

        df15, df1h, df4h = fetch_candles(base, "15m", 65), fetch_candles(base, "1H", 65), fetch_candles(base, "4H", 55)
        if len(df15) < 35 or len(df1h) < 55 or len(df4h) < 35: return None

        close_4h, e20_4h = closed_val(df4h["close"]), float(ema_s(df4h["close"], 20).iloc[-2])
        close_1h = closed_val(df1h["close"])
        e20_1h, e50_1h = float(ema_s(df1h["close"], 20).iloc[-2]), float(ema_s(df1h["close"], 50).iloc[-2])
        e20_15 = float(ema_s(df15["close"], 20).iloc[-2])
        adx_1h, adx_15 = calc_adx(df1h, 14), calc_adx(df15, 14)
        atr15_pct = (calc_atr(df15, 14) / bn_px) * 100.0
        rsi_1h, rsi_15 = calc_rsi(df1h["close"], 14), calc_rsi(df15["close"], 14)
        vwap_z = calc_vwap_zscore(df15, window=24)

        if adx_1h < 20.0: return None

        b_prev, b_last = df15.iloc[-3], df15.iloc[-2]
        lookback = df15.iloc[-27:-3]
        swing_high, swing_low = float(lookback["high"].max()), float(lookback["low"].min())
        avg_vol = float(lookback["volume"].mean())

        c15, o15 = float(b_last["close"]), float(b_last["open"])
        low_2bar = min(float(b_prev["low"]), float(b_last["low"]))
        high_2bar = max(float(b_prev["high"]), float(b_last["high"]))
        v_peak = max(float(b_prev["volume"]), float(b_last["volume"]))
        vol_ratio = min(v_peak / max(avg_vol, 1e-9), 4.0)

        if vol_ratio < 1.15: return None

        signal_dir, strat_note = None, ""
        if low_2bar < swing_low and c15 > swing_low and c15 > o15 and c15 > e20_15 and close_1h > e20_1h >= e50_1h and btc_bias == "BULL" and 42.0 <= rsi_1h <= 66.0:
            signal_dir, strat_note = "LONG", "LIQ-SWEEP (15m Reclaim + 1H/4H Bull)"
        elif high_2bar > swing_high and c15 < swing_high and c15 < o15 and c15 < e20_15 and close_1h < e20_1h <= e50_1h and btc_bias == "BEAR" and 34.0 <= rsi_1h <= 58.0:
            signal_dir, strat_note = "SHORT", "LIQ-SWEEP (15m Reject + 1H/4H Bear)"
        elif c15 > float(lookback["high"].iloc[-6:].max()) and c15 > o15 and c15 > e20_15 and close_1h > e20_1h >= e50_1h and adx_1h >= 22.0 and btc_bias == "BULL" and 48.0 <= rsi_1h <= 68.0:
            signal_dir, strat_note = "LONG", "MOM-FLOW (1H Trend + RVOL Breakout)"
        elif c15 < float(lookback["low"].iloc[-6:].min()) and c15 < o15 and c15 < e20_15 and close_1h < e20_1h <= e50_1h and adx_1h >= 22.0 and btc_bias == "BEAR" and 32.0 <= rsi_1h <= 52.0:
            signal_dir, strat_note = "SHORT", "MOM-FLOW (1H Trend + RVOL Breakdown)"

        if not signal_dir or abs(bn_px - c15) / c15 * 100.0 > 0.65: return None

        depth_obi = fetch_binance_book_obi(sym, levels=20)
        fund, oi_usdt = mexc_d.get("fund", 0.0), od.get("oi_usdt", 0.0)
        htf_ok = (close_4h > e20_4h) if signal_dir == "LONG" else (close_4h < e20_4h)
        vol_bonus = 5 if vol_m >= 100.0 else 3

        score = min(100, int(
            43 + (vol_ratio * 6) + (min(adx_1h, 40) * 0.4)
            + (6 if htf_ok else 0) + vol_bonus
            + (10 if (signal_dir == "LONG" and depth_obi > 1.35) or (signal_dir == "SHORT" and depth_obi < 0.72) else 4)
            + timing_bonus
        ))

        is_safe = bool(
            htf_ok and vol_ratio >= 1.25 and score >= 75
            and ((signal_dir == "LONG" and depth_obi >= 1.25 and fund <= 0.0008)
                 or (signal_dir == "SHORT" and depth_obi <= 0.80 and fund >= -0.0008))
        )

        return {
            "SAFE": is_safe, "Symbol": sym, "Direction": signal_dir, "Price": round(bn_px, 6),
            "24h Vol ($M)": vol_m, "15m ATR %": round(max(atr15_pct, 0.25), 3),
            "15m ADX": round(adx_15, 1), "15m RSI": round(rsi_15, 1), "5m RSI": round(rsi_15, 1),
            "VWAP Z-SD": vwap_z, "Total Score": score, "Score": score,
            "Strategy Note": strat_note, "Session": sess,
            "RVOL": round(vol_ratio, 2), "L2 OBI": round(depth_obi, 2), "OBI": round(depth_obi, 2),
            "OI ($M)": round(oi_usdt / 1_000_000, 2), "Funding %": round(fund * 100, 4),
            "1H ADX": round(adx_1h, 1), "1H RSI": round(rsi_1h, 1)
        }
    except Exception:
        return None

def run_swing_scan(*args, **kwargs):
    sess, timing_bonus = get_session_astro_timing()
    empty_cols = ["SAFE", "Symbol", "Direction", "Price", "24h Vol ($M)", "15m ATR %", "15m ADX", "15m RSI", "VWAP Z-SD", "Total Score", "Strategy Note", "RVOL", "L2 OBI", "OI ($M)", "Funding %", "1H ADX", "1H RSI"]

    if sess == "US-OPEN-PAUSE":
        return pd.DataFrame(columns=empty_cols), None, 0, "⏸️ US-Open Whipsaw Guard (07:15–07:50 PM PKT) — Auto-resuming at 07:50 PM PKT.", "PAUSE", 0.0

    bn_fapi, bn_spot_px, mexc, okx = fetch_universe()
    btc_bias, adx_btc, btc_shock = get_btc_regime_context()

    if btc_shock or btc_bias not in ("BULL", "BEAR"):
        return pd.DataFrame(columns=empty_cols), None, 0, f"⚠️ BTC Trend Filter Active (BTC: {btc_bias}, ADX {adx_btc}) — Waiting for clear BULL/BEAR trend.", btc_bias, adx_btc

    candidates = sorted([{"base": d["base"], "sym": sym, "vol": d["vol"]} for sym, d in bn_fapi.items()], key=lambda x: x["vol"], reverse=True)[:45]
    rows = list()
    with ThreadPoolExecutor(max_workers=12) as pool:
        for res in [f.result() for f in [pool.submit(_eval_liquidity_sweep, c, bn_fapi, bn_spot_px, mexc, okx, btc_bias, timing_bonus, sess) for c in candidates]]:
            if res: rows.append(res)

    if not rows:
        return pd.DataFrame(columns=empty_cols), None, len(candidates), f"✅ Scanned {len(candidates)} pairs ($35M+ Vol, {sess}) | BTC: {btc_bias} (ADX {adx_btc}) | No high-conviction setups.", btc_bias, adx_btc

    df_results = pd.DataFrame(rows).sort_values(
        by=["SAFE", "Total Score", "24h Vol ($M)"],
        ascending=[False, False, False]
    ).reset_index(drop=True)
    safe_count = int(df_results["SAFE"].sum())
    top_sig = df_results.iloc.to_dict()
    return df_results, top_sig, len(candidates), f"✅ Scanned {len(candidates)} pairs ($35M+ Vol, {sess}) | BTC: {btc_bias} (ADX {adx_btc}) | {len(rows)} setup(s), {safe_count} SAFE.", btc_bias, adx_btc
