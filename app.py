import streamlit as st
import pandas as pd
import requests, time, pytz
from datetime import datetime
from engine import run_market_scan, get_session_astro_timing

st.set_page_config(page_title="0.30%-0.60% Scalp Terminal", layout="wide")

st.markdown("""
<style>
.stApp { background-color: #0b0e14; color: #e2e8f0; }
.metric-box { background: #141923; border: 1px solid #263042; border-radius: 8px; padding: 12px; text-align: center; }
.banner-ok { background: #064e3b; border: 1px solid #10b981; padding: 10px 14px; border-radius: 8px; color: #ecfdf5; font-weight: 600; }
.banner-wait { background: #451a03; border: 1px solid #f59e0b; padding: 10px 14px; border-radius: 8px; color: #fef3c7; font-weight: 600; }
.banner-stop { background: #3f151b; border: 1px solid #ef4444; padding: 10px 14px; border-radius: 8px; color: #fee2e2; font-weight: 600; }
</style>
""", unsafe_allow_html=True)

def get_tg_creds():
    token = st.secrets.get("TELEGRAM_BOT_TOKEN", "") or st.secrets.get("TELEGRAM_TOKEN", "")
    chat_id = st.secrets.get("TELEGRAM_CHAT_ID", "")
    return str(token).strip(), str(chat_id).strip()

def send_telegram_alert(msg):
    token, chat_id = get_tg_creds()
    if not token or not chat_id:
        return False, "Missing Telegram secrets"
    tg_base = "https" + chr(58) + chr(47) + chr(47) + chr(46).join(["api", "telegram", "org"])
    url = f"{tg_base}/bot{token}/sendMessage"
    try:
        r = requests.post(url, json={"chat_id": chat_id, "text": msg, "parse_mode": "HTML"}, timeout=5)
        if r.status_code == 200:
            return True, "Sent"
        return False, f"HTTP {r.status_code}"
    except Exception as e:
        return False, str(e)

def format_price(p):
    if p >= 100: return f"{p:,.2f}"
    if p >= 1: return f"{p:,.4f}"
    if p >= 0.01: return f"{p:,.5f}"
    return f"{p:,.6f}"

if "auto_running" not in st.session_state:
    st.session_state.auto_running = True
if "saved_df" not in st.session_state:
    st.session_state.saved_df = pd.DataFrame()
if "alerted_keys" not in st.session_state:
    st.session_state.alerted_keys = set()
if "last_scan_time" not in st.session_state:
    st.session_state.last_scan_time = "Never"
if "last_btc_status" not in st.session_state:
    st.session_state.last_btc_status = "BTC:OK"
if "scanned_count" not in st.session_state:
    st.session_state.scanned_count = 0
with st.sidebar:
    st.header("Scalp Controls")
    margin_usd = st.selectbox("Margin per Trade ($)", [20, 50, 100], index=0)
    leverage = st.selectbox("Isolated Leverage", [20, 30], index=0)
    min_score = st.slider("Min Signal Score", 74, 95, 76)
    safe_only = st.checkbox("Show SAFE Signals Only (Score >= 82)", value=False)
    override_window = st.checkbox("Override PKT Window (Manual Test)", value=False)
    scan_interval = st.slider("Auto-Scan Interval (sec)", 10, 45, 20)
    tg_enabled = st.checkbox("Send Telegram Alerts", value=True)

    if st.button("Test Telegram Alert"):
        ok, info = send_telegram_alert("<b>Scalp Terminal Connected</b>\n0.30% Imminent / 0.60% Target Engine Ready.")
        if ok:
            st.success("Telegram test sent!")
        else:
            st.error(f"Telegram failed: {info}")

    st.divider()
    st.caption("Safe PKT Scalp Windows:")
    st.caption("1. 11:05 AM – 12:30 PM PKT (Asia)")
    st.caption("2. 02:05 PM – 03:15 PM PKT (London)")
    st.caption("3. 04:05 PM – 06:45 PM PKT (EU Day)")
    st.caption("4. 08:05 PM – 09:30 PM PKT (US Peak)")
    st.caption("Pause: :58 – :04 every hour")

timing = get_session_astro_timing()
st.title("0.30% – 0.60% Imminent Scalp Terminal")

if "WAIT" in timing["status"]:
    st.markdown(f'<div class="banner-wait">{timing["pkt_time"]} | {timing["status"]}</div>', unsafe_allow_html=True)
elif timing["can_trade"]:
    st.markdown(f'<div class="banner-ok">{timing["pkt_time"]} | {timing["status"]}</div>', unsafe_allow_html=True)
else:
    st.markdown(f'<div class="banner-stop">{timing["pkt_time"]} | {timing["status"]}</div>', unsafe_allow_html=True)

st.write("")
col_btn1, col_btn2, col_btn3, col_info = st.columns([1.3, 1.3, 1.1, 2.3])
if col_btn1.button("Start Auto-Scan", type="primary", use_container_width=True):
    st.session_state.auto_running = True
if col_btn2.button("Stop Auto-Scan", use_container_width=True):
    st.session_state.auto_running = False
if col_btn3.button("Clear Table", use_container_width=True):
    st.session_state.saved_df = pd.DataFrame()
    st.session_state.alerted_keys = set()

mode_txt = f"RUNNING (every {scan_interval}s)" if st.session_state.auto_running else "PAUSED (Click Start Auto-Scan)"
col_info.markdown(f"**Scanner Status:** `{mode_txt}`")

if st.session_state.auto_running:
    if not timing["can_trade"] and not override_window:
        st.warning("Auto-scan standby: waiting for next active PKT window or :58–:04 rollover to finish (checking every 10s).")
    else:
        with st.spinner("Auto-scanning top 60 liquid Binance Futures pairs (1m impulse + L2 order book + 1H/15m/5m structure)..."):
            signals, scanned_n, btc_stat = run_market_scan(max_workers=12)
            st.session_state.last_scan_time = timing["pkt_time"]
            st.session_state.last_btc_status = btc_stat
            st.session_state.scanned_count = scanned_n

            if signals:
                df_new = pd.DataFrame(signals)
                st.session_state.saved_df = df_new
                if tg_enabled:
                    for row in signals:
                        if row["Score"] < min_score:
                            continue
                        if safe_only and row["Tier"] != "SAFE":
                            continue
                        alert_key = f"{row['Symbol']}_{row['Side']}_{datetime.now().strftime('%Y%m%d_%H')}"
                        if alert_key not in st.session_state.alerted_keys:
                            st.session_state.alerted_keys.add(alert_key)
                            msg = (
                                f"<b>{row['Tier']} {row['Side']} — {row['Symbol']}</b>\n"
                                f"Score: <b>{row['Score']}</b> | {btc_stat}\n"
                                f"Entry: <code>{format_price(row['Entry'])}</code>\n"
                                f"Quick +0.30%: <code>{format_price(row['Entry'] * (1.003 if row['Side']=='LONG' else 0.997))}</code>\n"
                                f"Full TP (+{row['TP_Pct']}%): <code>{format_price(row['TP'])}</code>\n"
                                f"Stop Loss (-{row['SL_Pct']}%): <code>{format_price(row['SL'])}</code>\n"
                                f"Hold: 8–12 min | RVOL: {row['RVOL']}x | OBI: {row['OBI']}"
                            )
                            send_telegram_alert(msg)
            else:
                st.session_state.saved_df = pd.DataFrame()
m1, m2, m3, m4 = st.columns(4)
m1.markdown(f'<div class="metric-box"><small>Last Scan</small><br><b>{st.session_state.last_scan_time}</b></div>', unsafe_allow_html=True)
m2.markdown(f'<div class="metric-box"><small>Pairs Checked</small><br><b>{st.session_state.scanned_count}</b></div>', unsafe_allow_html=True)
m3.markdown(f'<div class="metric-box"><small>BTC Macro Guard</small><br><b>{st.session_state.last_btc_status}</b></div>', unsafe_allow_html=True)
active_cnt = 0 if st.session_state.saved_df.empty else len(st.session_state.saved_df)
m4.markdown(f'<div class="metric-box"><small>Active Setups</small><br><b>{active_cnt}</b></div>', unsafe_allow_html=True)

st.write("")
df_show = st.session_state.saved_df.copy()

if not df_show.empty:
    df_show = df_show[df_show["Score"] >= min_score]
    if safe_only:
        df_show = df_show[df_show["Tier"] == "SAFE"]

if not df_show.empty:
    st.subheader("Top Imminent 0.30% – 0.60% Scalp Setups")
    top_rows = df_show.head(3).to_dict("records")
    cols = st.columns(len(top_rows))
    pos_size = margin_usd * leverage

    for idx, r in enumerate(top_rows):
        quick_tp = r["Entry"] * (1.003 if r["Side"] == "LONG" else 0.997)
        est_quick_usd = round(pos_size * 0.003, 2)
        est_full_usd = round(pos_size * (r["TP_Pct"] / 100.0), 2)
        est_risk_usd = round(pos_size * (r["SL_Pct"] / 100.0), 2)
        side_color = "#10b981" if r["Side"] == "LONG" else "#ef4444"

        with cols[idx]:
            st.markdown(f"""
            <div style="background:#141923; border:1px solid {side_color}; border-radius:10px; padding:14px;">
                <h4 style="margin:0; color:{side_color};">{r['Symbol']} — {r['Side']} ({r['Tier']})</h4>
                <p style="margin:4px 0 8px 0; font-size:13px; color:#94a3b8;">Score: <b>{r['Score']}</b> | Est. Hold: <b>8–12 min</b></p>
                <p style="margin:3px 0;"><b>Entry:</b> <code>{format_price(r['Entry'])}</code></p>
                <p style="margin:3px 0; color:#34d399;"><b>Quick +0.30%:</b> <code>{format_price(quick_tp)}</code> (+${est_quick_usd})</p>
                <p style="margin:3px 0; color:#10b981;"><b>Full TP (+{r['TP_Pct']}%):</b> <code>{format_price(r['TP'])}</code> (+${est_full_usd})</p>
                <p style="margin:3px 0; color:#f87171;"><b>Stop Loss (-{r['SL_Pct']}%):</b> <code>{format_price(r['SL'])}</code> (-${est_risk_usd})</p>
                <hr style="border-color:#263042; margin:8px 0;">
                <small style="color:#cbd5e1;">RVOL: {r['RVOL']}x | ADX: {r['ADX']} | OBI: {r['OBI']} | OI Δ: {r['OI_Delta']:+.2f}%</small>
            </div>
            """, unsafe_allow_html=True)

    st.write("")
    st.subheader("All Qualified Signals")
    disp = df_show.copy()
    disp["Quick_0.30%"] = disp.apply(lambda x: format_price(x["Entry"] * (1.003 if x["Side"] == "LONG" else 0.997)), axis=1)
    disp["Entry"] = disp["Entry"].apply(format_price)
    disp["TP"] = disp["TP"].apply(format_price)
    disp["SL"] = disp["SL"].apply(format_price)
    ordered_cols = ["Symbol", "Side", "Tier", "Score", "Entry", "Quick_0.30%", "TP", "TP_Pct", "SL", "SL_Pct", "RR", "RVOL", "ADX", "OBI", "OI_Delta", "Vol24h_M"]
    st.dataframe(disp[ordered_cols], use_container_width=True, hide_index=True)
else:
    st.info("No active signals meeting all 1m impulse, L2 order-flow, and 1H/15m/5m structure gates right now.")

if st.session_state.auto_running:
    time.sleep(scan_interval if (timing["can_trade"] or override_window) else 10)
    st.rerun()
