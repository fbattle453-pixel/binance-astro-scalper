import streamlit as st, streamlit.components.v1 as components, requests, time, pytz
from datetime import datetime, timedelta
from engine import run_market_scan

st.set_page_config(page_title="Binance Futures Quant Scalp", page_icon="⚡", layout="wide")

TG_BASE = "https" + chr(58) + chr(47) + chr(47) + chr(46).join(["api", "telegram", "org"]) + "/bot"

@st.cache_resource
def get_token_lock():
    return {"last_symbol": None, "cooldowns": {}}

TOKEN_LOCK = get_token_lock()

for k, v in {
    "scanner_running": False,
    "saved_df": None,
    "saved_signal": None,
    "saved_matched": 0,
    "saved_status": "Stopped",
    "saved_time": "Not scanned yet",
    "sim_bal": 100.0,
    "sim_trades": 0
}.items():
    if k not in st.session_state:
        st.session_state[k] = v

def fmt_price(p):
    if p is None or p == 0: return "$0.00"
    if p >= 1000: return f"${p:,.2f}"
    if p >= 1: return f"${p:,.4f}"
    return f"${p:,.6f}".rstrip("0").rstrip(".")

def play_chime():
    components.html("""<script>try{const c=new(window.AudioContext||window.webkitAudioContext)();const o=c.createOscillator(),g=c.createGain();o.type='triangle';o.frequency.setValueAtTime(880,c.currentTime);o.frequency.setValueAtTime(1174.66,c.currentTime+0.12);g.gain.setValueAtTime(0.25,c.currentTime);g.gain.exponentialRampToValueAtTime(0.001,c.currentTime+0.4);o.connect(g);g.connect(c.destination);o.start();o.stop(c.currentTime+0.4);}catch(e){}</script>""", height=0)

def send_telegram(msg, show_feedback=False):
    tk = str(st.secrets.get("TELEGRAM_BOT_TOKEN", "") or st.secrets.get("TELEGRAM_TOKEN", "")).strip()
    cid = str(st.secrets.get("TELEGRAM_CHAT_ID", "")).strip()
    if not tk or not cid:
        if show_feedback:
            st.sidebar.error("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in Secrets.")
        return False
    try:
        r = requests.post(
            f"{TG_BASE}{tk}/sendMessage",
            json={"chat_id": cid, "text": msg, "parse_mode": "Markdown"},
            timeout=6
        )
        if r.status_code == 200:
            if show_feedback:
                st.sidebar.success("✅ Test alert sent to Telegram!")
            return True
        elif show_feedback:
            st.sidebar.error(f"Telegram Error ({r.status_code}): {r.text}")
    except Exception:
        if show_feedback:
            st.sidebar.error("Connection Error: Could not reach Telegram API.")
    return False

with st.sidebar:
    st.header("🛡️ Risk & Sizing Guard")
    wallet_usdt = st.number_input("Futures Wallet (USDT)", min_value=10.0, value=float(st.session_state.sim_bal), step=10.0)
    st.session_state.sim_bal = wallet_usdt
    risk_pct = st.slider("Max Risk Per Trade (%)", 0.5, 5.0, 2.0, 0.5)
    margin_mode = st.selectbox("Margin Mode", ["Auto-Risk (Recommended)", "Fixed $20 USDT", "Fixed $50 USDT"])
    lev_choice = st.selectbox("Isolated Leverage", [20, 30], index=0)

    st.divider()
    st.subheader("📲 Telegram Alerts")
    if st.button("🔔 Send Test Telegram Alert", use_container_width=True):
        play_chime()
        send_telegram("✅ *Binance Futures Quant Scalp Terminal*\nTelegram alerts & audio chime are active!", show_feedback=True)

    st.divider()
    st.subheader("🧪 Live Trade Tracker")
    st.metric("Tracked Balance", f"${st.session_state.sim_bal:.2f} USDT", f"{st.session_state.sim_trades} Trades")
    c_win, c_loss = st.columns(2)
    if c_win.button("✅ Log Win", use_container_width=True):
        st.session_state.sim_bal = round(st.session_state.sim_bal * 1.0095, 2)
        st.session_state.sim_trades += 1
        st.rerun()
    if c_loss.button("❌ Log Loss", use_container_width=True):
        st.session_state.sim_bal = round(st.session_state.sim_bal * 0.9925, 2)
        st.session_state.sim_trades += 1
        st.rerun()

    st.divider()
    st.caption("🕒 **PKT Scanner Schedule**")
    st.caption("• **Active:** 01:00 PM – 07:10 PM & 07:50 PM – 01:00 AM PKT\n• **Auto-Paused:** 07:15 PM – 07:45 PM PKT (US Open) & `:58–:02` hourly rollover")

st.title("⚡ Binance Futures Quant Scalp Terminal")
st.caption("Real-Time Multi-Exchange Perp Sync • Adaptive ATR Stop-Loss (0.55%–0.90%) • Single 100% Take-Profit")

b1, b2, _ = st.columns([1.2, 1.2, 4])
if b1.button("▶️ Start Scanner", type="primary", use_container_width=True, disabled=st.session_state.scanner_running):
    st.session_state.scanner_running = True
    st.rerun()
if b2.button("⏹️ Stop Scanner", use_container_width=True, disabled=not st.session_state.scanner_running):
    st.session_state.scanner_running = False
    st.session_state.saved_status = "Stopped by user"
    st.rerun()
@st.fragment(run_every=8)
def live_scanner_panel():
    if st.session_state.scanner_running:
        now_pkt_dt = datetime.now(pytz.timezone("Asia/Karachi"))
        cur_hm = now_pkt_dt.hour * 60 + now_pkt_dt.minute

        # Guard A: Automatic 07:15 PM - 07:45 PM PKT US-Open Whipsaw Pause
        if (19 * 60 + 15) <= cur_hm <= (19 * 60 + 45):
            st.warning(f"🇺🇸 **US-Open Whipsaw Pause ({now_pkt_dt.strftime('%I:%M:%S %p PKT')}):** Entries automatically paused from `07:15 PM` to `07:45 PM PKT` to dodge NY open liquidity sweeps.")
            return

        # Guard B: Top-of-Hour Rollover Wick Guard (:58 to :02)
        if now_pkt_dt.minute >= 58 or now_pkt_dt.minute <= 2:
            st.warning(f"⏳ **Hourly Rollover Wick Guard ({now_pkt_dt.strftime('%I:%M:%S %p PKT')}):** Pausing entries from `:58` to `:02` to avoid hourly stop-hunts. Resuming automatically at `:03`.")
            return

        df_results, _, matched, debug_msg = run_market_scan()
        if not df_results.empty:
            now_ts = time.time()
            valid_safe = []
            for row in df_results[df_results["SAFE"] == True].to_dict("records"):
                s_name = row["Symbol"]
                if s_name == TOKEN_LOCK["last_symbol"]:
                    continue
                if now_ts < TOKEN_LOCK["cooldowns"].get(s_name, 0):
                    continue
                valid_safe.append(row)

            picked_sig = None
            if valid_safe:
                b = valid_safe[0]
                ent, atr_p = float(b["Price"]), float(b["ATR %"])
                # Adaptive Volatility SL (0.55% - 0.90%) & Single 100% Full-Exit Target (0.85% - 1.45%)
                sl_p = round(max(0.0055, min(0.0090, (atr_p * 1.65) / 100.0)), 4)
                tp_p = round(max(0.0085, min(0.0145, (atr_p * 2.45) / 100.0)), 4)
                is_l = b["Direction"] == "LONG"
                hold_m = 20 if atr_p < 0.45 else 15
                c_utc = datetime.now(pytz.UTC) + timedelta(minutes=hold_m)
                c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
                picked_sig = dict(
                    symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]),
                    leverage=lev_choice, entry=ent,
                    tp1=(ent * (1 + tp_p) if is_l else ent * (1 - tp_p)),
                    tp_pct=round(tp_p * 100, 2),
                    sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)),
                    sl_pct=round(sl_p * 100, 2), ob_ratio=b["OB Ratio"], atr_pct=b["ATR %"],
                    close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"),
                    hold_mins=hold_m, astro_note=f"{debug_msg.replace('OK (', '').rstrip(')')} | {b['Astro Note']}"
                )

            st.session_state.saved_df = df_results
            st.session_state.saved_signal = picked_sig
            st.session_state.saved_matched = matched
            st.session_state.saved_status = debug_msg
            st.session_state.saved_time = now_pkt_dt.strftime("%I:%M:%S %p PKT")
        else:
            st.session_state.saved_df = None
            st.session_state.saved_signal = None
            st.session_state.saved_status = debug_msg
            st.session_state.saved_time = now_pkt_dt.strftime("%I:%M:%S %p PKT")
    elif st.session_state.saved_df is None:
        st.info("👋 **Ready to Scan:** Click **▶️ Start Scanner** to monitor all 180 liquid Binance Futures pairs.")

    df_display = st.session_state.saved_df
    signal = st.session_state.saved_signal
    st.caption(f"Last Scan: {st.session_state.saved_time} | {st.session_state.saved_matched} Binance Futures analyzed | Status: {st.session_state.saved_status}")

    if signal:
        if margin_mode == "Fixed $20 USDT":
            rec_margin = 20.0
        elif margin_mode == "Fixed $50 USDT":
            rec_margin = 50.0
        else:
            risk_usdt = wallet_usdt * (risk_pct / 100.0)
            rec_margin = round((risk_usdt / (signal["sl_pct"] / 100.0)) / lev_choice, 2)

        dir_icon = "🟢 LONG" if signal["direction"] == "LONG" else "🔴 SHORT"
        st.success(f"### 🎯 SAFE MOMENTUM SCALP QUALIFIED: **{signal['symbol']}** — {dir_icon} ({signal['score']}%)")

        r1_c1, r1_c2, r1_c3 = st.columns(3)
        r1_c1.metric("Entry Price", fmt_price(signal["entry"]))
        r1_c2.metric("Leverage (Isolated)", f"{lev_choice}x")
        r1_c3.metric("Suggested Margin", f"${rec_margin:.2f} USDT")

        r2_c1, r2_c2 = st.columns(2)
        r2_c1.metric("🎯 Take-Profit (100% Full Exit)", fmt_price(signal["tp1"]), f"+{signal['tp_pct']}% (~{signal['hold_mins']}m)")
        r2_c2.metric("🛑 Stop-Loss (ATR-Scaled)", fmt_price(signal["sl"]), f"-{signal['sl_pct']}%")

        st.info(f"⏳ **Close By: {signal['close_pkt']}** ({signal['close_utc']} — ~{signal['hold_mins']}m) | {signal['astro_note']} | OBI: {signal['ob_ratio']}x | ATR: {signal['atr_pct']}%")

        if st.session_state.scanner_running:
            sym_key = signal["symbol"]
            now_t = time.time()
            if sym_key != TOKEN_LOCK["last_symbol"] and (now_t >= TOKEN_LOCK["cooldowns"].get(sym_key, 0)):
                TOKEN_LOCK["last_symbol"] = sym_key
                TOKEN_LOCK["cooldowns"][sym_key] = now_t + 1800
                play_chime()
                msg = (
                    f"\u26a1 *QUANT SCALP SIGNAL (PERP-SYNC)*\n"
                    f"Pair: `{signal['symbol']}` | {signal['direction']} ({signal['score']}%)\n"
                    f"Leverage: *{lev_choice}x Isolated* | Margin: `${rec_margin:.2f}`\n"
                    f"Entry: `{fmt_price(signal['entry'])}`\n"
                    f"Take-Profit (100% Exit): `{fmt_price(signal['tp1'])}` (+{signal['tp_pct']}%)\n"
                    f"Stop-Loss: `{fmt_price(signal['sl'])}` (-{signal['sl_pct']}%)\n"
                    f"Expected Hold: `~{signal['hold_mins']}m` | Close By: `{signal['close_pkt']}`"
                )
                send_telegram(msg)

    if df_display is not None and not df_display.empty:
        st.subheader("📊 Active Binance Futures Pairs — 6-Gate Momentum Matrix")
        st.dataframe(df_display, use_container_width=True, hide_index=True)

live_scanner_panel()
