import requests, pandas as pd, numpy as np, pytz
from datetime import datetime, timedelta
from astro_core import get_astro, score_astro

PROTO = "https" + chr(58) + chr(47) + chr(47)
HOST = chr(46).join(["futures", "kraken", "com"])
BASE = PROTO + HOST + "/derivatives/api/v3"
OKX_CHART = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5/market/candles"
HEADERS = {"User-Agent": "Mozilla/5.0"}

BINANCE_FUTURES_COINS = {
    "SOL", "XRP", "SUI", "NEAR", "LINK", "FET", "AVAX", "DOT", "ADA", "UNI",
    "ATOM", "TRX", "OM", "APT", "ARB", "OP", "INJ", "TIA", "LTC", "FIL",
    "RENDER", "SEI", "DOGE", "PEPE", "WIF", "BONK", "AAVE", "TAO", "HYPE",
    "ENA", "WLD", "ICP", "ETC", "ALGO", "VET", "TON", "GALA", "SAND", "MANA",
    "CRV", "DYDX", "RUNE", "ORDI", "JUP", "PYTH", "STRK", "ZK", "NOT", "BOME"
}

def last_val(series):
    return float(series.to_list().pop())

def fetch_okx_candles(base, bar="5m", limit=105):
    r = requests.get(OKX_CHART, params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=4).json()
    data = r.get("data", [])
    rows = []
    for x in reversed(data):
        it = iter(x)
        next(it)
        rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
    return pd.DataFrame(rows)

def get_btc_regime():
    try:
        df5 = fetch_okx_candles("BTC", "5m", 35)
        p = last_val(df5["close"])
        ma7 = last_val(df5["close"].rolling(7).mean())
        ma25 = last_val(df5["close"].rolling(25).mean())
        if p > ma25 and ma7 >= ma25:
            return "BULL"
        if p < ma25 and ma7 <= ma25:
            return "BEAR"
        return "CHOP"
    except Exception:
        return "NEUTRAL"

def run_market_scan(mode="Western"):
    btc_state = get_btc_regime()
    try:
        r = requests.get(BASE + "/tickers", headers=HEADERS, timeout=8)
        if r.status_code != 200:
            return pd.DataFrame(), None, 0, f"HTTP {r.status_code}"
        cands = []
        for t in r.json().get("tickers", []):
            sym = t.get("symbol", "")
            if not sym.startswith("PF_") or not sym.endswith("USD"):
                continue
            base = sym.replace("PF_", "").replace("USD", "")
            if base not in BINANCE_FUTURES_COINS:
                continue
            p = float(t.get("last") or 0)
            vol = float(t.get("volumeQuote") or 0)
            op = float(t.get("open24h") or 0)
            pct = abs((p - op) / op) * 100.0 if op > 0 else 2.0
            fund = float(t.get("fundingRate") or 0) * 100.0
            if 0.001 <= p <= 200.00 and vol >= 50_000 and 0.8 <= pct <= 18.0:
                cands.append({"inst": sym, "base": base, "sym": f"{base}USDT", "vol": vol, "fund": fund, "rank": pct * np.log10(max(vol, 10))})
        cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:20]
    except Exception as e:
        return pd.DataFrame(), None, 0, f"Err: {e}"

    ctx, rows = get_astro(mode), []
    for c in cands:
        try:
            df5 = fetch_okx_candles(c["base"], "5m", 105)
            df15 = fetch_okx_candles(c["base"], "15m", 30)
            obd = requests.get(BASE + "/orderbook", params={"symbol": c["inst"]}, timeout=4).json().get("orderBook", {})
            if len(df5) < 100 or len(df15) < 26:
                continue

            price = last_val(df5["close"])
            open5 = last_val(df5["open"])
            if price <= 0:
                continue

            # 15m Trend Guard + 5m Fast Micro-Scalp MAs
            m15_ma25 = last_val(df15["close"].rolling(25).mean())
            m15_bull = price > m15_ma25
            m15_bear = price < m15_ma25

            ma7 = last_val(df5["close"].rolling(7).mean())
            ma25 = last_val(df5["close"].rolling(25).mean())
            ma99 = last_val(df5["close"].rolling(99).mean())
            vwap = float((df5["close"].tail(36) * df5["volumeto"].tail(36)).sum() / max(df5["volumeto"].tail(36).sum(), 1e-9))

            d = df5["close"].diff()
            rsi = 100.0 - (100.0 / (1.0 + last_val(d.clip(lower=0).rolling(14).mean()) / max(last_val((-d.clip(upper=0)).rolling(14).mean()), 1e-9)))
            tr = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
            atr_pct = (last_val(tr.rolling(14).mean()) / price) * 100.0

            raw_ob = sum(float(q) for _, q in list(obd.get("bids", []))[:20]) / max(sum(float(q) for _, q in list(obd.get("asks", []))[:20]), 1e-9)
            ob = round(float(np.clip(raw_ob, 0.2, 5.0)), 2)

            # 5m Trend Alignment + Micro-Pullback Sweet Spot (avoids extreme RSI > 72 spikes)
            bull_5m = (price > ma25) and (ma7 >= ma25) and m15_bull
            bear_5m = (price < ma25) and (ma7 <= ma25) and m15_bear

            lp = 25.0 + (28.0 if bull_5m else -15.0) + (20.0 if (46.0 <= rsi <= 66.0) else (-15.0 if rsi > 74.0 else 0.0)) + (12.0 if price >= vwap else 0.0) + (10.0 if price >= open5 else 0.0)
            sp = 25.0 + (28.0 if bear_5m else -15.0) + (20.0 if (34.0 <= rsi <= 54.0) else (-15.0 if rsi < 26.0 else 0.0)) + (12.0 if price <= vwap else 0.0) + (10.0 if price <= open5 else 0.0)

            if btc_state == "BULL":
                lp, sp = lp + 8.0, sp - 15.0
            elif btc_state == "BEAR":
                sp, lp = sp + 8.0, lp - 15.0

            direction = "LONG" if lp >= sp else "SHORT"
            safe = (direction == "LONG" and bull_5m and (44.0 <= rsi <= 68.0) and btc_state != "BEAR") or (
                direction == "SHORT" and bear_5m and (32.0 <= rsi <= 56.0) and btc_state != "BULL"
            )
            flow = float(np.clip(max(lp, sp), 0, 100))
            astro, anote = score_astro(c["base"], ctx, mode)
            total = round(min(99.0, flow * 0.80 + astro * 0.20), 1)
            ma_txt = "5m+15m Bull" if bull_5m else ("5m+15m Bear" if bear_5m else "5m Chop")

            rows.append({"Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2), "Direction": direction, "5m RSI": round(rsi, 1), "OB Ratio": ob, "Funding %": round(c["fund"], 4), "Flow Score": round(flow, 1), "Astro Score": round(astro, 1), "Total Score": total, "SAFE": safe, "ATR %": atr_pct, "Astro Note": f"BTC:{btc_state} | {ma_txt} | {anote}"})
        except Exception:
            continue

    if not rows:
        return pd.DataFrame(), None, len(cands), f"BTC:{btc_state} | No setups"
    df = pd.DataFrame(rows).sort_values("Total Score", ascending=False).reset_index(drop=True)
    qual = df[(df["SAFE"] == True) & (df["Total Score"] >= 70.0)].to_dict("records")
    sig = None
    for b in qual[:1]:
        sc = float(b["Total Score"])
        lev = 30 if sc >= 84 else (25 if sc >= 76 else 20)
        ent, atr = float(b["Price"]), max(0.20, float(b["ATR %"]))
        # Fast repeatable scalp targets: TP1 ~0.60%-0.85%, TP2 ~1.10%-1.50%, tight SL ~0.48%-0.65%
        tp1_p = round(max(0.0060, min(0.0085, (atr * 1.8) / 100.0)), 4)
        tp2_p = round(max(0.0110, min(0.0150, (atr * 3.2) / 100.0)), 4)
        sl_p = round(max(0.0048, min(0.0065, tp1_p * 0.78)), 4)
        sl = ent * (1 - sl_p) if b["Direction"] == "LONG" else ent * (1 + sl_p)
        tp1 = ent * (1 + tp1_p) if b["Direction"] == "LONG" else ent * (1 - tp1_p)
        tp2 = ent * (1 + tp2_p) if b["Direction"] == "LONG" else ent * (1 - tp2_p)
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=20)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(symbol=b["Symbol"], direction=b["Direction"], score=sc, leverage=lev, entry=ent, tp1=tp1, tp2=tp2, sl=sl, sl_pct=round(sl_p * 100, 2), close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"), hold_mins=20, astro_note=b["Astro Note"], ob_ratio=b["OB Ratio"], rsi=b["5m RSI"])
    return df, sig, len(cands), f"BTC:{btc_state} | 5m Micro-Scalp ({len(rows)} scored)"
