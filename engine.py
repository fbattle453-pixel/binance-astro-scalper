import pytz
import requests
import numpy as np
import pandas as pd
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

HEADERS = {"User-Agent": "Mozilla/5.0"}
TV_SCAN_URL = "https:" + chr(47) + chr(47) + chr(46).join(["scanner", "tradingview", "com"]) + "/crypto/scan"
TV_FX_URL = "https:" + chr(47) + chr(47) + chr(46).join(["scanner", "tradingview", "com"]) + "/forex/scan"
TV_CFD_URL = "https:" + chr(47) + chr(47) + chr(46).join(["scanner", "tradingview", "com"]) + "/cfd/scan"
OKX_API = "https:" + chr(47) + chr(47) + chr(46).join(["www", "okx", "com"]) + "/api/v5"
BN_FAPI = "https:" + chr(47) + chr(47) + chr(46).join(["fapi", "binance", "com"]) + "/fapi/v1"

CRYPTO_WATCHLIST = [
    ("BINANCE", "BTCUSDT.P", "BTCUSDT"), ("BINANCE", "ETHUSDT.P", "ETHUSDT"),
    ("BINANCE", "SOLUSDT.P", "SOLUSDT"), ("BINANCE", "BNBUSDT.P", "BNBUSDT"),
    ("BINANCE", "XRPUSDT.P", "XRPUSDT"), ("BINANCE", "DOGEUSDT.P", "DOGEUSDT"),
    ("BINANCE", "ADAUSDT.P", "ADAUSDT"), ("BINANCE", "AVAXUSDT.P", "AVAXUSDT"),
    ("BINANCE", "LINKUSDT.P", "LINKUSDT"), ("BINANCE", "DOTUSDT.P", "DOTUSDT"),
    ("BINANCE", "SUIUSDT.P", "SUIUSDT"), ("BINANCE", "APTUSDT.P", "APTUSDT"),
    ("BINANCE", "NEARUSDT.P", "NEARUSDT"), ("BINANCE", "ATOMUSDT.P", "ATOMUSDT"),
    ("BINANCE", "LTCUSDT.P", "LTCUSDT"), ("BINANCE", "BCHUSDT.P", "BCHUSDT"),
    ("BINANCE", "UNIUSDT.P", "UNIUSDT"), ("BINANCE", "AAVEUSDT.P", "AAVEUSDT"),
    ("BINANCE", "OPUSDT.P", "OPUSDT"), ("BINANCE", "ARBUSDT.P", "ARBUSDT"),
    ("BINANCE", "INJUSDT.P", "INJUSDT"), ("BINANCE", "TIAUSDT.P", "TIAUSDT"),
    ("BINANCE", "SEIUSDT.P", "SEIUSDT"), ("BINANCE", "RENDERUSDT.P", "RENDERUSDT"),
    ("BINANCE", "FETUSDT.P", "FETUSDT"), ("BINANCE", "TAOUSDT.P", "TAOUSDT"),
    ("BINANCE", "WIFUSDT.P", "WIFUSDT"), ("BINANCE", "PEPEUSDT.P", "PEPEUSDT"),
    ("BINANCE", "BONKUSDT.P", "BONKUSDT"), ("BINANCE", "SHIBUSDT.P", "SHIBUSDT"),
    ("BINANCE", "TONUSDT.P", "TONUSDT"), ("BINANCE", "FILUSDT.P", "FILUSDT"),
    ("BINANCE", "ETCUSDT.P", "ETCUSDT"), ("BINANCE", "HBARUSDT.P", "HBARUSDT"),
    ("BINANCE", "ICPUSDT.P", "ICPUSDT"), ("BINANCE", "VETUSDT.P", "VETUSDT"),
    ("BINANCE", "ALGOUSDT.P", "ALGOUSDT"), ("BINANCE", "RUNEUSDT.P", "RUNEUSDT"),
    ("BINANCE", "GALAUSDT.P", "GALAUSDT"), ("BINANCE", "SANDUSDT.P", "SANDUSDT"),
    ("BINANCE", "MANAUSDT.P", "MANAUSDT"), ("BINANCE", "CRVUSDT.P", "CRVUSDT"),
    ("BINANCE", "LDOUSDT.P", "LDOUSDT"), ("BINANCE", "MKRUSDT.P", "MKRUSDT"),
    ("BINANCE", "SNXUSDT.P", "SNXUSDT"), ("BINANCE", "COMPUSDT.P", "COMPUSDT"),
    ("BINANCE", "DYDXUSDT.P", "DYDXUSDT"), ("BINANCE", "GMXUSDT.P", "GMXUSDT"),
    ("BINANCE", "PENDLEUSDT.P", "PENDLEUSDT"), ("BINANCE", "JUPUSDT.P", "JUPUSDT"),
    ("BINANCE", "PYTHUSDT.P", "PYTHUSDT"), ("BINANCE", "WLDUSDT.P", "WLDUSDT"),
    ("BINANCE", "STRKUSDT.P", "STRKUSDT"), ("BINANCE", "ORDIUSDT.P", "ORDIUSDT"),
    ("BINANCE", "STXUSDT.P", "STXUSDT"), ("BINANCE", "IMXUSDT.P", "IMXUSDT"),
    ("BINANCE", "TRXUSDT.P", "TRXUSDT"), ("BINANCE", "XLMUSDT.P", "XLMUSDT"),
    ("BINANCE", "EOSUSDT.P", "EOSUSDT"), ("BINANCE", "XTZUSDT.P", "XTZUSDT"),
]

METALS_FOREX_WATCHLIST = [
    ("BINANCE", "XAUUSDT.P", "XAUUSDT (Gold)"),
    ("BINANCE", "XAGUSDT.P", "XAGUSDT (Silver)"),
    ("OANDA", "XAUUSD", "XAUUSD (Gold Spot)"),
    ("OANDA", "XAGUSD", "XAGUSD (Silver Spot)"),
    ("OANDA", "EURUSD", "EURUSD"),
    ("OANDA", "GBPUSD", "GBPUSD"),
    ("OANDA", "USDJPY", "USDJPY"),
    ("OANDA", "GBPJPY", "GBPJPY"),
    ("OANDA", "AUDUSD", "AUDUSD"),
    ("OANDA", "USDCAD", "USDCAD"),
    ("OANDA", "NAS100USD", "NAS100 (US100)"),
    ("OANDA", "US30USD", "US30 (Dow)"),
]

def get_session_timing_info():
    pkt = pytz.timezone("Asia/Karachi")
    now = datetime.now(pkt)
    hm = now.hour * 60 + now.minute
    m = now.minute

    w_asia = (11 * 60 + 5) <= hm <= (12 * 60 + 30)
    w_london = (14 * 60 + 5) <= hm <= (15 * 60 + 15)
    w_eu_day = (16 * 60 + 5) <= hm <= (18 * 60 + 45)
    w_us_peak = (20 * 60 + 5) <= hm <= (21 * 60 + 30)
    rollover = (m >= 58) or (m <= 4)

    if rollover:
        status = "ROLLOVER (:58–:04) — Hourly Candle Reset"
    elif w_us_peak:
        status = "OPTIMAL — US Post-Open Peak (08:05–09:30 PM PKT)"
    elif w_london:
        status = "ACTIVE — London Afternoon (02:05–03:15 PM PKT)"
    elif w_eu_day:
        status = "ACTIVE — EU Daytime (04:05–06:45 PM PKT)"
    elif w_asia:
        status = "ACTIVE — Late Asia (11:05 AM–12:30 PM PKT)"
    else:
        status = "OFF-PEAK HOURS (24/7 Scan Active)"

    return {
        "pkt_time": now.strftime("%I:%M:%S %p PKT"),
        "status": status,
        "in_safe_window": (w_asia or w_london or w_eu_day or w_us_peak) and (not rollover),
    }

def get_amd_phase_pkt():
    pkt = pytz.timezone("Asia/Karachi")
    hm = datetime.now(pkt).hour * 60 + datetime.now(pkt).minute
    if (12 * 60 + 30) <= hm < (14 * 60 + 5) or (17 * 60 + 30) <= hm < (20 * 60 + 15):
        return "AMD:Sweep-Window"
    if (14 * 60 + 5) <= hm <= (16 * 60 + 45) or (20 * 60 + 15) <= hm <= (22 * 60 + 30):
        return "AMD:Distribution"
    return "AMD:Accumulation"

def ema_s(series, span):
    return series.ewm(span=span, adjust=False).mean()

def atr_val(high, low, close, period=14):
    prev_c = close.shift(1)
    tr = pd.concat([high - low, (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    return float(tr.ewm(alpha=1 / period, adjust=False).mean().iloc[-1])

def compute_volume_poc(df, bins=24):
    if df.empty or len(df) < 10:
        return 0.0
    lo, hi = float(df["low"].min()), float(df["high"].max())
    if hi <= lo:
        return float(df["close"].iloc[-1])
    edges = np.linspace(lo, hi, bins + 1)
    tp = ((df["high"] + df["low"] + df["close"]) / 3.0).values
    vol = df["volume"].values
    hist, _ = np.histogram(tp, bins=edges, weights=vol)
    idx = int(np.argmax(hist))
    return float((edges[idx] + edges[idx + 1]) / 2.0)
def fetch_candles_multi(exchange, tv_sym, bar="5m", limit=80):
    if exchange == "BINANCE":
        base = tv_sym.replace("USDT.P", "")
        try:
            r = requests.get(
                f"{OKX_API}/market/candles",
                params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)},
                headers=HEADERS,
                timeout=3.5,
            ).json()
            rows = []
            for x in reversed(r.get("data", [])):
                rows.append({
                    "open": float(x), "high": float(x), "low": float(x),
                    "close": float(x), "volume": float(x),
                })
            if len(rows) >= 25:
                return pd.DataFrame(rows), "OKX/TV"
        except Exception:
            pass

        bn_int = {"5m": "5m", "15m": "15m", "1H": "1h", "4H": "4h", "1D": "1d"}.get(bar, "5m")
        try:
            r = requests.get(
                f"{BN_FAPI}/klines",
                params={"symbol": f"{base}USDT", "interval": bn_int, "limit": str(limit)},
                headers=HEADERS,
                timeout=3.5,
            ).json()
            if isinstance(r, list) and len(r) >= 25:
                rows = [{
                    "open": float(k), "high": float(k), "low": float(k),
                    "close": float(k), "volume": float(k),
                } for k in r]
                return pd.DataFrame(rows), "BINANCE"
        except Exception:
            pass

    yf_map = {
        "XAUUSD": ("GC=F", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "XAGUSD": ("SI=F", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "EURUSD": ("EURUSD=X", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "GBPUSD": ("GBPUSD=X", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "USDJPY": ("JPY=X", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "GBPJPY": ("GBPJPY=X", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "AUDUSD": ("AUDUSD=X", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "USDCAD": ("CAD=X", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "NAS100USD": ("NQ=F", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
        "US30USD": ("YM=F", "5m" if bar == "5m" else ("15m" if bar == "15m" else "1h")),
    }
    if tv_sym in yf_map:
        ytick, yint = yf_map[tv_sym]
        rng = "5d" if yint in ("5m", "15m") else "1mo"
        try:
            yurl = "https:" + chr(47) + chr(47) + chr(46).join(["query1", "finance", "yahoo", "com"]) + f"/v8/finance/chart/{ytick}"
            r = requests.get(yurl, params={"interval": yint, "range": rng}, headers=HEADERS, timeout=4.0).json()
            res = r["chart"]["result"]
            q = res["indicators"]["quote"]
            df = pd.DataFrame({
                "open": q["open"], "high": q["high"], "low": q["low"],
                "close": q["close"], "volume": [v if v is not None else 1.0 for v in q["volume"]],
            }).dropna()
            if len(df) >= 25:
                return df.tail(limit).reset_index(drop=True), "TV/OANDA"
        except Exception:
            pass
    return pd.DataFrame(), ""

def get_btc_market_regime():
    df1h, _ = fetch_candles_multi("BINANCE", "BTCUSDT.P", "1H", 40)
    if len(df1h) >= 25:
        c = df1h["close"]
        px = float(c.iloc[-1])
        e21 = float(ema_s(c, 21).iloc[-1])
        chg = ((px - float(c.iloc[-4])) / float(c.iloc[-4])) * 100.0
        if px > e21 and chg > 0.25:
            return "BULL", round(chg, 2)
        if px < e21 and chg < -0.25:
            return "BEAR", round(chg, 2)
        return "NEUTRAL", round(chg, 2)
    return "NEUTRAL", 0.0

def prefilter_active_symbols(watchlist, style="Scalp", top_n=45):
    tf_suffix = "|5" if style == "Scalp" else "|15"
    crypto_syms = [f"{ex}:{sym}" for ex, sym, _ in watchlist if ex == "BINANCE"]
    active_scores = {}
    try:
        payload = {
            "symbols": {"tickers": crypto_syms, "query": {"types": []}},
            "columns": ["close", f"change{tf_suffix}", f"volume{tf_suffix}", "Value.Traded"],
        }
        r = requests.post(TV_SCAN_URL, json=payload, headers=HEADERS, timeout=4.0).json()
        for row in r.get("data", []):
            s = row.get("s", "")
            d = row.get("d", [])
            if len(d) >= 4 and d is not None:
                chg_abs = abs(float(d or 0.0))
                vol_24h = float(d or 0.0)
                if vol_24h >= 12_000_000:
                    active_scores[s] = chg_abs * 10.0 + np.log10(max(vol_24h, 1.0))
    except Exception:
        pass

    ranked = []
    for item in watchlist:
        key = f"{item}:{item}"
        if item != "BINANCE":
            ranked.append((999.0, item))
        elif key in active_scores:
            ranked.append((active_scores[key], item))
        elif not active_scores:
            ranked.append((1.0, item))
    ranked.sort(key=lambda x: x, reverse=True)
    return [x for x in ranked[:top_n]]

def inspect_candle_quality(df):
    if len(df) < 5:
        return False, False, False
    c1, o1, h1, l1 = float(df["close"].iloc[-2]), float(df["open"].iloc[-2]), float(df["high"].iloc[-2]), float(df["low"].iloc[-2])
    rng = max(h1 - l1, 1e-9)
    body = abs(c1 - o1)
    upper_wick = h1 - max(c1, o1)
    lower_wick = min(c1, o1) - l1

    is_doji = (body / rng) < 0.26
    bull_hammer = (lower_wick >= 1.5 * max(body, 1e-9)) and (c1 >= o1)
    bear_star = (upper_wick >= 1.5 * max(body, 1e-9)) and (c1 <= o1)
    return is_doji, bull_hammer, bear_star

def detect_smc_zones(df):
    if len(df) < 15:
        return {}
    h, l, c, o = df["high"].values, df["low"].values, df["close"].values, df["open"].values
    bull_fvg, bear_fvg, ifvg_bull, ifvg_bear = None, None, False, False

    for i in range(len(df) - 3, max(len(df) - 14, 1), -1):
        if l[i + 1] > h[i - 1] and c[i] > o[i]:
            if bull_fvg is None:
                bull_fvg = (float(h[i - 1]), float(l[i + 1]))
            if c[-2] < h[i - 1]:
                ifvg_bear = True
        if h[i + 1] < l[i - 1] and c[i] < o[i]:
            if bear_fvg is None:
                bear_fvg = (float(h[i + 1]), float(l[i - 1]))
            if c[-2] > l[i - 1]:
                ifvg_bull = True

    return {"bull_fvg": bull_fvg, "bear_fvg": bear_fvg, "ifvg_bull": ifvg_bull, "ifvg_bear": ifvg_bear}
def evaluate_smc_symbol(item, style="Scalp", btc_regime="NEUTRAL"):
    ex, tv_sym, disp = item
    is_scalp = (style == "Scalp")
    tf_ltf = "5m" if is_scalp else "15m"
    tf_mtf = "15m" if is_scalp else "1H"
    tf_htf = "1H" if is_scalp else "4H"

    df_ltf, src = fetch_candles_multi(ex, tv_sym, tf_ltf, 70)
    if len(df_ltf) < 35:
        return None
    df_mtf, _ = fetch_candles_multi(ex, tv_sym, tf_mtf, 60)
    df_htf, _ = fetch_candles_multi(ex, tv_sym, tf_htf, 60)
    if len(df_mtf) < 25 or len(df_htf) < 25:
        return None

    px = float(df_ltf["close"].iloc[-1])
    if px <= 0:
        return None

    atr_ltf = atr_val(df_ltf["high"], df_ltf["low"], df_ltf["close"], 14)
    atr_pct = (atr_ltf / px) * 100.0
    if is_scalp and atr_pct < 0.15:
        return None

    is_doji, bull_hammer, bear_star = inspect_candle_quality(df_ltf)
    if is_doji:
        return None

    poc = compute_volume_poc(df_htf.tail(48))
    if poc <= 0:
        return None
    in_discount = px < poc
    in_premium = px > poc

    htf_high = float(df_htf["high"].iloc[-14:-1].max())
    htf_low = float(df_htf["low"].iloc[-14:-1].min())
    mtf_high = float(df_mtf["high"].iloc[-16:-2].max())
    mtf_low = float(df_mtf["low"].iloc[-16:-2].min())

    recent_l_low = float(df_ltf["low"].iloc[-6:].min())
    recent_l_high = float(df_ltf["high"].iloc[-6:].max())
    c_prev = float(df_ltf["close"].iloc[-2])

    swept_low = (recent_l_low < mtf_low) and (c_prev > mtf_low)
    swept_high = (recent_l_high > mtf_high) and (c_prev < mtf_high)
    if not swept_low and not swept_high:
        return None

    idm_high = float(df_ltf["high"].iloc[-5:-1].max())
    idm_low = float(df_ltf["low"].iloc[-5:-1].min())
    zones = detect_smc_zones(df_ltf)

    e21_htf = float(ema_s(df_htf["close"], 21).iloc[-1])
    direction = None
    setup_state = "NEAR ENTRY"
    safe_entry = px
    confluences = []
    score = 62

    if swept_low and in_discount:
        if ex == "BINANCE" and btc_regime == "BEAR" and px < e21_htf:
            return None
        direction = "LONG"
        confluences.append("Discount(POC)")
        confluences.append(f"{tf_mtf} Low Sweep")
        score += 8
        if recent_l_low < htf_low and c_prev > htf_low:
            confluences.append(f"{tf_htf} Low Sweep")
            score += 5
        if bull_hammer:
            confluences.append("Hammer Rejection")
            score += 5
        if zones.get("ifvg_bull"):
            confluences.append("Bull iFVG")
            score += 5
        elif zones.get("bull_fvg"):
            confluences.append(f"{tf_ltf} FVG")
            score += 4
        if px > e21_htf:
            confluences.append(f"{tf_htf} Trend")
            score += 4

        if px > idm_high and c_prev > idm_high:
            setup_state = "ENTRY NOW"
            safe_entry = px
            confluences.append("IDM+MSS Confirmed")
            score += 6
        else:
            dist_trig = ((idm_high - px) / px) * 100.0
            if dist_trig > (0.45 if is_scalp else 0.90):
                return None
            setup_state = "NEAR ENTRY"
            safe_entry = idm_high
            confluences.append(f"Wait >{idm_high:.4f}" if idm_high >= 1 else f"Wait >{idm_high:.6f}")

    elif swept_high and in_premium:
        if ex == "BINANCE" and btc_regime == "BULL" and px > e21_htf:
            return None
        direction = "SHORT"
        confluences.append("Premium(POC)")
        confluences.append(f"{tf_mtf} High Sweep")
        score += 8
        if recent_l_high > htf_high and c_prev < htf_high:
            confluences.append(f"{tf_htf} High Sweep")
            score += 5
        if bear_star:
            confluences.append("Star Rejection")
            score += 5
        if zones.get("ifvg_bear"):
            confluences.append("Bear iFVG")
            score += 5
        elif zones.get("bear_fvg"):
            confluences.append(f"{tf_ltf} FVG")
            score += 4
        if px < e21_htf:
            confluences.append(f"{tf_htf} Trend")
            score += 4

        if px < idm_low and c_prev < idm_low:
            setup_state = "ENTRY NOW"
            safe_entry = px
            confluences.append("IDM+MSS Confirmed")
            score += 6
        else:
            dist_trig = ((px - idm_low) / px) * 100.0
            if dist_trig > (0.45 if is_scalp else 0.90):
                return None
            setup_state = "NEAR ENTRY"
            safe_entry = idm_low
            confluences.append(f"Wait <{idm_low:.4f}" if idm_low >= 1 else f"Wait <{idm_low:.6f}")

    if not direction or score < 72:
        return None

    tier = "SAFE" if score >= 82 else "MODERATE"
    amd_phase = get_amd_phase_pkt()

    if direction == "LONG":
        raw_sl = recent_l_low - (0.35 * atr_ltf)
        sl_pct = ((safe_entry - raw_sl) / safe_entry) * 100.0
        min_sl, max_sl = (0.30, 0.45) if is_scalp else (0.65, 1.35)
        sl_pct = min(max(sl_pct, min_sl), max_sl)
        protected_sl = safe_entry * (1.0 - sl_pct / 100.0)

        if is_scalp:
            tp_pct = round(min(max(sl_pct * (1.85 if score >= 82 else 1.70), 0.52), 0.80), 2)
            opposing_tp = safe_entry * (1.0 + tp_pct / 100.0)
        else:
            opposing_tp = max(poc, mtf_high)
            if opposing_tp <= safe_entry * (1.0 + (sl_pct * 1.65) / 100.0):
                opposing_tp = safe_entry * (1.0 + (sl_pct * 1.95) / 100.0)
            tp_pct = round(((opposing_tp - safe_entry) / safe_entry) * 100.0, 2)
    else:
        raw_sl = recent_l_high + (0.35 * atr_ltf)
        sl_pct = ((raw_sl - safe_entry) / safe_entry) * 100.0
        min_sl, max_sl = (0.30, 0.45) if is_scalp else (0.65, 1.35)
        sl_pct = min(max(sl_pct, min_sl), max_sl)
        protected_sl = safe_entry * (1.0 + sl_pct / 100.0)

        if is_scalp:
            tp_pct = round(min(max(sl_pct * (1.85 if score >= 82 else 1.70), 0.52), 0.80), 2)
            opposing_tp = safe_entry * (1.0 - tp_pct / 100.0)
        else:
            opposing_tp = min(poc, mtf_low)
            if opposing_tp >= safe_entry * (1.0 - (sl_pct * 1.65) / 100.0):
                opposing_tp = safe_entry * (1.0 - (sl_pct * 1.95) / 100.0)
            tp_pct = round(((safe_entry - opposing_tp) / safe_entry) * 100.0, 2)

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
            if item == "BINANCE" or not is_fx_closed:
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
