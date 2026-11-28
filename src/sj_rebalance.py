# 永豐 Shioaji 換股下單 (主策略) — 讀 paper\targets_YYYYMM.csv, 比對帳戶持股, 列出/送出盤中零股限價單
#
# 金鑰只從環境變數讀 (不要寫進程式): SJ_API_KEY, SJ_SECRET_KEY; 正式下單另需 SJ_CA_PATH, SJ_CA_PASSWD, SJ_PERSON_ID
#   Windows 設定一次 (新開的終端機才生效):  setx SJ_API_KEY "..."   setx SJ_SECRET_KEY "..."
#
# 用法:
#   python sj_rebalance.py                     模擬環境, 只列出清單 (預設)
#   python sj_rebalance.py --send              模擬環境送單 (永豐要求先在模擬環境下單測試, 才開通正式下單)
#   python sj_rebalance.py --live              正式環境, 只列出清單
#   python sj_rebalance.py --live --send       正式環境送單 (會要求輸入 YES 確認)
#   python sj_rebalance.py --status [--live]   查今天委託/成交, 存成 paper\fills_YYYYMMDD.csv
# 選項: --targets 路徑   --capital 金額(覆寫帳戶總資產)   --allow-disposal   --cash-use 0.98
#
# 【2026-10-17 起預設 = 開盤基準版】(回測: 舊版「昨收+3%上限」近三年年化 48% vs 開盤都買得到 64%, 被擋掉的跳空股正是最賺的)
#   9:00 前執行 --send → 確認後程式等到開盤 → 抓整股開盤價 → 股數用開盤價重算 → 先賣後買, 限價 = 開盤價 ±1% (不超過漲跌停)
#   → 9:12 (--early-check, 零股 9:10 首次撮合後) 與 9:30 (--reprice-at) 各一次: 還沒成交的撤單, 依「目標 − (已成交+還掛著)」重算剩餘重掛
#     賣 = 現價 −1%; 買 = min(漲停, 現價 +1%, 開盤價 ×(1+--reprice-cap 0.03)) → 可以追價, 最多追到開盤 +3%
#   → 9:40 買單到此為止 → 13:00 (--final-sell) 還沒賣掉的用現價 −2% (--final-slip, 不低於跌停) 補賣; 賣單沒剩就不等
#   中途中斷 (當機/斷線): python sj_rebalance.py --live --send --resume → 讀今天委託 + 計畫檔 paper\plan_YYYYMMDD.json, 只補剩下的
#   選項: --open-slip 0.01   --open-wait 09:05 (等開盤價最晚到幾點, 沒開出的用參考價)
# 【防違約交割】(2026-10-17 審查後改) 買單只用「已經成交的」賣出款: 開盤先下賣單, 買單先用交割戶現金, 之後每 20 秒看賣單成交多少再補買單
#   (買進最壞金額 = 已成交 + 還掛著的按限價全成交 + 手續費 ≤ (現金 + 已成交賣出淨額) × 99.5%); 賣單鎖跌停/被拒 → 少買, 不會違約
#   未交割款一律當成要付的錢扣掉; 讀不到現金餘額時拒絕正式送單; 9:30 重掛的買進限價不高於原限價; 撤單後用撤單後的成交量算剩餘股數
#   正式送單另有: 名單換股日必須是今天 (--allow-stale 例外) / 今天已送過單 (paper\sent_YYYYMMDD.lock) 或帳戶今天已有委託 → 拒絕重跑 / --legacy 停用
#         --legacy (舊版: 限價 = 昨收 ±--buy-slip/--sell-slip, 預設 3%)   --no-wait (模擬環境測試用: 不等時間, 直接用目前報價)
#
# 【2026-10-21 收緊 (Wei 指示, 依據 validation\slippage_20261019.md: 10/19 加權滑價 +1.07%, 9 檔追價組 +2.45%)】
#   買進初始限價 = 開盤 ×1.005 (--open-slip 0.005); 重掛最多追到開盤 +1% (--reprice-cap 0.01)
#   賣出限價 = 開盤 ×0.995, 重掛/補賣都不低於 開盤 ×0.99 (--sell-floor 0.01); 當天賣不掉的寫 paper\carry_sell.json,
#     隔天  python sj_rebalance.py --live --send --resume  只賣這些 (以隔天開盤價為基準, 同一套限價)
#   13:00 (--final-sell) 還沒成交的買單一律取消、不追, 留現金到下次換股 (log 記「未成交放棄」)
#   換股日開盤鎖漲停的買單: 跳過、留現金, 事後不補買 (= 回測規則)
#   --late: 換股日之後才執行 → 跳過「最近收盤 ≥ 換股日開盤 ×1.05」(--late-jump) 與「換股日開盤鎖漲停」的股票, 其餘照買
#   送單前印出「跳過清單 + 原因」再要求輸入 YES; 每次換股結束把加權滑價 (vs 整股開盤) 寫進 paper\slippage_log.csv
#   --dry-run [--date YYYY-MM-DD] [--late]: 不下單, 用該日 1 分 K 重現開盤價/漲停/延後漲幅, 印出會跳過哪些股票
#
# 【2026-10-22 依回測改回「買得到/賣得掉優先」(validation\fillsim_*.py, PROGRESS.md 10-22; 2020-26 每筆換股用 1 分 K 重演)】
#   追價上限 +1%·9:30 截止 年化 50.5% (9% 買不到) vs 追到 +5%·13:00 57.3% (0.4%); 被擋的是強股 (9:10>開盤+1% 該期 +7.3% vs +5.2%)
#   賣出: 下限 −1%+隔天續賣 55.6% (7.8% 拖到隔天) vs 9:10 一定賣掉 56.0% → 賣出不設緊下限
#   --late 跳過已漲 ≥5%: 延後 1 日 12 年 −4.6pp/年 (換股日開盤鎖漲停也跳過 −1.6pp) → 預設不跳過
#   買進: 開盤 ×1.005 起 → 9:20 起每 15 分 (--chase-every) 用零股賣一價重掛, 上限 min(漲停, 開盤 ×1.05) (--reprice-cap 0.05) → 13:00 (--o3-end) 才放棄
#   賣出: 開盤 ×0.97 起 (--sell-open-slip 0.03, 不低於跌停; 零股簿子薄時不會被殺到太低), 重掛 現價 −0.5% 不低於開盤 ×0.97 (--sell-floor 0.03)
#         13:00 還沒賣完 → 用跌停價掛 (集合競價成交價 = 撮合價) 確保賣掉; 仍賣不掉 (鎖跌停) 才寫 carry_sell.json 隔天續賣
#   --late: 只跳過「執行當天」開盤鎖漲停的 (同平常); 要舊規則才加 --late-jump 0.05
# 規則 (2026-10-06/07 回測): 換股日開盤附近以盤中零股進場; 先賣後買; 處置中(第二次/再次)的買單預設跳過 (回測顯示跳過不傷績效)
# 盤中零股是定期集合競價撮合, 成交價 = 撮合價 (不是你的限價), 所以限價放寬只是確保成交
import os, sys, glob, math, time, json, csv, datetime as dt
for _s in (sys.stdout, sys.stderr): _s.reconfigure(encoding="utf-8", errors="replace")   # cp950 終端印 ⚠️ 會當掉 (2026-10-08)
import pandas as pd
BASE = os.environ.get("TW_DATA", os.getcwd()); PAPER = os.path.join(BASE, "paper")
A = sys.argv
def opt(name, default=None, cast=str):
    return cast(A[A.index(name) + 1]) if name in A and A.index(name) + 1 < len(A) else default
LIVE, SEND = "--live" in A, "--send" in A
BUY_SLIP, SELL_SLIP = opt("--buy-slip", 0.03, float), opt("--sell-slip", 0.03, float)
LEGACY, NO_WAIT = "--legacy" in A, "--no-wait" in A
OPEN_SLIP, REPRICE_AT, OPEN_WAIT = opt("--open-slip", 0.005, float), opt("--reprice-at", "09:30"), opt("--open-wait", "09:05")   # 買進初始 開盤 ×1.005; 重掛賣單 現價 −0.5%
SELL_OPEN_SLIP = opt("--sell-open-slip", 0.03, float)   # 10-22: 賣出初始限價 開盤 ×0.97 (不低於跌停)
CASH_USE = opt("--cash-use", 0.98, float)          # 只投入 98%, 留現金吸收價差與手續費 (開盤價可能高於昨收)
REPRICE_CAP = opt("--reprice-cap", 0.05, float)    # 重掛買單最多追到 開盤價 ×(1+此值), 不超過漲停 (10-21: 0.03 → 0.01; 10-22 回測後 → 0.05)
SELL_FLOOR = opt("--sell-floor", 0.03, float)      # 重掛賣出限價不低於 開盤價 ×(1−此值); 13:00 補賣改掛跌停 (10-22: 0.01 → 0.03)
LATE, LATE_JUMP = "--late" in A, opt("--late-jump", None, float)   # 換股日之後才執行; 10-22: 預設不跳過已上漲的 (回測 −4.6pp), 要舊規則加 --late-jump 0.05
DRY = "--dry-run" in A
def carry_path(): return os.path.join(PAPER, "carry_sell.json")   # 當天沒賣完的 {date, keep: {代號: 賣完後應剩股數}, left}
EARLY_CHECK, FINAL_SELL = opt("--early-check", "09:12"), opt("--final-sell", "13:00")   # 零股 9:10 首次撮合後的早期重掛 / 收盤前補賣
FINAL_SLIP = opt("--final-slip", 0.02, float)      # (10-22 起 13:00 補賣直接掛跌停, 此值只剩續跑用)
RESUME = "--resume" in A
# 2026-10-20 第 3 輪審查 O3 (預設): 9:10 首撮只用開盤 +OPEN_SLIP 限價、不追價; 沒成交的在 O3_AT 撤單, 用「零股賣一價」重掛一次
#   (上限 min(漲停, 開盤×(1+REPRICE_CAP))), 買單到 O3_END 為止. 依據: 10-19 9:12 追價 9 檔多付 +1.7~2.9%; 盤中零股 2024-12 起 5 秒撮合 → 首撮後簿子會補回
#   --odd-mode chase = 舊版 (9:12 早期重掛 + 9:30 重掛, 現價 +1% 追到開盤 +3%)
ODD_MODE = opt("--odd-mode", "o3")
O3_AT, O3_END = opt("--o3-at", "09:20"), opt("--o3-end", "13:00")   # 10-22: 買單截止 9:30 → 13:00
CHASE_EVERY = opt("--chase-every", 15, int)        # 10-22: O3_AT 之後每幾分鐘用零股賣一價重掛一次 (到 O3_END 前 5 分)
if ODD_MODE not in ("o3", "chase"): sys.exit(f"❌ --odd-mode 只能是 o3 或 chase (收到 {ODD_MODE})")


def tick(p):
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1.0 if p < 1000 else 5.0


def round_tick(p, up):
    t = tick(p); n = p / t
    return round((math.ceil(n - 1e-9) if up else math.floor(n + 1e-9)) * t, 2)


def login():
    import shioaji as sj
    k, s = os.environ.get("SJ_API_KEY"), os.environ.get("SJ_SECRET_KEY")
    if not k or not s:
        sys.exit("❌ 找不到環境變數 SJ_API_KEY / SJ_SECRET_KEY (setx 設定後要開新的終端機)")
    api = sj.Shioaji(simulation=not (LIVE or DRY))                  # --dry-run 用正式環境的歷史 K 線 (唯讀, 不啟用憑證)
    api.login(api_key=k, secret_key=s)
    if LIVE and SEND:
        cp, cw, pid = os.environ.get("SJ_CA_PATH"), os.environ.get("SJ_CA_PASSWD"), os.environ.get("SJ_PERSON_ID")
        if not (cp and cw and pid):
            sys.exit("❌ 正式下單需要 SJ_CA_PATH / SJ_CA_PASSWD / SJ_PERSON_ID")
        api.activate_ca(ca_path=cp, ca_passwd=cw, person_id=pid)
    print(f"已登入 {'【正式】' if LIVE else '【正式·唯讀 dry-run】' if DRY else '【模擬】'} 證券帳戶 {api.stock_account.account_id if api.stock_account else '?'}")
    return api, sj


def status(api, sj):
    api.update_status(api.stock_account)
    rows = []
    for t in api.list_trades():
        o, s_, c = t.order, t.status, t.contract
        k = k_of(o.order_lot, sj)
        for d in (s_.deals or []):
            q_ = int(d.quantity); q_ = q_ * k if k == 1000 and q_ <= int(o.quantity) else q_   # 整張成交回報單位是張 → 換成股
            rows.append(dict(date=str(dt.date.today()), mkt="台股", code=c.code, name=getattr(c, "name", ""), side="買進" if str(o.action).endswith("Buy") else "賣出",
                             shares=q_, price=d.price, order_price=o.price, lot=str(o.order_lot), status=str(s_.status), ts=str(d.ts)))
        if not s_.deals:
            rows.append(dict(date=str(dt.date.today()), mkt="台股", code=c.code, name=getattr(c, "name", ""), side="買進" if str(o.action).endswith("Buy") else "賣出",
                             shares=0, price=None, order_price=o.price, lot=str(o.order_lot), status=str(s_.status), ts=""))
    F = pd.DataFrame(rows)
    if F.empty:
        print("今天沒有委託"); return
    out = os.path.join(PAPER, f"fills_{dt.date.today():%Y%m%d}{'' if LIVE else '_sim'}.csv"); F.to_csv(out, index=False, encoding="utf-8-sig")
    print(F.to_string(index=False)); print("→", out)


def wait_until(hhmm):
    if NO_WAIT: return
    t = dt.datetime.combine(dt.date.today(), dt.time.fromisoformat(hhmm))
    if dt.datetime.now() < t: print(f"等到 {hhmm} ...", flush=True)
    while dt.datetime.now() < t:
        mon_status(refresh=True)                                    # 盯盤快照 (每 60 秒; 開盤前 MON 還沒設定 → 不做事)
        time.sleep(max(0.5, min(20, (t - dt.datetime.now()).total_seconds())))


# ── 盯盤檔 (2026-10-19): 委託即時 log / 狀態快照 / 警示; 只讀狀態, 寫檔失敗只印警告, 不影響下單 ──
MON = {}                # 開盤下單前由 mon_start 設定: api, sj, con, P, live, cash, log_path, phase, last
LOG_COLS = ["time", "step", "code", "side", "qty", "unit", "limit", "status"]
PHASE = {"開盤": "開盤", "早期重掛": "早期重掛", "重掛": "9:30 重掛", "收盤前補賣": "補賣", "續跑": "續跑"}


def mon_file(kind):
    return os.path.join(PAPER, f"{kind}_{dt.date.today():%Y%m%d}{'' if LIVE else '_sim'}.{'txt' if kind == 'alerts' else 'csv'}")


def alert(msg):
    try:
        with open(mon_file("alerts"), "a", encoding="utf-8") as fh:
            fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n"); fh.flush()
    except Exception as e:
        print(f"⚠️ 寫警示檔失敗 (不影響下單): {e}")


def mon_start(api, sj, con, P, st, cash, phase, fresh):
    try:
        MON.update(api=api, sj=sj, con=con, P=P, live=st["live"], cash=float(cash), phase=phase, last=None,
                   log_path=st["out"].replace(".csv", "_log.csv"))
        if fresh or not os.path.exists(MON["log_path"]):
            with open(MON["log_path"], "w", encoding="utf-8-sig", newline="") as fh:
                csv.writer(fh).writerow(LOG_COLS); fh.flush()
        mon_status(force=True)
    except Exception as e:
        print(f"⚠️ 盯盤檔初始化失敗 (不影響下單): {e}")


def mon_append(rec):
    if not MON.get("log_path"): return
    try:
        with open(MON["log_path"], "a", encoding="utf-8", newline="") as fh:
            csv.writer(fh).writerow([rec.get(k, "") for k in LOG_COLS]); fh.flush()
    except Exception as e:
        print(f"⚠️ 寫即時委託紀錄失敗 (不影響下單): {e}")


def mon_phase(tag):
    if MON: MON["phase"] = PHASE.get(tag, tag); mon_status(force=True)


def mon_status(force=False, refresh=False):
    """整份覆蓋 live_status: 第一行摘要, 之後每檔一行; force=每次 fund_buys 檢查/換階段, 否則 60 秒一次 (refresh=先更新委託狀態)"""
    if not MON: return
    try:
        now = dt.datetime.now()
        if not force and MON["last"] is not None and (now - MON["last"]).total_seconds() < 60: return
        MON["last"] = now
        sj, P, live = MON["sj"], MON["P"], MON["live"]
        if refresh: safe_update(MON["api"])
        sold, commit = book(live, sj)
        rows = []
        for side, tgt in (("賣出", P["sell"]), ("買進", P["buy"])):
            for c, q_t in tgt.items():
                mine = [(t, lot) for c_, s_, t, lot in live if c_ == c and s_ == side]
                f_q = f_amt = open_sh = 0
                for t, lot in mine:
                    q, amt = filled(t, lot, sj); f_q += q; f_amt += amt
                    if not is_done(t, sj): open_sh += max(0, int(t.order.quantity) * k_of(lot, sj) - q)
                unk = sum(int(x["qty"]) * k_of(x["lot"], sj) for x in UNTRACKED if x["code"] == c and x["side"] == side)
                lim = next((float(t.order.price) for t, lot in reversed(mine) if not is_done(t, sj)), float(mine[-1][0].order.price) if mine else "")
                state = ("全部成交" if f_q >= q_t else "掛單中" if open_sh else "部分成交(未掛)" if f_q else "已撤/未成交" if mine else "未下單") + (f" 下單出錯待確認{unk}股" if unk else "")
                rows.append([c, getattr(MON["con"].get(c), "name", ""), side, int(q_t), int(f_q), int(open_sh), round(f_amt / f_q, 2) if f_q else "", lim, state, f"{now:%H:%M:%S}"])
        room = (MON["cash"] + sold) * 0.995 - commit
        path = mon_file("live_status"); tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow([f"# 階段={MON['phase']}", f"起始現金={MON['cash']:.0f}", f"可用現金={room:.0f}", f"已成交賣出={sold:.0f}", f"已掛買單最壞={commit:.0f}", f"更新={now:%H:%M:%S}"])
            w.writerow(["代號", "名稱", "方向", "目標股數", "已成交股數", "掛著股數", "成交均價", "委託限價", "狀態", "更新時間"])
            w.writerows(rows)
        try: os.replace(tmp, path)
        except OSError:                                             # 雲端/編輯器正開著檔 (Windows 不能覆蓋) → 直接寫
            with open(path, "w", encoding="utf-8-sig", newline="") as fh, open(tmp, encoding="utf-8-sig") as src: fh.write(src.read())
    except Exception as e:
        print(f"⚠️ 寫狀態快照失敗 (不影響下單): {e}")


def snapshots(api, con, codes):
    out = {}
    cs = [con[c] for c in codes if c in con]
    for i in range(0, len(cs), 100):
        for x in api.snapshots(cs[i:i + 100]):
            out[x.code] = x
    return out


def traded_today(x):
    try:
        ok_day = NO_WAIT or dt.datetime.utcfromtimestamp(x.ts / 1e9).date() == dt.date.today()   # snapshot ts = 台灣牆鐘時間當 UTC 編碼 (實測 14:30 收盤)
        return ok_day and float(x.open or 0) > 0 and float(x.total_volume or 0) > 0
    except Exception:
        return False


def place(api, sj, con, c, side, qty, limit, log, tag):
    """整張用一般盤, 零頭用盤中零股; 回傳 [(trade, lot)]"""
    out = []
    lots, odd = divmod(int(qty), 1000)
    for lot, q in [(sj.constant.StockOrderLot.Common, lots), (sj.constant.StockOrderLot.IntradayOdd, odd)]:
        if q <= 0: continue
        o = api.Order(price=limit, quantity=q, action=sj.constant.Action.Buy if side == "買進" else sj.constant.Action.Sell,
                      price_type=sj.constant.StockPriceType.LMT, order_type=sj.constant.OrderType.ROD, order_lot=lot, account=api.stock_account)
        unit = "張" if lot == sj.constant.StockOrderLot.Common else "股"
        try:
            t = api.place_order(con[c], o)
            if t is None: raise RuntimeError("place_order 回傳 None")
            out.append((t, lot))
            print(f"{tag} {side} {c} {getattr(con[c], 'name', '')} {q}{unit} @{limit} → {t.status.status}")
            log.append(dict(time=dt.datetime.now().strftime("%H:%M:%S"), step=tag, code=c, side=side, qty=q, unit=unit, limit=limit, status=str(t.status.status)))
            mon_append(log[-1])
        except Exception as e:
            # 逾時/斷線時委託可能其實已送到交易所 → 買單先當成「已掛」記最壞金額, 之後在委託清單裡找到就換成真的 (adopt)
            UNTRACKED.append(dict(code=c, side=side, lot=lot, qty=q, price=float(limit)))
            print(f"❌ {tag} {c} 下單失敗: {e} (若其實有送出, 會在委託清單出現後自動納入追蹤)")
            log.append(dict(time=dt.datetime.now().strftime("%H:%M:%S"), step=tag, code=c, side=side, qty=q, unit=unit, limit=limit, status=f"失敗 {e}"))
            mon_append(log[-1]); alert(f"下單失敗 {tag} {side} {c} {q}{unit} @{limit}: {e}")
    return out


UNTRACKED = []          # 下單時拋例外的委託 (不確定有沒有送出); 買單的最壞金額照算


def safe_update(api):
    """update_status 失敗 (斷線) 不讓程式死掉; 狀態沒更新時算出的可用金額只會偏少 (已成交賣出沒算到/已撤買單仍算掛著)"""
    try:
        api.update_status(api.stock_account); return True
    except Exception as e:
        print(f"⚠️ 更新委託狀態失敗 (沿用上次狀態, 偏保守): {e}"); return False


def adopt(api, sj, live, pre):
    """委託清單中不在 live、也不是開始前就有的 → 是我們下單時拋例外但其實送出的 → 納入追蹤, 並抵銷對應的 UNTRACKED"""
    try:
        mine = {id(t) for _, _, t, _ in live}
        for t in api.list_trades():
            if id(t) in mine or id(t) in pre: continue
            side = "買進" if str(t.order.action).endswith("Buy") else "賣出"
            live.append((t.contract.code, side, t, t.order.order_lot)); mine.add(id(t))
            for u in UNTRACKED:
                if u["code"] == t.contract.code and u["side"] == side and u["lot"] == t.order.order_lot and int(u["qty"]) == int(t.order.quantity):
                    UNTRACKED.remove(u); break
            print(f"  納入追蹤: {side} {t.contract.code} {t.order.quantity} ({t.status.status})")
    except Exception as e:
        print(f"⚠️ 讀委託清單失敗: {e}")


FEE, TAX = 0.001425, 0.003


def k_of(lot, sj):
    return 1000 if lot == sj.constant.StockOrderLot.Common else 1     # 整張委託/成交的數量單位是張


def is_done(t, sj):
    return t.status.status in (sj.constant.Status.Filled, sj.constant.Status.Cancelled, sj.constant.Status.Failed)


def filled(t, lot, sj):
    """回傳 (成交股數, 成交金額); 只有 deal_quantity 沒有逐筆成交 (或狀態已 Filled 但數量還沒回來) 時用委託價補 = 保守"""
    k, oq = k_of(lot, sj), int(t.order.quantity)
    def u(x):                                   # 整張: 數量照理是張 (模擬實測 order_quantity/cancel_quantity=張); 若回傳的是股 (>委託張數) 也能正確換算
        x = int(x or 0)
        return x // 1000 if k == 1000 and x > oq else x
    deals = t.status.deals or []
    q = sum(u(d.quantity) for d in deals); amt = sum(u(d.quantity) * float(d.price) for d in deals)
    dq = u(t.status.deal_quantity)
    if t.status.status == sj.constant.Status.Filled: dq = max(dq, oq)
    if dq > q: amt += (dq - q) * float(t.order.price); q = dq
    if q > oq: amt *= oq / q; q = oq           # 成交量不可能超過委託量 (防單位/重複回報錯誤把賣出款灌大)
    return q * k, amt * k


def book(live, sj):
    """(賣出已成交淨額, 買進最壞金額): 賣出只算真的成交的; 買進 = 已成交按成交價 + 還掛著的按限價全成交"""
    sold = commit = 0.0
    for c, side, t, lot in live:
        q, amt = filled(t, lot, sj)
        open_sh = 0 if is_done(t, sj) else max(0, int(t.order.quantity) * k_of(lot, sj) - q)
        if side == "賣出": sold += amt * (1 - FEE - TAX)
        else: commit += (amt + open_sh * float(t.order.price)) * (1 + FEE)
    commit += sum(x["qty"] * k_of(x["lot"], sj) * x["price"] for x in UNTRACKED if x["side"] == "買進") * (1 + FEE)
    return sold, commit


def fund_buys(api, sj, con, need, lim, live, cash, log, tag, until, pre=frozenset()):
    """有錢才買 (防違約交割核心): 可用 = (交割戶現金 + 已成交的賣出淨額) × 99.5% − 已掛買單最壞金額
    每 20 秒檢查一次, 錢夠就照比例補買單; 賣單沒成交 (鎖跌停/被拒/價格跑掉) 的錢絕對不拿來買"""
    while True:
        safe_update(api); adopt(api, sj, live, pre)
        pending = any(s == "賣出" and not is_done(t, sj) for _, s, t, _ in live)   # 先看狀態再算錢: 之後才成交的只會讓錢變多
        final = not pending or NO_WAIT or dt.datetime.now() >= until
        sold, commit = book(live, sj)
        room = (cash + sold) * 0.995 - commit
        mon_status(force=True)
        rem = {c: q for c, q in need.items() if q > 0}
        tot = sum(q * lim[c] * (1 + FEE) for c, q in rem.items())
        if rem and room > 0 and (final or room >= tot or room >= max(0.1 * tot, 2000)):   # 避免每 20 秒拆一堆小單
            f_ = min(1.0, room / tot)
            print(f"  {dt.datetime.now():%H:%M:%S} 可用 {room:,.0f} (現金 {cash:,.0f} + 已成交賣出 {sold:,.0f} − 已掛買單 {commit:,.0f}) → 買單補到剩餘的 {f_:.0%}", flush=True)
            for c, q in rem.items():
                n = q if f_ >= 1 else int(q * f_)
                if n <= 0: continue
                live += [(c, "買進", t, lot) for t, lot in place(api, sj, con, c, "買進", n, lim[c], log, tag)]
                need[c] -= n                                              # 下單失敗也扣掉, 不重試 (避免重複下單)
        if final or not any(q > 0 for q in need.values()):
            if any(q > 0 for q in need.values()):
                print(f"  {tag}: 還有 {sum(1 for q in need.values() if q > 0)} 檔買不足 (錢要等賣單成交), 先停")
            return
        time.sleep(20)


def cash_guard(O, cash, FEE=0.001425, TAX=0.003):
    """防違約交割: 買進最壞金額 (限價全成交 + 手續費) ≤ (現金 + 賣出款×95%) × 99.5%, 否則等比例縮減買進股數"""
    b = (O.side == "買進") & ~O.skip
    sells = float((O[O.side == "賣出"].qty * O[O.side == "賣出"].limit).sum() * (1 - FEE - TAX))
    avail = (cash + sells * 0.95) * 0.995
    worst = float((O[b].qty * O[b].limit).sum() * (1 + FEE))
    print(f"\n防違約交割: 可用 {avail:,.0f} (現金 {cash:,.0f} + 賣出款×95% {sells * 0.95:,.0f}, 再×99.5%) vs 買進最壞金額 {worst:,.0f} (限價全成交 + 手續費)")
    if worst > avail and worst > 0:
        f_ = avail / worst
        O.loc[b, "qty"] = (O.loc[b, "qty"] * f_).astype(int)
        O.loc[b & (O.qty <= 0), "skip"] = True
        print(f"⚠️ 錢不夠付最壞情況 → 買進股數全部縮成 {f_:.1%} (縮後最壞金額 {float((O[b].qty * O[b].limit).sum() * (1 + FEE)):,.0f})")
    else:
        print("✅ 現金足夠, 不會違約交割")
    return O


def open_prices(api, con, codes):
    """等每檔都有開盤價 (整股第一筆成交), 最晚到 OPEN_WAIT → {代號: 開盤價}"""
    wait_until("09:00:15")
    deadline = dt.datetime.combine(dt.date.today(), dt.time.fromisoformat(OPEN_WAIT))
    n_need = len([c for c in codes if c in con])
    while True:
        S = snapshots(api, con, codes); op = {c: float(S[c].open) for c in codes if c in S and traded_today(S[c])}
        if len(op) == n_need or NO_WAIT or dt.datetime.now() >= deadline: return op
        print(f"  已開出 {len(op)}/{n_need} 檔, 15 秒後再查", flush=True); time.sleep(15)


def skip_reason(side, c, dsp, base, lu, opened, LS):
    """買進跳過原因 (空字串 = 不跳過): 延後執行漲幅過大/換股日鎖漲停 (LS) → 處置中 → 今天開盤鎖漲停"""
    if side != "買進": return ""
    if c in LS: return LS[c]
    if dsp and ("第一次" not in dsp) and "--allow-disposal" not in A: return "跳過: 處置中需預收款券"
    if opened and base >= lu: return "跳過: 開盤鎖漲停 (同回測, 留現金到下次換股, 不補買)"
    return ""


def print_skips(rows, when):
    """C3: 送單前印出跳過清單 + 原因"""
    sk = [r for r in rows if r.get("note", "").startswith("跳過")]
    print(f"\n【跳過清單 {when}】" + ("無" if not sk else f"{len(sk)} 檔"))
    for r in sk: print(f"  {r['code']} {r.get('name', '')}: {r['note']}")
    return sk


def open_anchor(api, sj, con, codes, pos, W, cap, DS, cash, LS=None):
    """開盤基準版: 等開盤 → 開盤價 ±OPEN_SLIP 限價 → 未成交者撤單重掛 (追價上限 開盤 +REPRICE_CAP) → 13:00 未成交買單放棄
    LS = 送單前就確定要跳過的買進 {代號: 原因} (--late)"""
    LS = LS or {}
    op = open_prices(api, con, codes); n_need = len([c for c in codes if c in con])
    rows = []
    for c in codes:
        if c not in con: continue
        base = op.get(c) or float(con[c].reference)                # 沒開出 (可能停牌/暫停) → 參考價
        lu, ld = float(con[c].limit_up), float(con[c].limit_down)
        cur, want = pos.get(c, 0), int(W.get(c, 0) * cap * CASH_USE // base)
        dq = want - cur
        if dq == 0: continue
        side = "賣出" if dq < 0 else "買進"
        lim = min(lu, round_tick(base * (1 + OPEN_SLIP), True)) if side == "買進" else max(ld, round_tick(base * (1 - SELL_OPEN_SLIP), True))
        why = skip_reason(side, c, DS.get(c, ("",))[0], base, lu, c in op, LS)
        note = why or ("開盤鎖跌停, 掛跌停排隊" if side == "賣出" and base <= ld else "沒有開盤價, 用參考價" if c not in op else "")
        rows.append(dict(code=c, name=getattr(con[c], "name", ""), side=side, cur=cur, target=want, qty=abs(dq), open=op.get(c), limit=lim, skip=bool(why), note=note))
    print_skips(rows, f"開盤 {dt.datetime.now():%H:%M:%S}")
    return place_plan(api, sj, con, rows, op, n_need, cash)


def place_plan(api, sj, con, rows, op, n_need, cash):
    """開盤後: 計畫檔 (續跑用) → 先下賣單 → run_schedule (買單由 fund_buys 依已成交賣出款補下)"""
    O = pd.DataFrame(rows)
    if O.empty:
        print("持股已等於目標, 不需下單"); return
    O = O.sort_values(["side", "qty"], ascending=[False, False])     # 賣出在前 (「賣出」排序在「買進」之後, 所以 descending)
    O = cash_guard(O, cash)                                          # 計畫層上限; 真正把關在 fund_buys (只用已成交的賣出款)
    print(f"\n開盤基準 ({dt.datetime.now():%H:%M:%S}) 開出 {len(op)}/{n_need} 檔:"); print(O.drop(columns=["skip"]).to_string(index=False))
    out = os.path.join(PAPER, f"orders_{dt.date.today():%Y%m%d}{'' if LIVE else '_sim'}.csv")
    O.to_csv(out, index=False, encoding="utf-8-sig")
    P = dict(date=str(dt.date.today()), cash=float(cash),            # 當天計畫 (續跑用): 目標賣/買股數 + 開盤價 + 起始現金
             sell={r.code: int(r.qty) for r in O.itertuples() if r.side == "賣出"},
             buy={r.code: int(r.qty) for r in O.itertuples() if r.side == "買進" and not r.skip and int(r.qty) > 0},
             open={c: float(op.get(c) or con[c].reference) for c in O.code},
             keep={r.code: int(r.target) for r in O.itertuples() if r.side == "賣出"})   # 賣完後應剩的股數 (隔天續賣用)
    with open(plan_path(), "w", encoding="utf-8") as fh: json.dump(P, fh, ensure_ascii=False, indent=1)
    safe_update(api)
    st = dict(live=[], log=[], out=out, pre=frozenset(id(t) for t in api.list_trades()),   # 開始前就存在的委託 (正式環境已保證沒有; 模擬環境可能有舊測試單)
              need=dict(P["buy"]), lim={r.code: float(r.limit) for r in O.itertuples() if r.code in P["buy"]})
    mon_start(api, sj, con, P, st, cash, "開盤", fresh=True)
    for r in O.itertuples():                                          # 先賣
        if r.side == "賣出": st["live"] += [(r.code, r.side, t, lot) for t, lot in place(api, sj, con, r.code, r.side, r.qty, r.limit, st["log"], "開盤")]
    return run_schedule(api, sj, con, P, st, cash)


def plan_path():
    return os.path.join(PAPER, f"plan_{dt.date.today():%Y%m%d}{'' if LIVE else '_sim'}.json")


def before(t):
    """還沒到 t (--no-wait 測試模式: 一律當作還沒到, 每一步都跑)"""
    return NO_WAIT or dt.datetime.now() < t


def at(hhmm):
    return dt.datetime.combine(dt.date.today(), dt.time.fromisoformat(hhmm))


def buy_limit(c, px, P, con):
    """重掛買進限價 = min(漲停, 現價+OPEN_SLIP, 開盤價×(1+REPRICE_CAP)): 可以追價, 但最多追到開盤 +REPRICE_CAP
    (提高限價不會違約: fund_buys 用限價算最壞金額, 錢不夠就少下)"""
    return min(float(con[c].limit_up), round_tick(px * (1 + OPEN_SLIP), True), round_tick(P["open"][c] * (1 + REPRICE_CAP), False))


def sell_limit(c, px, slip, P, con):
    """重掛的賣出限價 = max(跌停, 現價×(1−slip), 開盤×(1−SELL_FLOOR)): 盤中不殺到開盤 −3% 以下; 13:00 補賣另外直接掛跌停 (reprice_round final)"""
    return max(float(con[c].limit_down), round_tick(px * (1 - slip), False), round_tick(P["open"][c] * (1 - SELL_FLOOR), True))


def odd_ask(codes):
    """盤中零股 賣一價 (證交所 MIS getOddInfo, 欄位 a = 賣價 '_' 分隔); 抓不到的代號不回傳 → 呼叫端退回 buy_limit"""
    import requests
    out, chans = {}, [f"{m}_{c}.tw" for c in codes for m in ("tse", "otc")]
    for i in range(0, len(chans), 40):
        u = f"https://mis.twse.com.tw/stock/api/getOddInfo.jsp?ex_ch={'|'.join(chans[i:i + 40])}&json=1&delay=0"
        for _ in range(3):
            try:
                for r in requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=10).json().get("msgArray", []):
                    a = str(r.get("a") or "").split("_")[0]
                    try:
                        if r.get("c") and float(a) > 0: out[r["c"]] = float(a)
                    except ValueError:
                        pass                                              # "-" = 沒有賣單
                break
            except Exception:
                time.sleep(1)
    return out


def o3_limit(c, ask, px, P, con):
    """O3 重掛買進限價 = 零股賣一價, 但不超過 min(漲停, 開盤×(1+REPRICE_CAP)); 沒有賣一價 → 退回 buy_limit (現價 +OPEN_SLIP)"""
    if c not in ask: return buy_limit(c, px, P, con)
    return min(float(con[c].limit_up), round_tick(ask[c], True), round_tick(P["open"][c] * (1 + REPRICE_CAP), False))


def buy_end():
    """買單截止時間: O3 = O3_END; 舊版 = REPRICE_AT + 10 分"""
    return at(O3_END) if ODD_MODE == "o3" else at(REPRICE_AT) + dt.timedelta(minutes=10)


def placed(live, sj, side):
    """各代號 已成交 + 還掛著 的股數 (含下單出錯、不確定有沒有送出的) → 剩餘 = 目標 − 這個, 重掛/補賣/續跑都不會重複下單"""
    out = {}
    for c, s, t, lot in live:
        if s != side: continue
        q = filled(t, lot, sj)[0] if is_done(t, sj) else max(filled(t, lot, sj)[0], int(t.order.quantity) * k_of(lot, sj))
        out[c] = out.get(c, 0) + q
    for x in UNTRACKED:
        if x["side"] == side: out[x["code"]] = out.get(x["code"], 0) + int(x["qty"]) * k_of(x["lot"], sj)
    return out


def reprice_round(api, sj, con, P, st, tag, sell_slip, buys=True, final=False):
    """撤掉還沒成交的單 → 等撤單確認 → 每檔剩餘 = 目標 − (已成交 + 還掛著) → 賣單用現價 −sell_slip 重掛; 買單併入 need, 由 fund_buys 依可用現金下"""
    live = st["live"]
    mon_phase(tag)
    safe_update(api); adopt(api, sj, live, st["pre"])
    cxl =[x for x in live if not is_done(x[2], sj) and (buys or x[1] == "賣出")]
    for c, side, t, lot in cxl:
        try:
            api.cancel_order(t)
        except Exception as e:
            print(f"⚠️ {c} 撤單失敗 (可能剛好成交): {e}")
            alert(f"撤單失敗 {tag} {side} {c}: {e}")
    for _ in range(5):                                                # 撤單瞬間可能剛好成交 → 剩餘要用撤單「後」的成交量算; 沒確認的仍算掛著 (不會重複下)
        if not cxl: break
        time.sleep(3); safe_update(api)
        if all(is_done(t, sj) for _, _, t, _ in cxl): break
    for c, side, t, lot in cxl:
        if not is_done(t, sj): print(f"⚠️ {c} {side} 撤單未確認 ({t.status.status}) → 仍當成掛著, 這部分不重掛")
    sold = placed(live, sj, "賣出")
    s_left = {c: q - sold.get(c, 0) for c, q in P["sell"].items() if q - sold.get(c, 0) > 0}
    if buys:
        got = placed(live, sj, "買進")
        st["need"] = {c: q - got.get(c, 0) for c, q in P["buy"].items() if q - got.get(c, 0) > 0}
    codes = sorted(set(s_left) | (set(st["need"]) if buys else set()))
    print(f"\n{dt.datetime.now():%H:%M:%S} {tag}: 撤單 {len(cxl)} 筆; 還要賣 {len(s_left)} 檔" + (f", 還要買 {len(st['need'])} 檔" if buys else ""))
    if not codes: return
    S = snapshots(api, con, codes)
    px = {c: (float(S[c].close) if c in S and float(S[c].close or 0) > 0 else float(con[c].reference)) for c in codes}
    for c, q in s_left.items():
        lim_s = float(con[c].limit_down) if final else sell_limit(c, px[c], sell_slip, P, con)   # 13:00: 掛跌停確保賣掉 (成交價 = 撮合價)
        live += [(c, "賣出", t, lot) for t, lot in place(api, sj, con, c, "賣出", q, lim_s, st["log"], tag)]
    if buys:
        ask = odd_ask(sorted(st["need"])) if ODD_MODE == "o3" and st["need"] else {}
        for c in st["need"]:
            st["lim"][c] = o3_limit(c, ask, px[c], P, con) if ODD_MODE == "o3" else buy_limit(c, px[c], P, con)
        if ODD_MODE == "o3" and st["need"]:
            print(f"  O3 零股賣一價重掛: 抓到賣一 {len(ask)}/{len(st['need'])} 檔; 限價 " + ", ".join(f"{c}@{st['lim'][c]}" for c in st["need"]))


def run_schedule(api, sj, con, P, st, cash):
    """開盤後的時程 (新跑/續跑共用; 續跑時已經過的檢查點跳過):
    買到 EARLY_CHECK → 早期重掛 → 買到 REPRICE_AT → 重掛 → 買到 REPRICE_AT+10分 (買單到此為止) → FINAL_SELL 補賣還沒賣掉的"""
    t_buy_end = buy_end()
    stops = [(at(O3_AT), "賣一重掛")] if ODD_MODE == "o3" else [(at(EARLY_CHECK), "早期重掛"), (at(REPRICE_AT), "重掛")]
    if ODD_MODE == "o3" and CHASE_EVERY > 0:                          # 10-22: 買單掛到 13:00, 中間定期用零股賣一價重掛 (上限 開盤 +REPRICE_CAP)
        t = at(O3_AT) + dt.timedelta(minutes=CHASE_EVERY)
        while t <= t_buy_end - dt.timedelta(minutes=5):
            stops.append((t, "追價重掛")); t += dt.timedelta(minutes=CHASE_EVERY)
    nxt = next((t for t, _ in stops if before(t)), t_buy_end)
    if not before(t_buy_end):
        print(f"⚠️ 現在已過買單時段 ({t_buy_end:%H:%M}), 這次只賣不買")
    if before(t_buy_end):
        fund_buys(api, sj, con, st["need"], st["lim"], st["live"], cash, st["log"], "開盤", nxt, st["pre"])   # 先用現金, 賣單成交一筆補一筆
    for k, (t, tag) in enumerate(stops):
        if not before(t + dt.timedelta(minutes=1)): continue      # 續跑時已經過了的檢查點跳過
        wait_until(t.strftime("%H:%M:%S"))
        reprice_round(api, sj, con, P, st, tag, OPEN_SLIP, buys=True)
        nxt = stops[k + 1][0] if k + 1 < len(stops) else t_buy_end
        fund_buys(api, sj, con, st["need"], st["lim"], st["live"], cash, st["log"], tag, nxt, st["pre"])
    if before(t_buy_end):
        wait_until(t_buy_end.strftime("%H:%M:%S"))
    save_log(st)
    try:
        status(api, sj)
    except Exception as e:
        print("⚠️ 讀成交紀錄失敗:", e)
    # 13:00: 未成交買單取消 (留現金) + 還沒賣完的掛跌停補賣 (確保賣掉; 鎖跌停才留到隔天)
    safe_update(api); adopt(api, sj, st["live"], st["pre"])
    rest = sell_left(st["live"], sj, P)
    open_buys = [x for x in st["live"] if x[1] == "買進" and not is_done(x[2], sj)]
    if rest or open_buys:
        print(f"\n還有 {len(rest)} 檔沒賣完 {rest}、{len(open_buys)} 筆買單未成交 → 程式繼續跑到 {FINAL_SELL} (不要關電腦)")
        wait_until(FINAL_SELL)
        abandon_buys(api, sj, con, st)
        if rest: reprice_round(api, sj, con, P, st, "收盤前補賣", FINAL_SLIP, buys=False, final=True)
        if not NO_WAIT: time.sleep(90)
        save_log(st)
        try:
            status(api, sj)
        except Exception as e:
            print("⚠️ 讀成交紀錄失敗:", e)
    else:
        print("\n賣單全部成交、沒有掛著的買單, 不需要 13:00 處理")
    if UNTRACKED:
        print(f"🔴 有 {len(UNTRACKED)} 筆下單時出錯、委託清單也找不到: {UNTRACKED} → 請在 App 確認這些單有沒有掛著")
    safe_update(api)
    carry_out(st["live"], sj, P)
    try:
        slip_log(st["live"], sj, P)
    except Exception as e:
        print("⚠️ 寫滑價紀錄失敗:", e)
    if MON: mon_phase("結束")
    print("\n收盤後再跑一次  python sj_rebalance.py --status" + (" --live" if LIVE else "") + "  確認最終成交")
    return st["live"]


def sell_left(live, sj, P):
    """各代號 還沒成交的賣出股數 (目標 − 已成交)"""
    done = {}
    for c, s, t, lot in live:
        if s == "賣出": done[c] = done.get(c, 0) + filled(t, lot, sj)[0]
    return {c: q - done.get(c, 0) for c, q in P["sell"].items() if q - done.get(c, 0) > 0}


def abandon_buys(api, sj, con, st):
    """B2: 13:00 還掛著的買單全部取消, 不重掛; 每筆在委託 log 記「未成交放棄」"""
    ob = [x for x in st["live"] if x[1] == "買進" and not is_done(x[2], sj)]
    if not ob: return
    mon_phase("未成交放棄")
    for c, side, t, lot in ob:
        try: api.cancel_order(t)
        except Exception as e: print(f"⚠️ {c} 買單撤單失敗 (可能剛好成交): {e}"); alert(f"撤單失敗 未成交放棄 買進 {c}: {e}")
    for _ in range(5):
        time.sleep(0 if NO_WAIT else 3); safe_update(api)
        if all(is_done(t, sj) for _, _, t, _ in ob): break
    for c, side, t, lot in ob:
        k = k_of(lot, sj); left = int(t.order.quantity) * k - filled(t, lot, sj)[0]
        st_ = "取消" if is_done(t, sj) else f"撤單未確認 ({t.status.status})"
        print(f"  未成交放棄 買進 {c} {getattr(con.get(c), 'name', '')} 剩 {left} 股 @{t.order.price} → {st_}, 這份資金留現金")
        st["log"].append(dict(time=dt.datetime.now().strftime("%H:%M:%S"), step="未成交放棄", code=c, side="買進", qty=left // k if k > 1 else left,
                              unit="張" if k > 1 else "股", limit=float(t.order.price), status=st_))
        mon_append(st["log"][-1])


def carry_out(live, sj, P):
    """B3: 當天沒賣完的寫進 carry_sell.json (記「賣完後應剩股數」, 隔天用當時持股 − 應剩 = 要賣的, 13:00 後才成交的也不會多賣); 全賣完就刪檔"""
    rest = sell_left(live, sj, P)
    keep = P.get("keep") or {}
    if rest:
        json.dump(dict(date=str(dt.date.today()), keep={c: int(keep.get(c, 0)) for c in rest}, left=rest), open(carry_path(), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"\n🟡 還有 {len(rest)} 檔沒賣完 {rest} → 已記在 {carry_path()}; 下個交易日 9:00 前執行  python sj_rebalance.py" + (" --live" if LIVE else "") + " --send --resume  續賣")
    elif os.path.exists(carry_path()):
        os.remove(carry_path()); print(f"賣單全部成交, 刪除續賣檔 {carry_path()}")


def slip_log(live, sj, P):
    """B4: 加權平均滑價 vs 整股開盤價 (以開盤價計的金額加權; 正數 = 吃虧: 買貴/賣便宜) → paper\\slippage_log.csv"""
    agg = {}
    for c, s, t, lot in live:
        q, amt = filled(t, lot, sj)
        if q <= 0 or c not in P["open"]: continue
        a = agg.setdefault(s, [set(), 0, 0.0, 0.0]); a[0].add(c); a[1] += q; a[2] += amt; a[3] += q * P["open"][c]
    tgt = {"買進": P["buy"], "賣出": P["sell"]}
    rows = []
    for s in ("賣出", "買進"):
        if s not in agg and not tgt[s]: continue
        codes, q, amt, base = agg.get(s, [set(), 0, 0.0, 0.0])
        slip = ((amt - base) if s == "買進" else (base - amt)) / base if base else None
        rows.append(dict(date=str(dt.date.today()), side=s, n=len(codes), n_target=len(tgt[s]), shares=q, amount=round(amt),
                         slip=round(slip, 5) if slip is not None else "", env="live" if LIVE else "sim"))
        print(f"滑價 {s}: {len(codes)}/{len(tgt[s])} 檔成交, 金額 {amt:,.0f}, 加權滑價 vs 整股開盤 " + (f"{slip:+.2%}" if slip is not None else "–"))
    p = os.path.join(PAPER, "slippage_log.csv")
    pd.DataFrame(rows).to_csv(p, mode="a", header=not os.path.exists(p), index=False, encoding="utf-8-sig" if not os.path.exists(p) else "utf-8")
    print("→", p)


def save_log(st):
    pd.DataFrame(st["log"]).to_csv(st["out"].replace(".csv", "_log.csv"), index=False, encoding="utf-8-sig")
    print("→", st["out"], "(委託紀錄", st["out"].replace(".csv", "_log.csv"), ")")


def resume(api, sj, con, P, cash):
    """續跑: 今天的委託全部納入追蹤 (lock 保證都是這個程式下的), 依計畫檔算剩餘, 只補剩下的; 買進同樣只用已成交的賣出款"""
    st = dict(live=[], log=[], pre=frozenset(), need={}, lim={},
              out=os.path.join(PAPER, f"orders_{dt.date.today():%Y%m%d}{'' if LIVE else '_sim'}_resume{dt.datetime.now():%H%M%S}.csv"))
    if not safe_update(api): sys.exit("❌ 讀不到今天的委託, 無法安全續跑 (稍後再試)")
    adopt(api, sj, st["live"], frozenset())
    mon_start(api, sj, con, P, st, cash, "續跑", fresh=True)
    sold, got = placed(st["live"], sj, "賣出"), placed(st["live"], sj, "買進")
    print(f"\n續跑: 今天已有 {len(st['live'])} 筆委託; 賣出(已成交+掛著) {sold} / 買進(已成交+掛著) {got}")
    now = dt.datetime.now()
    if not before(at("13:30")): print("已收盤, 只能查成交:"); return status(api, sj)
    buys = before(buy_end())
    if not buys: print(f"已過買單截止 {buy_end():%H:%M}, 買單不補, 只補賣")
    reprice_round(api, sj, con, P, st, "續跑", OPEN_SLIP, buys=buys, final=now >= at(FINAL_SELL))
    return run_schedule(api, sj, con, P, st, cash)


def day_ohlc(api, con, c, start, end):
    """Shioaji 1 分 K 合成日線: open = 當天第一根 Open (整股第一筆), close = 最後一根 Close"""
    K = pd.DataFrame({**api.kbars(con[c], start=str(start), end=str(end))})
    if K.empty: return K
    K["d"] = pd.to_datetime(K.ts).dt.date
    return K.groupby("d").agg(open=("Open", "first"), close=("Close", "last"))


def limit_up_of(prev):
    return round_tick(prev * 1.1, False)


def late_skips(api, con, codes, ed, today):
    """C1+C2 (換股日之後才執行): {代號: 跳過原因}, {代號: (換股日開盤, 換股日漲停, 最近收盤日, 最近收盤)}
    10-22 起預設 (LATE_JUMP=None) 不跳過任何股票: 回測延後 1 日時 跳過已漲 ≥5% −4.6pp/年, 跳過換股日開盤鎖漲停 −1.6pp
    加 --late-jump J 才用舊規則: 換股日開盤鎖漲停 → 跳過; 最近收盤 ≥ 換股日開盤 ×(1+J) → 跳過"""
    out, info = {}, {}
    for c in codes:
        if c not in con: continue
        try:
            D = day_ohlc(api, con, c, ed - dt.timedelta(days=14), today - dt.timedelta(days=1))
        except Exception as e:
            print(f"⚠️ {c} 查不到換股日 K 線 ({e}) → 不套延後規則"); continue
        if D.empty or ed not in D.index:
            print(f"⚠️ {c} 換股日 {ed} 沒有成交 (停牌?) → 不套延後規則"); continue
        o = float(D.loc[ed, "open"]); pv = D[D.index < ed].close
        lu = limit_up_of(float(pv.iloc[-1])) if len(pv) else float("inf")
        ld_, last = D.index[-1], float(D.close.iloc[-1])
        info[c] = (o, lu, ld_, last)
        if LATE_JUMP is None: continue
        if o >= lu - 1e-9: out[c] = f"跳過: 換股日 {ed} 開盤鎖漲停 {o:g} (--late-jump 舊規則)"
        elif last >= o * (1 + LATE_JUMP): out[c] = f"跳過(--late): {ld_} 收盤 {last:g} 比換股日開盤 {o:g} 高 {last / o - 1:+.1%} (≥{LATE_JUMP:.0%})"
    return out, info


def odd_first(day):
    """odd_recorder 錄到的 盤中零股 當天第一次撮合價 {代號: 價} (沒錄就空)"""
    p, out = os.path.join(BASE, "odd_rec", f"{day:%Y%m%d}.jsonl"), {}
    if not os.path.exists(p): return out
    for L in open(p, encoding="utf-8"):
        j = json.loads(L)
        if j.get("kind") != "odd": continue
        r = j["r"]; c = r.get("c")
        v = r.get("o") if r.get("o") not in (None, "-", "") else r.get("z")
        if c and c not in out and v not in (None, "-", ""): out[c] = float(v)
    return out


def dry_run(api, sj, T):
    """--dry-run [--date YYYY-MM-DD] [--late]: 不下單。用該日 1 分 K 重現: 開盤價/漲停/處置/延後漲幅 → 印出跳過清單,
    並用 odd_recorder 錄到的零股首撮價看新限價 (開盤 +OPEN_SLIP, 追價上限 +REPRICE_CAP) 能不能成交"""
    day = dt.date.fromisoformat(opt("--date", str(dt.date.today())))
    ed = dt.date.fromisoformat(str(T.entry_date.iloc[0])) if "entry_date" in T else day
    late = LATE or day > ed
    print(f"\n=== DRY RUN {day} (名單換股日 {ed}) — 不下單 ===")
    if day > ed and not LATE: print(f"ℹ️ {day} 晚於換股日 {ed}: 正式執行必須加 --late, 這裡照 --late 規則算")
    print(f"規則: 買進限價 開盤×{1 + OPEN_SLIP:g}, 追價上限 開盤×{1 + REPRICE_CAP:g} (不超過漲停), 掛到 {O3_END}; 賣出 開盤×{1 - SELL_OPEN_SLIP:g} 起, 13:00 掛跌停"
          + (f"; 延後: 收盤 ≥ 換股日開盤×{1 + LATE_JUMP:g} 跳過" if late and LATE_JUMP is not None else "; 延後: 照買 (只跳過當天開盤鎖漲停)" if late else ""))
    print("⚠️ 歷史日期查不到當時持股 → 假設當天開盤前沒有策略持股 (全部是買進)" if day < dt.date.today() else "")
    codes = [c for c in T.code if api.Contracts.Stocks[c] is not None]
    con = {c: api.Contracts.Stocks[c] for c in codes}
    from disposal_now import current_disposal
    DS = current_disposal(day)
    LS, LI = late_skips(api, con, codes, ed, day) if late else ({}, {})
    ODD = odd_first(day)
    rows = []
    for c in codes:
        D = day_ohlc(api, con, c, day - dt.timedelta(days=14), day)
        o = float(D.loc[day, "open"]) if day in D.index else None
        pv = D[D.index < day].close
        lu = limit_up_of(float(pv.iloc[-1])) if len(pv) else float("inf")
        why = skip_reason("買進", c, DS.get(c, ("",))[0], o or 0, lu, o is not None, LS)
        lim = round_tick(o * (1 + OPEN_SLIP), True) if o else None; cap_ = round_tick(o * (1 + REPRICE_CAP), False) if o else None
        f = ODD.get(c)
        cap_ = min(cap_, lu) if cap_ else cap_
        fill = "" if why or not o or f is None else ("9:10 首撮成交" if f <= lim else f"首撮 {f:g} > 限價 → 重掛 (上限 {cap_:g})" if f <= cap_ else f"首撮 {f:g} > 追價上限 {cap_:g} → 要等回落, 13:00 前沒回落就放棄")
        li = LI.get(c)
        rows.append(dict(code=c, name=getattr(con[c], "name", ""), ed_open=li[0] if li else "", last_close=li[3] if li else "",
                         jump=f"{li[3] / li[0] - 1:+.1%}" if li else "", open=o, limit_up=lu, buy_limit=lim, odd_first=f, note=why or "照買", fill=fill))
    R = pd.DataFrame(rows)
    print(R.to_string(index=False))
    sk = print_skips(rows, f"{day} dry-run")
    if ODD:
        nb = R[(R.note == "照買") & R.fill.str.contains("買不到")]
        print(f"\n照買 {int((R.note == '照買').sum())} 檔中, 零股首撮已超過追價上限 (可能整天買不到) {len(nb)} 檔: " + ", ".join(f"{r.code}{r.name}" for r in nb.itertuples()))
    out = os.path.join(PAPER, f"dryrun_{day:%Y%m%d}.csv"); R.to_csv(out, index=False, encoding="utf-8-sig"); print("→", out)
    return sk


def carry_run(api, sj, pos, cash):
    """B3: 前一個交易日沒賣完的 (carry_sell.json) → 今天開盤後只賣這些; 股數 = 現在持股 − 應剩股數, 限價規則同換股日"""
    C = json.load(open(carry_path(), encoding="utf-8"))
    sell = {c: pos.get(c, 0) - int(k) for c, k in C["keep"].items() if pos.get(c, 0) - int(k) > 0}
    print(f"\n續賣 {C['date']} 沒賣完的: " + (", ".join(f"{c} {q}股" for c, q in sell.items()) or "無 (都已賣掉)"))
    if not sell:
        os.remove(carry_path()); return
    con = {c: api.Contracts.Stocks[c] for c in sell if api.Contracts.Stocks[c] is not None}
    if LIVE and input(f"確定用【正式】帳戶續賣以上 {len(sell)} 檔 (開盤 ×{1 - SELL_OPEN_SLIP:g} 起, 13:00 掛跌停)? 輸入 YES: ").strip() != "YES":
        print("已取消"); return
    if LIVE:
        with open(os.path.join(PAPER, f"sent_{dt.date.today():%Y%m%d}.lock"), "w") as fh: fh.write(dt.datetime.now().isoformat() + " carry")
    op = open_prices(api, con, sorted(con))
    rows = []
    for c in con:
        base = op.get(c) or float(con[c].reference); ld = float(con[c].limit_down)
        rows.append(dict(code=c, name=getattr(con[c], "name", ""), side="賣出", cur=pos.get(c, 0), target=int(C["keep"][c]), qty=sell[c], open=op.get(c),
                         limit=max(ld, round_tick(base * (1 - SELL_OPEN_SLIP), True)), skip=False, note=f"續賣 {C['date']}"))
    return place_plan(api, sj, con, rows, op, len(con), cash)


def main():
    api, sj = login()
    if "--status" in A:
        return status(api, sj)
    tp = opt("--targets") or sorted(glob.glob(os.path.join(PAPER, "targets_[0-9][0-9][0-9][0-9][0-9][0-9].csv")))[-1]
    T = pd.read_csv(tp, dtype={"code": str}); print("目標檔:", tp, f"({len(T)} 檔, 權重合計 {T.weight.sum():.1%})")
    if T.weight.sum() > 1.0001 or (T.weight < 0).any():
        sys.exit("❌ 目標檔權重合計 > 100% 或有負權重, 檔案有問題")
    if DRY:
        if SEND: sys.exit("❌ --dry-run 不能和 --send 一起用")
        return dry_run(api, sj, T)
    ed_d = dt.date.fromisoformat(str(T.entry_date.iloc[0])) if "entry_date" in T else None
    carry_mode = RESUME and SEND and not os.path.exists(plan_path()) and os.path.exists(carry_path()) \
        and json.load(open(carry_path(), encoding="utf-8")).get("date", "") < str(dt.date.today())   # 前一天沒賣完 → 今天只續賣
    if LATE and ed_d and ed_d >= dt.date.today():
        sys.exit(f"❌ --late 只用在換股日 ({ed_d}) 之後才執行; 今天就是/早於換股日, 不要加 --late")
    if LIVE and SEND:
        if LEGACY:
            sys.exit("❌ 舊版 (--legacy) 沒有「賣出成交才買」的保護, 正式環境停用")
        ed = str(T.entry_date.iloc[0]) if "entry_date" in T else ""
        if ed != str(dt.date.today()) and "--allow-stale" not in A and not LATE and not carry_mode:
            sys.exit(f"❌ 目標檔的換股日是 {ed or '?'}, 不是今天 {dt.date.today()} → 先跑 paper_monthly.py 產生今天的名單"
                     f" (換股日已過、確定要補做才加 --late: 照名單買, 只跳過當天開盤鎖漲停的)")
        lock = os.path.join(PAPER, f"sent_{dt.date.today():%Y%m%d}.lock")
        if os.path.exists(lock) and not RESUME:
            sys.exit(f"❌ 今天已經執行過送單 ({lock})。重跑會重複下單 → 中途中斷要接著做, 請改用  python sj_rebalance.py --live --send --resume")
        api.update_status(api.stock_account)
        act = [t for t in api.list_trades() if not (t.status.status in (sj.constant.Status.Cancelled, sj.constant.Status.Failed) and not int(t.status.deal_quantity or 0))]
        if act and not RESUME:
            sys.exit(f"❌ 帳戶今天已經有 {len(act)} 筆委託/成交。直接重跑會重複下單 → 中途中斷要接著做, 請改用  python sj_rebalance.py --live --send --resume")
        if RESUME and act and not os.path.exists(plan_path()):
            sys.exit(f"❌ 帳戶今天有委託, 但找不到今天的計畫檔 {plan_path()} (不是這個程式下的單?) → 無法安全續跑, 請在 App 手動處理")
    # 帳戶持股 (股數) 與現金
    pos, odd_pos = {}, []
    for p in api.list_positions(api.stock_account, unit=sj.constant.Unit.Share):
        cash_long = str(getattr(p, "direction", "Buy")).endswith("Buy") and str(getattr(p, "cond", "Cash")).endswith("Cash")
        if cash_long: pos[p.code] = pos.get(p.code, 0) + int(p.quantity)      # 同代號多筆要加總, 不能覆蓋
        else: odd_pos.append(f"{p.code}({getattr(p, 'cond', '')}/{getattr(p, 'direction', '')} {p.quantity})")
    if odd_pos:
        print("⚠️ 有非現股多單的部位 (融資/融券/當沖空), 不納入計算:", odd_pos)
        if LIVE and SEND: sys.exit("❌ 帳戶有融資/融券/空單部位, 這個程式只處理現股, 請先手動處理")
    strat = set()                                                    # 曾經出現在任何一期名單的代號 = 策略持股; 其他持股 (例如自己長抱的 0050) 不賣也不算進資金
    for f_ in glob.glob(os.path.join(PAPER, "targets_[0-9][0-9][0-9][0-9][0-9][0-9].csv")) + [tp]:
        try: strat |= set(pd.read_csv(f_, dtype={"code": str}).code)
        except Exception: pass
    other = {c: q for c, q in pos.items() if c not in strat}
    if other and "--sell-others" not in A:
        print(f"ℹ️ 非策略持股 (不在任何一期名單, 不會賣、不算進資金): {other}  (要一起換掉才加 --sell-others)")
        pos = {c: q for c, q in pos.items() if c not in other}
    codes = sorted(set(pos) | set(T.code))
    con = {c: api.Contracts.Stocks[c] for c in codes if api.Contracts.Stocks[c] is not None}
    miss = [c for c in codes if c not in con]
    if miss: print("⚠️ 找不到合約(停止交易/下市?):", miss)
    ref = {c: float(con[c].reference) for c in con}
    mv = sum(pos[c] * ref.get(c, 0) for c in pos)
    cash = None
    try:
        b_ = api.account_balance()
        if str(getattr(b_, "status", "Fetched")).split(".")[-1] != "Fetched" or getattr(b_, "errmsg", ""):
            raise RuntimeError(f"餘額查詢未成功: status={getattr(b_, 'status', '?')} errmsg={getattr(b_, 'errmsg', '')}")
        cash = acc_raw = float(b_.acc_balance)
        pend = 0.0                                          # 未交割款 (今天/T+1/T+2): 正負號慣例無法實測確認 → 一律當成要付的錢扣掉 (保守)
        for x in api.settlements(api.stock_account) or []:   # 新舊兩種回傳格式都處理
            if hasattr(x, "t1_money"): pend += abs(float(x.t_money or 0)) + abs(float(x.t1_money or 0)) + abs(float(x.t2_money or 0))
            else: pend += abs(float(x.amount or 0))
        if pend:
            print(f"⚠️ 有未交割款 {pend:,.0f} → 保守起見全部當成要付的錢, 從可用現金扣掉 (月換股正常應該是 0)")
        cash -= pend
    except Exception as e:
        print("⚠️ 讀不到現金餘額:", e); cash = None
        alert(f"讀不到現金餘額: {e}")
    acct = (mv + cash) if cash is not None else None
    cap = opt("--capital", None, float) or acct
    if not cap:
        sys.exit("❌ 無法取得帳戶總資產, 請用 --capital 金額 指定")
    print(f"持股市值 {mv:,.0f} + 現金 {cash if cash is not None else float('nan'):,.0f} → 計算用總資產 {cap:,.0f}")
    if acct and abs(cap / acct - 1) > 0.05:
        print(f"⚠️⚠️ --capital {cap:,.0f} 跟帳戶實際 {acct:,.0f} 差 {cap / acct - 1:+.0%} → 打錯會多賣/多買! (買進仍受現金上限保護)")
    if LIVE and SEND and con:
        ud = "".join(ch for ch in str(getattr(next(iter(con.values())), "update_date", "")) if ch.isdigit())
        if ud and ud != f"{dt.date.today():%Y%m%d}":
            print(f"⚠️ 合約資料日期 {ud} 不是今天 → 參考價/漲跌停可能是舊的 (太早執行?), 開盤後的限價仍以開盤價為準")
    if LIVE and SEND:
        try:                                                         # 電子交易額度 (只有 08:30-15:00 查得到); 超過額度的單會被券商拒絕 = 少買, 不會違約
            tl = api.trading_limits(api.stock_account)
            print(f"電子交易可用額度 {float(tl.trading_available):,.0f} (總額度 {float(tl.trading_limit):,.0f})")
            if cash is not None and float(tl.trading_available) < min(cap, cash + mv) * 0.9:
                print("⚠️ 可用額度小於這次可能的買進金額 → 部分買單會被拒, 請向永豐申請提高額度")
        except Exception as e:
            print("ℹ️ 查不到電子交易額度 (非 08:30-15:00?):", str(e)[:80])
    if RESUME and SEND and not LEGACY and os.path.exists(plan_path()):
        with open(plan_path(), encoding="utf-8") as fh: P = json.load(fh)
        if cash is None:
            if LIVE: sys.exit("❌ 讀不到現金餘額, 無法確認不會違約交割, 不續跑")
            acc_raw = P["cash"]
        cash_r = min(P["cash"], acc_raw)     # 起始現金 (計畫檔) vs 現在交割戶餘額取小 (今天的成交 T+2 才交割, 不影響餘額; 有提款就用較少的)
        pc = sorted(set(P["sell"]) | set(P["buy"]))
        con_r = {c: api.Contracts.Stocks[c] for c in pc if api.Contracts.Stocks[c] is not None}
        if LIVE and input(f"\n確定用【正式】帳戶續跑 (計畫檔 {plan_path()}, 現金 {cash_r:,.0f})? 輸入 YES: ").strip() != "YES":
            print("已取消"); return
        return resume(api, sj, con_r, P, max(0.0, cash_r))
    if carry_mode:
        if cash is None and LIVE: sys.exit("❌ 讀不到現金餘額, 不續賣")
        return carry_run(api, sj, pos, max(0.0, cash or 0.0))
    if RESUME:
        print("ℹ️ --resume: 找不到今天的計畫檔, 帳戶今天也沒有委託 → 當作第一次執行")
    from disposal_now import current_disposal
    DS = current_disposal()
    LS = {}
    if LATE:
        LS, LI = late_skips(api, con, [c for c in T.code if c in con], ed_d, dt.date.today())
        print(f"\n--late: 換股日 {ed_d} 之後執行, {len(LI)} 檔換股日開盤 vs 最近收盤" + (f" (≥{LATE_JUMP:.0%} 跳過)" if LATE_JUMP is not None else " (只列出, 照買)"))
        for c, (o, lu, d_, last) in LI.items(): print(f"  {c} 換股日開盤 {o:g} → {d_} 收盤 {last:g} ({last / o - 1:+.1%})")
    W = {r.code: float(r.weight) for r in T.itertuples()}
    tgt = {c: int(w * cap * CASH_USE // ref[c]) for c, w in W.items() if c in ref and ref[c] > 0}
    orders = []
    for c in codes:
        if c not in con: continue
        cur, want = pos.get(c, 0), tgt.get(c, 0); dq = want - cur
        if dq == 0: continue
        side = "賣出" if dq < 0 else "買進"; q = abs(dq)
        r = ref[c]; lu, ld = float(con[c].limit_up), float(con[c].limit_down)
        px_ = min(lu, round_tick(r * (1 + BUY_SLIP), True)) if side == "買進" else max(ld, round_tick(r * (1 - SELL_SLIP), False))
        dsp = DS.get(c, ("",))[0]
        why = skip_reason(side, c, dsp, 0, 1, False, LS)            # 開盤鎖漲停要開盤才知道, 在開盤時判斷
        orders.append(dict(code=c, name=getattr(con[c], "name", ""), side=side, cur=cur, target=want, qty=q, ref=r, limit=px_, amount=round(q * r),
                           disposal=dsp, note=why or ("跌出名單" if want == 0 else ("新買" if cur == 0 else "調整"))))
    O = pd.DataFrame(orders)
    if O.empty:
        print("持股已等於目標, 不需下單"); return
    O = O.sort_values(["side", "amount"], ascending=[False, False])   # 賣出在前
    print(O.to_string(index=False))
    buy = O[(O.side == "買進") & ~O.note.str.startswith("跳過")].amount.sum(); sell = O[O.side == "賣出"].amount.sum()
    print(f"\n賣出約 {sell:,.0f} / 買進約 {buy:,.0f} (以參考價估) / 共 {len(O)} 筆, 其中跳過 {O.note.str.startswith('跳過').sum()} 筆")
    out = os.path.join(PAPER, f"orders_{dt.date.today():%Y%m%d}{'' if LIVE else '_sim'}.csv"); O.to_csv(out, index=False, encoding="utf-8-sig"); print("→", out)
    print_skips(O.to_dict("records"), "送單前")
    print("  另外: 開盤時鎖漲停的買單會自動跳過 (同回測, 不補買), 開盤後會再印一次跳過清單")
    if not SEND:
        print("\n(只列清單, 未送單; 加 --send 送出)" + ("" if LEGACY else f"\n開盤基準版: 上表限價只是參考; 送單時會等開盤, 買進 開盤 +{OPEN_SLIP:.1%} 起 (最多追到 +{REPRICE_CAP:.0%}) / 賣出 開盤 −{SELL_OPEN_SLIP:.0%} 起, 並以開盤價重算股數")); return
    if not LEGACY:
        rp = f"{O3_AT} 起每 {CHASE_EVERY} 分用零股賣一價重掛, 買單到 {O3_END}" if ODD_MODE == "o3" else f"{EARLY_CHECK}/{REPRICE_AT} 重掛"
        if LIVE and input(f"\n確認上面的跳過清單後, 用【正式】帳戶執行開盤基準換股 (買進 開盤 +{OPEN_SLIP:.1%} 起、追價上限 +{REPRICE_CAP:.0%}; 賣出 開盤 −{SELL_OPEN_SLIP:.0%} 起、13:00 掛跌停; {rp})? 輸入 YES: ").strip() != "YES":
            print("已取消"); return
        if cash is None:
            if LIVE: sys.exit("❌ 讀不到現金餘額, 無法確認不會違約交割, 不送正式單")
            cash = cap - mv                                       # 模擬環境: 用 --capital 扣持股當現金
        if LIVE and not os.path.exists(os.path.join(PAPER, f"sent_{dt.date.today():%Y%m%d}.lock")):
            with open(os.path.join(PAPER, f"sent_{dt.date.today():%Y%m%d}.lock"), "w") as fh: fh.write(dt.datetime.now().isoformat())
        return open_anchor(api, sj, con, codes, pos, W, cap, DS, max(0.0, cash), LS)
    now = dt.datetime.now().time()
    if not (dt.time(9, 0) <= now <= dt.time(13, 25)):
        print(f"⚠️ 現在 {now:%H:%M} 不在盤中零股時段 09:00-13:30, 送出可能被拒")
    if LIVE and input("\n確定送出以上【正式】委託? 輸入 YES: ").strip() != "YES":
        print("已取消"); return
    for r in O.itertuples():
        if r.note.startswith("跳過"): continue
        lots, odd = divmod(int(r.qty), 1000)
        for lot, q in [(sj.constant.StockOrderLot.Common, lots), (sj.constant.StockOrderLot.IntradayOdd, odd)]:
            if q <= 0: continue
            o = api.Order(price=r.limit, quantity=q, action=sj.constant.Action.Buy if r.side == "買進" else sj.constant.Action.Sell,
                          price_type=sj.constant.StockPriceType.LMT, order_type=sj.constant.OrderType.ROD, order_lot=lot, account=api.stock_account)
            try:
                t = api.place_order(con[r.code], o)
                print(f"送出 {r.side} {r.code} {r.name} {q}{'張' if lot == sj.constant.StockOrderLot.Common else '股'} @{r.limit} → {t.status.status}")
            except Exception as e:
                print(f"❌ {r.code} 下單失敗: {e}")
    print("\n收盤後執行  python sj_rebalance.py --status" + (" --live" if LIVE else "") + "  記錄成交")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0): alert(f"程式結束: {e.code}")
        raise
    except BaseException as e:
        alert(f"程式例外結束: {type(e).__name__}: {e}")
        raise
