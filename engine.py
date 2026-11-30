import requests, pandas as pd, numpy as np, pytz
from datetime import datetime, timedelta

PROTO = "https" + chr(58) + chr(47) + chr(47)
HOST = chr(46).join(["futures", "kraken", "com"])
BASE = PROTO + HOST + "/derivatives/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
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

def fetch_okx_candles(base, bar="5m", limit=210):
    r = requests.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=4).json()
    rows = []
    for x in reversed(r.get("data", [])):
        it = iter(x)
        next(it)
        rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
    return pd.DataFrame(rows)

def fetch_microstructure(base):
    try:
        bk = requests.get(f"{OKX_API}/market/books", params={"instId": f"{base}-USDT-SWAP", "sz": "10"}, headers=HEADERS, timeout=4).json()
        book = list(bk.get("data", [])).pop()
        bids, asks = book.get("bids", []), book.get("asks", [])
        best_bid = float(next(iter(list(bids).pop(0))))
        best_ask = float(next(iter(list(asks).pop(0))))
        bid_sum = sum(float(list(b).pop(1)) for b in bids)
        ask_sum = sum(float(list(a).pop(1)) for a in asks)
        obi = bid_sum / max(ask_sum, 1e-9)

        trd = requests.get(f"{OKX_API}/market/trades", params={"instId": f"{base}-USDT-SWAP", "limit": "100"}, headers=HEADERS, timeout=4).json()
        trades = trd.get("data", [])
        cvd_now = 0.0
        cvd_prev = 0.0
        idx = 0
        for t in trades:
            sz = float(t.get("sz") or 0)
            signed = sz if t.get("side") == "buy" else -sz
            cvd_now += signed
            if idx >= 20:
                cvd_prev += signed
            idx += 1
        cvd_sma5 = (cvd_now + cvd_prev * 4.0) / 5.0

        oi_r = requests.get(f"{OKX_API}/rubik/stat/contracts/open-interest-history", params={"instId": f"{base}-USDT-SWAP", "period": "5m"}, headers=HEADERS, timeout=4).json()
        oi_list = oi_r.get("data", [])
        oi_now = float(list(list(oi_list).pop(0)).pop(1)) if len(oi_list) >= 4 else 1.0
        oi_15m = float(list(list(oi_list).pop(3)).pop(1)) if len(oi_list) >= 4 else 1.0

        fr_r = requests.get(f"{OKX_API}/public/funding-rate", params={"instId": f"{base}-USDT-SWAP"}, headers=HEADERS, timeout=4).json()
        fund = float(list(fr_r.get("data", [])).pop().get("fundingRate") or 0)

        return best_bid, best_ask, obi, cvd_now, cvd_sma5, oi_now, oi_15m, fund
    except Exception:
        return 0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 0.0

def run_market_scan(mode="Pure Technical"):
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
            pct = abs((p - op) / op) * 100.0 if op > 0 else 1.0
            if 0.001 <= p <= 200.00 and vol >= 50_000:
                cands.append({"base": base, "sym": f"{base}USDT", "vol": vol, "rank": pct * np.log10(max(vol, 10))})
        cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:15]
    except Exception as e:
        return pd.DataFrame(), None, 0, f"Err: {e}"

    rows = []
    for c in cands:
        try:
            df5 = fetch_okx_candles(c["base"], "5m", 60)
            df15 = fetch_okx_candles(c["base"], "15m", 210)
            if len(df5) < 30 or len(df15) < 205:
                continue

            price = last_val(df5["close"])
            low_5m = last_val(df5["low"])
            high_5m = last_val(df5["high"])
            if price <= 0:
                continue

            best_bid, best_ask, obi, cvd_now, cvd_sma5, oi_now, oi_15m, fund = fetch_microstructure(c["base"])
            if best_bid <= 0 or best_ask <= 0:
                continue

            # Rule 1: Volatility & Spread Gate
            tr = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
            atr_ratio = last_val(tr.rolling(14).mean()) / price
            spread_ratio = (best_ask - best_bid) / price
            c1_regime = (atr_ratio > 0.0025) and (spread_ratio < 0.0002)

            # Rule 2: 15m Institutional Trend Alignment (EMA 50 & EMA 200)
            close_15m = last_val(df15["close"])
            ema50_15m = last_val(df15["close"].ewm(span=50).mean())
            ema200_15m = last_val(df15["close"].ewm(span=200).mean())
            c2_long = (close_15m > ema200_15m) and (ema50_15m > ema200_15m)
            c2_short = (close_15m < ema200_15m) and (ema50_15m < ema200_15m)

            # Rule 3: Session VWAP Pullback Location
            vwap = float((df5["close"].tail(48) * df5["volume"].tail(48)).sum() / max(df5["volume"].tail(48).sum(), 1e-9))
            c3_long = (low_5m <= vwap * 1.001) and (price > vwap)
            c3_short = (high_5m >= vwap * 0.999) and (price < vwap)

            # Rule 4: Net CVD Aggression Delta
            c4_long = (cvd_now > 0) and (cvd_now > cvd_sma5)
            c4_short = (cvd_now < 0) and (cvd_now < cvd_sma5)

            # Rule 5: Top-10 Resting Liquidity OBI
            c5_long = obi >= 1.80
            c5_short = obi <= 0.55

            # Rule 6: Derivatives Fuel (OI Expansion + Neutral Funding)
            c6_fuel = (oi_now >= oi_15m * 1.001) and (abs(fund) < 0.0005)

            long_hits = sum([c1_regime, c2_long, c3_long, c4_long, c5_long, c6_fuel])
            short_hits = sum([c1_regime, c2_short, c3_short, c4_short, c5_short, c6_fuel])

            direction = "LONG" if long_hits >= short_hits else "SHORT"
            hits = long_hits if direction == "LONG" else short_hits
            trend_ok = c2_long if direction == "LONG" else c2_short

            # Anti-Wall Guard: never SHORT into a buy wall (OBI > 1.05) or LONG into a sell wall (OBI < 0.95)
            no_opposing_wall = (obi >= 0.95) if direction == "LONG" else (obi <= 1.05)
            qual_5_of_6 = (hits >= 5) and c1_regime and trend_ok and no_opposing_wall

            tech_score = round((hits / 6.0) * 100.0, 1)
            passed_tags = []
            if c1_regime: passed_tags.append("Vol/Sprd")
            if trend_ok: passed_tags.append("15mEMA")
            if (c3_long if direction == "LONG" else c3_short): passed_tags.append("VWAP")
            if (c4_long if direction == "LONG" else c4_short): passed_tags.append("CVD")
            if (c5_long if direction == "LONG" else c5_short): passed_tags.append("OBI")
            if c6_fuel: passed_tags.append("OI+Fund")

            rows.append({
                "Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2),
                "Direction": direction, "5m RSI": round(atr_ratio * 100.0, 2), "OB Ratio": round(obi, 2),
                "Funding %": round(fund * 100.0, 4), "Flow Score": tech_score, "Astro Score": 0.0,
                "Total Score": tech_score, "SAFE": qual_5_of_6, "ATR %": atr_ratio * 100.0,
                "Astro Note": f"Rules:{hits}/6 [{'+'.join(passed_tags)}] | OBI:{obi:.2f} | CVD:{cvd_now:+.0f}"
            })
        except Exception:
            continue

    if not rows:
        return pd.DataFrame(), None, len(cands), "No pairs scored"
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
    return df, sig, len(cands), f"Pure 6-Rule Technical Engine (5/6 + Anti-Wall | {len(rows)} scored)"
