# 內部人持股轉讓事前申報 (MOPS t56sb12: q1 上市 report=SY / q2 上櫃 report=OY), 每交易日一檔 insider\YYYYMMDD_{SY,OY}.csv
import os, io, re, time, requests, pandas as pd
BASE = os.environ.get("TW_DATA", os.getcwd()); OUT = os.path.join(BASE, "insider")
days = sorted(f[:8] for f in os.listdir(os.path.join(BASE, "daily_twse")) if f.endswith(".csv"))
H = {"User-Agent": "Mozilla/5.0"}
COLS = ["status", "decl_date", "code", "name", "role", "person", "method", "shares", "daily_max", "transferee",
        "hold_own", "hold_trust", "plan_own", "plan_trust", "after_own", "after_trust", "period", "unfinished"]
for d in days:
    for rep in ["SY", "OY"]:
        fn = os.path.join(OUT, f"{d}_{rep}.csv")
        if os.path.exists(fn): continue
        data = {"encodeURIComponent": 1, "run": "", "step": 2, "year": str(int(d[:4]) - 1911), "month": d[4:6], "day": d[6:], "report": rep, "firstin": "true"}
        for k in range(6):
            try:
                r = requests.post("https://mopsov.twse.com.tw/mops/web/ajax_t56sb12", data=data, headers=H, timeout=60); r.encoding = "utf-8"
                if "總計" in r.text or "無持股轉讓" in r.text: break
                print(d, rep, "unexpected", re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<[^>]+>", " ", r.text, flags=re.S))[:120], flush=True)
            except Exception as e:
                print(d, rep, "err", e, flush=True)
            time.sleep(60 * (k + 1))
        else:
            continue
        rows = []
        if "總計" in r.text:
            for T in pd.read_html(io.StringIO(r.text), flavor="lxml"):
                if T.shape[1] in (17, 18):
                    T.columns = COLS[:T.shape[1]]; rows.append(T)
        X = pd.concat(rows) if rows else pd.DataFrame(columns=COLS)
        X.to_csv(fn, index=False)
        print(d, rep, len(X), flush=True); time.sleep(4)
