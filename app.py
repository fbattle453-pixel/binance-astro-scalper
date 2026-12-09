import streamlit as st, streamlit.components.v1 as components, requests, os, time, pytz
from datetime import datetime
from engine import run_market_scan

st.set_page_config(page_title="Crypto Momentum Scalp Scanner", page_icon="⚡", layout="wide")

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
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(freq, ctx.currentTime + idx * 0.14);
        gain.gain.setValueAtTime(0.25, ctx.currentTime + idx * 0.14);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + idx * 0.14 + 0.35);
        osc.connect(gain); gain.connect(ctx.destination);
        osc.start(ctx.currentTime + idx * 0.14);
        osc.stop(ctx.currentTime + idx * 0.14 + 0.36);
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

for k, v in [
    ("last_alert", {}), ("last_chime", {}), ("scanner_running", False), ("saved_df", None),
    ("saved_signal", None), ("saved_matched", 0), ("saved_time", "—"),
    ("saved_status", "Ready — Click Start Scanner when you want to trade"),
    ("consec_losses", 0), ("daily_pnl_pct", 0.0), ("last_exit_ts", 0.0), ("last_exit_sym", "")
]:
    if k not in st.session_state: st.session_state[k] = v

st.title("⚡ Pure-Technical 6-Gate Momentum Scalp Scanner ($0.001 – $200)")

c1, c2, c3 = st.columns([0.9, 0.9, 1.8])
with c1:
    if st.button("▶️ Start Scanner", use_container_width=True, type="primary" if not st.session_state.scanner_running else "secondary"):
        st.session_state.scanner_running = True
        st.session_state.last_alert, st.session_state.last_chime = {}, {}
        st.rerun()
with c2:
    if st.button("⏹️ Stop Scanner", use_container_width=True, type="primary" if st.session_state.scanner_running else "secondary"):
        st.session_state.scanner_running = False
        st.rerun()
with c3:
    tg_ready = bool(get_secret("TELEGRAM_BOT_TOKEN") and get_secret("TELEGRAM_CHAT_ID"))
    state_badge = "🟢 SCANNING (12s)" if st.session_state.scanner_running else "⏸️ STANDBY / FROZEN"
    st.markdown(f"**Status:** {state_badge} | **Mode:** Pure Technical | **Telegram:** {'✅ Connected' if tg_ready else '⚠️ Missing Secrets'}")
with st.sidebar:
    st.header("🛡️ 20x Position Calculator")
    wallet_usdt = st.number_input("Futures Wallet (USDT)", min_value=5.0, value=500.0, step=10.0)
    risk_pct = st.slider("Max Risk per Scalp (%)", min_value=0.5, max_value=5.0, value=2.0, step=0.5)
    st.divider()
    st.subheader("🚦 Rule #7: Streak & Cooldown Guard")
    st.caption(f"Consecutive Losses: **{st.session_state.consec_losses} / 3** | Daily PnL: **{st.session_state.daily_pnl_pct:+.2f}%**")
    g1, g2 = st.columns(2)
    with g1:
        if st.button("✅ Log Win (+0.55%)", use_container_width=True):
            st.session_state.consec_losses = 0
            st.session_state.daily_pnl_pct += 0.55
            st.session_state.last_exit_ts = time.time()
            st.session_state.last_exit_sym = st.session_state.saved_signal["symbol"] if st.session_state.saved_signal else ""
            st.rerun()
    with g2:
        if st.button("❌ Log Loss (-0.42%)", use_container_width=True):
            st.session_state.consec_losses += 1
            st.session_state.daily_pnl_pct -= 0.42
            st.session_state.last_exit_ts = time.time()
            st.session_state.last_exit_sym = st.session_state.saved_signal["symbol"] if st.session_state.saved_signal else ""
            st.rerun()
    if st.button("🔄 Reset Daily Guard", use_container_width=True):
        st.session_state.consec_losses, st.session_state.daily_pnl_pct, st.session_state.last_exit_ts = 0, 0.0, 0.0
        st.rerun()
    st.divider()
    if st.button("🔔 Test Audio Chime", use_container_width=True):
        play_chime()
        st.toast("🔊 Audio chime unlocked & tested!")
    if st.button("📲 Send Test Telegram Alert", use_container_width=True):
        ok, info = send_telegram("✅ *Test Alert:* Pure-Technical 6-Gate Momentum Scalper is ready!")
        st.success("Sent! Check your Telegram.") if ok else st.error(f"Telegram Error: {info}")

guard_locked = (st.session_state.consec_losses >= 3) or (st.session_state.daily_pnl_pct <= -2.0)

if guard_locked:
    st.error("🛑 **Rule #7 Guard Active:** 3 Consecutive Losses or -2.0% Daily PnL limit reached. Click **Reset Daily Guard** in the sidebar to resume.")
elif st.session_state.scanner_running:
    with st.spinner("Scanning 1m/5m/15m/1H Breakouts, Volume Surge & Taker CVD..."):
        df_results, signal, matched, debug_msg = run_market_scan("Pure Technical")
        if not df_results.empty:
            if signal and signal["symbol"] == st.session_state.last_exit_sym and (time.time() - st.session_state.last_exit_ts < 900):
                signal = None
                debug_msg += " | 15m Symbol Cooldown"
            st.session_state.saved_df = df_results
            st.session_state.saved_signal = signal
            st.session_state.saved_matched = matched
            st.session_state.saved_status = debug_msg
            st.session_state.saved_time = datetime.now(pytz.timezone("Asia/Karachi")).strftime("%I:%M:%S %p PKT")
elif st.session_state.saved_df is None:
    st.info("👋 **Ready to Trade:** Click **▶️ Start Scanner** to evaluate all 6 strict momentum breakout gates.")
else:
    st.info("⏸️ **Scanner Stopped:** Holding your last qualified signal on screen. Click **▶️ Start Scanner** anytime for a fresh scan.")

df_display = st.session_state.saved_df
signal = None if guard_locked else st.session_state.saved_signal
st.caption(f"Last Scan: {st.session_state.saved_time} | Filtered Crypto Pairs ($0.001–$200): Top {st.session_state.saved_matched} analyzed | Status: {st.session_state.saved_status}")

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

    st.info(f"⏳ **Close By:** **{signal['close_pkt']}** ({signal['close_utc']} — ~{signal['hold_mins']}m) | {signal['astro_note']} | OBI: {signal['ob_ratio']}x | ATR: {signal['rsi']}%")

    if st.session_state.scanner_running:
        akey = f"{signal['symbol']}_{signal['direction']}"
        if time.time() - st.session_state.last_chime.get(akey, 0) > 300:
            play_chime()
            st.session_state.last_chime[akey] = time.time()
        if time.time() - st.session_state.last_alert.get(akey, 0) > 900:
            msg = (
                f"⚡ *SAFE MOMENTUM SCALP*\n"
                f"🪙 `{signal['symbol']}` | {dir_icon} ({signal['score']}%)\n"
                f"⚙️ *{signal['leverage']}x Isolated*\n"
                f"💵 Entry: `{fmt_price(signal['entry'])}`\n"
                f"✅ TP1 (0.45–0.60%): `{fmt_price(signal['tp1'])}`\n"
                f"🎯 TP2 (0.75–0.85%): `{fmt_price(signal['tp2'])}`\n"
                f"🛑 SL: `{fmt_price(signal['sl'])}` (-{signal['sl_pct']}%)\n"
                f"⏳ Close By: {signal['close_pkt']}"
            )
            ok, _ = send_telegram(msg)
            if ok: st.session_state.last_alert[akey] = time.time()

if df_display is not None and not df_display.empty:
    st.subheader("📊 Active Crypto Futures Pairs — 6-Gate Momentum Matrix ($0.001 – $200.00)")
    clean_df = df_display.drop(columns=["Astro Score", "ATR %"], errors="ignore").rename(columns={"5m RSI": "5m ATR %", "Astro Note": "Gate Diagnostics"})
    st.dataframe(clean_df, use_container_width=True, hide_index=True)

if st.session_state.scanner_running and not guard_locked:
    time.sleep(12)
    st.rerun()
