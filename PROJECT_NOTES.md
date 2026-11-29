# ⚡ Pure-Crypto Astro Scalp Scanner ($0.001 – $200)

## 1. Live Links & Infrastructure
- **Live Dashboard:** https://streamlit.app
- **GitHub Repository:** https://github.com (`main` branch)
- **Hosting:** Streamlit Community Cloud (Python 3.11)
- **Secrets Configured in Streamlit Cloud:**
  - `TELEGRAM_BOT_TOKEN`
  - `TELEGRAM_CHAT_ID`

## 2. Repository File Structure
- `app.py`: Streamlit dashboard UI featuring:
  - On-demand **Start Scanner** / **Stop Scanner** buttons (freezes last qualified signal on screen when stopped).
  - **Western (Tropical)** vs. **Vedic (Sidereal - Lahiri)** astrology toggle.
  - 5–6 decimal price formatting for sub-dollar tokens (`$0.001` – `$200.00`).
  - Sidebar **20x–30x Position Size & Margin Calculator** (USDT wallet + max risk %).
  - Instant Telegram alert dispatch with 15-minute anti-spam cooldown per symbol/direction.
- `engine.py`: 5-Minute Micro-Scalp market scanner & qualification engine:
  - Scans 50 verified **Binance USDT-M Futures** cryptocurrencies (`$0.001` – `$200.00`).
  - Fetches 5m and 15m USDT-SWAP candles (OKX primary for exact USDT price sync, Kraken Futures order book).
  - Checks **BTC 5m Market Regime** (`BULL`, `BEAR`, `CHOP`) before qualifying altcoins.
  - Enforces **5m + 15m MA(7)/MA(25) Alignment**, **5m RSI Pullback Sweet Spot (`42–71` LONG / `29–58` SHORT)**, and **24h High/Low Room (`>= 0.90%` space)** so TP1 sits safely inside the 24h range.
  - Targets **0.60%–0.85% (TP1)** and **1.10%–1.50% (TP2)** with a **~0.48%–0.65% Stop-Loss**, **20x–30x Isolated Leverage**, and a **20-minute time-stop**.
- `astro_core.py`: Financial astrology calculation module (`ephem` + Lahiri Ayanamsa):
  - Evaluates **Planetary Hours (Hora)**, tight-orb **Moon aspects** (`<= 0.6°`), **Void-of-Course Moon** penalty, and **Vedic Nakshatra** alignments.
- `requirements.txt`: `streamlit`, `requests`, `pandas`, `numpy`, `ephem`, `pytz`

## 3. Daily Scalping Routine
1. Open the live Streamlit URL on desktop or mobile.
2. Select **Western** or **Vedic** astrology mode and click **▶️ Start Scanner**.
3. Wait for a qualified signal (`Total Score >= 64.0%` + `SAFE` alignment) to appear on screen and arrive on Telegram.
4. Click **⏹️ Stop Scanner** to freeze Entry, TP1, TP2, SL, and Suggested Margin on screen.
5. On **Binance Futures**, confirm Margin Mode is set to **Isolated** (never Cross), enter near the Entry Price, close 70%–80% at TP1 (`+0.60%–0.85%`), move SL to breakeven, and respect the **20-minute Close By** timer.

## 4. AI Handover Note (For Continuing in Another Gmail Account)
> When generating updated Python code for this repository, use bracket-free helpers (e.g., `.to_list().pop()`, `iter()`, and `chr()` for URL protocols/dots) and keep files under ~120 lines so copy-pasting into GitHub's web editor never truncates or strips characters.
