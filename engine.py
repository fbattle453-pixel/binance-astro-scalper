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

def fetch_top35_universe():
    bn_px, mexc, okx = {}, {}, {}
    for url in [f"{BN_FAPI}/ticker/price", f"{BN_VIS}/ticker/price"]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=2.5)
            if r.status_code == 200:
                bn_px = {x["symbol"]: float(x["price"]) for x in r.json() if x.get("symbol", "").endswith("USDT")}
                if bn_px: break
        except Exception: pass
    try:
        r = requests.get(f"{MEXC_API}/ticker", headers=HEADERS, timeout=4).json()
        for t in r.get("data", []):
            sym = t.get("symbol", "")
            if sym.endswith("_USDT"):
                base = sym.replace("_USDT", "")
                if base not in EXCLUDE and not base.startswith("1000"):
                    mexc[base] = {"price": float(t.get("lastPrice") or 0), "vol": float(t.get("amount24") or 0), "fund": float(t.get("fundingRate") or 0)}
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
                    okx[base] = {"price": p, "vol": float(t.get("volCcy24h") or 0) * p, "bb": bb, "ba": ba, "obi": bsz / max(asz, 1e-9)}
    except Exception: pass
    return bn_px, mexc, okx

def fetch_candles(base, bar="5m", limit=80):
    try:
        r = requests.get(f"{OKX_API}/market/candles", params={"instId": f"{base}-USDT-SWAP", "bar": bar, "limit": str(limit)}, headers=HEADERS, timeout=4).json()
        rows = []
        for x in reversed(r.get("data", [])):
            it = iter(x); next(it)
            rows.append({"open": float(next(it)), "high": float(next(it)), "low": float(next(it)), "close": float(next(it)), "volume": float(next(it))})
        if len(rows) >= 25: return pd.DataFrame(rows)
    except Exception: pass
    try:
        mbar = {"5m": "Min5", "15m": "Min15", "30m": "Min30"}.get(bar, "Min5")
        r = requests.get(f"{MEXC_API}/kline/{base}_USDT", params={"interval": mbar}, headers=HEADERS, timeout=4).json().get("data", {})
        return pd.DataFrame({"open": r.get("open", [])[-limit:], "high": r.get("high", [])[-limit:], "low": r.get("low", [])[-limit:], "close": r.get("close", [])[-limit:], "volume": r.get("vol", [])[-limit:]}, dtype=float)
    except Exception:
        return pd.DataFrame()
def get_btc_15m_guard():
    try:
        btc15 = fetch_candles("BTC", "15m", 35)
        if len(btc15) >= 25:
            c = btc15["close"]
            bp = last_val(c)
            e21 = last_val(ema_s(c, 21))
            chg_15m = ((bp - float(c.iloc[-2])) / float(c.iloc[-2])) * 100.0
            allow_l = (chg_15m > -0.45) and (bp >= e21 * 0.996)
            allow_s = (chg_15m < 0.45) and (bp <= e21 * 1.004)
            tag = f"BTC:{chg_15m:+.2f}%"
            return allow_l, allow_s, tag
    except Exception:
        pass
    return True, True, "BTC:OK"

def fetch_5m_oi_delta(base):
    try:
        r = requests.get(f"{OKX_API}/rubik/stat/contracts/open-interest-history", params={"instId": f"{base}-USDT-SWAP", "period": "5m"}, headers=HEADERS, timeout=3).json().get("data", [])
        if len(r) >= 4:
            oi_now, oi_15m = float(r[0][1]), float(r[3][1])
            return ((oi_now - oi_15m) / max(oi_15m, 1e-9)) * 100.0
    except Exception:
        pass
    return 0.0

def _eval_quant_scalp(c, bn_px, mexc, okx, allow_l, allow_s):
    try:
        time.sleep(0.035)
        df5 = fetch_candles(c["base"], "5m", 70)
        df15 = fetch_candles(c["base"], "15m", 100)
        if len(df5) < 40 or len(df15) < 96: return None

        od = okx.get(c["base"], {})
        bb, ba, obi = od.get("bb", 0.0), od.get("ba", 0.0), od.get("obi", 1.0)
        mexc_d = mexc.get(c["base"], {})
        fund = mexc_d.get("fund", 0.0)
        live_px = bn_px.get(c["sym"]) or mexc_d.get("price", 0.0) or last_val(df5["close"])
        if live_px <= 0 or bb <= 0: return None

        # 1. Strict Spread & Slippage Cap (< 0.03%)
        spread_pct = ((ba - bb) / bb) * 100.0
        if spread_pct > 0.03: return None

        # 2. 15m Higher-Timeframe Structure + 24h Clear Room Guard
        c15, h15, l15, v15 = df15["close"], df15["high"], df15["low"], df15["volume"]
        e21_15, e55_15 = last_val(ema_s(c15, 21)), last_val(ema_s(c15, 55))
        tp15 = (h15 + l15 + c15) / 3.0
        vwap15 = float((tp15 * v15).tail(24).sum() / max(v15.tail(24).sum(), 1e-9))
        adx15, pdi15, mdi15 = adx_di(h15, l15, c15, 14)

        room_hi = ((float(h15.tail(96).max()) - live_px) / live_px) * 100.0
        room_lo = ((live_px - float(l15.tail(96).min())) / max(float(l15.tail(96).min()), 1e-9)) * 100.0

        htf_l = allow_l and (live_px > vwap15) and (e21_15 > e55_15) and (room_hi >= 0.85)
        htf_s = allow_s and (live_px < vwap15) and (e21_15 < e55_15) and (room_lo >= 0.85)

        # 3. Closed 5m Candle Confirmation + Wick Rejection Guard (<= 25% wick)
        c5, h5, l5, o5, v5 = df5["close"], df5["high"], df5["low"], df5["open"], df5["volume"]
        closed_c, closed_o = float(c5.iloc[-2]), float(o5.iloc[-2])
        closed_h, closed_l = float(h5.iloc[-2]), float(l5.iloc[-2])
        closed_rng = max(closed_h - closed_l, 1e-9)
        closed_v = float(v5.iloc[-2])
        avg_v20 = float(v5.iloc[-22:-2].mean())
        rvol = closed_v / max(avg_v20, 1e-9)

        clean_close_l = ((closed_h - closed_c) / closed_rng) <= 0.25
        clean_close_s = ((closed_c - closed_l) / closed_rng) <= 0.25
        if abs(live_px - closed_c) / closed_c > 0.0012: return None

        atr5 = atr_val(h5, l5, c5, 14)
        atr5_pct = (atr5 / live_px) * 100.0
        if not (0.20 <= atr5_pct <= 1.25): return None

        rsi5 = rsi_val(c5, 14)
        e9_5 = float(ema_s(c5, 9).iloc[-2])
        mid_bb5 = c5.rolling(20).mean()
        std_bb5 = c5.rolling(20).std()
        bb_up5, bb_dn5 = float((mid_bb5 + 2.0 * std_bb5).iloc[-2]), float((mid_bb5 - 2.0 * std_bb5).iloc[-2])

        # 4. Futures Microstructure: 5m Open Interest Delta + Taker Aggression + Funding Guard
        oi_delta = fetch_5m_oi_delta(c["base"])
        taker_delta = float(((c5 - o5).apply(np.sign) * v5).iloc[-4:-1].sum())
        fund_ok_l = fund <= 0.00035
        fund_ok_s = fund >= -0.00035

        # REGIME A: Trending Breakout / Retest
        brk_l = (closed_c > float(h5.iloc[-8:-2].max())) and (closed_c > closed_o) and clean_close_l
        brk_s = (closed_c < float(l5.iloc[-8:-2].min())) and (closed_c < closed_o) and clean_close_s
        ret_l = (closed_l <= e9_5 * 1.001) and (closed_c > e9_5) and (closed_c > closed_o) and clean_close_l
        ret_s = (closed_h >= e9_5 * 0.999) and (closed_c < e9_5) and (closed_c < closed_o) and clean_close_s

        trend_mode_l = (adx15 > 21.0) and htf_l and (brk_l or ret_l) and (rvol >= 1.20) and (oi_delta >= -0.05) and (taker_delta > 0) and fund_ok_l and (42.0 <= rsi5 <= 66.0)
        trend_mode_s = (adx15 > 21.0) and htf_s and (brk_s or ret_s) and (rvol >= 1.20) and (oi_delta >= -0.05) and (taker_delta < 0) and fund_ok_s and (34.0 <= rsi5 <= 58.0)

        # REGIME B: Low-ADX Mean Reversion (15m ADX < 20)
        mr_l = (adx15 < 20.0) and allow_l and (room_hi >= 0.85) and (closed_l <= bb_dn5) and (closed_c > closed_o) and clean_close_l and (rsi5 <= 39.0) and (rvol >= 1.15) and (taker_delta > 0) and fund_ok_l
        mr_s = (adx15 < 20.0) and allow_s and (room_lo >= 0.85) and (closed_h >= bb_up5) and (closed_c < closed_o) and clean_close_s and (rsi5 >= 61.0) and (rvol >= 1.15) and (taker_delta < 0) and fund_ok_s

        cand_l = trend_mode_l or mr_l
        cand_s = trend_mode_s or mr_s
        direction = "LONG" if cand_l else ("SHORT" if cand_s else ("LONG" if htf_l else "SHORT"))
        is_l = direction == "LONG"

        regime_tag = ("5M-BREAKOUT" if (trend_mode_l or trend_mode_s) else "BB-REVERT") if (cand_l or cand_s) else ("TREND-WAIT" if adx15 > 21 else "CHOP-WAIT")
        r_txt = f"Room:{room_hi:.1f}%H" if is_l else f"Room:{room_lo:.1f}%L"

        score = 52.0
        if (is_l and htf_l) or (not is_l and htf_s): score += 14
        if adx15 > 21.0: score += 10
        if rvol >= 1.35: score += 10
        elif rvol >= 1.20: score += 6
        if oi_delta > 0.02: score += 8
        elif oi_delta >= -0.05: score += 4
        if (is_l and taker_delta > 0) or (not is_l and taker_delta < 0): score += 6
        score = min(98.0, round(score, 1))

        safe_ok = (cand_l or cand_s) and (score >= 78.0)
        if not safe_ok: score = min(score, 72.0)

        return {
            "Symbol": c["sym"], "Price": live_px, "24h Vol ($M)": round(c["vol"] / 1e6, 2),
            "Direction": direction, "5m RSI": round(atr5_pct, 2), "OB Ratio": round(obi, 2),
            "Funding %": round(fund * 100.0, 4), "Flow Score": round(adx15, 1), "Astro Score": round(oi_delta, 2),
            "Total Score": score, "SAFE": safe_ok, "ATR %": round(atr5_pct, 3),
            "Astro Note": f"{regime_tag} | {r_txt} | 15mADX:{adx15:.0f} | RVOL:{rvol:.1f}x | OIΔ:{oi_delta:+.2f}%"
        }
    except Exception:
        return None

def run_market_scan(mode="Pure Technical"):
    bn_px, mexc, okx = fetch_top35_universe()
    cands = []
    for base in set(mexc.keys()) & set(okx.keys()):
        sym = f"{base}USDT"
        if bn_px and sym not in bn_px: continue
        vol = max(mexc[base]["vol"], okx[base]["vol"])
        p = mexc[base]["price"]
        if 0.01 <= p <= 1000.00 and vol >= 12_000_000:
            cands.append({"base": base, "sym": sym, "vol": vol})
    cands = list(sorted(cands, key=lambda x: x["vol"], reverse=True))[:35]
    if not cands: return pd.DataFrame(), None, 0, "No Top-35 liquid Binance pairs found"

    allow_l, allow_s, btc_tag = get_btc_15m_guard()
    src = "+".join([k for k, v in [("BN", bn_px), ("MEXC", mexc), ("OKX", okx)] if v]) or "Live"
    with ThreadPoolExecutor(max_workers=8) as ex:
        rows = [res for res in ex.map(lambda c: _eval_quant_scalp(c, bn_px, mexc, okx, allow_l, allow_s), cands) if res is not None]

    if not rows: return pd.DataFrame(), None, len(cands), f"No pairs scored ({src} | {btc_tag})"
    df = pd.DataFrame(rows).sort_values(["SAFE", "Total Score"], ascending=[False, False]).reset_index(drop=True)
    sig = None
    for b in df[df["SAFE"] == True].to_dict("records")[:1]:
        ent, atr_p = float(b["Price"]), float(b["ATR %"])
        sl_p = round(max(0.0028, min(0.0048, (atr_p * 1.25) / 100.0)), 4)
        tp1_p = round(max(0.0040, min(0.0068, (atr_p * 1.65) / 100.0)), 4)
        tp2_p = round(max(0.0062, min(0.0095, (atr_p * 2.35) / 100.0)), 4)
        is_l = b["Direction"] == "LONG"
        c_utc = datetime.now(pytz.UTC) + timedelta(minutes=15)
        c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
        sig = dict(
            symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]),
            leverage=20, entry=ent,
            tp1=(ent * (1 + tp1_p) if is_l else ent * (1 - tp1_p)),
            tp2=(ent * (1 + tp2_p) if is_l else ent * (1 - tp2_p)),
            sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)),
            sl_pct=round(sl_p * 100, 2), ob_ratio=b["OB Ratio"], rsi=b["5m RSI"],
            close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"),
            hold_mins=15, astro_note=f"{src} | {btc_tag} | {b['Astro Note']}"
        )
    return df, sig, len(cands), f"OK ({src} | {btc_tag})"
