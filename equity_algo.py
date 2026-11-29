import os
import json
import time
import datetime as dt
import pandas as pd
import yfinance as yf
import requests

# ================= CONFIGURATION =================
CFG = {
    "telegram_token": "9052640999:AAHB6cRVO4KrgUplHhZi3vB0a70A-m9JGWE",
    "telegram_chat_id": "8614440597",
    "state_file": "equity_state_v2.json",
    "min_vol_ratio": 1.5,     # Kam se kam 1.5x Volume spike zaroori
    "swing_sl_pct": 0.04,     # 4% Swing Stop-Loss
    "swing_t1_pct": 0.08,     # 8% Swing Target 1 (1:2 RR)
    "swing_t2_pct": 0.12,     # 12% Swing Target 2 (1:3 RR)
}

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

# Top Liquid Nifty 50 + Next 50 Stocks (Sector ke saath)
STOCKS = {
    "RELIANCE.NS": "Energy/Telecom", "TCS.NS": "IT", "HDFCBANK.NS": "Banking",
    "ICICIBANK.NS": "Banking", "BHARTIARTL.NS": "Telecom", "SBIN.NS": "PSU Bank",
    "INFY.NS": "IT", "LT.NS": "Infra/Engg", "ITC.NS": "FMCG",
    "HINDUNILVR.NS": "FMCG", "BAJFINANCE.NS": "NBFC", "AXISBANK.NS": "Banking",
    "KOTAKBANK.NS": "Banking", "MARUTI.NS": "Auto", "M&M.NS": "Auto",
    "SUNPHARMA.NS": "Pharma", "TITAN.NS": "Consumer", "ULTRACEMCO.NS": "Cement",
    "TATAMOTORS.NS": "Auto", "TATASTEEL.NS": "Metals", "NTPC.NS": "Power",
    "POWERGRID.NS": "Power", "ADANIPORTS.NS": "Infra/Ports", "ASIANPAINT.NS": "Paints",
    "WIPRO.NS": "IT", "HCLTECH.NS": "IT", "TECHM.NS": "IT",
    "BAJAJFINSV.NS": "FinServ", "JSWSTEEL.NS": "Metals", "HINDALCO.NS": "Metals",
    "COALINDIA.NS": "Mining", "ONGC.NS": "Oil & Gas", "BEL.NS": "Defence",
    "HAL.NS": "Defence", "TRENT.NS": "Retail", "ZOMATO.NS": "New Age Tech",
    "DLF.NS": "Realty", "INDIGO.NS": "Aviation", "BANKBARODA.NS": "PSU Bank",
    "PNB.NS": "PSU Bank", "CHOLAFIN.NS": "NBFC", "TVSMOTOR.NS": "Auto",
    "DRREDDY.NS": "Pharma", "CIPLA.NS": "Pharma", "DIVISLAB.NS": "Pharma",
    "SIEMENS.NS": "Capital Goods", "ABB.NS": "Capital Goods", "POLYCAB.NS": "Cables",
    "IRCTC.NS": "Railways", "RVNL.NS": "Railways"
}

INDICES = {
    "^NSEI": "NIFTY 50",
    "^NSEBANK": "BANK NIFTY",
    "^BSESN": "SENSEX",
    "^CNXIT": "NIFTY IT",
    "^INDIAVIX": "INDIA VIX"
}

def now_ist():
    return dt.datetime.now(IST).replace(tzinfo=None)

def is_market_open():
    n = now_ist()
    if n.weekday() >= 5:
        return False
    t = n.hour * 60 + n.minute
    return (9 * 60 + 15) <= t <= (15 * 60 + 40)

def notify(msg):
    print(f"[{now_ist():%d-%b %I:%M %p}]\n{msg}\n")
    try:
        requests.post(
            f"https://api.telegram.org/bot{CFG['telegram_token']}/sendMessage",
            data={"chat_id": CFG["telegram_chat_id"], "text": msg},
            timeout=15,
        )
    except Exception as e:
        print("Telegram error:", e)

def load_state():
    default = {
        "init": False,
        "morning_sent_date": "",
        "eod_sent_date": "",
        "alerted_today": {},
        "active_swings": {}
    }
    if os.path.exists(CFG["state_file"]):
        try:
            with open(CFG["state_file"]) as f:
                return {**default, **json.load(f)}
        except Exception:
            pass
    return default

def save_state(state):
    with open(CFG["state_file"], "w") as f:
        json.dump(state, f, indent=2)

def compute_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    rs = gain / loss.replace(0, 1e-9)
    return 100 - (100 / (1 + rs))

def get_index_summary():
    lines = ["📊 INDIAN INDEX MARKET LIVE STATUS", "━━━━━━━━━━━━━━━━━━━━━━"]
    nifty_chg = 0.0
    for ticker, name in INDICES.items():
        try:
            df = yf.download(ticker, period="5d", interval="1d", progress=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            if len(df) >= 2:
                prev_close = float(df["Close"].iloc[-2])
                curr = float(df["Close"].iloc[-1])
                chg = ((curr - prev_close) / prev_close) * 100
                if ticker == "^NSEI":
                    nifty_chg = chg
                icon = "🟢" if chg >= 0 else "🔴"
                lines.append(f"{icon} {name}: {curr:,.2f} ({chg:+.2f}%)")
        except Exception:
            pass

    mood = "BULLISH (Uptrend)" if nifty_chg > 0.3 else ("BEARISH (Pressure)" if nifty_chg < -0.3 else "SIDEWAYS / RANGEBOUND")
    lines.append("━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"🧭 Market Mood: {mood}")
    return "\n".join(lines)

def analyze_stock(ticker, sector):
    try:
        df = yf.download(ticker, period="1y", interval="1d", progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        if len(df) < 60:
            return None

        close = df["Close"]
        high = df["High"]
        low = df["Low"]
        vol = df["Volume"]

        curr_price = float(close.iloc[-1])
        prev_close = float(close.iloc[-2])
        day_chg = ((curr_price - prev_close) / prev_close) * 100

        ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
        ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
        ema200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1])
        rsi = float(compute_rsi(close, 14).iloc[-1])

        avg_vol_20 = float(vol.iloc[-21:-1].mean())
        curr_vol = float(vol.iloc[-1])
        vol_ratio = curr_vol / avg_vol_20 if avg_vol_20 > 0 else 0

        high_52w = float(high.max())
        low_52w = float(low.min())
        prev_20d_high = float(high.iloc[-21:-1].max())
        support_20d = float(low.iloc[-21:-1].min())

        # 3-STEP CONFIRMED SWING BREAKOUT CHECK
        trend_ok = (curr_price > ema20 > ema50) and (curr_price > ema200)
        momentum_ok = (55 <= rsi <= 72) and (day_chg >= 1.2)
        breakout_ok = (curr_price >= prev_20d_high * 0.995) and (vol_ratio >= CFG["min_vol_ratio"])

        if trend_ok and momentum_ok and breakout_ok:
            sl = round(curr_price * (1 - CFG["swing_sl_pct"]), 1)
            t1 = round(curr_price * (1 + CFG["swing_t1_pct"]), 1)
            t2 = round(curr_price * (1 + CFG["swing_t2_pct"]), 1)
            dist_52h = ((high_52w - curr_price) / high_52w) * 100

            return {
                "symbol": ticker.replace(".NS", ""),
                "sector": sector,
                "price": round(curr_price, 1),
                "day_chg": round(day_chg, 2),
                "rsi": round(rsi, 1),
                "vol_ratio": round(vol_ratio, 1),
                "ema20": round(ema20, 1),
                "ema50": round(ema50, 1),
                "ema200": round(ema200, 1),
                "high_52w": round(high_52w, 1),
                "low_52w": round(low_52w, 1),
                "dist_52h": round(dist_52h, 1),
                "support": round(support_20d, 1),
                "resistance": round(prev_20d_high, 1),
                "sl": sl,
                "t1": t1,
                "t2": t2,
            }
    except Exception:
        pass
    return None

def track_swing_trades(state):
    closed = []
    for sym, trade in list(state["active_swings"].items()):
        try:
            df = yf.download(f"{sym}.NS", period="2d", interval="1d", progress=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            if df.empty:
                continue
            ltp = round(float(df["Close"].iloc[-1]), 1)

            if ltp >= trade["t1"] and not trade.get("t1_hit"):
                trade["t1_hit"] = True
                notify(
                    f"🎯 SWING TARGET 1 HIT! | {sym}\n"
                    f"Entry: ₹{trade['entry']} -> Current: ₹{ltp} (+8%)\n"
                    f"✅ 50% Profit book karein aur SL ko Entry (₹{trade['entry']}) par trail karein!"
                )
            elif ltp >= trade["t2"]:
                notify(
                    f"🏆 SWING TARGET 2 HIT! | {sym}\n"
                    f"Entry: ₹{trade['entry']} -> Exit: ₹{ltp} (+12%)\n"
                    f"💰 Poora profit book karein!"
                )
                closed.append(sym)
            elif ltp <= trade["sl"]:
                notify(
                    f"🛑 SWING STOP-LOSS HIT! | {sym}\n"
                    f"Entry: ₹{trade['entry']} -> Exit: ₹{ltp} (-4%)\n"
                    f"⚠️ Position exit karein."
                )
                closed.append(sym)
        except Exception:
            pass

    for sym in closed:
        del state["active_swings"][sym]

def main():
    state = load_state()
    n = now_ist()
    today_str = n.strftime("%Y-%m-%d")

    if not state["init"]:
        state["init"] = True
        notify(
            "🚀 JS MASTER EQUITY & SWING BOT LIVE!\n"
            "✅ Nifty 50 / BankNifty / Sensex / VIX Index Tracker\n"
            "✅ Confirmed Swing & Equity Breakout Scanner (3-Step Filter)\n"
            "✅ Full A-to-Z Stock Levels, RSI, Volume & SL/Target Alerts"
        )
        notify(get_index_summary())

    if not is_market_open():
        print("Market abhi band hai (Mon-Fri 9:15 AM - 3:40 PM IST chalega).")
        save_state(state)
        return

    # Subah 9:20 AM par Morning Index Report
    if n.hour == 9 and 18 <= n.minute <= 35 and state["morning_sent_date"] != today_str:
        state["morning_sent_date"] = today_str
        state["alerted_today"] = {}
        notify("🌅 GOOD MORNING TRADER!\n\n" + get_index_summary())

    # Active Swing Trades ko track karein
    track_swing_trades(state)

    # Top 50 Stocks scan karke sirf 100% Confirmed Signals bhejein
    for ticker, sector in STOCKS.items():
        sym = ticker.replace(".NS", "")
        if sym in state["alerted_today"] or sym in state["active_swings"]:
            continue

        res = analyze_stock(ticker, sector)
        if res:
            state["alerted_today"][sym] = today_str
            state["active_swings"][sym] = {
                "entry": res["price"],
                "sl": res["sl"],
                "t1": res["t1"],
                "t2": res["t2"],
                "date": today_str,
                "t1_hit": False
            }

            msg = (
                f"💎 CONFIRMED SWING & EQUITY SIGNAL\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🏢 Stock: {res['symbol']} ({res['sector']})\n"
                f"🟢 BUY ZONE: ₹{res['price']} ({res['day_chg']:+.2f}%)\n"
                f"🛑 STOP-LOSS: ₹{res['sl']} (-4%)\n"
                f"🎯 TARGET 1: ₹{res['t1']} (+8%)\n"
                f"🏆 TARGET 2: ₹{res['t2']} (+12%)\n"
                f"⏳ Hold Period: 2 - 10 Days (Swing/Delivery)\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📋 STOCK A-TO-Z TECHNICAL DATA:\n"
                f"• Trend: Strong Uptrend (20>50>200 EMA)\n"
                f"• EMA Levels: 20E ₹{res['ema20']} | 50E ₹{res['ema50']} | 200E ₹{res['ema200']}\n"
                f"• RSI (14): {res['rsi']} (Strong Momentum)\n"
                f"• Volume Spike: {res['vol_ratio']}x (20-Day Avg se zyada)\n"
                f"• 52W High/Low: ₹{res['high_52w']} / ₹{res['low_52w']} ({res['dist_52h']}% below 52W High)\n"
                f"• Key Support: ₹{res['support']} | Breakout Level: ₹{res['resistance']}"
            )
            notify(msg)

    # Shaam 3:30 PM par Closing Market Summary
    if n.hour == 15 and 28 <= n.minute <= 40 and state["eod_sent_date"] != today_str:
        state["eod_sent_date"] = today_str
        active_list = ", ".join(state["active_swings"].keys()) or "None"
        notify(
            f"🌆 MARKET CLOSING SUMMARY ({today_str})\n\n"
            + get_index_summary()
            + f"\n\n📌 Active Swing Positions: {active_list}"
        )

    save_state(state)

if __name__ == "__main__":
    main()
