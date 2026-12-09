import requests, pandas as pd, numpy as np, pytz
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

PROTO = "https" + chr(58) + chr(47) + chr(47)
KRAKEN_API = PROTO + chr(46).join(["futures", "kraken", "com"]) + "/derivatives/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
MEXC_API = PROTO + chr(46).join(["contract", "mexc", "com"]) + "/api/v1/contract"
BN_FAPI = PROTO + chr(46).join(["fapi", "binance", "com"]) + "/fapi/v1"
BN_SPOT = PROTO + chr(46).join(["api", "binance", "com"]) + "/api/v3"
HEADERS = {"User-Agent": "Mozilla/5.0"}
COINS = {
    "ETH", "BNB", "SOL", "XRP", "SUI", "NEAR", "LINK", "FET", "AVAX", "DOT",
    "ADA", "UNI", "ATOM", "TRX", "APT", "ARB", "OP", "INJ", "TIA", "LTC",
    "FIL", "RENDER", "SEI", "DOGE", "AAVE", "TAO", "ENA", "WLD", "ETC", "TON",
    "CRV", "DYDX", "RUNE", "STX", "IMX", "GRT", "POL",
    "LDO", "MKR", "SNX", "COMP", "PENDLE", "JUP", "ONDO", "1INCH",
    "ALGO", "HBAR", "VET", "ICP", "KAS", "FTM", "MNT", "ZK", "AR", "THETA",
    "SUSHI", "BAL", "YFI", "KNC", "ZRX", "UMA", "RSR", "CVX", "ENS",
    "EGLD", "FLOW", "XTZ", "KAVA", "CELO", "ONE", "QTUM", "IOTA", "ZIL", "ANKR", "CHZ"
}

def last_val(s): return float(s.to_list().pop())

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    rs = gain / loss.replace(0, 1e-9)
    return float((100.0 - (100.0 / (1.0 + rs))).iloc[-1])

def fetch_multi_tickers():
    bn, mexc, okx, krk = {}, {}, {}, {}
    for url in [f"{BN_FAPI}/ticker/price", f"{BN_SPOT}/ticker/price"]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=2.5)
            if r.status_code == 200:
                bn = {x["symbol"]: float(x["price"]) for x in r.json() if x.get("symbol", "").endswith("USDT")}
                if bn: break
        except Exception: pass
    try:
        r = requests.get(f"{MEXC_API}/ticker", headers=HEADERS, timeout=4).json()
        for t in r.get("data", []):
            sym = t.get("symbol", "")
            if sym.endswith("_USDT"):
                base = sym.replace("_USDT", "")
                if base in COINS:
                    mexc[base] = {"price": float(t.get("lastPrice") or 0), "vol": float(t.get("amount24") or 0), "pct": abs(float(t.get("riseFallRate") or 0)) * 100.0}
    except Exception: pass
    try:
        r = requests.get(f"{OKX_API}/market/tickers", params={"instType": "SWAP"}, headers=HEADERS, timeout=4).json()
        for t in r.get("data", []):
            inst = t.get("instId", "")
            if inst.endswith("-USDT-SWAP"):
                base = inst.replace("-USDT-SWAP", "")
                if base in COINS:
                    p, op = float(t.get("last") or 0), float(t.get("open24h") or 0)
                    okx[base] = {"price": p, "vol": float(t.get("volCcy24h") or 0) * p, "pct": abs((p - op) / op) * 100.0 if op > 0 else 1.0}
    except Exception: pass
    try:
        r = requests.get(f"{KRAKEN_API}/tickers", headers=HEADERS, timeout=4).json()
        for t in r.get("tickers", []):
            sym = t.get("symbol", "")
            if sym.startswith("PF_") and sym.endswith("USD"):
                base = sym.replace("PF_", "").replace("USD", "")
                if base in COINS:
                    p, op = float(t.get("last") or 0), float(t.get("open24h") or 0)
                    krk[base] = {"price": p, "vol": float(t.get("volumeQuote") or 0), "pct": abs((p - op) / op) * 100.0 if op > 0 else 1.0}
    except Exception: pass
    return bn, mexc, okx, krk

def fetch_candles(base, bar="5m", limit=110):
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
        closes = r.get("close", [])[-limit:]
        return pd.DataFrame({"open": r.get("open", [])[-limit:], "high": r.get("high", [])[-limit:], "low": r.get("low", [])[-limit:], "close": closes, "volume": r.get("vol", [])[-limit:]}, dtype=float)
    except Exception:
        return pd.DataFrame()
def get_btc_bias():
    try:
        btc15 = fetch_candles("BTC", "15m", 35)
        bp, be20 = last_val(btc15["close"]), last_val(btc15["close"].ewm(span=20).mean())
        b_chg = (bp - float(btc15["close"].iloc[-8])) / float(btc15["close"].iloc[-8])
        return (bp >= be20 * 0.9985) and (b_chg > -0.0045), (bp <= be20 * 1.0015) and (b_chg < 0.0045)
    except Exception:
        return True, True

def fetch_micro(base):
    try:
        bk = requests.get(f"{OKX_API}/market/books", params={"instId": f"{base}-USDT-SWAP", "sz": "5"}, headers=HEADERS, timeout=4).json()
        book = list(bk.get("data", [])).pop()
        bids, asks = book.get("bids", []), book.get("asks", [])
        bb, ba = float(next(iter(list(bids).pop(0)))), float(next(iter(list(asks).pop(0))))
        obi = sum(float(list(b).pop(1)) for b in bids) / max(sum(float(list(a).pop(1)) for a in asks), 1e-9)
        trd = requests.get(f"{OKX_API}/market/trades", params={"instId": f"{base}-USDT-SWAP", "limit": "100"}, headers=HEADERS, timeout=4).json()
        deltas = [float(t.get("sz") or 0) * (1.0 if t.get("side") == "buy" else -1.0) for t in reversed(trd.get("data", []))]
        rec_cvd = sum(deltas[-25:]) if len(deltas) >= 25 else sum(deltas)
        prior_cvd = (sum(deltas[:-25]) / 3.0) if len(deltas) >= 50 else 0.0
        oi_l = requests.get(f"{OKX_API}/rubik/stat/contracts/open-interest-history", params={"instId": f"{base}-USDT-SWAP", "period": "5m"}, headers=HEADERS, timeout=4).json().get("data", [])
        oi_now = float(list(list(oi_l).pop(0)).pop(1)) if len(oi_l) >= 4 else 1.0
        oi_15m = float(list(list(oi_l).pop(3)).pop(1)) if len(oi_l) >= 4 else 1.0
        fr = requests.get(f"{OKX_API}/public/funding-rate", params={"instId": f"{base}-USDT-SWAP"}, headers=HEADERS, timeout=4).json().get("data", [])
        return bb, ba, obi, rec_cvd, prior_cvd, oi_now, oi_15m, float(list(fr).pop().get("fundingRate") or 0)
    except Exception:
        return 0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 0.0

def _eval_coin(c, bn, mexc, allow_long, allow_short):
    try:
        df1, df5, df15, df1h = fetch_candles(c["base"], "1m", 30), fetch_candles(c["base"], "5m", 60), fetch_candles(c["base"], "15m", 100), fetch_candles(c["base"], "1H", 50)
        if len(df1) < 20 or len(df5) < 30 or len(df15) < 96 or len(df1h) < 35: return None
        okx_p, open1, high1, low1 = last_val(df1["close"]), last_val(df1["open"]), last_val(df1["high"]), last_val(df1["low"])
        open5, high5, low5 = last_val(df5["open"]), last_val(df5["high"]), last_val(df5["low"])
        bb, ba, obi, rec_cvd, prior_cvd, oi_now, oi_15m, fund = fetch_micro(c["base"])
        mexc_p = mexc.get(c["base"], {}).get("price", 0.0)
        price = bn.get(c["sym"]) or (mexc_p if mexc_p > 0 else okx_p)
        if price <= 0 or bb <= 0: return None

        max_1m_jump = float(((df1["high"].tail(10) - df1["low"].tail(10)) / df1["low"].tail(10)).max())
        curr_1m_jump = abs(price - open1) / open1
        if max_1m_jump > 0.0095 or curr_1m_jump > 0.0055: return None

        tr5 = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
        atr_r = last_val(tr5.rolling(14).mean()) / price
        c1_vol = (0.0022 <= atr_r <= 0.0105) and (((ba - bb) / okx_p) < 0.00025)

        e9_5, e21_5 = last_val(df5["close"].ewm(span=9).mean()), last_val(df5["close"].ewm(span=21).mean())
        e20_15, e25_1h = df15["close"].ewm(span=20).mean(), df1h["close"].ewm(span=25).mean()
        e20_val = last_val(e20_15)
        rsi5, rsi15 = calc_rsi(df5["close"], 14), calc_rsi(df15["close"], 14)

        # Anti-Climax Guard: block buying overbought tops (RSI > 68 or >0.65% stretched above 15m EMA20)
        not_overbought = (rsi5 <= 68.0) and (rsi15 <= 68.0) and ((price - e20_val) / e20_val <= 0.0065)
        not_oversold = (rsi5 >= 32.0) and (rsi15 >= 32.0) and ((e20_val - price) / e20_val <= 0.0065)

        c2_l = allow_long and not_overbought and (price > e9_5 > e21_5) and (e20_val > float(e20_15.iloc[-3])) and (price > last_val(e25_1h)) and (last_val(e25_1h) >= float(e25_1h.iloc[-3]))
        c2_s = allow_short and not_oversold and (price < e9_5 < e21_5) and (e20_val < float(e20_15.iloc[-3])) and (price < last_val(e25_1h)) and (last_val(e25_1h) <= float(e25_1h.iloc[-3]))

        move_5m, rng5, rng1 = (price - open5) / open5, max(high5 - low5, 1e-9), max(high1 - low1, 1e-9)
        near_hi = (((high5 - price) / rng5) <= 0.25) and (((high1 - price) / rng1) <= 0.30) and (price > open1) and (okx_p > open1)
        near_lo = (((price - low5) / rng5) <= 0.25) and (((price - low1) / rng1) <= 0.30) and (price < open1) and (okx_p < open1)
        brk_l = (price > float(df15["high"].iloc[-2])) or (price >= float(df1["high"].iloc[-7:-1].max()))
        brk_s = (price < float(df15["low"].iloc[-2])) or (price <= float(df1["low"].iloc[-7:-1].min()))
        pb_l = (min(low1, float(df1["low"].iloc[-2])) <= e9_5 * 1.0012) and (price > e9_5) and (price > open1)
        pb_s = (max(high1, float(df1["high"].iloc[-2])) >= e9_5 * 0.9988) and (price < e9_5) and (price < open1)
        c3_l = ((brk_l and near_hi) or pb_l) and (0.0002 <= move_5m <= 0.0060)
        c3_s = ((brk_s and near_lo) or pb_s) and (-0.0060 <= move_5m <= -0.0002)

        v1_now, v1_avg = float(df1["volume"].iloc[-2:].mean()), float(df1["volume"].iloc[-20:-2].mean())
        c4_surge = (v1_now >= v1_avg * 1.15) and (last_val(df5["volume"]) >= float(df5["volume"].iloc[-15:-1].mean()) * 1.00)
        c5_l = (rec_cvd > 0) and (rec_cvd >= prior_cvd) and (obi >= 0.70)
        c5_s = (rec_cvd < 0) and (rec_cvd <= prior_cvd) and (obi <= 1.40)

        # Require >= 1.20% clear room from 24h High/Low so TP1 never collides with double-top resistance
        room_hi = ((float(df15["high"].tail(96).max()) - price) / price) * 100.0
        room_lo = ((price - float(df15["low"].tail(96).min())) / max(float(df15["low"].tail(96).min()), 1e-9)) * 100.0
        c6_l = (oi_now >= oi_15m * 0.9990) and (fund < 0.0005) and (room_hi >= 1.20)
        c6_s = (oi_now >= oi_15m * 0.9990) and (fund > -0.0005) and (room_lo >= 1.20)

        must_l = all([c1_vol, c2_l, c3_l, c4_surge, c5_l]) and (room_hi >= 1.20)
        must_s = all([c1_vol, c2_s, c3_s, c4_surge, c5_s]) and (room_lo >= 1.20)
        lh, sh = sum([c1_vol, c2_l, c3_l, c4_surge, c5_l, c6_l]), sum([c1_vol, c2_s, c3_s, c4_surge, c5_s, c6_s])
        direction = "LONG" if lh >= sh else "SHORT"
        hits = lh if direction == "LONG" else sh
        safe_ok = must_l if direction == "LONG" else must_s
        sc = round((hits / 6.0) * 100.0, 1)
        r_txt = f"Room:{room_hi:.1f}%H" if direction == "LONG" else f"Room:{room_lo:.1f}%L"
        return {"Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2), "Direction": direction, "5m RSI": round(atr_r * 100.0, 2), "OB Ratio": round(obi, 2), "Funding %": round(fund * 100.0, 4), "Flow Score": sc, "Astro Score": 0.0, "Total Score": sc, "SAFE": safe_ok, "ATR %": atr_r * 100.0, "Astro Note": f"Gates:{hits}/6 | RSI:{rsi5:.0f} | {r_txt} | VolX:{v1_now/max(v1_avg,1e-9):.1f}x | CVD:{rec_cvd:+.0f}"}
    except Exception:
        return None

def run_market_scan(mode="Pure Technical"):
    bn, mexc, okx, krk = fetch_multi_tickers()
    cands = []
    for base in COINS:
        d = mexc.get(base) or okx.get(base) or krk.get(base)
        if not d: continue
        vol = max(mexc.get(base, {}).get("vol", 0), okx.get(base, {}).get("vol", 0), krk.get(base, {}).get("vol", 0))
        p, pct = d["price"], d["pct"]
        if 0.05 <= p <= 1000.00 and vol >= 1_000_000 and pct <= 18.0:
            cands.append({"base": base, "sym": f"{base}USDT", "vol": vol, "rank": pct * np.log10(max(vol, 10))})
    cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:45]
    if not cands: return pd.DataFrame(), None, 0, "No active pairs across MEXC/OKX/Kraken"

    allow_long, allow_short = get_btc_bias()
    ex_list = [name for name, mp in [("BN", bn), ("MEXC", mexc), ("OKX", okx), ("KRK", krk)] if mp]
    src_tag = "+".join(ex_list) if ex_list else "Live"
    with ThreadPoolExecutor(max_workers=16) as ex:
        rows = [res for res in ex.map(lambda c: _eval_coin(c, bn, mexc, allow_long, allow_short), cands) if res is not None]

    if not rows: return pd.DataFrame(), None, len(cands), f"No pairs scored ({src_tag})"
    df = pd.DataFrame(rows).sort_values(["SAFE", "Total Score"], ascending=[False, False]).reset_index(drop=True)
    sig = None
    for b in df[df["SAFE"] == True].to_dict("records")[:1]:
        ent, atr = float(b["Price"]), max(0.28, float(b["ATR %"]))
        tp1_p = round(max(0.0038, min(0.0045, (atr * 1.15) / 100.0)), 4)
        tp2_p = round(max(0.0062, min(0.0068, (atr * 1.75) / 100.0)), 4)
        sl_p = round(max(0.0032, min(0.0038, tp1_p * 0.84)), 4)
        is_l = b["Direction"] == "LONG"
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=20)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]), leverage=20, entry=ent, tp1=(ent * (1 + tp1_p) if is_l else ent * (1 - tp1_p)), tp2=(ent * (1 + tp2_p) if is_l else ent * (1 - tp2_p)), sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)), sl_pct=round(sl_p * 100, 2), ob_ratio=b["OB Ratio"], rsi=b["5m RSI"], close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"), hold_mins=20, astro_note=f"{src_tag} | {b['Astro Note']}")
    return df, sig, len(cands), f"OK ({src_tag})"
