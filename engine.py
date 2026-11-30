import requests, pandas as pd, numpy as np, pytz
from datetime import datetime, timedelta
from astro_core import get_astro, score_astro

PROTO = "https" + chr(58) + chr(47) + chr(47)
HOST = chr(46).join(["futures", "kraken", "com"])
BASE = PROTO + HOST + "/derivatives/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5/market"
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
    r = requests.get(f"{OKX_API}/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=4).json()
    data = r.get("data", [])
    rows = []
    for x in reversed(data):
        it = iter(x)
        next(it)
        rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
    return pd.DataFrame(rows)

def fetch_usdt_orderbook_ratio(base):
    try:
        r = requests.get(f"{OKX_API}/books", params={"instId": f"{base}-USDT-SWAP", "sz": "20"}, headers=HEADERS, timeout=4).json()
        book = list(r.get("data", [])).pop()
        bid_vol = sum(float(next(iter(b))) * float(list(b).pop(1)) for b in book.get("bids", []))
        ask_vol = sum(float(next(iter(a))) * float(list(a).pop(1)) for a in book.get("asks", []))
        return round(float(np.clip(bid_vol / max(ask_vol, 1e-9), 0.25, 4.0)), 2)
    except Exception:
        return 1.00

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
    ctx = get_astro(mode)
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
            signed_pct = ((p - op) / op) * 100.0 if op > 0 else 0.0
            pct = abs(signed_pct)
            fund = float(t.get("fundingRate") or 0) * 100.0
            if 0.001 <= p <= 200.00 and vol >= 50_000 and 0.8 <= pct <= 18.0:
                cands.append({"inst": sym, "base": base, "sym": f"{base}USDT", "vol": vol, "signed_pct": signed_pct, "fund": fund, "rank": pct * np.log10(max(vol, 10))})
        cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:20]
    except Exception as e:
        return pd.DataFrame(), None, 0, f"Err: {e}"

    rows = []
    for c in cands:
        try:
            df5 = fetch_okx_candles(c["base"], "5m", 105)
            df15 = fetch_okx_candles(c["base"], "15m", 105)
            df1h = fetch_okx_candles(c["base"], "1H", 105)
            if len(df5) < 100 or len(df15) < 100 or len(df1h) < 100:
                continue

            price = last_val(df5["close"])
            if price <= 0:
                continue

            ob = fetch_usdt_orderbook_ratio(c["base"])

            hi24, lo24 = float(df15["high"].tail(96).max()), float(df15["low"].tail(96).min())
            room_hi = ((hi24 - price) / max(price, 1e-9)) * 100.0
            room_lo = ((price - lo24) / max(lo24, 1e-9)) * 100.0

            h1_ma25 = last_val(df1h["close"].rolling(25).mean())
            h1_ma99 = last_val(df1h["close"].rolling(99).mean())
            m15_ma99 = last_val(df15["close"].rolling(99).mean())
            h1_bull_clear = (price > h1_ma25) and (price > h1_ma99) and (price > m15_ma99)
            h1_bear_clear = (price < h1_ma25) and (price < h1_ma99) and (price < m15_ma99)

            m15_ma7 = last_val(df15["close"].rolling(7).mean())
            m15_ma25 = last_val(df15["close"].rolling(25).mean())
            m15_bull = (price > m15_ma25) and (m15_ma7 >= m15_ma25) and h1_bull_clear
            m15_bear = (price < m15_ma25) and (m15_ma7 <= m15_ma25) and h1_bear_clear

            ma7 = last_val(df5["close"].rolling(7).mean())
            ma25 = last_val(df5["close"].rolling(25).mean())
            vwap = float((df5["close"].tail(36) * df5["volume"].tail(36)).sum() / max(df5["volume"].tail(36).sum(), 1e-9))

            d = df5["close"].diff()
            rsi = 100.0 - (100.0 / (1.0 + last_val(d.clip(lower=0).rolling(14).mean()) / max(last_val((-d.clip(upper=0)).rolling(14).mean()), 1e-9)))
            tr = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
            atr_pct = (last_val(tr.rolling(14).mean()) / price) * 100.0

            recent_vol = float(df5["volume"].tail(3).mean())
            avg_vol = float(df5["volume"].tail(30).mean())
            vol_pulse = recent_vol / max(avg_vol, 1e-9)
            is_moving = (atr_pct >= 0.24) and (0.75 <= vol_pulse <= 2.30)

            bull_5m = (price > ma25) and (ma7 >= ma25) and m15_bull
            bear_5m = (price < ma25) and (ma7 <= ma25) and m15_bear

            daily_bull_ok = c["signed_pct"] > 0.0 and c["fund"] <= 0.04
            daily_bear_ok = c["signed_pct"] < 0.0 and c["fund"] >= -0.005

            # Order Book Imbalance Scoring & Filter (USDT Top-20 Depth)
            ob_long_pts = 14.0 if ob >= 1.25 else (7.0 if ob >= 1.10 else -12.0)
            ob_short_pts = 14.0 if ob <= 0.80 else (7.0 if ob <= 0.90 else -12.0)

            mov_bonus = 8.0 if (atr_pct >= 0.32 and 1.00 <= vol_pulse <= 2.30) else (0.0 if is_moving else -25.0)
            lp = 20.0 + mov_bonus + ob_long_pts + (22.0 if bull_5m else -20.0) + (18.0 if (44.0 <= rsi <= 65.0) else -20.0) + (8.0 if price >= vwap else 0.0) + (10.0 if room_hi >= 1.80 else -30.0)
            sp = 20.0 + mov_bonus + ob_short_pts + (22.0 if bear_5m else -20.0) + (18.0 if (38.0 <= rsi <= 56.0) else -20.0) + (8.0 if price <= vwap else 0.0) + (10.0 if room_lo >= 1.80 else -30.0)

            if btc_state == "BULL":
                lp, sp = lp + 8.0, sp - 15.0
            elif btc_state == "BEAR":
                sp, lp = sp + 8.0, lp - 15.0

            direction = "LONG" if lp >= sp else "SHORT"
            no_voc = not ctx["voc"]
            ob_ok = (direction == "LONG" and ob >= 1.10) or (direction == "SHORT" and ob <= 0.90)
            safe = (direction == "LONG" and no_voc and ob_ok and is_moving and bull_5m and daily_bull_ok and (44.0 <= rsi <= 65.0) and room_hi >= 1.80 and btc_state != "BEAR") or (
                direction == "SHORT" and no_voc and ob_ok and is_moving and bear_5m and daily_bear_ok and (38.0 <= rsi <= 56.0) and room_lo >= 1.80 and btc_state != "BULL"
            )
            flow = float(np.clip(max(lp, sp), 0, 100))
            astro, anote = score_astro(c["base"], ctx, mode)
            total = round(min(99.0, flow * 0.80 + astro * 0.20), 1)
            r_txt = f"Room:{room_hi:.1f}%H" if direction == "LONG" else f"Room:{room_lo:.1f}%L"

            rows.append({"Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2), "Direction": direction, "5m RSI": round(rsi, 1), "OB Ratio": ob, "Funding %": round(c["fund"], 4), "Flow Score": round(flow, 1), "Astro Score": round(astro, 1), "Total Score": total, "SAFE": safe, "ATR %": atr_pct, "Astro Note": f"BTC:{btc_state} | OB:{ob}x | ATR:{atr_pct:.2f}% | {r_txt} | {anote}"})
        except Exception:
            continue

    if not rows:
        return pd.DataFrame(), None, len(cands), f"BTC:{btc_state} | No setups"
    df = pd.DataFrame(rows).sort_values("Total Score", ascending=False).reset_index(drop=True)
    qual = df[(df["SAFE"] == True) & (df["Total Score"] >= 64.0)].to_dict("records")
    sig = None
    for b in qual[:1]:
        sc = float(b["Total Score"])
        lev = 30 if sc >= 84 else (25 if sc >= 75 else 20)
        ent, atr = float(b["Price"]), max(0.24, float(b["ATR %"]))
        tp1_p = round(max(0.0060, min(0.0095, (atr * 1.8) / 100.0)), 4)
        tp2_p = round(max(0.0115, min(0.0180, (atr * 3.2) / 100.0)), 4)
        sl_p = round(max(0.0052, min(0.0075, tp1_p * 0.82)), 4)
        sl = ent * (1 - sl_p) if b["Direction"] == "LONG" else ent * (1 + sl_p)
        tp1 = ent * (1 + tp1_p) if b["Direction"] == "LONG" else ent * (1 - tp1_p)
        tp2 = ent * (1 + tp2_p) if b["Direction"] == "LONG" else ent * (1 - tp2_p)
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=20)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(symbol=b["Symbol"], direction=b["Direction"], score=sc, leverage=lev, entry=ent, tp1=tp1, tp2=tp2, sl=sl, sl_pct=round(sl_p * 100, 2), close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"), hold_mins=20, astro_note=b["Astro Note"], ob_ratio=b["OB Ratio"], rsi=b["5m RSI"])
    voc_tag = " | VoC Moon Pause" if ctx["voc"] else ""
    return df, sig, len(cands), f"BTC:{btc_state}{voc_tag} | USDT OrderBook + 1H Guard ({len(rows)} scored)"
