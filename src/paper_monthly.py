# 台股整合評分組合 (2026-09-30 起取代三分組) — 每月紙上交易 (idx_search\SPEC_TW_COMBO_2026_09_30.md, 實盤版: 前一交易日訊號、換股日收盤建倉)
# 用法: 每月 11 日(含)後第一個交易日 **早上 9:00 前** 執行 (早上模式: 用前一交易日收盤訊號, 開盤以盤中零股進場; 2026-10-06 回測開盤換股優於收盤)
#   也可在換股日收盤後執行 (舊流程)
#   python paper_monthly.py --capital 105000   → 以帳戶總資產計算每檔金額 (預設 100000), 只投入 98%
#   python paper_monthly.py            → 更新資料、結算上一期、產生本期目標持股
#   python paper_monthly.py --no-dl    → 不下載, 只用現有資料
#   (2026-10-17) 每次都會檢查上月營收家數, 不完整會重抓, 仍不完整就停止; --allow-partial 強制繼續
import os, sys, subprocess, json, numpy as np, pandas as pd
for _s in (sys.stdout, sys.stderr): _s.reconfigure(encoding="utf-8", errors="replace")   # cp950 終端印 ⚠️ 會當掉 (2026-10-08)
os.environ["PYTHONIOENCODING"] = "utf-8"   # 下載子程序也用 UTF-8 輸出
from datetime import date

BASE = os.environ.get("TW_DATA", os.getcwd())
PAPER = os.path.join(BASE, "paper")
CAPITAL = 100000     # 投入資金 (元); 可用 --capital 金額 覆寫 (建議填帳戶總資產 = 持股市值 + 現金)
for _i, _a in enumerate(sys.argv):
    if _a == "--capital" and _i + 1 < len(sys.argv):
        CAPITAL = float(sys.argv[_i + 1])
CASH_USE = 0.98
TODAY_OVERRIDE = None   # 測試用: --today 2026-10-12 --dry (輸出到 paper\dryrun, 不寫 ledger)
for _i, _a in enumerate(sys.argv):
    if _a == "--today" and _i + 1 < len(sys.argv):
        TODAY_OVERRIDE = sys.argv[_i + 1]      # 只投入 98%, 留 2% 現金吸收開盤價差與手續費
TOP_Q = 0.025        # 選前 2.5% (2026-10-01: 十萬元下約 16-20 檔, 每檔約 5-6 千元; 1.5% 以下 Sharpe 明顯變差)
if "--dry" in sys.argv:
    PAPER = os.path.join(PAPER, "dryrun")
os.makedirs(PAPER, exist_ok=True)


def update_data():
    today = date.today()
    # 日行情: 以今天為終點補抓 (已存在的日期會跳過)
    for src in ["twse", "tpex"]:
        s = open(os.path.join(BASE, "dl_allstocks.py"), encoding="utf-8").read()
        s = s.replace("date(2026,9,29)", f"date({today.year},{today.month},{today.day})")
        tmp = os.path.join(BASE, "_dl_allstocks_now.py")
        open(tmp, "w", encoding="utf-8").write(s)
        subprocess.run([sys.executable, tmp, src], cwd=BASE, check=False)
    # 月營收: 最近兩個資料月每次都重抓, 家數 >= 舊檔才覆蓋 (2026-10-17: 舊版先刪檔再抓, 抓失敗會弄丟資料; 且其餘月份見檔就跳過)
    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    from dl_revenue import update as rev_update
    rev_update(y, m, refresh=2)
    # 盤前/盤中跑會把今天存成空檔 (<200 bytes) 且之後被跳過 → 刪掉, 下次會重抓
    for dd in ["daily_twse", "daily_tpex"]:
        for f in os.listdir(os.path.join(BASE, dd)):
            p = os.path.join(BASE, dd, f)
            if f >= (pd.Timestamp(today) - pd.Timedelta(days=10)).strftime("%Y%m%d") and os.path.getsize(p) < 200:
                os.remove(p)
    # 內部人持股轉讓申報: 補抓日行情新增的交易日 (已存在的會跳過)
    subprocess.run([sys.executable, os.path.join(BASE, "dl_insider.py")], cwd=BASE, check=False)


def insider_exclude(days, d_sig):
    """PREREG_TW_INSIDER_FILTER_2026_10_02 (採用): 訊號日往回 20 交易日內(含)有「一般交易」轉讓申報者, 評分前移出宇宙"""
    i = days.get_loc(d_sig); lo = days[max(i - 19, 0)]
    for rep in ["SY", "OY"]:
        if not os.path.exists(os.path.join(BASE, "insider", f"{d_sig:%Y%m%d}_{rep}.csv")):
            print(f"⚠️ 內部人申報資料缺 {d_sig.date()} {rep} → 濾網不完整, 請先跑 dl_insider.py")
    fr = []
    for f in os.listdir(os.path.join(BASE, "insider")):
        if days[max(i - 40, 0)].strftime("%Y%m%d") <= f[:8] <= d_sig.strftime("%Y%m%d") + "~" and os.path.getsize(os.path.join(BASE, "insider", f)) > 0:
            fr.append(pd.read_csv(os.path.join(BASE, "insider", f), dtype=str))
    if not fr:
        return set()
    X = pd.concat(fr, ignore_index=True)
    X = X[X.code.str.fullmatch(r"[1-9]\d{3}", na=False) & X.method.str.contains("一般交易", na=False)]
    def roc(s):
        try: y, m, d = s.strip().split("/"); return pd.Timestamp(int(y) + 1911, int(m), int(d))
        except Exception: return pd.NaT
    a = X.decl_date.map(roc)
    return set(X[(a >= lo) & (a <= d_sig)].code)


def ath_forward_log(S, d_sig, d0):
    """PREREG_TW_ATH 前向追蹤 (只記錄, 不影響選股): P3≥0.95 中 ATH / 非 ATH 名單 + 大盤熱(前3月>10%)"""
    px, cl, amt, days = S["px"], S["cl"], S["amt"], S["days"]
    i = days.get_loc(d_sig)
    uni = (cl.iloc[i] >= 10) & (amt.iloc[i] >= 2e7); u = uni[uni].index
    hist = px.iloc[:i - 19]
    ath = ((px.iloc[i - 19:i + 1].max() > hist.max()) & (hist.notna().sum() >= 730)).reindex(u).fillna(False)
    p3 = (px.iloc[i] / S["hi"].iloc[i - 251:i + 1].max()).reindex(u)
    import yfinance as yf
    tw = yf.download("^TWII", start=str((d_sig - pd.Timedelta(days=120)).date()), end=str((d_sig + pd.Timedelta(days=1)).date()), progress=False, auto_adjust=False)
    tw.columns = [c[0] for c in tw.columns]; c = tw.Close.dropna()
    hot = bool(c.iloc[-1] / c[:d_sig - pd.Timedelta(days=91)].iloc[-1] - 1 > 0.10)
    near = p3 >= 0.95
    rows = [dict(entry_date=d0.date(), code=k, group="ath" if ath[k] else "non", hot=hot) for k in near[near].index]
    p = os.path.join(PAPER, "ath_forward.csv")
    old = pd.read_csv(p, dtype={"code": str}) if os.path.exists(p) else pd.DataFrame()
    if not old.empty and (old.entry_date.astype(str) == str(d0.date())).any():
        return
    pd.concat([old, pd.DataFrame(rows)], ignore_index=True).to_csv(p, index=False)
    print(f"ATH 前向記錄: P3≥0.95 中 ATH {sum(r['group']=='ath' for r in rows)} / 非ATH {sum(r['group']=='non' for r in rows)} 檔, 大盤{'熱' if hot else '非熱'}")


def rev_guard():
    """營收家數檢查, 分兩種月份 (2026-10-17 用戶規則: 不改換股日, 只用執行當下已公布的營收):
    截止日 (10 號, 遇假日順延到下一個營業日) >= 換股日 → 順延月份: 家數不足不停止, 用已公布的公司選股 (持股檔數固定)
    正常月份: 家數 < 上月 95% → 重抓, 仍不足就停止 (--allow-partial 可強制繼續)。回傳 是否順延月份"""
    from rev_check import ensure, count, month_type
    t = pd.Timestamp(TODAY_OVERRIDE) if TODAY_OVERRIDE else pd.Timestamp(date.today())
    y, m = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
    reb, ddl, deferred, official = month_type(t.year, t.month)
    print(f"{t.year}-{t.month:02d} 換股日 {reb} / 營收截止日 {ddl} → {'順延月份 (截止日 >= 換股日)' if deferred else '正常月份'}"
          + ("" if official else " ⚠️ 證交所還沒公布該年休市表, 只用週末+固定假日判斷 (農曆假日不準)"))
    if "--no-dl" in sys.argv:
        n, empty = count(y, m); n_prev = count(py, pm)[0]; ok = not empty and all(count(y, m, k)[0] >= 0.95 * count(py, pm, k)[0] for k in ['sii', 'otc'])
        if deferred and not ok:
            print(f"順延月份，已公布 {n}/{n_prev} 家 → 用已公布的公司選股, 持股檔數固定"); ok = True
    else:
        ok, n, n_prev = ensure(y, m, deferred=deferred)
    print(f"營收家數檢查 {y}{m:02d}: {n} 家 (上月 {n_prev}) → {'可以繼續' if ok else '不完整'}")
    if not ok and "--allow-partial" not in sys.argv:
        print("❌ 上月營收不完整 (正常月份), 名單會選錯, 已停止。等公開資訊觀測站資料齊了再跑 (或確認後加 --allow-partial)"); sys.exit(1)
    return deferred, n, n_prev


def fixed_n(S, Rs, days, d0, q):
    """持股檔數 = 上個月換股時的完整候選池 × q (四捨五入) — 只用已經完整的上月資料, 資料不齊時檔數也不會變少 (REPORT2 待辦 3)"""
    from combo import weights_integrated
    prev = [d for d in S["reb"] if d < d0 and (d.year, d.month) != (d0.year, d0.month)]
    if not prev: return None, None
    dp = days[days.get_loc(prev[-1]) - 1]
    import io, contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        ex = insider_exclude(days, dp)
    S2 = dict(S); a = S["amt"].copy(); a.loc[dp, sorted(ex & set(a.columns))] = 0; S2["amt"] = a
    _, _, info = weights_integrated(S2, Rs, dp, S["R"], q=q)
    pool = info.get("pool")
    return (max(1, int(round(pool * q))) if pool else None), (pool, dp)


def snapshot(d0, d_sig, ym, T, n_info):
    """把這期用到的營收檔 + 每家公司第一次看到的時間 複製到 paper\\snapshot_YYYYMMDD\\ (之後查「當時看到什麼」)"""
    import shutil
    sd = os.path.join(PAPER, f"snapshot_{d0:%Y%m%d}"); os.makedirs(sd, exist_ok=True)
    files = []
    for mk in ["sii", "otc"]:
        for k in ["0", "1"]:
            p = os.path.join(BASE, "revenue", f"{ym}_{mk}_{k}.csv")
            if os.path.exists(p):
                shutil.copy2(p, sd); files.append(dict(file=os.path.basename(p), codes=pd.read_csv(p, dtype={"code": str}).code.nunique(),
                                                        modified=pd.Timestamp(os.path.getmtime(p), unit="s", tz="UTC").tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M:%S")))
    seen = os.path.join(BASE, "revenue_seen", f"{ym}.csv")
    if os.path.exists(seen): shutil.copy2(seen, os.path.join(sd, f"seen_{ym}.csv"))
    T.to_csv(os.path.join(sd, "targets.csv"), index=False, encoding="utf-8-sig")
    json.dump(dict(created=pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"), entry_date=str(d0.date()), signal_date=str(d_sig.date()), revenue_ym=ym,
                   files=files, fixed_n=n_info), open(os.path.join(sd, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"資料快照 → {sd} (營收檔 {len(files)} 個 + 每家公司第一次看到的時間)")


def main():
    if "--no-dl" not in sys.argv:
        update_data()
    deferred, n_rev_now, n_rev_prev = rev_guard()
    import factors as F
    from combo import weights_integrated
    from revenue_bt import load_revenue
    S = F.setup(); Rs = load_revenue()
    days = S["days"]; last = days[-1]
    t = pd.Timestamp(last.year, last.month, 11)
    i0 = days.searchsorted(t)
    today = pd.Timestamp(TODAY_OVERRIDE or date.today())
    if i0 < len(days):
        d0 = days[i0]; d_sig = days[i0 - 1]; morning = False
    elif today >= pd.Timestamp(today.year, today.month, 11) and today > last and (today - last).days <= 6 and today.weekday() < 5:
        # 早上模式 (2026-10-06 回測: 開盤換股優於收盤): 今天就是換股日, 訊號用最近一個交易日 (= 前一交易日) 收盤
        d0 = today; d_sig = last; morning = True
        print(f"早上模式: 換股日 {d0.date()} (今天), 訊號日 {d_sig.date()}; ⚠️ 請確認今天是交易日且為本月 11 日後第一個交易日")
    else:
        print(f"本月換股日尚未到 (最新資料 {last.date()})"); return
    tag = d0.strftime("%Y%m")
    ledger_p = os.path.join(PAPER, "ledger.csv")
    ledger = pd.read_csv(ledger_p, parse_dates=["entry_date", "exit_date"]) if os.path.exists(ledger_p) else pd.DataFrame()

    # 1) 結算上一期
    prev = sorted(f for f in os.listdir(PAPER) if f.startswith("targets_") and f[8:14] < tag)
    if prev:
        P = pd.read_csv(os.path.join(PAPER, prev[-1]), dtype={"code": str})
        e0 = pd.Timestamp(P.entry_date.iloc[0])
        if ledger.empty or not (ledger.entry_date == e0).any():
            px = S["px"]
            ret = px.loc[e0:d0].ffill().iloc[-1] / px.loc[e0] - 1
            r = (P.set_index("code").weight * ret.reindex(P.code).fillna(0).values).sum()
            tri = pd.read_csv(os.path.join(BASE, "taiex_tr.csv"), index_col=0, parse_dates=True).taiex_tr
            mk = np.nan
            if e0 in tri.index and tri.index.max() >= min(d0, last):
                mk = tri.asof(min(d0, last)) / tri.loc[e0] - 1     # 早上模式結算到前一交易日收盤
            row = dict(entry_date=e0, exit_date=d0, gross=r, taiex_tr=mk, n=len(P))
            ledger = pd.concat([ledger, pd.DataFrame([row])], ignore_index=True)
            ledger.to_csv(ledger_p, index=False)
            print(f"結算 {e0.date()} → {d0.date()}: 組合 {r*100:+.2f}% (未扣成本) | 加權報酬指數 {mk*100:+.2f}%")

    # 2) 本期目標
    out = os.path.join(PAPER, f"targets_{tag}.csv")
    if os.path.exists(out):
        print("本期目標已存在:", out); return
    try:
        ath_forward_log(S, d_sig, d0)
    except Exception as e:
        print("⚠️ ATH 前向記錄失敗 (不影響選股):", e)
    ex = insider_exclude(days, d_sig)
    S2 = dict(S); a = S["amt"].copy(); a.loc[d_sig, sorted(ex & set(a.columns))] = 0; S2["amt"] = a   # amt=0 → 不在宇宙
    print(f"內部人一般交易申報(過去20交易日) 剔除 {len(ex)} 家")
    N_FIX, n_src = fixed_n(S, Rs, days, d0, TOP_Q)
    if N_FIX:
        print(f"持股檔數固定 = 上月完整候選池 {n_src[0]} 家 (訊號日 {n_src[1].date()}) × {TOP_Q:.1%} → {N_FIX} 檔")
    else:
        print("⚠️ 找不到上月候選池, 改用分位取股")
    w, u, ns = weights_integrated(S2, Rs, d_sig, S["R"], q=TOP_Q, n=N_FIX)
    print(f"本月候選池 {ns.get('pool', 0)} 家" + (f" (順延月份，已公布 {n_rev_now}/{n_rev_prev} 家)" if deferred else ""))
    if w.empty:
        print("❌ 選不出股票: 上個月營收資料不足 (尚未公布或未下載), 請確認 revenue\\ 有上個月檔案後再跑"); return
    ym_need = (d0.year * 100 + d0.month - 1) if d0.month > 1 else (d0.year - 1) * 100 + 12
    n_rev = (Rs.ym == ym_need).sum()
    print(f"上月({ym_need})營收筆數 {n_rev} (正常約 1,700+; 明顯偏少 = 還沒公布完, 名單不完整)")
    # 大盤空頭保護 (PREREG_TW_WEIGHT_REGIME_2026_10_01 G1 通過): 訊號日加權指數 < 200 日均 → 股票 50%、現金 50%
    import yfinance as yf
    tw = yf.download("^TWII", start=str(d_sig.year - 2) + "-01-01", end=str((d_sig + pd.Timedelta(days=1)).date()), progress=False, auto_adjust=False)
    tw.columns = [c[0] for c in tw.columns]; twc = tw.Close.dropna()
    if twc.index[-1].date() != d_sig.date():
        print(f"⚠️⚠️ 加權指數資料最後一天 {twc.index[-1].date()} ≠ 訊號日 {d_sig.date()} → 空頭判斷可能用錯日期, 請確認 (yfinance 偶爾缺最後一天)")
    bear = bool(twc.iloc[-1] < twc.rolling(200).mean().iloc[-1])
    if bear:
        w = w * 0.5
    print(f"加權指數 {twc.iloc[-1]:.0f} vs 200日均 {twc.rolling(200).mean().iloc[-1]:.0f} → {'空頭: 股票 50% / 現金 50%' if bear else '多頭: 股票 100%'}")
    names = {}
    ym = int(d0.strftime("%Y%m")) - 1 if d0.month > 1 else (d0.year - 1) * 100 + 12
    for mk_ in ["sii", "otc"]:
        for k in ["0", "1"]:
            p = os.path.join(BASE, "revenue", f"{ym}_{mk_}_{k}.csv")
            if os.path.exists(p) and os.path.getsize(p) > 100:
                x = pd.read_csv(p, dtype={"code": str}); names.update(dict(zip(x.code, x.name)))
    # 買不起一股者剔除 (以訊號日收盤價、每檔分配金額判斷), 重新均分
    budget = CAPITAL * CASH_USE * float(w.sum())          # 預留現金緩衝 (開盤價可能高於訊號日收盤, 避免交割不足)
    price = S["cl"].loc[d_sig].reindex(w.index)
    for _ in range(5):
        per = budget / len(w); keep = price[w.index] <= per
        if keep.all(): break
        w = w[keep.values]; w = w / w.sum() * (budget / CAPITAL)
    T = pd.DataFrame({"code": w.index, "weight": w.values})
    T["name"] = T.code.map(names)
    T["close_signal"] = S["cl"].loc[d_sig].reindex(T.code).values
    T["close_entry"] = S["cl"].reindex([d0]).iloc[0].reindex(T.code).values if d0 in S["cl"].index else np.nan
    try:
        from disposal_now import current_disposal
        DS = current_disposal(d0.date()); T["disposal"] = T.code.map(lambda c: DS[c][0] if c in DS else "")
        if (T.disposal != "").any():
            print("處置中:", ", ".join(f"{r.code}{r.name}({r.disposal})" for r in T[T.disposal != ""].itertuples()), "→ 第二次/再次處置需預收款券; 買不到就跳過 (回測中性)")
    except Exception as e:
        T["disposal"] = "?"; print("⚠️ 處置名單檢查失敗:", e)
    T["signal_date"] = d_sig.date(); T["entry_date"] = d0.date()
    T["amount"] = (T.weight * CAPITAL).round(0)
    T["shares"] = (T.amount / T.close_signal).fillna(0).astype(int)   # 零股股數 (以訊號日收盤估算, 下單時以當日價調整)
    T.sort_values("weight", ascending=False).to_csv(out, index=False, encoding="utf-8-sig")
    print(f"本期 {d0.date()} 目標持股 {len(T)} 檔 (整合評分, 固定 {N_FIX} 檔, 資金 {CAPITAL:,} 元) → {out}")
    try:
        snapshot(d0, d_sig, ym, T, dict(n=N_FIX, prev_pool=n_src[0] if n_src else None, prev_signal=str(n_src[1].date()) if n_src else None,
                                        pool_now=ns.get("pool"), deferred=bool(deferred), rev_now=n_rev_now, rev_prev=n_rev_prev))
    except Exception as e:
        print("⚠️ 資料快照失敗 (不影響名單):", e)


if __name__ == "__main__":
    main()
