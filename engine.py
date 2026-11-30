import requests, pandas as pd, numpy as np, pytz
from datetime import datetime, timedelta

PROTO = "https" + chr(58) + chr(47) + chr(47)
HOST = chr(46).join(["futures", "kraken", "com"])
BASE = PROTO + HOST + "/derivatives/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
HEADERS = {"User-Agent": "Mozilla/5.0"}

COINS = {
    "SOL", "XRP", "SUI", "NEAR", "LINK", "FET", "AVAX", "DOT", "ADA", "UNI",
    "ATOM", "TRX", "OM", "APT", "ARB", "OP", "INJ", "TIA", "LTC", "FIL",
    "RENDER", "SEI", "DOGE", "PEPE", "WIF", "BONK", "AAVE", "TAO", "HYPE",
    "ENA", "WLD", "ICP", "ETC", "ALGO", "VET", "TON", "GALA", "SAND", "MANA",
    "CRV", "DYDX", "RUNE", "ORDI", "JUP", "PYTH", "STRK", "ZK", "NOT", "BOME"
}

def last_val(series):
    return float(series.to_list().pop())

def fetch_candles(base, bar="5m", limit=210):
    r = requests.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=4).json()
    rows = []
    for x in reversed(r.get("data", [])):
        it = iter(x)
        next(it)
        rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
    return pd.DataFrame(rows)

def fetch_micro(base):
    try:
        bk = requests.get(f"{OKX_API}/market/books", params={"instId": f"{base}-USDT-SWAP", "sz": "10"}, headers=HEADERS, timeout=4).json()
        book = list(bk.get("data", [])).pop()
        bids, asks = book.get("bids", []), book.get("asks", [])
        bb, ba = float(next(iter(list(bids).pop(0)))), float(next(iter(list(asks).pop(0))))
        obi = sum(float(list(b).pop(1)) for b in bids) / max(sum(float(list(a).pop(1)) for a in asks), 1e-9)

        trd = requests.get(f"{OKX_API}/market/trades", params={"instId": f"{base}-USDT-SWAP", "limit": "100"}, headers=HEADERS, timeout=4).json()
        cvd_now, cvd_prev, idx = 0.0, 0.0, 0
        for t in trd.get("data", []):
            s = float(t.get("sz") or 0) * (1.0 if t.get("side") == "buy" else -1.0)
            cvd_now += s
            if idx >= 20: cvd_prev += s
            idx += 1
        cvd_sma = (cvd_now + cvd_prev * 4.0) / 5.0

        oi_r = requests.get(f"{OKX_API}/rubik/stat/contracts/open-interest-history", params={"instId": f"{base}-USDT-SWAP", "period": "5m"}, headers=HEADERS, timeout=4).json()
        oi_l = oi_r.get("data", [])
        oi_now = float(list(list(oi_l).pop(0)).pop(1)) if len(oi_l) >= 4 else 1.0
        oi_15m = float(list(list(oi_l).pop(3)).pop(1)) if len(oi_l) >= 4 else 1.0

        fr_r = requests.get(f"{OKX_API}/public/funding-rate", params={"instId": f"{base}-USDT-SWAP"}, headers=HEADERS, timeout=4).json()
        fund = float(list(fr_r.get("data", [])).pop().get("fundingRate") or 0)
        return bb, ba, obi, cvd_now, cvd_sma, oi_now, oi_15m, fund
    except Exception:
        return 0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 0.0

def run_market_scan(mode="Pure Technical"):
    try:
        r = requests.get(BASE + "/tickers", headers=HEADERS, timeout=8)
        if r.status_code != 200: return pd.DataFrame(), None, 0, f"HTTP {r.status_code}"
        cands = []
        for t in r.json().get("tickers", []):
            sym = t.get("symbol", "")
            if not sym.startswith("PF_") or not sym.endswith("USD"): continue
            base = sym.replace("PF_", "").replace("USD", "")
            if base not in COINS: continue
            p, vol, op = float(t.get("last") or 0), float(t.get("volumeQuote") or 0), float(t.get("open24h") or 0)
            pct = abs((p - op) / op) * 100.0 if op > 0 else 1.0
            if 0.001 <= p <= 200.00 and vol >= 50_000:
                cands.append({"base": base, "sym": f"{base}USDT", "vol": vol, "rank": pct * np.log10(max(vol, 10))})
        cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:15]
    except Exception as e:
        return pd.DataFrame(), None, 0, f"Err: {e}"

    rows = []
    for c in cands:
        try:
            df5, df15 = fetch_candles(c["base"], "5m", 60), fetch_candles(c["base"], "15m", 210)
            if len(df5) < 30 or len(df15) < 205: continue
            price, open5, low5, high5 = last_val(df5["close"]), last_val(df5["open"]), last_val(df5["low"]), last_val(df5["high"])
            bb, ba, obi, cvd_now, cvd_sma, oi_now, oi_15m, fund = fetch_micro(c["base"])
            if price <= 0 or bb <= 0: continue

            rng = max(high5 - low5, 1e-9)
            fresh_l = (abs(price - open5) / open5 <= 0.0035) and ((high5 - max(price, open5)) / rng < 0.45)
            fresh_s = (abs(price - open5) / open5 <= 0.0035) and ((min(price, open5) - low5) / rng < 0.45)
            room_hi = ((float(df15["high"].tail(96).max()) - price) / price) * 100.0
            room_lo = ((price - float(df15["low"].tail(96).min())) / max(float(df15["low"].tail(96).min()), 1e-9)) * 100.0

            tr = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
            atr_r = last_val(tr.rolling(14).mean()) / price
            c1 = (atr_r > 0.0025) and ((ba - bb) / price < 0.0002)

            c15, e50, e200 = last_val(df15["close"]), last_val(df15["close"].ewm(span=50).mean()), last_val(df15["close"].ewm(span=200).mean())
            c2_l, c2_s = (c15 > e200 and e50 > e200), (c15 < e200 and e50 < e200)
            vwap = float((df5["close"].tail(48) * df5["volume"].tail(48)).sum() / max(df5["volume"].tail(48).sum(), 1e-9))
            c3_l, c3_s = (low5 <= vwap * 1.001 and price > vwap), (high5 >= vwap * 0.999 and price < vwap)
            c4_l, c4_s = (cvd_now > 0 and cvd_now > cvd_sma), (cvd_now < 0 and cvd_now < cvd_sma)
            c5_l, c5_s = (obi >= 1.80), (obi <= 0.55)
            c6 = (oi_now >= oi_15m * 1.001) and (abs(fund) < 0.0005)

            lh, sh = sum([c1, c2_l, c3_l, c4_l, c5_l, c6]), sum([c1, c2_s, c3_s, c4_s, c5_s, c6])
            direction = "LONG" if lh >= sh else "SHORT"
            hits = lh if direction == "LONG" else sh
            wall_ok = (obi >= 0.95) if direction == "LONG" else (obi <= 1.05)
            fresh_ok = (fresh_l and room_hi >= 0.75) if direction == "LONG" else (fresh_s and room_lo >= 0.75)
            safe = (hits >= 5) and c1 and wall_ok and fresh_ok

            sc = round((hits / 6.0) * 100.0, 1)
            r_txt = f"Room:{room_hi:.1f}%H" if direction == "LONG" else f"Room:{room_lo:.1f}%L"
            rows.append({"Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2), "Direction": direction, "5m RSI": round(atr_r * 100.0, 2), "OB Ratio": round(obi, 2), "Funding %": round(fund * 100.0, 4), "Flow Score": sc, "Astro Score": 0.0, "Total Score": sc, "SAFE": safe, "ATR %": atr_r * 100.0, "Astro Note": f"Rules:{hits}/6 | {r_txt} | OBI:{obi:.2f} | CVD:{cvd_now:+.0f}"})
        except Exception:
            continue

    if not rows: return pd.DataFrame(), None, len(cands), "No pairs scored"
    df = pd.DataFrame(rows).sort_values(["SAFE", "Total Score"], ascending=[False, False]).reset_index(drop=True)
    qual = df[df["SAFE"] == True].to_dict("records")
    sig = None
    for b in qual[:1]:
        sc = float(b["Total Score"])
        lev = 30 if sc >= 99.0 else 25
        ent, atr = float(b["Price"]), max(0.25, float(b["ATR %"]))
        tp1_p = round(max(0.0060, min(0.0095, (atr * 1.8) / 100.0)), 4)
        tp2_p = round(max(0.0115, min(0.0180, (atr * 3.2) / 100.0)), 4)
        sl_p = round(max(0.0050, min(0.0072, tp1_p * 0.80)), 4)
        sl = ent * (1 - sl_p) if b["Direction"] == "LONG" else ent * (1 + sl_p)
        tp1 = ent * (1 + tp1_p) if b["Direction"] == "LONG" else ent * (1 - tp1_p)
        tp2 = ent * (1 + tp2_p) if b["Direction"] == "LONG" else ent * (1 - tp2_p)
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=20)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(symbol=b["Symbol"], direction=b["Direction"], score=sc, leverage=lev, entry=ent, tp1=tp1, tp2=tp2, sl=sl, sl_pct=round(sl_p * 100, 2), close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"), hold_mins=20, astro_note=b["Astro Note"], ob_ratio=b["OB Ratio"], rsi=b["5m RSI"])
    return df, sig, len(cands), f"Pure 6-Rule Engine (Fresh Entry + 24h Room | {len(rows)} scored)"
