import streamlit as st
import pandas as pd
import requests, time
from datetime import datetime
from engine import run_smc_scan, get_session_timing_info

st.set_page_config(page_title="Multi-Market SMC Terminal", layout="wide")

st.markdown("""
<style>
.stApp { background-color: #0b0e14; color: #e2e8f0; }
.metric-box { background: #141923; border: 1px solid #263042; border-radius: 8px; padding: 12px; text-align: center; }
.banner-247 { background: #0c4a6e; border: 1px solid #38bdf8; padding: 10px 14px; border-radius: 8px; color: #e0f2fe; font-weight: 600; }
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
    if p >= 0.0001: return f"{p:,.6f}"
    return f"{p:,.8f}"

if "auto_running" not in st.session_state:
    st.session_state.auto_running = True
if "saved_df" not in st.session_state:
    st.session_state.saved_df = pd.DataFrame()
if "alerted_keys" not in st.session_state:
    st.session_state.alerted_keys = set()
if "last_scan_time" not in st.session_state:
    st.session_state.last_scan_time = "Never"
if "last_amd_status" not in st.session_state:
    st.session_state.last_amd_status = "READY"
if "scanned_count" not in st.session_state:
    st.session_state.scanned_count = 0
with st.sidebar:
    st.header("SMC Strategy Controls")
    smc_style = st.radio("Trading Style", ["Scalp", "Day"], horizontal=True)
    include_metals_fx = st.checkbox("Include Gold (XAU) & Major Forex/Indices", value=True)
    margin_usd = st.selectbox("Margin per Trade ($)", [50, 100, 250, 500, 1000], index=0)
    leverage = st.selectbox("Isolated Leverage", [5, 10, 15, 20], index=1)
    min_score = st.slider("Min SMC Confluence Score", 70, 95, 75)
    safe_only = st.checkbox("Show SAFE Setups Only (Score >= 82)", value=False)
    safe_window_on = st.toggle("Safe Timing Window Filter (ON / OFF)", value=False)
    scan_interval = st.slider("Auto-Scan Interval (sec)", 15, 60, 25)
    tg_enabled = st.checkbox("Send Telegram Alerts", value=True)

    if st.button("Test Telegram Alert"):
        ok, info = send_telegram_alert(f"<b>Multi-Market SMC Terminal ({smc_style})</b>\nTradingView SMC Scanner Online.")
        if ok:
            st.success("Telegram test sent!")
        else:
            st.error(f"Telegram failed: {info}")

    st.divider()
    st.caption("Safe PKT Timing Windows:")
    st.caption("1. 11:05 AM – 12:30 PM PKT (Asia)")
    st.caption("2. 02:05 PM – 03:15 PM PKT (London)")
    st.caption("3. 04:05 PM – 06:45 PM PKT (EU Day)")
    st.caption("4. 08:05 PM – 09:30 PM PKT (US Peak)")
    st.caption("Rollover Guard: :58 – :04 every hour")

timing = get_session_timing_info()
SAFE_WINDOWS_TXT = "Safe PKT Windows: 11:05 AM–12:30 PM | 02:05–03:15 PM (London) | 04:05–06:45 PM | 08:05–09:30 PM (NY)"

st.title(f"Multi-Market SMC Terminal ({smc_style} Mode)")

if not safe_window_on:
    st.markdown(
        f'<div class="banner-247">{timing["pkt_time"]} | 24/7 WIDE SCAN ACTIVE (Window Filter: OFF) — {SAFE_WINDOWS_TXT}</div>',
        unsafe_allow_html=True,
    )
elif "ROLLOVER" in timing["status"]:
    st.markdown(
        f'<div class="banner-wait">{timing["pkt_time"]} | {timing["status"]} — {SAFE_WINDOWS_TXT}</div>',
        unsafe_allow_html=True,
    )
elif timing["in_safe_window"]:
    st.markdown(
        f'<div class="banner-ok">{timing["pkt_time"]} | {timing["status"]} — {SAFE_WINDOWS_TXT}</div>',
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        f'<div class="banner-stop">{timing["pkt_time"]} | {timing["status"]} — {SAFE_WINDOWS_TXT}</div>',
        unsafe_allow_html=True,
    )

st.write("")
col_btn1, col_btn2, col_btn3, col_info = st.columns([1.2, 1.2, 1.2, 3.4])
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
    if safe_window_on and not timing["in_safe_window"]:
        st.warning("Safe Timing Window Filter is ON: paused outside safe PKT hours or during :58–:04 rollover (turn toggle OFF in sidebar for 24/7 scanning).")
    else:
        tf_desc = "1H / 15m / 5m" if smc_style == "Scalp" else "1D / 4H / 15m"
        spin_msg = f"Scanning wide Crypto Futures{' + Gold/Forex' if include_metals_fx else ''} via TradingView ({tf_desc}: Sweep + IDM/MSS + Breaker/FVG + POC + AMD)..."
        with st.spinner(spin_msg):
            signals, scanned_n, amd_stat = run_smc_scan(
                style=smc_style, include_metals_fx=include_metals_fx, max_workers=8
            )
            st.session_state.last_scan_time = timing["pkt_time"]
            st.session_state.last_amd_status = amd_stat
            st.session_state.scanned_count = scanned_n

            if signals:
                st.session_state.saved_df = pd.DataFrame(signals)
                if tg_enabled:
                    tg_df = st.session_state.saved_df[st.session_state.saved_df["Score"] >= min_score]
                    if safe_only:
                        tg_df = tg_df[tg_df["Tier"] == "SAFE"]
                    top_tg_rows = tg_df.head(3).to_dict("records")

                    for rank, row in enumerate(top_tg_rows, start=1):
                        alert_key = f"{smc_style}_{row['Symbol']}_{row['Side']}_{datetime.now().strftime('%Y%m%d_%H')}"
                        if alert_key not in st.session_state.alerted_keys:
                            st.session_state.alerted_keys.add(alert_key)
                            live_p = row.get("Live_Px", row["Entry"])
                            entry_lbl = "Entry Zone (Active Now)" if row["State"] == "ENTRY NOW" else f"Safe Limit Entry (Live: {format_price(live_p)})"
                            msg = (
                                f"<b>#{rank} [{row['State']}] SMC {row['Style'].upper()} {row['Side']} — {row['Symbol']}</b>\n"
                                f"Score: <b>{row['Score']}</b> ({row['Tier']}) | R:R <b>1:{row['RR']}</b>\n"
                                f"{entry_lbl}: <code>{format_price(row['Entry'])}</code>\n"
                                f"Expected TP (+{row['TP_Pct']}%): <code>{format_price(row['TP'])}</code>\n"
                                f"Rational SL (-{row['SL_Pct']}%): <code>{format_price(row['SL'])}</code>\n"
                                f"Volume POC: <code>{format_price(row['POC'])}</code> | {row['AMD']}\n"
                                f"Confluence: {row['Confluence']}"
                            )
                            send_telegram_alert(msg)
            else:
                st.session_state.saved_df = pd.DataFrame()

m1, m2, m3, m4 = st.columns(4)
m1.markdown(f'<div class="metric-box"><small>Last Scan</small><br><b>{st.session_state.last_scan_time}</b></div>', unsafe_allow_html=True)
m2.markdown(f'<div class="metric-box"><small>Markets Audited</small><br><b>{st.session_state.scanned_count}</b></div>', unsafe_allow_html=True)
m3.markdown(f'<div class="metric-box"><small>Power of 3 Phase</small><br><b>{st.session_state.last_amd_status}</b></div>', unsafe_allow_html=True)
active_cnt = 0 if st.session_state.saved_df.empty else len(st.session_state.saved_df)
m4.markdown(f'<div class="metric-box"><small>Qualified Setups</small><br><b>{active_cnt}</b></div>', unsafe_allow_html=True)

st.write("")
df_show = st.session_state.saved_df.copy()

if not df_show.empty:
    df_show = df_show[df_show["Score"] >= min_score]
    if safe_only:
        df_show = df_show[df_show["Tier"] == "SAFE"]

if not df_show.empty:
    st.subheader(f"Top Multi-Market SMC {smc_style} Opportunities")
    top_rows = df_show.head(3).to_dict("records")
    cols = st.columns(len(top_rows))
    pos_size = margin_usd * leverage

    for idx, r in enumerate(top_rows):
        est_tp_usd = round(pos_size * (r["TP_Pct"] / 100.0), 2)
        est_sl_usd = round(pos_size * (r["SL_Pct"] / 100.0), 2)
        side_color = "#10b981" if r["Side"] == "LONG" else "#ef4444"
        live_p = r.get("Live_Px", r["Entry"])
        entry_caption = "Entry Zone (Active Now)" if r["State"] == "ENTRY NOW" else f"Safe Limit Entry (Live: {format_price(live_p)})"
        with cols[idx]:
            st.markdown(f"""
            <div style="background:#141923; border:1px solid {side_color}; border-radius:10px; padding:14px;">
                <h4 style="margin:0; color:{side_color};">{r['Symbol']} — {r['Side']} [{r['State']}]</h4>
                <p style="margin:4px 0 8px 0; font-size:13px; color:#94a3b8;">Score: <b>{r['Score']}</b> ({r['Tier']}) | R:R <b>1:{r['RR']}</b> | {r['Source']}</p>
                <p style="margin:3px 0;"><b>{entry_caption}:</b> <code>{format_price(r['Entry'])}</code></p>
                <p style="margin:3px 0; color:#10b981;"><b>Expected TP (+{r['TP_Pct']}%):</b> <code>{format_price(r['TP'])}</code> (+${est_tp_usd})</p>
                <p style="margin:3px 0; color:#f87171;"><b>Rational SL (-{r['SL_Pct']}%):</b> <code>{format_price(r['SL'])}</code> (-${est_sl_usd})</p>
                <p style="margin:3px 0; color:#38bdf8;"><b>Volume POC:</b> <code>{format_price(r['POC'])}</code> | {r['AMD']}</p>
                <hr style="border-color:#263042; margin:8px 0;">
                <small style="color:#cbd5e1;"><b>SMC:</b> {r['Confluence']}</small>
            </div>
            """, unsafe_allow_html=True)

    st.write("")
    st.subheader("All Qualified SMC Setups")
    disp = df_show.copy()
    disp["Entry"] = disp["Entry"].apply(format_price)
    if "Live_Px" in disp.columns:
        disp["Live_Px"] = disp["Live_Px"].apply(format_price)
    disp["TP"] = disp["TP"].apply(format_price)
    disp["SL"] = disp["SL"].apply(format_price)
    disp["POC"] = disp["POC"].apply(format_price)
    st.dataframe(disp, use_container_width=True, hide_index=True)
else:
    st.info("No SMC setups matched all confluence rules on this cycle. Auto-scanner will re-check automatically.")

if st.session_state.auto_running:
    wait_sec = 10 if (safe_window_on and not timing["in_safe_window"]) else scan_interval
    time.sleep(wait_sec)
    st.rerun()
