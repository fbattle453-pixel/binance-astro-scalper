import requests, pandas as pd, numpy as np, pytz
from datetime import datetime, timedelta

PROTO = "https" + chr(58) + chr(47) + chr(47)
BASE = PROTO + chr(46).join(["futures", "kraken", "com"]) + "/derivatives/api/v3"
OKX_API = PROTO + chr(46).join(["www", "okx", "com"]) + "/api/v5"
HEADERS = {"User-Agent": "Mozilla/5.0"}
COINS = {
    "ETH", "BNB", "SOL", "XRP", "SUI", "NEAR", "LINK", "FET", "AVAX", "DOT",
    "ADA", "UNI", "ATOM", "TRX", "APT", "ARB", "OP", "INJ", "TIA", "LTC",
    "FIL", "RENDER", "SEI", "DOGE", "AAVE", "TAO", "ENA", "WLD", "ETC", "TON",
    "CRV", "DYDX", "RUNE", "STX", "IMX", "GRT", "POL"
}

def last_val(s): return float(s.to_list().pop())

def fetch_candles(base, bar="5m", limit=100):
    r = requests.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=4).json()
    rows = []
    for x in reversed(r.get("data", [])):
        it = iter(x); next(it)
        rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
    return pd.DataFrame(rows)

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
            if 0.05 <= p <= 1000.00 and vol >= 250_000 and pct <= 18.0:
                cands.append({"base": base, "sym": f"{base}USDT", "vol": vol, "rank": pct * np.log10(max(vol, 10))})
        cands = list(sorted(cands, key=lambda x: x["rank"], reverse=True))[:15]
    except Exception as e:
        return pd.DataFrame(), None, 0, f"Err: {e}"

    rows = []
    for c in cands:
        try:
            df1, df5, df15, df1h = fetch_candles(c["base"], "1m", 30), fetch_candles(c["base"], "5m", 60), fetch_candles(c["base"], "15m", 60), fetch_candles(c["base"], "1H", 50)
            if len(df1) < 20 or len(df5) < 30 or len(df15) < 40 or len(df1h) < 30: continue
            price, open5, high5, low5 = last_val(df1["close"]), last_val(df5["open"]), last_val(df5["high"]), last_val(df5["low"])
            bb, ba, obi, rec_cvd, prior_cvd, oi_now, oi_15m, fund = fetch_micro(c["base"])
            if price <= 0 or bb <= 0: continue

            max_1m_jump = float(((df1["high"].tail(10) - df1["low"].tail(10)) / df1["low"].tail(10)).max())
            curr_1m_jump = abs(price - last_val(df1["open"])) / last_val(df1["open"])
            if max_1m_jump > 0.0075 or curr_1m_jump > 0.0045: continue

            tr5 = pd.concat([df5["high"] - df5["low"], (df5["high"] - df5["close"].shift()).abs(), (df5["low"] - df5["close"].shift()).abs()], axis=1).max(axis=1)
            atr_r = last_val(tr5.rolling(14).mean()) / price
            c1_vol = (0.0028 <= atr_r <= 0.0095) and (((ba - bb) / price) < 0.00025)

            # 2. Multi-Timeframe Trend: 5m EMA9>21 + 15m EMA20 + 1H EMA25 macro filter (blocks counter-trend traps)
            e9_5, e21_5 = last_val(df5["close"].ewm(span=9).mean()), last_val(df5["close"].ewm(span=21).mean())
            e20_15 = df15["close"].ewm(span=20).mean()
            e25_1h = df1h["close"].ewm(span=25).mean()
            c2_l = (price > e9_5 > e21_5) and (last_val(e20_15) > float(e20_15.iloc[-3])) and (price > last_val(e25_1h)) and (last_val(e25_1h) >= float(e25_1h.iloc[-2]))
            c2_s = (price < e9_5 < e21_5) and (last_val(e20_15) < float(e20_15.iloc[-3])) and (price < last_val(e25_1h)) and (last_val(e25_1h) <= float(e25_1h.iloc[-2]))

            # 3. Early 1m Breakout (0.08% to 0.28% 5m impulse so we don't buy the top of the candle)
            move_5m, body5 = (price - open5) / open5, abs(price - open5) / max(high5 - low5, 1e-9)
            c3_l = (price > float(df1["high"].iloc[-11:-1].max())) and (0.0008 <= move_5m <= 0.0028) and (body5 >= 0.55)
            c3_s = (price < float(df1["low"].iloc[-11:-1].min())) and (-0.0028 <= move_5m <= -0.0008) and (body5 >= 0.55)

            # 4. Mandatory Real Volume Surge (>= 1.35x 1m average — never enter on 0.8x dead volume)
            v1_now, v1_avg = float(df1["volume"].iloc[-2:].mean()), float(df1["volume"].iloc[-20:-2].mean())
            c4_surge = (v1_now >= v1_avg * 1.35) and (last_val(df5["volume"]) >= float(df5["volume"].iloc[-15:-1].mean()) * 1.10)

            # 5. Live Taker CVD Acceleration
            c5_l = (rec_cvd > 0) and (rec_cvd > prior_cvd * 1.15) and (obi >= 0.85)
            c5_s = (rec_cvd < 0) and (rec_cvd < prior_cvd * 1.15) and (obi <= 1.18)

            # 6. Supporting OI & Room Gate (optional bonus if 1-5 all pass)
            room_hi = ((float(df15["high"].tail(48).max()) - price) / price) * 100.0
            room_lo = ((price - float(df15["low"].tail(48).min())) / max(float(df15["low"].tail(48).min()), 1e-9)) * 100.0
            c6_l = (oi_now >= oi_15m * 0.9995) and (fund < 0.0005) and (room_hi >= 0.60)
            c6_s = (oi_now >= oi_15m * 0.9995) and (fund > -0.0005) and (room_lo >= 0.60)

            core_l, core_s = all([c1_vol, c2_l, c3_l, c4_surge, c5_l]), all([c1_vol, c2_s, c3_s, c4_surge, c5_s])
            lh, sh = sum([c1_vol, c2_l, c3_l, c4_surge, c5_l, c6_l]), sum([c1_vol, c2_s, c3_s, c4_surge, c5_s, c6_s])
            direction = "LONG" if lh >= sh else "SHORT"
            hits = lh if direction == "LONG" else sh
            core_ok = core_l if direction == "LONG" else core_s
            sc = round((hits / 6.0) * 100.0, 1)
            r_txt = f"Room:{room_hi:.1f}%H" if direction == "LONG" else f"Room:{room_lo:.1f}%L"
            rows.append({"Symbol": c["sym"], "Price": price, "24h Vol ($M)": round(c["vol"] / 1e6, 2), "Direction": direction, "5m RSI": round(atr_r * 100.0, 2), "OB Ratio": round(obi, 2), "Funding %": round(fund * 100.0, 4), "Flow Score": sc, "Astro Score": 0.0, "Total Score": sc, "SAFE": core_ok, "ATR %": atr_r * 100.0, "Astro Note": f"Gates:{hits}/6 | {r_txt} | VolX:{v1_now/max(v1_avg,1e-9):.1f}x | CVD:{rec_cvd:+.0f}"})
        except Exception:
            continue

    if not rows: return pd.DataFrame(), None, len(cands), "No pairs scored"
    df = pd.DataFrame(rows).sort_values(["SAFE", "Total Score"], ascending=[False, False]).reset_index(drop=True)
    sig = None
    for b in df[df["SAFE"] == True].to_dict("records")[:1]:
        ent, atr = float(b["Price"]), max(0.30, float(b["ATR %"]))
        tp1_p = round(max(0.0045, min(0.0060, (atr * 1.35) / 100.0)), 4)
        tp2_p = round(max(0.0075, min(0.0085, (atr * 2.10) / 100.0)), 4)
        sl_p = round(max(0.0035, min(0.0048, tp1_p * 0.78)), 4)
        is_l = b["Direction"] == "LONG"
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=20)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]), leverage=20, entry=ent, tp1=(ent * (1 + tp1_p) if is_l else ent * (1 - tp1_p)), tp2=(ent * (1 + tp2_p) if is_l else ent * (1 - tp2_p)), sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)), sl_pct=round(sl_p * 100, 2), ob_ratio=b["OB Ratio"], rsi=b["5m RSI"], close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"), hold_mins=20, astro_note=b["Astro Note"])
    return df, sig, len(cands), "OK"
