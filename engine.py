import re
import json
import time
import random
import string
import pytz
import requests
import numpy as np
import pandas as pd
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

try:
    import websocket
    WS_AVAILABLE = True
except Exception:
    WS_AVAILABLE = False

try:
    from tradingview_ta import get_multiple_analysis, Interval as TaInterval
    TV_TA_AVAILABLE = True
except Exception:
    TV_TA_AVAILABLE = False

PROTO = "https" + chr(58) + chr(47) + chr(47)
WSS_PROTO = "wss" + chr(58) + chr(47) + chr(47)
TV_WS_URL = WSS_PROTO + chr(46).join(["data", "tradingview", "com"]) + "/socket.io/websocket"
TV_ORIGIN = PROTO + chr(46).join(["www", "tradingview", "com"])
BINANCE_FAPI = PROTO + chr(46).join(["fapi", "binance", "com"]) + "/fapi/v1"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
MEXC_API = PROTO + chr(46).join(["contract", "mexc", "com"]) + "/api/v1/contract"
HEADERS = {"User-Agent": "Mozilla/5.0"}

CRYPTO_WATCHLIST = [
    ("BINANCE", "BTCUSDT.P", "BTCUSDT", "BTC"),
    ("BINANCE", "ETHUSDT.P", "ETHUSDT", "ETH"),
    ("BINANCE", "SOLUSDT.P", "SOLUSDT", "SOL"),
    ("BINANCE", "BNBUSDT.P", "BNBUSDT", "BNB"),
    ("BINANCE", "XRPUSDT.P", "XRPUSDT", "XRP"),
    ("BINANCE", "DOGEUSDT.P", "DOGEUSDT", "DOGE"),
    ("BINANCE", "ADAUSDT.P", "ADAUSDT", "ADA"),
    ("BINANCE", "AVAXUSDT.P", "AVAXUSDT", "AVAX"),
    ("BINANCE", "LINKUSDT.P", "LINKUSDT", "LINK"),
    ("BINANCE", "SUIUSDT.P", "SUIUSDT", "SUI"),
    ("BINANCE", "PEPEUSDT.P", "PEPEUSDT", "PEPE"),
    ("BINANCE", "NEARUSDT.P", "NEARUSDT", "NEAR"),
    ("BINANCE", "APTUSDT.P", "APTUSDT", "APT"),
    ("BINANCE", "INJUSDT.P", "INJUSDT", "INJ"),
    ("BINANCE", "OPUSDT.P", "OPUSDT", "OP"),
    ("BINANCE", "ARBUSDT.P", "ARBUSDT", "ARB"),
    ("BINANCE", "TIAUSDT.P", "TIAUSDT", "TIA"),
    ("BINANCE", "SEIUSDT.P", "SEIUSDT", "SEI"),
    ("BINANCE", "RENDERUSDT.P", "RENDERUSDT", "RENDER"),
    ("BINANCE", "FETUSDT.P", "FETUSDT", "FET"),
    ("BINANCE", "WIFUSDT.P", "WIFUSDT", "WIF"),
    ("BINANCE", "TONUSDT.P", "TONUSDT", "TON"),
    ("BINANCE", "AAVEUSDT.P", "AAVEUSDT", "AAVE"),
    ("BINANCE", "LTCUSDT.P", "LTCUSDT", "LTC"),
    ("BINANCE", "BCHUSDT.P", "BCHUSDT", "BCH"),
    ("BINANCE", "FILUSDT.P", "FILUSDT", "FIL"),
    ("BINANCE", "ATOMUSDT.P", "ATOMUSDT", "ATOM"),
    ("BINANCE", "DOTUSDT.P", "DOTUSDT", "DOT"),
    ("BINANCE", "ETCUSDT.P", "ETCUSDT", "ETC"),
    ("BINANCE", "UNIUSDT.P", "UNIUSDT", "UNI"),
    ("BINANCE", "ORDIUSDT.P", "ORDIUSDT", "ORDI"),
    ("BINANCE", "STXUSDT.P", "STXUSDT", "STX"),
    ("BINANCE", "IMXUSDT.P", "IMXUSDT", "IMX"),
    ("BINANCE", "RUNEUSDT.P", "RUNEUSDT", "RUNE"),
    ("BINANCE", "ENAUSDT.P", "ENAUSDT", "ENA"),
    ("BINANCE", "ONDOUSDT.P", "ONDOUSDT", "ONDO"),
    ("BINANCE", "WLDUSDT.P", "WLDUSDT", "WLD"),
    ("BINANCE", "TAOUSDT.P", "TAOUSDT", "TAO"),
]

METALS_FOREX_WATCHLIST = [
    ("BINANCE", "XAUUSDT", "XAUUSDT", "XAU"),
    ("OANDA", "XAUUSD", "XAUUSD", "XAU"),
    ("OANDA", "XAGUSD", "XAGUSD", "XAG"),
    ("OANDA", "EURUSD", "EURUSD", "EURUSD"),
    ("OANDA", "GBPUSD", "GBPUSD", "GBPUSD"),
    ("OANDA", "USDJPY", "USDJPY", "USDJPY"),
    ("FOREXCOM", "NAS100", "NAS100", "NAS100"),
]
def _tv_pack(func, args):
    payload = json.dumps({"m": func, "p": args}, separators=(",", ":"))
    return f"~m~{len(payload)}~m~{payload}"

def _tv_rand_id(prefix):
    chars = string.ascii_lowercase + string.digits
    return prefix + "".join(random.choice(chars) for _ in range(12))

def fetch_tv_websocket_candles(full_symbol, tf="15m", n_bars=110):
    if not WS_AVAILABLE:
        return pd.DataFrame()
    tv_res = {"1m": "1", "5m": "5", "15m": "15", "1H": "60", "4H": "240", "1D": "1D"}.get(tf, "15")
    chart_session = _tv_rand_id("cs_")
    ws = None
    try:
        ws = websocket.create_connection(
            TV_WS_URL,
            header=[f"Origin: {TV_ORIGIN}", "User-Agent: Mozilla/5.0"],
            timeout=4.0,
        )
        ws.send(_tv_pack("set_auth_token", ["unauthorized_user_token"]))
        ws.send(_tv_pack("chart_create_session", [chart_session, ""]))
        sym_cfg = json.dumps({"symbol": full_symbol, "adjustment": "splits"})
        ws.send(_tv_pack("resolve_symbol", [chart_session, "sds_sym_1", f"={sym_cfg}"]))
        ws.send(_tv_pack("create_series", [chart_session, "sds_1", "s1", "sds_sym_1", tv_res, n_bars, ""]))

        raw_chunks = ""
        deadline = time.time() + 3.5
        while time.time() < deadline:
            msg = ws.recv()
            if not msg:
                break
            if "~h~" in msg:
                for h in re.findall(r"~m~\d+~m~~h~\d+", msg):
                    ws.send(h)
            raw_chunks += msg
            if "series_completed" in msg or "symbol_error" in msg:
                break

        bars = []
        for m in re.finditer(r"~m~(\d+)~m~", raw_chunks):
            start = m.end()
            length = int(m.group(1))
            chunk = raw_chunks[start:start + length]
            if not chunk.startswith("{"):
                continue
            data = json.loads(chunk)
            if data.get("m") in ("timescale_update", "du"):
                series = data.get("p", [None, {}])[1]
                s_data = series.get("sds_1", {}).get("s", [])
                for item in s_data:
                    v = item.get("v", [])
                    if len(v) >= 5:
                        bars.append({
                            "open": float(v[1]),
                            "high": float(v[2]),
                            "low": float(v[3]),
                            "close": float(v[4]),
                            "volume": float(v[5]) if len(v) >= 6 else 1.0,
                        })
        if len(bars) >= 30:
            return pd.DataFrame(bars[-n_bars:])
    except Exception:
        pass
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
    return pd.DataFrame()

def fetch_smc_candles(exchange, tv_sym, base, tf="15m", n_bars=110):
    df_tv = fetch_tv_websocket_candles(f"{exchange}:{tv_sym}", tf=tf, n_bars=n_bars)
    if len(df_tv) >= 30:
        return df_tv, "TV-WebSocket"

    if exchange == "BINANCE" and tv_sym.endswith(".P"):
        try:
            b_bar = {"1m": "1m", "5m": "5m", "15m": "15m", "1H": "1h", "4H": "4h", "1D": "1d"}.get(tf, "15m")
            r = requests.get(
                f"{BINANCE_FAPI}/klines",
                params={"symbol": f"{base}USDT", "interval": b_bar, "limit": min(n_bars, 150)},
                headers=HEADERS,
                timeout=3.0,
            ).json()
            if isinstance(r, list) and len(r) >= 30:
                rows = [{"open": float(x[1]), "high": float(x[2]), "low": float(x[3]), "close": float(x[4]), "volume": float(x[5])} for x in r]
                return pd.DataFrame(rows), "TV-Backup(Binance)"
        except Exception:
            pass

        try:
            okx_bar = {"1m": "1m", "5m": "5m", "15m": "15m", "1H": "1H", "4H": "4H", "1D": "1D"}.get(tf, "15m")
            r = requests.get(
                f"{OKX_API}/market/candles",
                params={"instId": f"{base}-USDT-SWAP", "bar": okx_bar, "limit": str(min(n_bars, 150))},
                headers=HEADERS,
                timeout=3.0,
            ).json()
            rows = [{"open": float(x[1]), "high": float(x[2]), "low": float(x[3]), "close": float(x[4]), "volume": float(x[5])} for x in reversed(r.get("data", []))]
            if len(rows) >= 30:
                return pd.DataFrame(rows), "TV-Backup(OKX)"
        except Exception:
            pass

        try:
            m_bar = {"1m": "Min1", "5m": "Min5", "15m": "Min15", "1H": "Min60", "4H": "Hour4", "1D": "Day1"}.get(tf, "Min15")
            r = requests.get(
                f"{MEXC_API}/kline/{base}_USDT",
                params={"interval": m_bar},
                headers=HEADERS,
                timeout=3.0,
            ).json().get("data", {})
            df_m = pd.DataFrame({
                "open": r.get("open", [])[-n_bars:],
                "high": r.get("high", [])[-n_bars:],
                "low": r.get("low", [])[-n_bars:],
                "close": r.get("close", [])[-n_bars:],
                "volume": r.get("vol", [])[-n_bars:],
            }, dtype=float)
            if len(df_m) >= 30:
                return df_m, "TV-Backup(MEXC)"
        except Exception:
            pass

    return pd.DataFrame(), "None"
def prefilter_active_symbols(watchlist, style="Scalp", top_n=45):
    if not TV_TA_AVAILABLE or len(watchlist) <= top_n:
        return watchlist[:top_n]
    try:
        ta_tf = TaInterval.INTERVAL_15_MINUTES if style == "Scalp" else TaInterval.INTERVAL_1_HOUR
        screener_map = {}
        for item in watchlist:
            ex, tv_sym, disp, base = item
            scr = "crypto" if ex == "BINANCE" else ("cfd" if ex in ("FOREXCOM", "TVC") else "forex")
            screener_map.setdefault(scr, []).append((f"{ex}:{tv_sym}", item))

        scored = []
        for scr, items in screener_map.items():
            syms = [x[0] for x in items]
            lookup = dict(items)
            res = get_multiple_analysis(screener=scr, interval=ta_tf, symbols=syms)
            for k, analysis in (res or {}).items():
                if not analysis:
                    continue
                ind = analysis.indicators
                adx = float(ind.get("ADX") or 15.0)
                rsi = float(ind.get("RSI") or 50.0)
                chg = abs(float(ind.get("change") or 0.0))
                activity = adx + (chg * 8.0) + (abs(rsi - 50.0) * 0.6)
                scored.append((activity, lookup[k]))
        if scored:
            scored.sort(key=lambda x: x[0], reverse=True)
            return [x[1] for x in scored[:top_n]]
    except Exception:
        pass
    return watchlist[:top_n]

def compute_volume_profile_poc(df, bins=24):
    sub = df.tail(60)
    lo, hi = float(sub["low"].min()), float(sub["high"].max())
    if hi <= lo:
        return float(sub["close"].iloc[-1])
    edges = np.linspace(lo, hi, bins + 1)
    tp = (sub["high"] + sub["low"] + sub["close"]) / 3.0
    hist, _ = np.histogram(tp.values, bins=edges, weights=sub["volume"].values)
    max_idx = int(np.argmax(hist))
    return float((edges[max_idx] + edges[max_idx + 1]) / 2.0)

def detect_untested_engulfing(df):
    if len(df) < 12:
        return None, None
    bull_zone, bear_zone = None, None
    cur_px = float(df["close"].iloc[-1])
    for i in range(len(df) - 10, len(df) - 2):
        o1, c1 = float(df["open"].iloc[i]), float(df["close"].iloc[i])
        o2, c2 = float(df["open"].iloc[i + 1]), float(df["close"].iloc[i + 1])
        h2, l2 = float(df["high"].iloc[i + 1]), float(df["low"].iloc[i + 1])
        subsequent_low = float(df["low"].iloc[i + 2:].min())
        subsequent_high = float(df["high"].iloc[i + 2:].max())
        if c1 < o1 and c2 > o2 and c2 > o1 and abs(c2 - o2) > abs(c1 - o1) * 1.1:
            if subsequent_low > l2 and cur_px >= l2 * 0.996:
                bull_zone = (l2, max(o2, c1))
        if c1 > o1 and c2 < o2 and c2 < o1 and abs(c2 - o2) > abs(c1 - o1) * 1.1:
            if subsequent_high < h2 and cur_px <= h2 * 1.004:
                bear_zone = (min(o2, c1), h2)
    return bull_zone, bear_zone

def detect_breaker_and_fvg_zones(df):
    if len(df) < 18:
        return None, None
    bull_res, bear_res = None, None

    for i in range(len(df) - 16, len(df) - 3):
        o_b, c_b = float(df["open"].iloc[i]), float(df["close"].iloc[i])
        l_b, h_b = float(df["low"].iloc[i]), float(df["high"].iloc[i])
        if c_b > o_b:
            post_low = float(df["low"].iloc[i + 1:i + 5].min())
            post_close = float(df["close"].iloc[-1])
            if post_low < l_b and post_close > h_b:
                bull_res = {"bb": (l_b, h_b), "fvg": None, "overlap": False}
        elif c_b < o_b:
            post_high = float(df["high"].iloc[i + 1:i + 5].max())
            post_close = float(df["close"].iloc[-1])
            if post_high > h_b and post_close < l_b:
                bear_res = {"bb": (l_b, h_b), "fvg": None, "overlap": False}

    for i in range(len(df) - 12, len(df) - 2):
        h0, l0 = float(df["high"].iloc[i]), float(df["low"].iloc[i])
        o1, c1 = float(df["open"].iloc[i + 1]), float(df["close"].iloc[i + 1])
        h1, l1 = float(df["high"].iloc[i + 1]), float(df["low"].iloc[i + 1])
        h2, l2 = float(df["high"].iloc[i + 2]), float(df["low"].iloc[i + 2])
        body1 = abs(c1 - o1)
        rng1 = max(h1 - l1, 1e-9)

        if l2 > h0 and c1 > o1 and (body1 / rng1) >= 0.45:
            if bull_res is None:
                bull_res = {"bb": None, "fvg": (h0, l2), "overlap": False}
            else:
                bull_res["fvg"] = (h0, l2)
                if bull_res["bb"] is not None:
                    bb_l, bb_h = bull_res["bb"]
                    if max(bb_l, h0) <= min(bb_h, l2):
                        bull_res["overlap"] = True

        if h2 < l0 and c1 < o1 and (body1 / rng1) >= 0.45:
            if bear_res is None:
                bear_res = {"bb": None, "fvg": (h2, l0), "overlap": False}
            else:
                bear_res["fvg"] = (h2, l0)
                if bear_res["bb"] is not None:
                    bb_l, bb_h = bear_res["bb"]
                    if max(bb_l, h2) <= min(bb_h, l0):
                        bear_res["overlap"] = True

    return bull_res, bear_res

def get_amd_phase_pkt():
    pkt = pytz.timezone("Asia/Karachi")
    now = datetime.now(pkt)
    hr = now.hour + now.minute / 60.0
    if 5.0 <= hr < 12.0:
        return "ASIA-ACCUM"
    if (12.0 <= hr < 14.5) or (17.5 <= hr < 20.25):
        return "Sweep-Window"
    if (14.5 <= hr < 17.5) or (20.25 <= hr < 22.25):
        return "DISTRIBUTION"
    return "NY-LATE"

def get_session_timing_info():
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
        status = "ROLLOVER — 1H Candle Close (:58–:04)"
    elif w_us_peak:
        status = "OPTIMAL — US Post-Open Peak (08:05–09:30 PM PKT)"
    elif w_london:
        status = "ACTIVE — London Window (02:05–03:15 PM PKT)"
    elif w_eu_day:
        status = "ACTIVE — EU Daytime Window (04:05–06:45 PM PKT)"
    elif w_asia:
        status = "ACTIVE — Late Asia Window (11:05 AM–12:30 PM PKT)"
    else:
        status = "OFF-PEAK — Outside Safe PKT Windows"

    return {
        "pkt_time": now.strftime("%I:%M:%S %p PKT"),
        "status": status,
        "in_safe_window": (w_asia or w_london or w_eu_day or w_us_peak) and (not rollover_pause),
        "amd": get_amd_phase_pkt(),
    }

def get_btc_market_regime():
    df_btc, _ = fetch_smc_candles("BINANCE", "BTCUSDT.P", "BTC", "1H", 40)
    if len(df_btc) < 25:
        return "NEUTRAL", 0.0
    c = df_btc["close"]
    cur = float(c.iloc[-1])
    prev_12h = float(c.iloc[-13])
    ema20 = float(c.ewm(span=20, adjust=False).mean().iloc[-1])
    chg_pct = ((cur - prev_12h) / max(prev_12h, 1e-9)) * 100.0
    if chg_pct >= 0.85 and cur > ema20:
        return "BULLISH", round(chg_pct, 2)
    if chg_pct <= -0.85 and cur < ema20:
        return "BEARISH", round(chg_pct, 2)
    return "NEUTRAL", round(chg_pct, 2)
def evaluate_smc_symbol(item, style="Scalp", btc_regime="NEUTRAL"):
    ex, tv_sym, disp, base = item
    time.sleep(0.02)

    if style == "Scalp":
        htf0, htf1, htf2, ltf = "4H", "1H", "15m", "5m"
    else:
        htf0, htf1, htf2, ltf = "1D", "4H", "1H", "15m"

    df_htf0, _ = fetch_smc_candles(ex, tv_sym, base, htf0, 80)
    df_htf1, src = fetch_smc_candles(ex, tv_sym, base, htf1, 110)
    df_htf2, _ = fetch_smc_candles(ex, tv_sym, base, htf2, 100)
    df_ltf, _ = fetch_smc_candles(ex, tv_sym, base, ltf, 110)

    if len(df_htf0) < 50 or len(df_htf1) < 55 or len(df_htf2) < 40 or len(df_ltf) < 45:
        return None

    px = float(df_ltf["close"].iloc[-1])
    closed_ltf = float(df_ltf["close"].iloc[-2])
    if px <= 0:
        return None

    # 1. 4H Macro Bias & Overhead Ceiling/Floor Check
    htf0_ema50 = float(df_htf0["close"].ewm(span=50, adjust=False).mean().iloc[-1])
    htf0_major_hi = float(df_htf0["high"].iloc[-30:-1].max())
    htf0_major_lo = float(df_htf0["low"].iloc[-30:-1].min())
    htf0_bull_ok = (px >= htf0_ema50 * 0.996) and ((htf0_major_hi - px) / px >= 0.0075)
    htf0_bear_ok = (px <= htf0_ema50 * 1.004) and ((px - htf0_major_lo) / px >= 0.0075)

    # 2. 1H Trend Alignment
    htf_close = df_htf1["close"]
    ema20 = float(htf_close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(htf_close.ewm(span=50, adjust=False).mean().iloc[-1])
    ema90 = float(htf_close.ewm(span=90, adjust=False).mean().iloc[-1])

    htf_bull_trend = htf0_bull_ok and (px > ema90) and (ema20 >= ema50 * 0.999)
    htf_bear_trend = htf0_bear_ok and (px < ema90) and (ema20 <= ema50 * 1.001)

    prev_htf1_hi = float(df_htf1["high"].iloc[-2])
    prev_htf1_lo = float(df_htf1["low"].iloc[-2])
    htf2_near_hi = float(df_htf2["high"].iloc[-18:-2].max())
    htf2_near_lo = float(df_htf2["low"].iloc[-18:-2].min())
    htf2_major_hi = float(df_htf2["high"].iloc[-45:-2].max())
    htf2_major_lo = float(df_htf2["low"].iloc[-45:-2].min())

    # 3. Fresh Sweep (<= 10 LTF bars) + Anti-Chase + Exhaustion Guard
    sweep_low = float(df_ltf["low"].iloc[-10:].min())
    sweep_high = float(df_ltf["high"].iloc[-10:].max())
    prior_pool_lo = float(df_ltf["low"].iloc[-45:-10].min())
    prior_pool_hi = float(df_ltf["high"].iloc[-45:-10].max())

    max_chase = 0.0075 if style == "Scalp" else 0.0150
    not_chased_long = ((px - sweep_low) / max(sweep_low, 1e-9)) <= max_chase
    not_chased_short = ((sweep_high - px) / max(px, 1e-9)) <= max_chase

    # Block shorts if major sell-side liquidity was already swept; block longs if buy-side highs already swept
    ssl_exhausted = sweep_low <= htf2_major_lo
    bsl_exhausted = sweep_high >= htf2_major_hi

    bull_sweep = (not bsl_exhausted) and (sweep_low <= prior_pool_lo or sweep_low <= htf2_near_lo or sweep_low <= prev_htf1_lo) and (px > prior_pool_lo) and not_chased_long
    bear_sweep = (not ssl_exhausted) and (sweep_high >= prior_pool_hi or sweep_high >= htf2_near_hi or sweep_high >= prev_htf1_hi) and (px < prior_pool_hi) and not_chased_short

    idm_hi = float(df_ltf["high"].iloc[-14:-3].max())
    idm_lo = float(df_ltf["low"].iloc[-14:-3].min())
    bull_mss = bull_sweep and (closed_ltf > idm_hi) and (px > idm_hi)
    bear_mss = bear_sweep and (closed_ltf < idm_lo) and (px < idm_lo)

    last_o, last_c = float(df_ltf["open"].iloc[-1]), float(df_ltf["close"].iloc[-1])
    prev_o, prev_c = float(df_ltf["open"].iloc[-2]), float(df_ltf["close"].iloc[-2])
    bull_near = bull_sweep and (not bull_mss) and (last_c > last_o or prev_c > prev_o) and (px >= idm_hi * 0.993)
    bear_near = bear_sweep and (not bear_mss) and (last_c < last_o or prev_c < prev_o) and (px <= idm_lo * 1.007)

    want_long = (bull_mss or bull_near) and htf_bull_trend
    want_short = (bear_mss or bear_near) and htf_bear_trend

    is_altcoin = (ex == "BINANCE") and (base not in ("BTC", "XAU"))
    if is_altcoin:
        if btc_regime == "BULLISH" and want_short:
            want_short = False
        elif btc_regime == "BEARISH" and want_long:
            want_long = False

    if not (want_long or want_short):
        return None

    direction = "LONG" if want_long else "SHORT"
    poc = compute_volume_profile_poc(df_htf2)
    bull_eng, bear_eng = detect_untested_engulfing(df_htf2)
    bull_zones, bear_zones = detect_breaker_and_fvg_zones(df_ltf)
    zones = bull_zones if direction == "LONG" else bear_zones
    amd_phase = get_amd_phase_pkt()

    ltf_close = df_ltf["close"]
    ema9_ltf = float(ltf_close.ewm(span=9, adjust=False).mean().iloc[-2])
    ema21_ltf = float(ltf_close.ewm(span=21, adjust=False).mean().iloc[-2])
    ema9_21_bull = (ema9_ltf > ema21_ltf) and (closed_ltf > ema9_ltf)
    ema9_21_bear = (ema9_ltf < ema21_ltf) and (closed_ltf < ema9_ltf)

    zone_low, zone_high = None, None
    if zones:
        if zones["overlap"] and zones["bb"] and zones["fvg"]:
            zone_low = max(zones["bb"][0], zones["fvg"][0])
            zone_high = min(zones["bb"][1], zones["fvg"][1])
        elif zones["bb"]:
            zone_low, zone_high = zones["bb"]
        elif zones["fvg"]:
            zone_low, zone_high = zones["fvg"]

    safe_entry = px
    in_entry_zone = True
    if zone_low is not None and zone_high is not None and zone_high >= zone_low:
        zone_mid = (zone_low + zone_high) / 2.0
        pad = px * (0.0025 if style == "Scalp" else 0.0050)
        in_entry_zone = (zone_low - pad) <= px <= (zone_high + pad)
        if not in_entry_zone:
            safe_entry = zone_mid

    is_enter_now = (bull_mss or bear_mss) and in_entry_zone
    if not is_enter_now and in_entry_zone:
        safe_entry = idm_hi if direction == "LONG" else idm_lo
    setup_state = "ENTRY NOW" if is_enter_now else "NEAR ENTRY"

    # 4. Strict Premium / Discount POC Rule (Buy Discount <= POC, Sell Premium >= POC)
    poc_tol = 0.0015 if style == "Scalp" else 0.0030
    if direction == "LONG" and safe_entry > poc * (1.0 + poc_tol):
        return None
    if direction == "SHORT" and safe_entry < poc * (1.0 - poc_tol):
        return None

    confluences = [setup_state, f"{htf0}+{htf1} Aligned", "Fresh Sweep"]
    score = 74 if is_enter_now else 70

    if bull_mss or bear_mss:
        confluences.append("IDM+MSS")
        score += 3
    else:
        confluences.append("Limit@Zone")

    if zones:
        if zones["overlap"]:
            confluences.append(f"{ltf} Breaker+FVG Overlap")
            score += 10
        elif zones["bb"]:
            confluences.append(f"{ltf} Breaker Block")
            score += 7
        elif zones["fvg"]:
            confluences.append(f"{ltf} FVG")
            score += 6

    if is_altcoin and ((direction == "LONG" and btc_regime == "BULLISH") or (direction == "SHORT" and btc_regime == "BEARISH")):
        confluences.append(f"BTC-{btc_regime}")
        score += 4

    if direction == "LONG":
        confluences.append("Discount<=POC")
        score += 3
        if bull_eng:
            confluences.append(f"{htf2} Untested Engulf")
            score += 5
        if sweep_low <= prev_htf1_lo:
            confluences.append(f"{htf1} Low Sweep")
            score += 4
    else:
        confluences.append("Premium>=POC")
        score += 3
        if bear_eng:
            confluences.append(f"{htf2} Untested Engulf")
            score += 5
        if sweep_high >= prev_htf1_hi:
            confluences.append(f"{htf1} High Sweep")
            score += 4

    if amd_phase in ("Sweep-Window", "DISTRIBUTION"):
        confluences.append(f"AMD:{amd_phase}")
        score += 3
    elif amd_phase == "NY-LATE" and style == "Scalp":
        confluences.append("Late-Session Penalty")
        score -= 10

    if (direction == "LONG" and ema9_21_bull) or (direction == "SHORT" and ema9_21_bear):
        confluences.append(f"{ltf} EMA9>21" if direction == "LONG" else f"{ltf} EMA9<21")
        score += 4

    if score < 70:
        return None
    score = min(score, 98)
    tier = "SAFE" if score >= 82 else "MODERATE"

    atr_ltf = float((df_ltf["high"] - df_ltf["low"]).tail(14).mean())
    min_sl, max_sl = (0.35, 1.85) if style == "Scalp" else (0.65, 3.20)
    poc_pad = max(atr_ltf * 0.30, safe_entry * 0.0015)

    if direction == "LONG":
        struct_floor = min(sweep_low, zone_low) if zone_low else sweep_low
        protected_sl = struct_floor - (atr_ltf * 0.35)
        if poc < safe_entry and protected_sl >= (poc - poc_pad):
            protected_sl = poc - poc_pad
            confluences.append("POC-Shield SL")

        sl_pct = ((safe_entry - protected_sl) / safe_entry) * 100.0
        if sl_pct < min_sl:
            protected_sl = safe_entry * (1.0 - min_sl / 100.0)
            sl_pct = min_sl
        elif sl_pct > max_sl:
            return None

        near_target = max(htf2_near_hi, prev_htf1_hi)
        major_target = max(htf2_major_hi, prev_htf1_hi)
        opposing_tp = major_target if score >= 86 else near_target
        if opposing_tp <= safe_entry * (1.0 + (sl_pct * 1.65) / 100.0):
            opposing_tp = safe_entry * (1.0 + (sl_pct * (2.15 if score >= 86 else 1.75)) / 100.0)
        tp_pct = ((opposing_tp - safe_entry) / safe_entry) * 100.0
    else:
        struct_ceil = max(sweep_high, zone_high) if zone_high else sweep_high
        protected_sl = struct_ceil + (atr_ltf * 0.35)
        if poc > safe_entry and protected_sl <= (poc + poc_pad):
            protected_sl = poc + poc_pad
            confluences.append("POC-Shield SL")

        sl_pct = ((protected_sl - safe_entry) / safe_entry) * 100.0
        if sl_pct < min_sl:
            protected_sl = safe_entry * (1.0 + min_sl / 100.0)
            sl_pct = min_sl
        elif sl_pct > max_sl:
            return None

        near_target = min(htf2_near_lo, prev_htf1_lo)
        major_target = min(htf2_major_lo, prev_htf1_lo)
        opposing_tp = major_target if score >= 86 else near_target
        if opposing_tp >= safe_entry * (1.0 - (sl_pct * 1.65) / 100.0):
            opposing_tp = safe_entry * (1.0 - (sl_pct * (2.15 if score >= 86 else 1.75)) / 100.0)
        tp_pct = ((safe_entry - opposing_tp) / safe_entry) * 100.0

    rr = round(tp_pct / max(sl_pct, 1e-6), 2)
    if rr < 1.65:
        return None

    return {
        "Symbol": disp,
        "State": setup_state,
        "Style": style,
        "Side": direction,
        "Score": score,
        "Tier": tier,
        "Entry": safe_entry,
        "Live_Px": px,
        "TP": opposing_tp,
        "TP_Pct": round(tp_pct, 2),
        "SL": protected_sl,
        "SL_Pct": round(sl_pct, 2),
        "RR": rr,
        "POC": poc,
        "AMD": amd_phase,
        "Confluence": " + ".join(confluences),
        "Source": src,
    }

def run_smc_scan(style="Scalp", include_metals_fx=True, max_workers=10):
    pkt = pytz.timezone("Asia/Karachi")
    now_pkt = datetime.now(pkt)
    is_fx_closed = (now_pkt.weekday() in (5, 6)) or (now_pkt.weekday() == 0 and now_pkt.hour < 4)

    watchlist = list(CRYPTO_WATCHLIST)
    if include_metals_fx:
        for item in METALS_FOREX_WATCHLIST:
            if item[0] == "BINANCE" or not is_fx_closed:
                watchlist.append(item)

    btc_regime, btc_chg = get_btc_market_regime()
    candidates = prefilter_active_symbols(watchlist, style=style, top_n=45)
    signals = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(evaluate_smc_symbol, item, style, btc_regime) for item in candidates]
        for f in futures:
            try:
                res = f.result()
                if res:
                    signals.append(res)
            except Exception:
                pass

    signals.sort(key=lambda x: (x["State"] == "ENTRY NOW", x["Score"], x["RR"]), reverse=True)
    status_label = f"{get_amd_phase_pkt()} | BTC:{btc_regime}({btc_chg:+}%)"
    return signals, len(candidates), status_label
