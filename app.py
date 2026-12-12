import streamlit as st, streamlit.components.v1 as components, requests, os, time, pytz
from datetime import datetime, timedelta
from engine import run_market_scan

st.set_page_config(page_title="Quant Futures Scalper (5m/15m)", page_icon="⚡", layout="wide")

def get_secret(key):
    try:
        if key in st.secrets: return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.environ.get(key, "").strip()

def play_chime():
    components.html("""
    <script>
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      [523.25, 659.25, 783.99].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, ctx.currentTime + idx * 0.14);
        gain.gain.setValueAtTime(0.25, ctx.currentTime + idx * 0.14);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + idx * 0.14 + 0.35);
        osc.connect(gain); gain.connect(ctx.destination);
        osc.start(ctx.currentTime + idx * 0.14);
        osc.stop(ctx.currentTime + idx * 0.14 + 0.37);
      });
    } catch (e) {}
    </script>
    """, height=0)

def send_telegram(msg):
    token, chat_id = get_secret("TELEGRAM_BOT_TOKEN"), get_secret("TELEGRAM_CHAT_ID")
    if not token or not chat_id: return False, "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"
    try:
        host = chr(46).join(["api", "telegram", "org"])
        endpoint = "https" + chr(58) + chr(47) + chr(47) + host + "/bot" + token + "/sendMessage"
        r = requests.post(endpoint, json={"chat_id": chat_id, "text": msg, "parse_mode": "Markdown"}, timeout=8)
        return (True, "OK") if r.status_code == 200 else (False, r.json().get("description", f"HTTP {r.status_code}"))
    except Exception as e:
        return False, str(e)

def fmt_price(val):
    if val < 0.01: return f"${val:.6f}"
    if val < 1.0: return f"${val:.5f}"
    return f"${val:.4f}"

@st.cache_resource
def get_token_lock():
    return {"last_symbol": "", "cooldowns": {}}

TOKEN_LOCK = get_token_lock()

for k, v in [
    ("scanner_running", False), ("saved_df", None), ("saved_signal", None),
    ("saved_matched", 0), ("saved_time", "—"), ("saved_status", "Ready — Click Start Scanner"),
    ("consec_losses", 0), ("daily_pnl", 0.0)
]:
    if k not in st.session_state: st.session_state[k] = v

st.title("⚡ Quant 5m/15m Futures Scalper (PERP-SYNC)")

c1, c2, c3 = st.columns([0.9, 0.9, 2.0])
with c1:
    if st.button("▶️ Start Scanner", use_container_width=True, type="primary" if not st.session_state.scanner_running else "secondary"):
        st.session_state.scanner_running = True
        st.rerun()
with c2:
    if st.button("⏹️ Stop Scanner", use_container_width=True, type="primary" if st.session_state.scanner_running else "secondary"):
        st.session_state.scanner_running = False
        st.rerun()
with c3:
    tg_ready = bool(get_secret("TELEGRAM_BOT_TOKEN") and get_secret("TELEGRAM_CHAT_ID"))
    state_badge = "🟢 SCANNING (12s)" if st.session_state.scanner_running else "⏸️ STANDBY"
    last_tok = TOKEN_LOCK["last_symbol"] or "None"
    st.markdown(f"**Status:** {state_badge} | **Blocked Next:** `{last_tok}` | **Telegram:** {'✅ Connected' if tg_ready else '⚠️ Missing Secrets'}")
with st.sidebar:
    st.header("🛡️ 20x Scalp Risk Calculator")
    wallet_usdt = st.number_input("Futures Wallet (USDT)", min_value=5.0, value=500.0, step=10.0)
    risk_pct = st.slider("Max Risk per Scalp (%)", min_value=0.5, max_value=5.0, value=2.0, step=0.5)
    st.divider()
    st.subheader("🚦 Rule #7: Streak & Cooldown Guard")
    st.caption(f"Consecutive Losses: {st.session_state.consec_losses} / 3 | Daily PnL: {st.session_state.daily_pnl:+.2f}%")

    b_win, b_loss = st.columns(2)
    with b_win:
        if st.button("✅ Log Win (+0.55%)", use_container_width=True):
            st.session_state.consec_losses = 0
            st.session_state.daily_pnl = round(st.session_state.daily_pnl + 0.55, 2)
            if st.session_state.saved_signal:
                sym_w = st.session_state.saved_signal["symbol"]
                TOKEN_LOCK["cooldowns"][sym_w] = time.time() + 1800
                TOKEN_LOCK["last_symbol"] = sym_w
            st.rerun()
    with b_loss:
        if st.button("❌ Log Loss (-0.45%)", use_container_width=True):
            st.session_state.consec_losses += 1
            st.session_state.daily_pnl = round(st.session_state.daily_pnl - 0.45, 2)
            if st.session_state.saved_signal:
                sym_l = st.session_state.saved_signal["symbol"]
                TOKEN_LOCK["cooldowns"][sym_l] = time.time() + 1800
                TOKEN_LOCK["last_symbol"] = sym_l
            st.rerun()

    if st.button("🔄 Reset Daily Guard", use_container_width=True):
        st.session_state.consec_losses = 0
        st.session_state.daily_pnl = 0.0
        TOKEN_LOCK["cooldowns"] = {}
        TOKEN_LOCK["last_symbol"] = ""
        st.rerun()

    st.divider()
    if st.button("🔔 Test Audio Chime", use_container_width=True):
        play_chime()
        st.toast("🔊 Audio chime played!")
    if st.button("📲 Send Test Telegram Alert", use_container_width=True):
        ok, info = send_telegram("✅ *Test Alert:* Quant 5m/15m Futures Scalper is connected!")
        st.success("Sent! Check your Telegram.") if ok else st.error(f"Telegram Error: {info}")

@st.fragment(run_every=12 if st.session_state.scanner_running else None)
def live_scanner_panel():
    if st.session_state.consec_losses >= 3:
        st.error("🛑 **Rule #7 Circuit Breaker Active (3 Consecutive Losses):** Trading paused for safety. Click **🔄 Reset Daily Guard** in the sidebar to resume.")
        return

    if st.session_state.scanner_running:
        df_results, _, matched, debug_msg = run_market_scan()
        if not df_results.empty:
            now_ts = time.time()
            valid_safe = []
            for row in df_results[df_results["SAFE"] == True].to_dict("records"):
                s_name = row["Symbol"]
                # Never pick the same token twice in a row or within 30 minutes
                if s_name == TOKEN_LOCK["last_symbol"]:
                    continue
                if now_ts < TOKEN_LOCK["cooldowns"].get(s_name, 0):
                    continue
                valid_safe.append(row)

            picked_sig = None
            if valid_safe:
                b = valid_safe[0]
                ent, atr_p = float(b["Price"]), float(b["ATR %"])
                sl_p = round(max(0.0028, min(0.0048, (atr_p * 1.25) / 100.0)), 4)
                tp1_p = round(max(0.0040, min(0.0068, (atr_p * 1.65) / 100.0)), 4)
                tp2_p = round(max(0.0062, min(0.0095, (atr_p * 2.35) / 100.0)), 4)
                is_l = b["Direction"] == "LONG"
                c_utc = datetime.now(pytz.UTC) + timedelta(minutes=15)
                c_pkt = c_utc.astimezone(pytz.timezone("Asia/Karachi"))
                picked_sig = dict(
                    symbol=b["Symbol"], direction=b["Direction"], score=float(b["Total Score"]),
                    leverage=20, entry=ent,
                    tp1=(ent * (1 + tp1_p) if is_l else ent * (1 - tp1_p)),
                    tp2=(ent * (1 + tp2_p) if is_l else ent * (1 - tp2_p)),
                    sl=(ent * (1 - sl_p) if is_l else ent * (1 + sl_p)),
                    sl_pct=round(sl_p * 100, 2), ob_ratio=b["OB Ratio"], rsi=b["5m RSI"],
                    close_utc=c_utc.strftime("%H:%M:%S UTC"), close_pkt=c_pkt.strftime("%I:%M:%S %p PKT"),
                    hold_mins=15, astro_note=f"{debug_msg.replace('OK (', '').rstrip(')')} | {b['Astro Note']}"
                )

            st.session_state.saved_df = df_results
            st.session_state.saved_signal = picked_sig
            st.session_state.saved_matched = matched
            st.session_state.saved_status = debug_msg
            st.session_state.saved_time = datetime.now(pytz.timezone("Asia/Karachi")).strftime("%I:%M:%S %p PKT")
    elif st.session_state.saved_df is None:
        st.info("👋 **Ready to Scan:** Click **▶️ Start Scanner** to monitor Top 35 Perpetual pairs.")

    df_display = st.session_state.saved_df
    signal = st.session_state.saved_signal
    st.caption(f"Last Scan: {st.session_state.saved_time} | Top {st.session_state.saved_matched} analyzed | Status: {st.session_state.saved_status}")

    if signal:
        risk_usdt = wallet_usdt * (risk_pct / 100.0)
        rec_margin = round((risk_usdt / (signal["sl_pct"] / 100.0)) / signal["leverage"], 2)
        dir_icon = "🟢 LONG" if signal["direction"] == "LONG" else "🔴 SHORT"
        st.success(f"### 🎯 SAFE MOMENTUM SCALP QUALIFIED: **{signal['symbol']}** — {dir_icon} ({signal['score']}%)")

        r1_c1, r1_c2, r1_c3 = st.columns(3)
        r1_c1.metric("Entry Price", fmt_price(signal["entry"]))
        r1_c2.metric("Leverage (Isolated)", f"{signal['leverage']}x")
        r1_c3.metric("Suggested Margin", f"${rec_margin:.2f} USDT")

        r2_c1, r2_c2, r2_c3 = st.columns(3)
        r2_c1.metric("TP 1 (1-TP Full Exit)", fmt_price(signal["tp1"]))
        r2_c2.metric("TP 2 (Extended)", fmt_price(signal["tp2"]))
        r2_c3.metric("Stop-Loss", fmt_price(signal["sl"]), f"-{signal['sl_pct']}%")

        st.info(f"⏳ **Close By: {signal['close_pkt']}** ({signal['close_utc']} — ~{signal['hold_mins']}m) | {signal['astro_note']} | OBI: {signal['ob_ratio']}x | ATR: {signal['rsi']}%")

        if st.session_state.scanner_running:
            sym_key = signal["symbol"]
            now_t = time.time()
            # Lock immediately before sending so the same symbol can never fire twice in a row
            if sym_key != TOKEN_LOCK["last_symbol"] and (now_t >= TOKEN_LOCK["cooldowns"].get(sym_key, 0)):
                TOKEN_LOCK["last_symbol"] = sym_key
                TOKEN_LOCK["cooldowns"][sym_key] = now_t + 1800
                play_chime()
                msg = (
                    f"⚡ *QUANT SCALP SIGNAL (PERP-SYNC)*\n"
                    f"🪙 `{signal['symbol']}` | {dir_icon} ({signal['score']}%)\n"
                    f"⚙️ *{signal['leverage']}x Isolated* | Margin: `${rec_margin:.2f}`\n"
                    f"💵 Entry: `{fmt_price(signal['entry'])}`\n"
                    f"✅ TP1: `{fmt_price(signal['tp1'])}`\n"
                    f"🎯 TP2: `{fmt_price(signal['tp2'])}`\n"
                    f"🛑 SL: `{fmt_price(signal['sl'])}` (-{signal['sl_pct']}%)\n"
                    f"⏳ Close By: `{signal['close_pkt']}`"
                )
                send_telegram(msg)

    if df_display is not None and not df_display.empty:
        st.subheader("📊 Active Crypto Futures Pairs — 6-Gate Momentum Matrix")
        st.dataframe(df_display, use_container_width=True, hide_index=True)

live_scanner_panel()
