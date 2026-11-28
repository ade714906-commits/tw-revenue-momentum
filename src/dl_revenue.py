# 月營收下載 (MOPS t21sc03 彙總頁) → revenue\YYYYMM_{sii,otc}_{0,1}.csv
# 2026-10-17 改 (原版見 dl_revenue.py.bak_1017): 原本「檔案已存在就跳過」→ 截止日前抓到的半套資料永遠不會更新 (202609 曾只有 1,606/1,980 家)
#   - 最近兩個資料月 (y_end/m_end 與前一個月) 每次都重抓; 新檔家數 ≥ 舊檔才覆蓋 (抓到空頁/半頁不會蓋掉好資料); 更早的月份已存在就跳過
#   - 抓不到 (空頁/連線失敗) 不寫檔 (舊版會寫一個空 csv, 之後就永遠跳過)
#   - 每次下載都記錄每家公司「第一次看到」的時間與營收 → revenue_seen\YYYYMM.csv (不能放 revenue\, load_revenue 會把每個檔都當營收讀)
# 用法: python dl_revenue.py            下載到上個月
#       python dl_revenue.py 202609     下載到 202609
#       from dl_revenue import update; update(2026, 9)
import requests, pandas as pd, io, time, os, sys, datetime as dt
h = {"User-Agent": "Mozilla/5.0"}
BASE = os.environ.get("TW_DATA", os.getcwd())
OUT = os.path.join(BASE, "revenue"); SEEN = os.path.join(BASE, "revenue_seen")
os.makedirs(OUT, exist_ok=True); os.makedirs(SEEN, exist_ok=True)
FILES = [(mk, k) for mk in ["sii", "otc"] for k in ["0", "1"]]
COLS = ["code", "name", "rev", "rev_prev", "rev_ly", "mom", "yoy", "cum", "cum_ly", "cum_yoy", "note"]


def fetch(y, m, mk, k, tries=3):
    """回傳 DataFrame (沒資料 = 空的) 或 None (連線一直失敗)"""
    u = f"https://mopsov.twse.com.tw/nas/t21/{mk}/t21sc03_{y - 1911}_{m}_{k}.html"
    for a in range(tries):
        try:
            r = requests.get(u, headers=h, timeout=60); r.encoding = "big5"
            rows = []
            if r.status_code == 200 and "table" in r.text.lower():
                for t in pd.read_html(io.StringIO(r.text)):
                    if t.shape[1] >= 10 and t.shape[0] > 0:
                        t.columns = COLS[:t.shape[1]] if t.shape[1] <= 11 else list(range(t.shape[1]))
                        rows.append(t)
            D = pd.concat(rows) if rows else pd.DataFrame(columns=COLS)
            if len(D): D = D[D.code.astype(str).str.fullmatch(r"\d{4}")]
            return D
        except Exception:
            time.sleep(10)
    return None


def ncodes(p):
    try:
        return pd.read_csv(p, dtype={"code": str}).code.nunique() if os.path.exists(p) and os.path.getsize(p) > 0 else 0
    except Exception:
        return 0


def record_seen(y, m, mk, k, D, now):
    """每家公司第一次被看到的時間 (= 最晚的公布時間上限) 與當時營收; 之後再看到只更新 last_seen"""
    p = os.path.join(SEEN, f"{y}{m:02d}.csv")
    old = pd.read_csv(p, dtype={"code": str, "file": str}) if os.path.exists(p) else pd.DataFrame(columns=["code", "file", "first_seen", "first_rev", "last_seen", "last_rev"])
    f = f"{mk}_{k}"; ts = now.strftime("%Y-%m-%d %H:%M:%S")
    cur = D[["code", "rev"]].astype({"code": str}).drop_duplicates("code")
    o = old[old.file == f].set_index("code")
    new = cur[~cur.code.isin(o.index)]
    o.loc[o.index.intersection(cur.code), "last_seen"] = ts
    o.loc[o.index.intersection(cur.code), "last_rev"] = cur.set_index("code").rev.reindex(o.index.intersection(cur.code)).values
    add = pd.DataFrame(dict(code=new.code, file=f, first_seen=ts, first_rev=new.rev, last_seen=ts, last_rev=new.rev))
    out = pd.concat([old[old.file != f], o.reset_index(), add], ignore_index=True)
    out.to_csv(p, index=False, encoding="utf-8-sig")
    return len(new)


def save_if_better(y, m, mk, k, D, now=None):
    """新檔家數 ≥ 舊檔才覆蓋; 回傳 (舊家數, 新家數, 是否寫入)"""
    p = os.path.join(OUT, f"{y}{m:02d}_{mk}_{k}.csv")
    old = ncodes(p); new = D.code.nunique() if D is not None and len(D) else 0
    if D is not None and len(D): record_seen(y, m, mk, k, D, now or dt.datetime.now())
    if new == 0 or new < old:
        return old, new, False
    D.to_csv(p, index=False)
    return old, new, True


def update(y_end, m_end, refresh=2, quiet=False):
    """下載到 (y_end, m_end); 最近 refresh 個資料月強制重抓 (家數 ≥ 舊檔才覆蓋); 回傳 {ym: (舊家數, 新家數)}"""
    recent, (yy, mm) = [], (y_end, m_end)
    for _ in range(refresh):
        recent.append((yy, mm)); yy, mm = (yy, mm - 1) if mm > 1 else (yy - 1, 12)
    res, now = {}, dt.datetime.now()
    for y in range(2012, y_end + 1):
        for m in range(1, 13):
            if (y, m) > (y_end, m_end): break
            o_sum = n_sum = 0
            for mk, k in FILES:
                p = os.path.join(OUT, f"{y}{m:02d}_{mk}_{k}.csv")
                if (y, m) not in recent and os.path.exists(p): continue
                D = fetch(y, m, mk, k)
                o, n, w = save_if_better(y, m, mk, k, D, now)
                o_sum += o; n_sum += max(n, o) if not w else n
                if (y, m) in recent and not quiet:
                    print(f"  營收 {y}{m:02d} {mk}_{k}: 舊 {o} 家 → 抓到 {n} 家 {'→ 覆蓋' if w else ('(抓不到, 保留舊檔)' if D is None or n == 0 else '(比舊檔少, 不覆蓋)')}", flush=True)
                time.sleep(1.5)
            if (y, m) in recent: res[y * 100 + m] = (o_sum, n_sum)
    return res


if __name__ == "__main__":
    t = dt.date.today(); y, m = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    if len(sys.argv) > 1 and sys.argv[1].isdigit(): y, m = int(sys.argv[1][:4]), int(sys.argv[1][4:6])
    r = update(y, m)
    print("done", {k: f"{a}→{b}" for k, (a, b) in r.items()})
