# 台股多因子批次 (PREREG_TW_FACTORS_2026_09_29.md)
import os, sys, numpy as np, pandas as pd
from scipy import stats
from mom_breakout import load_panel

BASE = os.environ.get("TW_DATA", os.getcwd())
COST = 0.006


def load_rev_full():
    fr = []
    for f in os.listdir(os.path.join(BASE, "revenue")):
        p = os.path.join(BASE, "revenue", f)
        if os.path.getsize(p) < 100:
            continue
        x = pd.read_csv(p, dtype={"code": str})
        x["ym"] = int(f[:6])
        fr.append(x[["code", "ym", "rev", "rev_ly", "cum", "cum_ly"]])
    R = pd.concat(fr)
    for c in ["rev", "rev_ly", "cum", "cum_ly"]:
        R[c] = pd.to_numeric(R[c], errors="coerce")
    R = R.dropna(subset=["rev"]).drop_duplicates(["code", "ym"]).sort_values(["code", "ym"])
    R["yoy"] = np.where(R.rev_ly > 0, R.rev / R.rev_ly - 1, np.nan)
    R["cumyoy"] = np.where(R.cum_ly > 0, R.cum / R.cum_ly - 1, np.nan)
    g = R.groupby("code")
    R["max11"] = g.rev.transform(lambda s: s.shift(1).rolling(11, min_periods=11).max())
    R["yoy3"] = g.yoy.transform(lambda s: s.rolling(3).mean())
    R["yoy3p"] = g.yoy.transform(lambda s: s.shift(3).rolling(3).mean())
    pos = (R.yoy > 0).astype(int)
    R["streak"] = pos.groupby([R.code, (pos == 0).groupby(R.code).cumsum()]).cumsum()
    return R


def load_chips(days):
    fr = []
    for src in ["chips_twse", "chips_tpex"]:
        for f in os.listdir(os.path.join(BASE, src)):
            p = os.path.join(BASE, src, f)
            if os.path.getsize(p) < 100:
                continue
            x = pd.read_csv(p, dtype={"code": str})
            x = x[x.code.str.fullmatch(r"[1-9]\d{3}")]
            x["date"] = pd.Timestamp(f[:8])
            fr.append(x)
    C = pd.concat(fr).drop_duplicates(["code", "date"])
    out = []
    for c, fill in [("trust_net", 0), ("foreign_net", 0), ("margin_bal", None), ("short_bal", None)]:
        P = C.pivot(index="date", columns="code", values=c).reindex(days).astype("float32")
        if fill is not None:
            P = P.fillna(0)
        out.append(P)
    return out


def setup():
    D = load_panel(int(os.environ.get("FAC_START", 2012)), 2100)   # FAC_START: 只載入某年之後 (省記憶體, 預設 2012 不變)
    D["amt20"] = D.groupby("code").amt.transform(lambda s: s.rolling(20).mean())
    px = D.pivot(index="date", columns="code", values="aclose")
    hi = D.pivot(index="date", columns="code", values="ahigh")
    cl = D.pivot(index="date", columns="code", values="close")
    amt = D.pivot(index="date", columns="code", values="amt20")
    days = px.index
    reb = []
    for y in range(2012, 2027):
        for m in range(1, 13):
            i = days.searchsorted(pd.Timestamp(y, m, 11))
            if i < len(days):
                reb.append(days[i])
    reb = sorted(d for d in set(reb) if days.get_loc(d) >= 1)   # 2026-10-07: 資料第0天不可當換股日 (days[i0-1] 會繞到最後一天 = look-ahead)
    extra = {}
    if os.environ.get("FAC_EXTRA"):
        extra["ao"] = D.pivot(index="date", columns="code", values="aopen")
        extra["vol"] = D.pivot(index="date", columns="code", values="vol")
        extra["amtd"] = D.pivot(index="date", columns="code", values="amt")
    return dict(px=px, hi=hi, cl=cl, amt=amt, days=days, reb=reb,
                ret=px.pct_change(), R=load_rev_full(), **extra)


def signal(name, S, d0):
    px, days = S["px"], S["days"]
    i = days.get_loc(d0)
    if name == "P1":
        return px.iloc[i - 21] / px.iloc[i - 252] - 1, "high"
    if name == "P2":
        return px.iloc[i] / px.iloc[i - 21] - 1, "low"
    if name == "P3":
        return (px.iloc[i] / S["hi"].iloc[i - 251:i + 1].max()).round(8), "high"   # round: 消除還原價基準不同造成的浮點平手錯排 (2026-10-07)
    if name == "P4":
        return S["ret"].iloc[i - 59:i + 1].std(), "low"
    # 營收: 使用 d0 當月之前一個月的營收 (d0 是 11 日之後)
    ym = (d0.year * 100 + d0.month - 1) if d0.month > 1 else ((d0.year - 1) * 100 + 12)
    r = S["R"][S["R"].ym == ym].set_index("code")
    if name == "R1":
        ok = (r.rev >= r.max11) & (r.yoy > 0)
        return ok.astype(float).where(ok), "all"
    if name == "R2":
        return r.yoy3 - r.yoy3p, "high"
    if name == "R3":
        return r.cumyoy, "high"
    if name == "S1":
        reb = [d for d in S["reb"]]
        k = reb.index(d0) if d0 in reb else None
        if k is None:
            return pd.Series(dtype=float), "high"
        vals = []
        for lag in range(1, 6):
            j = k - 12 * lag
            if j < 0 or j + 1 >= len(reb):
                continue
            vals.append(px.loc[reb[j + 1]] / px.loc[reb[j]] - 1)
        if len(vals) < 3:
            return pd.Series(dtype=float), "high"
        V = pd.concat(vals, axis=1)
        return V.mean(1).where(V.notna().sum(1) >= 3), "high"
    if name in ("A1L", "A1H"):
        F_ = S.get("F")
        if F_ is None:
            F_ = S["F"] = pd.read_pickle(os.path.join(BASE, "fin_panel.pkl"))
        y4 = F_[(F_.q == 4) & (F_.avail < d0)].sort_values("y")
        g4 = y4.groupby("code")
        ag = (y4.assets / g4.assets.shift(1) - 1).groupby(y4.code).last()
        last_y = g4.y.last()
        ag = ag[last_y >= d0.year - 2]
        return ag.replace([np.inf, -np.inf], np.nan), ("low" if name == "A1L" else "high")
    if name in ("F60", "F120"):
        L = 60 if name == "F60" else 120
        r = S["ret"].iloc[i - L + 1:i + 1]
        return (px.iloc[i] / px.iloc[i - L] - 1) / r.abs().sum(), "high"
    if name == "N1":
        return S["ret"].iloc[i - 20:i + 1].max(), "high"
    if name == "N2":
        a = S["amtd"]
        return a.iloc[i - 4:i + 1].mean() / a.iloc[i - 59:i + 1].mean(), "high"
    if name == "N3":
        v = S["vol"].iloc[i - 249:i + 1]; p = px.iloc[i - 249:i + 1]
        rp = (p * v).sum() / v.sum()
        return (px.iloc[i] - rp) / px.iloc[i], "high"
    if name == "N4":
        on = S["ao"].iloc[i - 20:i + 1] / px.iloc[i - 21:i].values - 1
        return on.sum(), "high"
    if name == "N5":
        ym = (d0.year * 100 + d0.month - 1) if d0.month > 1 else ((d0.year - 1) * 100 + 12)
        r = S["R"][S["R"].ym == ym].set_index("code")
        s = r.streak
        return s.where(s >= s.quantile(0.9)), "all"
    if name.startswith("C"):
        if "chips" not in S:
            S["chips"] = load_chips(S["days"])
        T, Fo, M, Sh = S["chips"]
        cl, amt20 = S["cl"].iloc[i], S["amt"].iloc[i]
        if name == "C1":
            return T.iloc[i - 19:i + 1].sum() * cl / (amt20 * 20), "high"
        if name == "C2":
            ok = (T.iloc[i - 4:i + 1] > 0).all()
            return ok.astype(float).where(ok), "all"
        if name == "C3":
            return Fo.iloc[i - 19:i + 1].sum() * cl / (amt20 * 20), "high"
        if name == "C4":
            m0 = M.iloc[i - 20]
            return (M.iloc[i] / m0 - 1).where(m0 >= 100), "low"
        if name == "C5":
            return (Sh.iloc[i] / M.iloc[i]).where(M.iloc[i] >= 100), "high"
        if name == "C6":
            if d0.month not in (3, 6, 9, 12):
                return pd.Series(dtype=float), "high"
            return T.iloc[i - 59:i + 1].sum() * cl / (amt20 * 60), "high"
    if name.startswith("E"):
        F = S.get("F")
        if F is None:
            F = S["F"] = pd.read_pickle(os.path.join(BASE, "fin_panel.pkl"))
        f = F[(F.avail < d0) & (F.avail >= d0 - pd.Timedelta(days=200))].sort_values(["y", "q"]).groupby("code").tail(1).set_index("code")
        col = {"E1": "sue", "E2": "gm_chg", "E3": "om_chg", "E4": "roe", "E5": "gpa", "EB1L": "iss", "EB1H": "iss"}[name]
        return f[col].replace([np.inf, -np.inf], np.nan), ("low" if name == "EB1L" else "high")
    if name in ("V1", "V2", "V3"):
        p = os.path.join(BASE, "valuation", d0.strftime("%Y%m%d") + ".csv")
        if not os.path.exists(p):
            return pd.Series(dtype=float), "low"
        v = pd.read_csv(p, dtype={"code": str}).drop_duplicates("code").set_index("code")
        if name == "V1":
            return v.pb.where(v.pb > 0), "low"
        if name == "V2":
            return v.dy, "high"
        return v.pe.where(v.pe > 0), "low"


def run(name, S):
    reb = [d for d in S["reb"] if d.year >= 2013 and d <= pd.Timestamp(2026, 8, 31)]
    rows, prev = [], set()
    for k in range(len(reb) - 1):
        d0, d1 = reb[k], reb[k + 1]
        uni = (S["cl"].loc[d0] >= 10) & (S["amt"].loc[d0] >= 2e7)
        u = uni[uni].index
        sig, how = signal(name, S, d0)
        sig = sig.reindex(u).dropna()
        if len(sig) < 30:
            continue
        if how == "high":
            top = sig[sig >= sig.quantile(0.9)].index
        elif how == "low":
            top = sig[sig <= sig.quantile(0.1)].index
        else:
            top = sig.index
        ret = S["px"].loc[d0:d1].ffill().iloc[-1] / S["px"].loc[d0] - 1
        ub = ret[u].dropna().mean()
        rt = ret.reindex(top).dropna()
        if len(rt) == 0:
            continue
        to = 1 - len(set(top) & prev) / max(len(top), 1); prev = set(top)
        rows.append(dict(date=d0, n=len(rt), ex=rt.mean() - ub - to * COST, to=to))
    return pd.DataFrame(rows).set_index("date")


def rep(name, X):
    out = []
    for lo, hi in [("2013", "2019"), ("2020", "2026")]:
        x = X[lo:hi].ex
        t, _ = stats.ttest_1samp(x, 0) if len(x) > 2 else (np.nan, 0)
        out.append((x.mean() * 100, t))
    (a, ta), (b, tb) = out
    ok = (tb > 2.0) and (ta > 1.5) and (np.sign(a) == np.sign(b))
    print(f"{name}: n/mo {X.n.mean():5.0f} turnover {X.to.mean():.0%} | disc {a:+.2f}%/mo t {ta:+.2f} | exam {b:+.2f}%/mo t {tb:+.2f} | {'PASS' if ok else 'fail'}")


if __name__ == "__main__":
    S = setup()
    for nm in sys.argv[1:]:
        rep(nm, run(nm, S))
