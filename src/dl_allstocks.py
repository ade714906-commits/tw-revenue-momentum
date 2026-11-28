# 台股全市場日行情 (上市 TWSE MI_INDEX / 上櫃 TPEx otc), 含下市股 → 無倖存者偏差
import requests, time, pandas as pd, os, sys
from datetime import date, timedelta
src=sys.argv[1]; OUT=os.path.join(os.environ.get("TW_DATA", os.getcwd()), f"daily_{src}"); os.makedirs(OUT,exist_ok=True)
h={"User-Agent":"Mozilla/5.0"}
def num(s):
    s=str(s).replace(",","").replace(" ","").strip()
    try: return float(s)
    except: return None
d=date(2013,1,1)
while d<=date(2026,9,29):
    if d.weekday()<5:
        p=os.path.join(OUT,d.strftime("%Y%m%d")+".csv")
        if not os.path.exists(p):
            try:
                rows=[]
                if src=="twse":
                    j=requests.get(f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={d:%Y%m%d}&type=ALLBUT0999&response=json",headers=h,timeout=60).json()
                    for t in j.get("tables",[]) if j.get("stat")=="OK" else []:
                        f=t.get("fields",[])
                        if len(t.get("data",[]))>300 and len(f)>=11 and "收盤價" in f:
                            for x in t["data"]:
                                sign=-1 if "-" in str(x[9]) else 1
                                ch=num(x[10]); ch=None if ch is None else sign*ch
                                rows.append((x[0],num(x[5]),num(x[6]),num(x[7]),num(x[8]),ch,num(x[2]),num(x[4])))
                    time.sleep(3.5)
                else:
                    j=requests.get(f"https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?date={d:%Y}%2F{d:%m}%2F{d:%d}&type=EW&response=json",headers=h,timeout=60).json()
                    tb=(j.get("tables") or [{}])[0]
                    for x in tb.get("data",[]):
                        rows.append((x[0],num(x[4]),num(x[5]),num(x[6]),num(x[2]),num(x[3]),num(x[7]),num(x[8])))
                    time.sleep(2.0)
                pd.DataFrame(rows,columns=["code","open","high","low","close","chg","vol","amt"]).to_csv(p,index=False)
            except Exception as e:
                print("err",d,e,flush=True); time.sleep(60); continue
    d+=timedelta(days=1)
print("done",src,flush=True)
