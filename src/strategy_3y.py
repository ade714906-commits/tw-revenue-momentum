# 現行主策略 近三年逐筆回放 (整數零股、收盤成交、實測成本、複利、股息再投入同檔) → 交易紀錄 / 每期持股 / 每日淨值
import os, numpy as np, pandas as pd, yfinance as yf
import factors as F
from revenue_bt import load_revenue
from paper_monthly import insider_exclude
S = F.setup(); Rs = load_revenue(); RF = S["R"]; px, cl, days = S["px"], S["cl"], S["days"]
FEE, TAX, SPREAD = 0.001425, 0.003, 0.0015; CAP0 = 100000
tw = yf.download("^TWII", start="2021-01-01", progress=False, auto_adjust=False); tw.columns = [c[0] for c in tw.columns]
twc = tw.Close; ma = twc.rolling(200).mean()
names = {}
for f in sorted(os.listdir("revenue")):
    if f.endswith(".csv") and os.path.getsize(os.path.join("revenue", f)) > 100:
        x = pd.read_csv(os.path.join("revenue", f), dtype={"code": str}, usecols=lambda c: c in ("code", "name"))
        if "name" in x: names.update(dict(zip(x.code, x.name)))
def weights(d, q=0.025):
    ins = insider_exclude(days, d)
    uni = (cl.loc[d] >= 10) & (S["amt"].loc[d] >= 2e7); u = [c for c in uni[uni].index if c not in ins]
    ym = (d.year * 100 + d.month - 1) if d.month > 1 else ((d.year - 1) * 100 + 12)
    sur = Rs[Rs.ym == ym].set_index("code").sur.reindex(u)
    r = RF[RF.ym == ym].set_index("code"); rec = (r.rev / r.max11).reindex(u)
    p3, _ = F.signal("P3", S, d); p3 = p3.reindex(u)
    X = pd.DataFrame({"sur": sur, "rec": rec, "p3": p3}).dropna()
    sc = X.rank(pct=True).mean(1); top = sc[sc >= sc.quantile(1 - q)].sort_values(ascending=False)
    return top
reb = [d for d in S["reb"] if d >= pd.Timestamp(2023, 10, 1)]
units, cash, trades, hold, nav = {}, float(CAP0), [], [], []
def val(c, i): p = px[c].iloc[:i + 1].ffill().iloc[-1]; return units[c] * p
for k, d0 in enumerate(reb):
    i0 = days.get_loc(d0); d = days[i0 - 1]
    top = weights(d)
    bear = bool(twc[:d].iloc[-1] < ma[:d].iloc[-1])
    NAV = cash + sum(val(c, i0) for c in units)
    budget = NAV * (0.5 if bear else 1.0)
    sel = list(top.index)
    for _ in range(5):                                   # 買不起一股者剔除
        per = budget / len(sel); keep = [c for c in sel if cl.at[d, c] <= per]
        if len(keep) == len(sel): break
        sel = keep
    per = budget / len(sel)
    tgt = {c: int(per / cl.at[d0, c]) for c in sel if np.isfinite(cl.at[d0, c])}
    # 1) 賣出 / 減碼
    for c in list(units):
        p_cl = cl[c].iloc[:i0 + 1].ffill().iloc[-1]; v = val(c, i0); cur_sh = round(v / p_cl)
        t_sh = tgt.get(c, 0)
        if t_sh < cur_sh:
            sh = cur_sh - t_sh; amt = v if t_sh == 0 else sh * p_cl
            fee = amt * (FEE + TAX + SPREAD); cash += amt - fee
            units[c] -= units[c] * (amt / v)
            if t_sh == 0: del units[c]
            trades.append(dict(日期=d0.date(), 代號=c, 名稱=names.get(c, ""), 動作="賣出" if t_sh == 0 else "減碼", 股數=sh, 成交價=p_cl, 金額=round(amt), 費用稅=round(fee),
                               原因="跌出名單" if t_sh == 0 else "調整至等權", 大盤=("空頭半碼" if bear else "多頭")))
    # 2) 買進 / 加碼
    for c, t_sh in tgt.items():
        p_cl = cl.at[d0, c]; cur_sh = round(val(c, i0) / p_cl) if c in units else 0
        if t_sh > cur_sh:
            sh = t_sh - cur_sh; amt = sh * p_cl; fee = amt * (FEE + SPREAD)
            if amt + fee > cash: sh = int(cash / (p_cl * (1 + FEE + SPREAD))); amt = sh * p_cl; fee = amt * (FEE + SPREAD)
            if sh <= 0: continue
            cash -= amt + fee; units[c] = units.get(c, 0) + amt / px.at[d0, c]
            trades.append(dict(日期=d0.date(), 代號=c, 名稱=names.get(c, ""), 動作="買進" if cur_sh == 0 else "加碼", 股數=sh, 成交價=p_cl, 金額=round(amt), 費用稅=round(fee),
                               原因=f"新入選(評分排名 {list(top.index).index(c)+1}/{len(top)})" if cur_sh == 0 else "調整至等權", 大盤=("空頭半碼" if bear else "多頭")))
    NAVa = cash + sum(val(c, i0) for c in units)
    for c in units:
        v = val(c, i0); hold.append(dict(期別=d0.date(), 代號=c, 名稱=names.get(c, ""), 股數=round(v / cl.at[d0, c]), 收盤價=cl.at[d0, c], 市值=round(v), 權重=v / NAVa))
    end = reb[k + 1] if k + 1 < len(reb) else days[-1]
    for i in range(i0, days.get_loc(end) + (0 if k + 1 < len(reb) else 1)):
        nav.append(dict(日期=days[i].date(), 淨值=cash + sum(val(c, i) for c in units), 現金=cash, 持股檔數=len(units), 大盤=("空頭半碼" if bear else "多頭")))
T = pd.DataFrame(trades); H = pd.DataFrame(hold); N = pd.DataFrame(nav).drop_duplicates("日期", keep="last")
tri = pd.read_csv("taiex_tr.csv", index_col=0, parse_dates=True).taiex_tr
N["加權報酬指數"] = [tri.asof(pd.Timestamp(x)) for x in N.日期]
T.to_csv("strat3y_trades.csv", index=False, encoding="utf-8-sig"); H.to_csv("strat3y_holdings.csv", index=False, encoding="utf-8-sig"); N.to_csv("strat3y_nav.csv", index=False, encoding="utf-8-sig")
r = N.set_index("日期").淨值.pct_change().dropna(); yrs = (pd.Timestamp(N.日期.iloc[-1]) - pd.Timestamp(N.日期.iloc[0])).days / 365.25
tot = N.淨值.iloc[-1] / N.淨值.iloc[0] - 1; mk = N.加權報酬指數.iloc[-1] / N.加權報酬指數.iloc[0] - 1
dd = (N.淨值 / N.淨值.cummax() - 1).min()
print(f"{N.日期.iloc[0]} → {N.日期.iloc[-1]} ({yrs:.2f}年) 期末淨值 {N.淨值.iloc[-1]:,.0f} | 總報酬 {tot:+.1%} 年化 {(1+tot)**(1/yrs)-1:+.1%} | 大盤報酬指數 {mk:+.1%} 年化 {(1+mk)**(1/yrs)-1:+.1%} | MDD {dd:.1%} | Sharpe {r.mean()/r.std()*np.sqrt(252):.2f}")
print(f"交易 {len(T)} 筆 (買進 {(T.動作=='買進').sum()} / 賣出 {(T.動作=='賣出').sum()} / 加碼 {(T.動作=='加碼').sum()} / 減碼 {(T.動作=='減碼').sum()}), 費用稅合計 {T.費用稅.sum():,.0f}, 換股 {len(reb)} 次, 每期持股中位 {H.groupby('期別').size().median():.0f} 檔")
iL = len(days) - 1
pd.DataFrame([dict(代號=c, 名稱=names.get(c, ""), 股數=round(val(c, iL) / cl[c].iloc[:iL + 1].ffill().iloc[-1]), 收盤價=cl[c].iloc[:iL + 1].ffill().iloc[-1], 期末市值=round(val(c, iL))) for c in units]).to_csv("strat3y_end.csv", index=False, encoding="utf-8-sig")
print("期末持股", len(units), "檔, 現金", round(cash), "日期", days[iL].date())
