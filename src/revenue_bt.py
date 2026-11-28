# 月營收驚喜回測 (PREREG_TW_REVENUE_2026_09_29.md)
import os, sys, numpy as np, pandas as pd
from scipy import stats
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mom_breakout import load_panel

BASE = os.environ.get("TW_DATA", os.getcwd())
COST = 0.006


def load_revenue():
    fr = []
    for f in os.listdir(os.path.join(BASE, "revenue")):
        p = os.path.join(BASE, "revenue", f)
        if os.path.getsize(p) < 100:
            continue
        x = pd.read_csv(p, dtype={"code": str})
        x["ym"] = int(f[:6])
        fr.append(x[["code", "ym", "rev", "rev_ly"]])
    R = pd.concat(fr)
    R["rev"] = pd.to_numeric(R.rev, errors="coerce"); R["rev_ly"] = pd.to_numeric(R.rev_ly, errors="coerce")
    R = R.dropna().drop_duplicates(["code", "ym"]).sort_values(["code", "ym"])
    R = R[R.rev_ly > 0]
    R["yoy"] = R.rev / R.rev_ly - 1
    g = R.groupby("code").yoy
    R["mu"] = g.transform(lambda s: s.shift(1).rolling(12, min_periods=12).mean())
    R["sd"] = g.transform(lambda s: s.shift(1).rolling(12, min_periods=12).std())
    R["sur"] = (R.yoy - R.mu) / R.sd.replace(0, np.nan)
    return R


def run(y0, y1):
    D = load_panel(y0 - 1, y1)
    D["amt20"] = D.groupby("code").amt.transform(lambda s: s.rolling(20).mean())
    px = D.pivot(index="date", columns="code", values="aclose")
    cl = D.pivot(index="date", columns="code", values="close")
    amt = D.pivot(index="date", columns="code", values="amt20")
    days = px.index
    tri = pd.read_csv(os.path.join(BASE, "taiex_tr.csv"), index_col=0, parse_dates=True).taiex_tr.reindex(days).ffill()
    R = load_revenue()
    rows = []
    months = sorted(set(R.ym))
    rebal = []
    for ym in months:
        y, m = divmod(ym, 100)
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        t = pd.Timestamp(ny, nm, 11)
        idx = days.searchsorted(t)
        if idx < len(days):
            rebal.append((ym, days[idx]))
    rebal = [(ym, d) for ym, d in rebal if y0 <= d.year <= y1]
    prev_top = set()
    for i in range(len(rebal) - 1):
        ym, d0 = rebal[i]; d1 = rebal[i + 1][1]
        uni = (cl.loc[d0] >= 10) & (amt.loc[d0] >= 2e7)
        s = R[R.ym == ym].set_index("code").sur.dropna()
        s = s[s.index.isin(uni[uni].index)]
        if len(s) < 100:
            continue
        # 期間報酬: 用 d1 或該股最後一個有價日 (下市)
        p0 = px.loc[d0]
        seg = px.loc[d0:d1]
        p1 = seg.ffill().iloc[-1]
        ret = (p1 / p0 - 1)
        univ = ret[uni[uni].index].dropna()
        top = s[s >= s.quantile(0.9)].index
        bot = s[s <= s.quantile(0.1)].index
        rt = ret[top].dropna(); rb = ret[bot].dropna()
        turnover = 1 - len(set(top) & prev_top) / max(len(top), 1)
        prev_top = set(top)
        a = amt.loc[d0, rt.index]
        rows.append(dict(date=d0, d1=d1, n=len(rt), top=rt.mean(), bot=rb.mean(), uni=univ.mean(),
                         excess=rt.mean() - univ.mean() - turnover * COST, turnover=turnover,
                         cost=turnover * COST, mkt=tri.loc[d1] / tri.loc[d0] - 1,
                         amt_med=a.median(), amt_min=a.min(), codes=",".join(rt.index)))
    return pd.DataFrame(rows).set_index("date")


def report(X, label):
    e = X.excess
    t, _ = stats.ttest_1samp(e, 0)
    ls = X.top - X.bot
    tl, _ = stats.ttest_1samp(ls, 0)
    print(f"{label}: months {len(X)} avg n {X.n.mean():.0f} | net excess {e.mean()*100:+.2f}%/mo t {t:+.2f} (ann {e.mean()*1200:+.1f}%) "
          f"| top abs {X.top.mean()*100:+.2f}%/mo uni {X.uni.mean()*100:+.2f}% | L-S {ls.mean()*100:+.2f}% t {tl:+.2f} | turnover {X.turnover.mean():.0%}")
    print("   by year excess %:", (X.excess.groupby(X.index.year).sum() * 100).round(1).to_dict())


if __name__ == "__main__":
    y0, y1 = int(sys.argv[1]), int(sys.argv[2])
    X = run(y0, y1)
    X.to_csv(os.path.join(BASE, f"rev_{y0}_{y1}.csv"))
    report(X, f"{y0}-{y1}")
