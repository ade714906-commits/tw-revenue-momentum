# 台股個股動能突破 (PREREG_TW_MOMENTUM_BREAKOUT_2026_09_29.md) 回測引擎
import os, sys, numpy as np, pandas as pd, yfinance as yf

BASE = os.environ.get("TW_DATA", os.getcwd())
COST = 0.007


def load_panel(y0, y1):
    frames = []
    for src in ["daily_twse", "daily_tpex"]:
        for f in sorted(os.listdir(os.path.join(BASE, src))):
            y = int(f[:4])
            if y < y0 or y > y1:
                continue
            p = os.path.join(BASE, src, f)
            if os.path.getsize(p) < 200:
                continue
            x = pd.read_csv(p, dtype={"code": str})
            x["date"] = pd.Timestamp(f[:8])
            frames.append(x)
    D = pd.concat(frames, ignore_index=True)
    D["code"] = D.code.str.strip()
    D = D[D.code.str.fullmatch(r"[1-9]\d{3}")]                 # 4 碼普通股
    D = D.dropna(subset=["close", "open", "high", "low"])
    D = D[(D.close > 0) & (D.open > 0)]
    D = D.drop_duplicates(["code", "date"]).sort_values(["code", "date"])
    # 除權息調整: 報酬 = 漲跌 / (收盤 - 漲跌)
    ref = D.close - D.chg
    D["ret"] = np.where(ref > 0, D.chg / ref, np.nan)
    D["ret"] = D.groupby("code").ret.transform(lambda s: s.clip(-0.11, 0.11))   # 漲跌幅限制外視為資料錯誤
    D["ret"] = D.ret.fillna(0)
    D["adj"] = D.groupby("code").ret.transform(lambda s: (1 + s).cumprod())
    f = D.adj / D.close
    for c in ["open", "high", "low"]:
        D["a" + c] = D[c] * f
    D["aclose"] = D.adj
    return D


def signals(D, twii):
    g = D.groupby("code")
    D["r63"] = g.aclose.transform(lambda s: s / s.shift(63) - 1)
    D["r126"] = g.aclose.transform(lambda s: s / s.shift(126) - 1)
    D["hh10"] = g.ahigh.transform(lambda s: s.rolling(10).max())
    D["ll10"] = g.alow.transform(lambda s: s.rolling(10).min())
    D["ma10"] = g.aclose.transform(lambda s: s.rolling(10).mean())
    D["ma20"] = g.aclose.transform(lambda s: s.rolling(20).mean())
    D["amt20"] = g.amt.transform(lambda s: s.rolling(20).mean())
    pc = g.aclose.shift(1)
    tr = np.maximum(D.ahigh - D.alow, np.maximum((D.ahigh - pc).abs(), (D.alow - pc).abs()))
    D["atr14"] = tr.groupby(D.code).transform(lambda s: s.rolling(14).mean())
    uni = (D.close >= 10) & (D.amt20 >= 5e7)
    D["q63"] = D[uni].groupby("date").r63.rank(pct=True)
    D["q126"] = D[uni].groupby("date").r126.rank(pct=True)
    mkt = (twii > twii.rolling(50).mean())
    D["mkt"] = D.date.map(mkt).fillna(False)
    D["sig"] = (uni & ((D.q63 >= 0.98) | (D.q126 >= 0.98)) & (D.r63 >= 0.30)
                & ((D.hh10 - D.ll10) / D.aclose <= 0.12)
                & (D.aclose > D.ma10) & (D.ma10 > D.ma20) & D.mkt)
    return D


def backtest(D):
    trades = []
    for code, x in D.groupby("code", sort=False):
        x = x.reset_index(drop=True)
        o, h, l, c = x.aopen.values, x.ahigh.values, x.alow.values, x.aclose.values
        ma10, atr, hh, sig, dt = x.ma10.values, x.atr14.values, x.hh10.values, x.sig.values, x.date.values
        busy_until = -1
        n = len(x)
        for t in range(n - 1):
            if not sig[t] or t < busy_until or np.isnan(atr[t]):
                continue
            e = t + 1
            B = hh[t]
            if o[e] >= c[t] * 1.095:
                continue
            if o[e] >= B:
                px = o[e]
            elif h[e] >= B:
                px = B
            else:
                continue
            S = px - atr[t]
            R = px - S
            if R <= 0:
                continue
            # 模擬
            half_done = False; stop = S; res = 0.0; exit_i = None
            if l[e] <= S:                           # 同日停損 (保守)
                res = (S - px) / R; exit_i = e
            else:
                i = e + 1; pending_ma_exit = False
                while i < n:
                    if pending_ma_exit:
                        res += (0.5 if half_done else 1.0) * (o[i] - px) / R; exit_i = i; break
                    if l[i] <= stop:
                        fill = min(stop, o[i])
                        res += (0.5 if half_done else 1.0) * (fill - px) / R; exit_i = i; break
                    if not half_done and i - e >= 4:        # 第 5 個交易日收盤
                        res += 0.5 * (c[i] - px) / R; half_done = True; stop = max(stop, px)
                    if c[i] < ma10[i]:
                        pending_ma_exit = True
                    i += 1
                if exit_i is None:
                    res += (0.5 if half_done else 1.0) * (c[n - 1] - px) / R; exit_i = n - 1
            cost_R = COST * px / R
            trades.append(dict(code=code, date=pd.Timestamp(dt[e]), entry=px, R_pct=R / px,
                               gross_R=res, net_R=res - cost_R, hold=exit_i - e))
            busy_until = exit_i + 1
    return pd.DataFrame(trades)


def report(T, label):
    from scipy import stats
    if T.empty:
        print(label, "no trades"); return
    r = T.net_R
    pf = r[r > 0].sum() / -r[r < 0].sum() if (r < 0).any() else np.inf
    t, _ = stats.ttest_1samp(r, 0)
    streak = mx = 0
    for v in r:
        streak = streak + 1 if v <= 0 else 0; mx = max(mx, streak)
    top = r.sort_values(ascending=False)
    print(f"{label}: n {len(r)} win {(r>0).mean():.0%} avg net R {r.mean():+.3f} (gross {T.gross_R.mean():+.3f}) "
          f"PF {pf:.2f} t {t:+.2f} totR {r.sum():+.1f} maxLoseStreak {mx} avgHold {T.hold.mean():.1f}d "
          f"avg stop {T.R_pct.mean()*100:.1f}% | top5 share {top.head(5).sum()/r.sum() if r.sum()>0 else float('nan'):.0%}")
    print("   by year netR:", T.groupby(T.date.dt.year).net_R.agg(['count', 'sum']).round(1).to_dict('index'))


if __name__ == "__main__":
    y0, y1 = int(sys.argv[1]), int(sys.argv[2])
    tw = yf.download("^TWII", start=f"{y0-1}-01-01", progress=False, auto_adjust=False)
    tw.columns = [c[0] for c in tw.columns]
    D = load_panel(y0 - 1, y1)                       # 前一年暖身
    print("panel rows", len(D), "stocks", D.code.nunique(), D.date.min().date(), D.date.max().date())
    D = signals(D, tw.Close)
    T = backtest(D)
    T = T[(T.date.dt.year >= y0) & (T.date.dt.year <= y1)]
    T.to_csv(os.path.join(BASE, f"mom_trades_{y0}_{y1}.csv"), index=False)
    report(T, f"{y0}-{y1}")
