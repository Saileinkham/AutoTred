"""
╔══════════════════════════════════════════════════════════════╗
║    MT5 AUTO TRADING BOT + FIREBASE — OKJ AutoTrader v3.0     ║
║    Assets : XAUUSD · XAGUSD · BTCUSD                        ║
║    Strategy: EMA·RSI·MACD·ADX·StochRSI·WR·MTF·Candles      ║
║    v3.0 : High Win-Rate + Full Risk Controls                 ║
╚══════════════════════════════════════════════════════════════╝

INSTALL:
    pip install MetaTrader5 pandas numpy firebase-admin

SETUP:
    1. สร้าง Firebase project → Realtime Database
    2. Project Settings → Service Accounts → Generate private key → serviceAccountKey.json
    3. ตั้งค่า MT5 + Firebase ด้านล่าง
    4. เปิด MT5 แล้วรัน: python mt5_bot.py

v3.0 Win-Rate Improvements:
    ✅ ADX Filter        — เทรดเฉพาะตลาด Trending (ADX ≥ threshold)
    ✅ Multi-Timeframe   — ยืนยัน H1/H4 ก่อนเข้า M15/H1
    ✅ Stochastic RSI    — momentum reversal แม่นขึ้น
    ✅ Williams %R       — OB/OS ยืนยันเพิ่มเติม
    ✅ Candle Patterns   — Engulfing · Hammer · Shooting Star · 3 Soldiers/Crows
    ✅ EMA Full Alignment— bonus เมื่อ EMA เรียงทิศทาง 100%
    ✅ Daily Loss Limit  — หยุดเมื่อขาดทุนเกิน X% ต่อวัน
    ✅ Drawdown Guard    — หยุดเมื่อ Equity ลดเกิน X% จาก Peak
    ✅ Auto-Reconnect    — เชื่อมต่อ MT5 ใหม่อัตโนมัติ
    ✅ Trail Min Profit  — Trailing เริ่มเมื่อได้กำไรพอแล้ว
    ✅ Session Quality   — London/NY Overlap = คุณภาพสูงสุด
"""

import MetaTrader5 as mt5
import pandas as pd
import numpy as np
import time, logging, os
from datetime import datetime
from dataclasses import dataclass
from typing import Tuple
import firebase_admin
from firebase_admin import credentials, db

# ─── LOGGING ─────────────────────────────────────────────────
os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(f"logs/bot_{datetime.now().strftime('%Y%m%d')}.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger("MT5Bot")


# ══════════════════════════════════════════════════════════════
#  SYMBOL PROFILES
# ══════════════════════════════════════════════════════════════
SYMBOL_PROFILES = {
    "XAUUSD": {
        "name":            "ทองคำ (Gold)",
        "emoji":           "🥇",
        "timeframe":       mt5.TIMEFRAME_M15,
        "higher_tf":       mt5.TIMEFRAME_H1,
        "risk_pct":        1.0,
        "sl_atr_multi":    2.0,
        "tp_atr_multi":    4.0,      # RR 1:2
        "trail_atr":       1.5,
        "trail_min_rr":    1.0,      # เริ่ม trail เมื่อกำไร ≥ 1x ATR
        "ema_fast":        9,
        "ema_slow":        21,
        "ema_trend":       50,
        "rsi_period":      14,
        "rsi_ob":          70,
        "rsi_os":          30,
        "adx_min":         20,       # ≥ 20 = Trending
        "stoch_os":        25,
        "stoch_ob":        75,
        "score_threshold": 5.5,
        "min_confidence":  0.45,
        "session_24h":     False,
        "trade_london":    True,
        "trade_ny":        True,
        "trade_asia":      False,
        "price_digits":    2,
        "lot_min":         0.01,
        "lot_max":         5.0,
    },
    "XAGUSD": {
        "name":            "เงิน (Silver)",
        "emoji":           "🥈",
        "timeframe":       mt5.TIMEFRAME_M15,
        "higher_tf":       mt5.TIMEFRAME_H1,
        "risk_pct":        0.75,
        "sl_atr_multi":    2.5,
        "tp_atr_multi":    4.5,
        "trail_atr":       2.0,
        "trail_min_rr":    1.0,
        "ema_fast":        9,
        "ema_slow":        21,
        "ema_trend":       50,
        "rsi_period":      14,
        "rsi_ob":          68,
        "rsi_os":          32,
        "adx_min":         22,       # Silver noisy → ADX สูงกว่า
        "stoch_os":        25,
        "stoch_ob":        75,
        "score_threshold": 6.0,
        "min_confidence":  0.48,
        "session_24h":     False,
        "trade_london":    True,
        "trade_ny":        True,
        "trade_asia":      False,
        "price_digits":    3,
        "lot_min":         0.01,
        "lot_max":         10.0,
    },
    "BTCUSD": {
        "name":            "Bitcoin (BTC)",
        "emoji":           "₿",
        "timeframe":       mt5.TIMEFRAME_H1,
        "higher_tf":       mt5.TIMEFRAME_H4,
        "risk_pct":        0.5,
        "sl_atr_multi":    3.0,
        "tp_atr_multi":    5.0,
        "trail_atr":       2.5,
        "trail_min_rr":    1.5,
        "ema_fast":        12,
        "ema_slow":        26,
        "ema_trend":       100,
        "rsi_period":      14,
        "rsi_ob":          72,
        "rsi_os":          28,
        "adx_min":         20,
        "stoch_os":        20,
        "stoch_ob":        80,
        "score_threshold": 6.5,
        "min_confidence":  0.50,
        "session_24h":     True,
        "trade_london":    True,
        "trade_ny":        True,
        "trade_asia":      True,
        "price_digits":    2,
        "lot_min":         0.001,
        "lot_max":         1.0,
    },
}


# ══════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════
class Config:
    MT5_LOGIN    = 5049285180
    MT5_PASSWORD = "*4SkQbCz"
    MT5_SERVER   = "MetaQuotes-Demo"

    FIREBASE_KEY_FILE = "serviceAccountKey.json"
    FIREBASE_DB_URL   = "https://autotred-1e2d0-default-rtdb.asia-southeast1.firebasedatabase.app"

    SYMBOLS = ["XAUUSD", "XAGUSD", "BTCUSD"]

    MAX_TRADES_PER_SYMBOL = 1
    MAX_TOTAL_TRADES      = 3

    # ── Risk Guards ───────────────────────────────────────
    DAILY_LOSS_LIMIT_PCT = 2.0   # หยุดเมื่อขาดทุน > 2% ต่อวัน
    MAX_DRAWDOWN_PCT     = 5.0   # หยุดเมื่อ equity ลด > 5% จาก peak

    LOOP_SECONDS    = 60
    MAGIC           = 20240101
    COMMENT         = "OKJ_AutoBot_v3"
    LOOKBACK        = 250
    ATR_PERIOD      = 14
    RECONNECT_TRIES = 5
    RECONNECT_DELAY = 30


# ══════════════════════════════════════════════════════════════
#  FIREBASE MANAGER
# ══════════════════════════════════════════════════════════════
class FirebaseManager:
    def __init__(self):
        self.ok = False
        try:
            if os.path.exists(Config.FIREBASE_KEY_FILE):
                cred = credentials.Certificate(Config.FIREBASE_KEY_FILE)
                log.info("🔑 Firebase: using service account key")
            else:
                cred = credentials.ApplicationDefault()
                log.info("🔑 Firebase: using Application Default Credentials")
            firebase_admin.initialize_app(cred, {"databaseURL": Config.FIREBASE_DB_URL})
            self.ok = True
            log.info("✅ Firebase connected")
        except Exception as e:
            log.error(f"Firebase init failed: {e}")

    def push_trade(self, action, ticket, symbol, direction, lot, price,
                   sl, tp, pnl=0, reason="", confidence=0, patterns=""):
        if not self.ok: return
        try:
            today   = datetime.now().strftime("%Y-%m-%d")
            profile = SYMBOL_PROFILES.get(symbol, {})
            db.reference(f"trades/{today}").push({
                "action": action, "ticket": ticket, "symbol": symbol,
                "asset_name": profile.get("name", symbol),
                "emoji": profile.get("emoji", ""),
                "direction": direction, "lot": lot,
                "price": price, "sl": sl, "tp": tp,
                "pnl": round(pnl, 2), "reason": reason,
                "patterns": patterns,
                "confidence": round(confidence, 3),
                "timestamp": datetime.now().isoformat(),
            })
        except Exception as e:
            log.error(f"Firebase push_trade: {e}")

    def update_status(self, account, positions, signals, risk_status=None):
        if not self.ok: return
        try:
            db.reference("status").set({
                "account":     account,
                "positions":   positions,
                "signals":     signals,
                "risk_status": risk_status or {},
                "bot_running": True,
                "symbols":     {s: SYMBOL_PROFILES[s]["name"]
                                for s in Config.SYMBOLS if s in SYMBOL_PROFILES},
                "updated_at":  datetime.now().isoformat(),
            })
        except Exception as e:
            log.error(f"Firebase update_status: {e}")

    def update_daily(self, balance, equity, profit, trades, wins, losses):
        if not self.ok: return
        try:
            today = datetime.now().strftime("%Y-%m-%d")
            wr    = round(wins / trades * 100, 1) if trades > 0 else 0
            db.reference(f"daily/{today}").set({
                "balance": balance, "equity": equity,
                "profit": round(profit, 2), "trades": trades,
                "wins": wins, "losses": losses, "win_rate": wr,
                "updated_at": datetime.now().isoformat(),
            })
        except Exception as e:
            log.error(f"Firebase update_daily: {e}")

    def set_offline(self):
        if not self.ok: return
        try: db.reference("status/bot_running").set(False)
        except: pass


# ══════════════════════════════════════════════════════════════
#  TECHNICAL INDICATORS
# ══════════════════════════════════════════════════════════════
class Ind:
    @staticmethod
    def ema(s, n):
        return s.ewm(span=n, adjust=False).mean()

    @staticmethod
    def rsi(s, n=14):
        d = s.diff()
        g = d.clip(lower=0).rolling(n).mean()
        l = (-d.clip(upper=0)).rolling(n).mean()
        return 100 - (100 / (1 + g / l.replace(0, np.nan)))

    @staticmethod
    def stoch_rsi(s, rsi_n=14, stoch_n=14, k_s=3, d_s=3):
        """Stochastic RSI — sensitive momentum oscillator"""
        rsi     = Ind.rsi(s, rsi_n)
        rsi_min = rsi.rolling(stoch_n).min()
        rsi_max = rsi.rolling(stoch_n).max()
        denom   = (rsi_max - rsi_min).replace(0, np.nan)
        stoch   = (rsi - rsi_min) / denom
        k = stoch.rolling(k_s).mean() * 100
        d = k.rolling(d_s).mean()
        return k, d

    @staticmethod
    def macd(s, f=12, sl=26, sig=9):
        m  = s.ewm(span=f,   adjust=False).mean() - s.ewm(span=sl,  adjust=False).mean()
        sg = m.ewm(span=sig, adjust=False).mean()
        return m, sg, m - sg

    @staticmethod
    def atr(h, l, c, n=14):
        tr = pd.concat([(h - l),
                        (h - c.shift()).abs(),
                        (l - c.shift()).abs()], axis=1).max(axis=1)
        return tr.rolling(n).mean()

    @staticmethod
    def adx(h, l, c, n=14):
        """Average Directional Index — trend strength"""
        tr   = pd.concat([(h - l),
                           (h - c.shift()).abs(),
                           (l - c.shift()).abs()], axis=1).max(axis=1)
        up   = h - h.shift()
        down = l.shift() - l
        dm_p = np.where((up > down) & (up > 0),   up,   0.0)
        dm_m = np.where((down > up) & (down > 0), down, 0.0)

        tr_s   = pd.Series(tr.values,             index=h.index).rolling(n).sum()
        dm_p_s = pd.Series(dm_p,                  index=h.index).rolling(n).sum()
        dm_m_s = pd.Series(dm_m,                  index=h.index).rolling(n).sum()

        di_p = 100 * dm_p_s / tr_s.replace(0, np.nan)
        di_m = 100 * dm_m_s / tr_s.replace(0, np.nan)
        dx   = 100 * (di_p - di_m).abs() / (di_p + di_m).replace(0, np.nan)
        return dx.rolling(n).mean(), di_p, di_m

    @staticmethod
    def williams_r(h, l, c, n=14):
        """Williams %R — overbought/oversold"""
        hh = h.rolling(n).max()
        ll = l.rolling(n).min()
        return -100 * (hh - c) / (hh - ll).replace(0, np.nan)

    @staticmethod
    def bollinger(c, n=20, k=2):
        mid = c.rolling(n).mean()
        std = c.rolling(n).std()
        return mid + k * std, mid, mid - k * std


# ══════════════════════════════════════════════════════════════
#  CANDLESTICK PATTERN DETECTOR
# ══════════════════════════════════════════════════════════════
class CandlePatterns:
    @staticmethod
    def detect(df: pd.DataFrame) -> Tuple[float, list]:
        """
        Returns (score, patterns)
        Positive = bullish signal, Negative = bearish signal
        """
        if len(df) < 4:
            return 0.0, []

        r0 = df.iloc[-1]
        r1 = df.iloc[-2]

        body0  = abs(r0['close'] - r0['open'])
        range0 = r0['high'] - r0['low']
        if range0 == 0:
            return 0.0, []

        score    = 0.0
        patterns = []
        is_doji  = (body0 / range0) < 0.10

        # ── Bullish Engulfing ─────────────────────────────
        if (r1['close'] < r1['open'] and
                r0['close'] > r0['open'] and
                r0['close'] > r1['open'] and
                r0['open']  < r1['close']):
            score += 2.0
            patterns.append("Bull Engulf")

        # ── Bearish Engulfing ─────────────────────────────
        elif (r1['close'] > r1['open'] and
                r0['close'] < r0['open'] and
                r0['close'] < r1['open'] and
                r0['open']  > r1['close']):
            score -= 2.0
            patterns.append("Bear Engulf")

        # ── Hammer (bullish reversal) ─────────────────────
        if not is_doji and body0 > 0:
            lower = (r0['open'] - r0['low']  if r0['close'] > r0['open']
                     else r0['close'] - r0['low'])
            upper = (r0['high'] - r0['close'] if r0['close'] > r0['open']
                     else r0['high'] - r0['open'])
            if lower >= 2.0 * body0 and upper <= 0.3 * body0:
                score += 1.5
                patterns.append("Hammer")
            elif upper >= 2.0 * body0 and lower <= 0.3 * body0:
                score -= 1.5
                patterns.append("Shooting Star")

        # ── Three White Soldiers / Three Black Crows ──────
        if len(df) >= 4:
            last3 = [df.iloc[-i - 1] for i in range(3)]
            if all(c['close'] > c['open'] for c in last3):
                if last3[0]['close'] > last3[1]['close'] > last3[2]['close']:
                    score += 1.0
                    patterns.append("3 Soldiers")
            elif all(c['close'] < c['open'] for c in last3):
                if last3[0]['close'] < last3[1]['close'] < last3[2]['close']:
                    score -= 1.0
                    patterns.append("3 Crows")

        # ── Doji weakens pattern ──────────────────────────
        if is_doji:
            patterns.append("Doji")
            score *= 0.3

        return round(score, 2), patterns


# ══════════════════════════════════════════════════════════════
#  MULTI-TIMEFRAME ANALYZER
# ══════════════════════════════════════════════════════════════
class MultiTimeframe:
    @staticmethod
    def get_trend(symbol: str, higher_tf: int,
                  ema_fast: int, ema_slow: int, ema_trend: int) -> str:
        """
        BULL    — price > EMA_trend AND ema_fast > ema_slow (higher TF)
        BEAR    — price < EMA_trend AND ema_fast < ema_slow (higher TF)
        NEUTRAL — mixed
        """
        lookback = max(ema_trend + 10, 80)
        rates    = mt5.copy_rates_from_pos(symbol, higher_tf, 0, lookback)
        if rates is None or len(rates) < ema_trend + 5:
            return "NEUTRAL"
        df    = pd.DataFrame(rates)
        c     = df['close']
        ef    = Ind.ema(c, ema_fast).iloc[-1]
        es    = Ind.ema(c, ema_slow).iloc[-1]
        et    = Ind.ema(c, ema_trend).iloc[-1]
        price = c.iloc[-1]
        if price > et and ef > es:
            return "BULL"
        if price < et and ef < es:
            return "BEAR"
        return "NEUTRAL"


# ══════════════════════════════════════════════════════════════
#  SIGNAL
# ══════════════════════════════════════════════════════════════
@dataclass
class Signal:
    symbol:       str
    direction:    str       # BUY | SELL | NONE
    confidence:   float
    price:        float
    atr:          float
    sl:           float
    tp:           float
    score:        float
    reason:       str
    adx:          float = 0
    rsi_val:      float = 0
    stoch_k:      float = 50
    stoch_d:      float = 50
    williams_r:   float = -50
    mtf_trend:    str   = "NEUTRAL"
    patterns:     str   = ""
    profile_name: str   = ""
    timestamp:    str   = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now().isoformat()


# ══════════════════════════════════════════════════════════════
#  SIGNAL ENGINE v3.0
# ══════════════════════════════════════════════════════════════
class SignalEngine:
    """
    Score breakdown (MAX ~15):
      EMA Cross           ± 2.5
      EMA Trend Filter    ± 1.5
      EMA Full Alignment  ± 1.0   (bonus)
      RSI                 ± 2.0
      MACD Cross          ± 2.0
      MACD Histogram      ± 0.5
      Bollinger Band      ± 1.0
      Stochastic RSI      ± 1.5
      Williams %R         ± 1.0
      Multi-Timeframe     ± 2.0
      Candle Pattern      ± 2.0
      ADX Strength Bonus  ± 0.5   (ADX > 30)
    """
    MAX_SCORE = 15.0

    def analyze(self, symbol: str) -> Signal:
        p = SYMBOL_PROFILES.get(symbol)
        if not p:
            return Signal(symbol, "NONE", 0, 0, 0, 0, 0, 0, "No profile")

        rates = mt5.copy_rates_from_pos(symbol, p["timeframe"], 0, Config.LOOKBACK)
        if rates is None or len(rates) < 100:
            return Signal(symbol, "NONE", 0, 0, 0, 0, 0, 0, "No data",
                          profile_name=p["name"])

        df = pd.DataFrame(rates)
        c, h, l = df['close'], df['high'], df['low']

        df['ef']           = Ind.ema(c, p["ema_fast"])
        df['es']           = Ind.ema(c, p["ema_slow"])
        df['et']           = Ind.ema(c, p["ema_trend"])
        df['rsi']          = Ind.rsi(c, p["rsi_period"])
        df['macd'], df['ms'], df['mh'] = Ind.macd(c)
        df['atr']          = Ind.atr(h, l, c, Config.ATR_PERIOD)
        df['adx'], df['di_p'], df['di_m'] = Ind.adx(h, l, c, Config.ATR_PERIOD)
        df['sk'], df['sd'] = Ind.stoch_rsi(c)
        df['wr']           = Ind.williams_r(h, l, c)
        df['bb_u'], df['bb_m'], df['bb_l'] = Ind.bollinger(c)

        r, prev = df.iloc[-1], df.iloc[-2]
        price   = float(r['close'])
        atr_val = float(r['atr'])
        adx_val = float(r['adx']) if not np.isnan(r['adx']) else 0

        # ── ADX Filter: skip ranging markets ─────────────
        rsi_v = float(r['rsi'])
        sk_v  = float(r['sk'])  if not np.isnan(r['sk'])  else 50
        sd_v  = float(r['sd'])  if not np.isnan(r['sd'])  else 50
        wr_v  = float(r['wr'])  if not np.isnan(r['wr'])  else -50

        if adx_val < p["adx_min"]:
            return Signal(
                symbol, "NONE", 0, price, round(atr_val, 5), 0, 0, 0,
                f"ADX={adx_val:.1f} < {p['adx_min']} (ranging — skip)",
                adx=round(adx_val, 1), rsi_val=round(rsi_v, 1),
                stoch_k=round(sk_v, 1), stoch_d=round(sd_v, 1),
                williams_r=round(wr_v, 1), profile_name=p["name"]
            )

        score, reasons = 0.0, []

        # ── 1. EMA Cross ──────────────────────────────────
        cross_up   = prev['ef'] <= prev['es'] and r['ef'] > r['es']
        cross_down = prev['ef'] >= prev['es'] and r['ef'] < r['es']
        if cross_up:
            score += 2.5; reasons.append("EMA↑Cross")
        elif cross_down:
            score -= 2.5; reasons.append("EMA↓Cross")
        else:
            score += 1.0 if r['ef'] > r['es'] else -1.0

        # ── 2. EMA Trend Filter ───────────────────────────
        if price > r['et']:
            score += 1.5; reasons.append("Uptrend")
        else:
            score -= 1.5; reasons.append("Downtrend")

        # ── 3. EMA Full Alignment Bonus ───────────────────
        if r['ef'] > r['es'] > r['et']:
            score += 1.0; reasons.append("EMA Align↑")
        elif r['ef'] < r['es'] < r['et']:
            score -= 1.0; reasons.append("EMA Align↓")

        # ── 4. RSI ────────────────────────────────────────
        if rsi_v < p["rsi_os"]:
            score += 2.0; reasons.append(f"RSI OS({rsi_v:.0f})")
        elif rsi_v > p["rsi_ob"]:
            score -= 2.0; reasons.append(f"RSI OB({rsi_v:.0f})")
        elif 45 < rsi_v < 55:
            score += 0.5 if score > 0 else -0.5

        # ── 5. MACD ───────────────────────────────────────
        mc_up   = prev['macd'] <= prev['ms'] and r['macd'] > r['ms']
        mc_down = prev['macd'] >= prev['ms'] and r['macd'] < r['ms']
        if mc_up:
            score += 2.0; reasons.append("MACD↑")
        elif mc_down:
            score -= 2.0; reasons.append("MACD↓")
        else:
            score += 0.5 if r['mh'] > 0 else -0.5

        # ── 6. Bollinger Bands ────────────────────────────
        if price <= r['bb_l']:
            score += 1.0; reasons.append("BB Low")
        elif price >= r['bb_u']:
            score -= 1.0; reasons.append("BB High")

        # ── 7. Stochastic RSI ─────────────────────────────
        if sk_v < p["stoch_os"]:
            score += 1.5; reasons.append(f"StochRSI OS({sk_v:.0f})")
        elif sk_v > p["stoch_ob"]:
            score -= 1.5; reasons.append(f"StochRSI OB({sk_v:.0f})")
        # K cross D
        psk = float(prev['sk']) if not np.isnan(prev['sk']) else sk_v
        psd = float(prev['sd']) if not np.isnan(prev['sd']) else sd_v
        if psk <= psd and sk_v > sd_v:
            score += 0.5; reasons.append("Stoch K↑D")
        elif psk >= psd and sk_v < sd_v:
            score -= 0.5; reasons.append("Stoch K↓D")

        # ── 8. Williams %R ────────────────────────────────
        if wr_v < -80:
            score += 1.0; reasons.append(f"WR OS({wr_v:.0f})")
        elif wr_v > -20:
            score -= 1.0; reasons.append(f"WR OB({wr_v:.0f})")

        # ── 9. Multi-Timeframe Confirmation ──────────────
        mtf = MultiTimeframe.get_trend(
            symbol, p["higher_tf"],
            p["ema_fast"], p["ema_slow"], p["ema_trend"]
        )
        if mtf == "BULL":
            score += 2.0; reasons.append("HTF↑Bull")
        elif mtf == "BEAR":
            score -= 2.0; reasons.append("HTF↓Bear")

        # ── 10. Candlestick Patterns ──────────────────────
        candle_score, candle_list = CandlePatterns.detect(df)
        if candle_score != 0:
            score += candle_score
            reasons.extend(candle_list)

        # ── 11. ADX Strength Bonus ────────────────────────
        if adx_val > 30:
            bonus = min((adx_val - 30) / 20.0, 0.5)
            score += bonus if score > 0 else -bonus

        # ── Entry Decision ────────────────────────────────
        confidence = min(abs(score) / self.MAX_SCORE, 1.0)
        threshold  = p["score_threshold"]
        d          = p["price_digits"]

        def _make(direction):
            if direction == "BUY":
                sl = round(price - atr_val * p["sl_atr_multi"], d)
                tp = round(price + atr_val * p["tp_atr_multi"], d)
            else:
                sl = round(price + atr_val * p["sl_atr_multi"], d)
                tp = round(price - atr_val * p["tp_atr_multi"], d)
            return Signal(
                symbol, direction, round(confidence, 3),
                price, round(atr_val, 5), sl, tp, round(score, 2),
                " | ".join(reasons),
                adx=round(adx_val, 1), rsi_val=round(rsi_v, 1),
                stoch_k=round(sk_v, 1), stoch_d=round(sd_v, 1),
                williams_r=round(wr_v, 1), mtf_trend=mtf,
                patterns=",".join(candle_list), profile_name=p["name"]
            )

        if score >= threshold and confidence >= p["min_confidence"]:
            return _make("BUY")
        if score <= -threshold and confidence >= p["min_confidence"]:
            return _make("SELL")

        return Signal(
            symbol, "NONE", round(confidence, 3),
            price, round(atr_val, 5), 0, 0, round(score, 2),
            " | ".join(reasons),
            adx=round(adx_val, 1), rsi_val=round(rsi_v, 1),
            stoch_k=round(sk_v, 1), stoch_d=round(sd_v, 1),
            williams_r=round(wr_v, 1), mtf_trend=mtf,
            patterns=",".join(candle_list), profile_name=p["name"]
        )


# ══════════════════════════════════════════════════════════════
#  RISK GUARD — Daily Loss + Drawdown Protection
# ══════════════════════════════════════════════════════════════
class RiskGuard:
    def __init__(self):
        self.peak_equity   = 0.0
        self.day_start_bal = 0.0
        self.today         = ""

    def _refresh_day(self):
        today = datetime.now().strftime("%Y-%m-%d")
        if today != self.today:
            self.today = today
            acc = mt5.account_info()
            if acc:
                self.day_start_bal = acc.balance
                if acc.equity > self.peak_equity:
                    self.peak_equity = acc.equity
            log.info(
                f"📅 New day — start_balance={self.day_start_bal:.2f} "
                f"peak_equity={self.peak_equity:.2f}"
            )

    def can_trade(self) -> Tuple[bool, str]:
        self._refresh_day()
        acc = mt5.account_info()
        if not acc:
            return True, "OK"

        if acc.equity > self.peak_equity:
            self.peak_equity = acc.equity

        # Daily loss
        if self.day_start_bal > 0:
            daily_pct = (acc.balance - self.day_start_bal) / self.day_start_bal * 100
            if daily_pct <= -Config.DAILY_LOSS_LIMIT_PCT:
                return False, f"Daily loss limit {daily_pct:.1f}% reached"

        # Drawdown
        if self.peak_equity > 0:
            dd_pct = (self.peak_equity - acc.equity) / self.peak_equity * 100
            if dd_pct >= Config.MAX_DRAWDOWN_PCT:
                return False, f"Drawdown {dd_pct:.1f}% reached"

        return True, "OK"

    def get_status(self) -> dict:
        acc = mt5.account_info()
        if not acc:
            return {}
        daily_pct = ((acc.balance - self.day_start_bal) / self.day_start_bal * 100
                     if self.day_start_bal else 0)
        dd_pct    = ((self.peak_equity - acc.equity) / self.peak_equity * 100
                     if self.peak_equity else 0)
        can, reason = self.can_trade()
        return {
            "can_trade":       can,
            "reason":          reason,
            "daily_pnl_pct":   round(daily_pct, 2),
            "daily_limit_pct": -Config.DAILY_LOSS_LIMIT_PCT,
            "drawdown_pct":    round(dd_pct, 2),
            "max_dd_pct":      Config.MAX_DRAWDOWN_PCT,
            "peak_equity":     round(self.peak_equity, 2),
        }


# ══════════════════════════════════════════════════════════════
#  RISK MANAGER — Position Sizing + Trade Filters
# ══════════════════════════════════════════════════════════════
class RiskManager:
    def calc_lot(self, symbol: str, sl_dist: float) -> float:
        p   = SYMBOL_PROFILES.get(symbol, {})
        acc = mt5.account_info()
        if not acc or sl_dist <= 0:
            return p.get("lot_min", 0.01)

        risk_amt = acc.balance * (p.get("risk_pct", 1.0) / 100)
        si       = mt5.symbol_info(symbol)
        if not si or si.point == 0:
            return p.get("lot_min", 0.01)

        pip_val = si.trade_tick_value / si.trade_tick_size if si.trade_tick_size else 1
        sl_pips = sl_dist / si.point
        if pip_val * sl_pips == 0:
            return p.get("lot_min", 0.01)

        lot  = risk_amt / (pip_val * sl_pips)
        lot  = max(p.get("lot_min", si.volume_min),
                   min(p.get("lot_max", si.volume_max), lot))
        step = si.volume_step
        return round(round(lot / step) * step, 3)

    def can_open(self, symbol: str) -> Tuple[bool, str]:
        pos = mt5.positions_get(magic=Config.MAGIC) or []
        if len(pos) >= Config.MAX_TOTAL_TRADES:
            return False, f"Max {Config.MAX_TOTAL_TRADES} trades open"
        if len([p for p in pos if p.symbol == symbol]) >= Config.MAX_TRADES_PER_SYMBOL:
            return False, f"{symbol} already has position"
        return True, "OK"

    def in_session(self, symbol: str) -> bool:
        p = SYMBOL_PROFILES.get(symbol, {})
        if p.get("session_24h"): return True
        h = datetime.utcnow().hour
        if p.get("trade_london") and 8  <= h < 17: return True
        if p.get("trade_ny")     and 13 <= h < 22: return True
        if p.get("trade_asia")   and (h < 9 or h >= 23): return True
        return False

    def session_quality(self, symbol: str) -> str:
        p = SYMBOL_PROFILES.get(symbol, {})
        if p.get("session_24h"): return "24/7"
        h = datetime.utcnow().hour
        if 13 <= h < 17: return "Premium"    # London+NY Overlap
        if  8 <= h < 13: return "London"
        if 17 <= h < 22: return "NY"
        return "Closed"


# ══════════════════════════════════════════════════════════════
#  ORDER EXECUTOR
# ══════════════════════════════════════════════════════════════
class OrderExecutor:
    def __init__(self, fb: FirebaseManager):
        self.fb     = fb
        self.risk   = RiskManager()
        self.wins   = 0
        self.losses = 0
        self.total_trades = 0

    def open_order(self, sig: Signal) -> bool:
        if sig.direction == "NONE": return False
        can, why = self.risk.can_open(sig.symbol)
        if not can:
            log.info(f"[{sig.symbol}] Skip: {why}")
            return False

        mt5.symbol_select(sig.symbol, True)
        si   = mt5.symbol_info(sig.symbol)
        tick = mt5.symbol_info_tick(sig.symbol)
        if not si or not tick: return False

        otype = mt5.ORDER_TYPE_BUY if sig.direction == "BUY" else mt5.ORDER_TYPE_SELL
        price = tick.ask if sig.direction == "BUY" else tick.bid
        lot   = self.risk.calc_lot(sig.symbol, abs(price - sig.sl))
        d     = si.digits

        req = {
            "action":       mt5.TRADE_ACTION_DEAL,
            "symbol":       sig.symbol,
            "volume":       lot,
            "type":         otype,
            "price":        price,
            "sl":           round(sig.sl, d),
            "tp":           round(sig.tp, d),
            "deviation":    30,
            "magic":        Config.MAGIC,
            "comment":      Config.COMMENT,
            "type_time":    mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        res = mt5.order_send(req)
        if res.retcode == mt5.TRADE_RETCODE_DONE:
            em = SYMBOL_PROFILES.get(sig.symbol, {}).get("emoji", "")
            log.info(
                f"✅ {em} OPEN {sig.direction} {sig.symbol} Lot={lot} "
                f"@{price:.{d}f} SL={sig.sl:.{d}f} TP={sig.tp:.{d}f} "
                f"ADX={sig.adx} MTF={sig.mtf_trend} Conf={sig.confidence:.0%}"
            )
            log.info(f"   Reason: {sig.reason}")
            if sig.patterns:
                log.info(f"   Patterns: {sig.patterns}")
            self.total_trades += 1
            self.fb.push_trade(
                "OPEN", res.order, sig.symbol, sig.direction,
                lot, price, round(sig.sl, d), round(sig.tp, d),
                0, sig.reason, sig.confidence, sig.patterns
            )
            return True
        else:
            log.error(f"❌ [{sig.symbol}] Order failed: {res.retcode} — {res.comment}")
            return False

    def update_trailing(self):
        pos = mt5.positions_get(magic=Config.MAGIC) or []
        for p in pos:
            prof = SYMBOL_PROFILES.get(p.symbol, {})
            if not prof.get("trail_atr"): continue
            tick = mt5.symbol_info_tick(p.symbol)
            si   = mt5.symbol_info(p.symbol)
            if not tick or not si: continue

            rates = mt5.copy_rates_from_pos(p.symbol, prof["timeframe"], 0, 20)
            if rates is None: continue
            df         = pd.DataFrame(rates)
            atr        = Ind.atr(df['high'], df['low'], df['close'], 14).iloc[-1]
            trail_dist = atr * prof["trail_atr"]
            min_profit = atr * prof.get("trail_min_rr", 1.0)
            d          = si.digits

            if p.type == mt5.ORDER_TYPE_BUY:
                if tick.bid - p.price_open < min_profit: continue
                new_sl = round(tick.bid - trail_dist, d)
                if new_sl > p.sl and new_sl < tick.bid:
                    self._mod_sl(p, new_sl)
            else:
                if p.price_open - tick.ask < min_profit: continue
                new_sl = round(tick.ask + trail_dist, d)
                if (p.sl == 0 or new_sl < p.sl) and new_sl > tick.ask:
                    self._mod_sl(p, new_sl)

    def _mod_sl(self, pos, sl):
        res = mt5.order_send({
            "action":   mt5.TRADE_ACTION_SLTP,
            "position": pos.ticket,
            "sl":       sl,
            "tp":       pos.tp,
        })
        if res.retcode == mt5.TRADE_RETCODE_DONE:
            log.info(f"🔄 Trail [{pos.symbol}] #{pos.ticket} SL→{sl}")

    def check_closed(self, prev_tickets: set) -> set:
        cur = {p.ticket for p in (mt5.positions_get(magic=Config.MAGIC) or [])}
        for ticket in prev_tickets - cur:
            deals = mt5.history_deals_get(position=ticket)
            if deals:
                close = [d for d in deals if d.entry == mt5.DEAL_ENTRY_OUT]
                if close:
                    deal = close[-1]
                    if deal.profit >= 0: self.wins   += 1
                    else:                self.losses += 1
                    log.info(f"🔒 CLOSED #{ticket} {deal.symbol} P&L={deal.profit:.2f}")
                    self.fb.push_trade(
                        "CLOSE", ticket, deal.symbol,
                        "BUY" if deal.type == mt5.DEAL_TYPE_SELL else "SELL",
                        deal.volume, deal.price, 0, 0, deal.profit, "Auto closed"
                    )
        return cur


# ══════════════════════════════════════════════════════════════
#  MAIN BOT
# ══════════════════════════════════════════════════════════════
class AutoTradingBot:
    def __init__(self):
        self.fb       = FirebaseManager()
        self.engine   = SignalEngine()
        self.executor = OrderExecutor(self.fb)
        self.risk     = RiskManager()
        self.guard    = RiskGuard()
        self.running  = False
        self._tickets: set = set()

    def connect(self) -> bool:
        if not mt5.initialize():
            log.error("MT5 initialize() failed"); return False
        if Config.MT5_LOGIN:
            if not mt5.login(Config.MT5_LOGIN, Config.MT5_PASSWORD, Config.MT5_SERVER):
                log.error(f"MT5 login failed: {mt5.last_error()}"); return False
        acc = mt5.account_info()
        if acc:
            log.info(
                f"✅ MT5: #{acc.login} | {acc.name} | "
                f"Balance={acc.balance:.2f} {acc.currency} | Server={acc.server}"
            )
            self.guard.day_start_bal = acc.balance
            self.guard.peak_equity   = acc.equity
        for sym in Config.SYMBOLS:
            mt5.symbol_select(sym, True)
            si = mt5.symbol_info(sym)
            if si:
                p = SYMBOL_PROFILES.get(sym, {})
                log.info(
                    f"  ✓ {p.get('emoji','')} {sym} ({p.get('name',sym)}) "
                    f"Spread={si.spread} ADX≥{p.get('adx_min','?')} "
                    f"Score≥{p.get('score_threshold','?')}"
                )
            else:
                log.warning(f"  ✗ {sym} — not found (try XAUUSD.c or BTCUSD.c)")
        return True

    def _reconnect(self) -> bool:
        for i in range(Config.RECONNECT_TRIES):
            log.warning(f"🔄 Reconnect {i+1}/{Config.RECONNECT_TRIES}...")
            mt5.shutdown()
            time.sleep(Config.RECONNECT_DELAY)
            if self.connect():
                log.info("✅ Reconnected")
                return True
        log.error("❌ All reconnect attempts failed")
        return False

    def run(self):
        log.info("=" * 62)
        log.info("🤖 OKJ AutoTrader v3.0 — Gold · Silver · BTC")
        log.info("   EMA · RSI · MACD · ADX · StochRSI · WR · MTF · Candles")
        log.info("=" * 62)
        self.running = True
        if not self.connect(): return

        while self.running:
            try:
                if not mt5.terminal_info():
                    log.warning("⚠️  MT5 disconnected")
                    if not self._reconnect(): break
                self._cycle()
            except Exception as e:
                log.error(f"Cycle error: {e}", exc_info=True)
            log.info(f"⏳ Next in {Config.LOOP_SECONDS}s\n")
            time.sleep(Config.LOOP_SECONDS)

    def _cycle(self):
        log.info(f"── {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ──")

        can_trade, guard_reason = self.guard.can_trade()
        if not can_trade:
            log.warning(f"🛡️  Risk Guard: {guard_reason} — pausing new trades")

        self._tickets = self.executor.check_closed(self._tickets)

        signals = []
        for sym in Config.SYMBOLS:
            prof     = SYMBOL_PROFILES.get(sym, {})
            sig      = self.engine.analyze(sym)
            in_sess  = self.risk.in_session(sym)
            sess_q   = self.risk.session_quality(sym)
            signals.append(sig)

            log.info(
                f"  {prof.get('emoji','')} [{sym}] {sig.direction:4s} "
                f"score={sig.score:+.1f} conf={sig.confidence:.0%} "
                f"ADX={sig.adx:.1f} MTF={sig.mtf_trend} "
                f"StochK={sig.stoch_k:.0f} WR={sig.williams_r:.0f} "
                f"session={sess_q}"
            )
            log.info(f"     → {sig.reason}")
            if sig.patterns:
                log.info(f"     🕯 {sig.patterns}")

            if sig.direction != "NONE" and in_sess and can_trade:
                self.executor.open_order(sig)

        self.executor.update_trailing()

        acc = mt5.account_info()
        pos = mt5.positions_get(magic=Config.MAGIC) or []
        self._tickets = {p.ticket for p in pos}

        pos_list = []
        for p in pos:
            tick = mt5.symbol_info_tick(p.symbol)
            cur  = (tick.bid if p.type == mt5.ORDER_TYPE_BUY else tick.ask) if tick else p.price_open
            pnl  = (cur - p.price_open) * p.volume * (1 if p.type == mt5.ORDER_TYPE_BUY else -1)
            prof = SYMBOL_PROFILES.get(p.symbol, {})
            pos_list.append({
                "ticket":     p.ticket,
                "symbol":     p.symbol,
                "asset_name": prof.get("name", p.symbol),
                "emoji":      prof.get("emoji", ""),
                "type":       "BUY" if p.type == mt5.ORDER_TYPE_BUY else "SELL",
                "volume":     p.volume,
                "open_price": p.price_open,
                "current":    round(cur, prof.get("price_digits", 5)),
                "sl":         p.sl,
                "tp":         p.tp,
                "pnl":        round(pnl, 2),
                "open_time":  datetime.fromtimestamp(p.time).isoformat(),
            })

        sig_list = [{
            "symbol":     s.symbol,
            "asset_name": s.profile_name,
            "emoji":      SYMBOL_PROFILES.get(s.symbol, {}).get("emoji", ""),
            "direction":  s.direction,
            "confidence": s.confidence,
            "price":      s.price,
            "sl":         s.sl,
            "tp":         s.tp,
            "score":      s.score,
            "reason":     s.reason,
            "adx":        s.adx,
            "rsi":        s.rsi_val,
            "stoch_k":    s.stoch_k,
            "stoch_d":    s.stoch_d,
            "williams_r": s.williams_r,
            "mtf_trend":  s.mtf_trend,
            "patterns":   s.patterns,
            "time":       s.timestamp,
        } for s in signals]

        risk_status = self.guard.get_status()
        self.fb.update_status(
            {"balance": acc.balance, "equity": acc.equity, "margin": acc.margin,
             "free_margin": acc.margin_free, "profit": acc.profit,
             "currency": acc.currency, "login": acc.login, "server": acc.server
             } if acc else {},
            pos_list, sig_list, risk_status
        )

        if acc:
            self.fb.update_daily(
                acc.balance, acc.equity, acc.profit,
                self.executor.total_trades,
                self.executor.wins, self.executor.losses
            )

        total_pnl = sum(p["pnl"] for p in pos_list)
        wr_str = ""
        total_closed = self.executor.wins + self.executor.losses
        if total_closed:
            wr = self.executor.wins / total_closed * 100
            wr_str = f" | W:{self.executor.wins} L:{self.executor.losses} WR:{wr:.0f}%"
        log.info(f"📤 Firebase OK | {len(pos_list)} positions | P&L={total_pnl:+.2f}{wr_str}")

    def stop(self):
        self.running = False
        self.fb.set_offline()
        mt5.shutdown()
        log.info("🛑 Bot stopped")


# ══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    bot = AutoTradingBot()
    try:
        bot.run()
    except KeyboardInterrupt:
        bot.stop()
        print("\nBot stopped.")
