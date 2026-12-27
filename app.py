import time
import requests
import pandas as pd
import streamlit as st
from datetime import datetime
from engine import run_smc_scan, get_session_timing_info

st.set_page_config(
    page_title="Institutional SMC Multi-Market Terminal",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .block-container { padding-top: 1.0rem; padding-bottom: 1.5rem; }
        .metric-box { background: #141923; border: 1px solid #263042; border-radius: 10px; padding: 12px 14px; text-align: center; color: #f8fafc !important; }
    .metric-box small { color: #94a3b8 !important; font-size: 13px; }
    .metric-box b { color: #ffffff !important; font-size: 16px; }
    .session-banner { padding: 10px 14px; border-radius: 8px; font-weight: 600; margin-bottom: 12px; color: #ffffff !important; }

</style>
""", unsafe_allow_html=True)

def format_price(val):
    v = float(val)
    if v >= 1000:
        return f"{v:,.2f}"
    if v >= 1:
        return f"{v:,.4f}"
    if v >= 0.01:
        return f"{v:,.5f}"
    return f"{v:,.8f}"

def send_telegram_alert(text):
    try:
        token = st.secrets.get("TELEGRAM_BOT_TOKEN", "")
        chat_id = st.secrets.get("TELEGRAM_CHAT_ID", "")
        if not token or not chat_id:
            return False
        base = "https:" + chr(47) + chr(47) + chr(46).join(["api", "telegram", "org"])
        url = f"{base}/bot{token}/sendMessage"
        r = requests.post(
            url,
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=5,
        )
        return r.status_code == 200
    except Exception:
        return False

# Always start STOPPED on fresh page load or refresh
if "auto_running" not in st.session_state:
    st.session_state.auto_running = False
if "scan_gen" not in st.session_state:
    st.session_state.scan_gen = 0
if "saved_df" not in st.session_state:
    st.session_state.saved_df = pd.DataFrame()
if "alerted_keys" not in st.session_state:
    st.session_state.alerted_keys = set()
if "last_scan_time" not in st.session_state:
    st.session_state.last_scan_time = "Not Started"
if "last_amd_status" not in st.session_state:
    st.session_state.last_amd_status = "—"
if "scanned_count" not in st.session_state:
    st.session_state.scanned_count = 0

with st.sidebar:
    st.header("SMC Strategy Controls")
    smc_style = st.radio("Trading Style", ["Scalp", "Day"], index=0, horizontal=True)
    include_metals_fx = st.checkbox("Include Gold (XAU) & Major Forex/Indices", value=True)
    margin_usd = st.number_input("Margin per Trade ($)", min_value=5, max_value=10000, value=50, step=5)
    leverage = st.slider("Isolated Leverage", min_value=1, max_value=50, value=10)
    min_score = st.slider("Min SMC Confluence Score", min_value=70, max_value=95, value=75)
    safe_only = st.checkbox("Show SAFE Setups Only (Score ≥ 82)", value=False)
    safe_window_on = st.toggle("Safe Timing Window Filter (ON / OFF)", value=False)
    scan_interval = st.slider("Auto-Scan Interval (sec)", min_value=15, max_value=120, value=25, step=5)

    st.divider()
    st.subheader("Telegram Alerts")
    tg_enabled = st.toggle("Send Top-3 Signals to Telegram", value=True)
    if st.button("Test Telegram Connection", use_container_width=True):
        ok = send_telegram_alert("✅ <b>SMC Terminal Connected:</b> Ready for manual start.")
        if ok:
            st.success("Test alert sent to Telegram!")
        else:
            st.error("Check TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID in Streamlit Secrets.")

timing = get_session_timing_info()
st.title(f"Multi-Market SMC Terminal ({smc_style} Mode)")

banner_bg = "#0f3d2e" if ("OPTIMAL" in timing["status"] or "ACTIVE" in timing["status"]) else "#3b2314"
banner_border = "#10b981" if ("OPTIMAL" in timing["status"] or "ACTIVE" in timing["status"]) else "#f59e0b"
st.markdown(
    f'<div class="session-banner" style="background:{banner_bg}; border:1px solid {banner_border};">'
    f'🕒 {timing["pkt_time"]} | <b>{timing["status"]}</b> — '
    f'Safe PKT Windows: 11:05 AM–12:30 PM | 02:05–03:15 PM (London) | 04:05–06:45 PM | 08:05–09:30 PM (NY)'
    f'</div>',
    unsafe_allow_html=True,
)

c1, c2, c3, c4 = st.columns([1.2, 1.2, 1.2, 2.4])
if c1.button("▶ Start Auto-Scan", type="primary", use_container_width=True, disabled=st.session_state.auto_running):
    st.session_state.auto_running = True
    st.session_state.scan_gen += 1
    st.rerun()

if c2.button("⏹ Stop Auto-Scan", use_container_width=True, disabled=not st.session_state.auto_running):
    st.session_state.auto_running = False
    st.session_state.scan_gen += 1
    st.rerun()

if c3.button("🗑 Clear Table", use_container_width=True):
    st.session_state.saved_df = pd.DataFrame()
    st.session_state.alerted_keys = set()
    st.rerun()

mode_txt = f"RUNNING (every {scan_interval}s)" if st.session_state.auto_running else "STOPPED (Click Start Auto-Scan when ready)"
c4.markdown(f"**Scanner Status:** `{mode_txt}`")
if st.session_state.auto_running:
    active_gen = st.session_state.scan_gen
    if safe_window_on and not timing["in_safe_window"]:
        st.warning("Safe Timing Window Filter is ON: paused outside safe PKT hours or during :58–:04 rollover (turn toggle OFF in sidebar for 24/7 scanning).")
    else:
        tf_desc = "1H / 15m / 5m" if smc_style == "Scalp" else "1D / 4H / 15m"
        spin_msg = f"Scanning wide Crypto Futures{' + Gold/Forex' if include_metals_fx else ''} via TradingView ({tf_desc}: Sweep + IDM/MSS + Breaker/FVG + POC + AMD)..."
        with st.spinner(spin_msg):
            signals, scanned_n, amd_stat = run_smc_scan(
                style=smc_style, include_metals_fx=include_metals_fx, max_workers=8
            )

        # Only commit results & send Telegram if user did NOT press Stop during the scan
        if st.session_state.auto_running and st.session_state.scan_gen == active_gen:
            st.session_state.last_scan_time = timing["pkt_time"]
            st.session_state.last_amd_status = amd_stat
            st.session_state.scanned_count = scanned_n

            if signals:
                raw_df = pd.DataFrame(signals)
                st.session_state.saved_df = raw_df

                if tg_enabled:
                    tg_df = raw_df[raw_df["Score"] >= min_score]
                    if safe_only:
                        tg_df = tg_df[tg_df["Tier"] == "SAFE"]
                    top_tg_rows = tg_df.head(3).to_dict("records")

                    for rank, row in enumerate(top_tg_rows, start=1):
                        alert_key = f"{smc_style}_{row['Symbol']}_{row['Side']}_{row['State']}_{datetime.now().strftime('%Y%m%d_%H')}"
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
                <p style="margin:3px 0; color:#f8fafc;"><b>{entry_caption}:</b> <code>{format_price(r['Entry'])}</code></p>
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
    if st.session_state.auto_running:
        st.info("No SMC setups matched all confluence rules on this cycle. Auto-scanner will re-check automatically.")
    else:
        st.info("Scanner is STOPPED. Configure your sidebar filters and click ▶ Start Auto-Scan when you are ready.")

if st.session_state.auto_running:
    wait_sec = 10 if (safe_window_on and not timing["in_safe_window"]) else scan_interval
    for _ in range(wait_sec):
        if not st.session_state.auto_running:
            break
        time.sleep(1)
    if st.session_state.auto_running:
        st.rerun()
