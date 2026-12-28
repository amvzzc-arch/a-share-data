#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
缩量行情"高开冲高回落 vs N字低吸"验证（体系第六章/5.4 配套）
用法: python3 tools/fade_low_analysis.py [YYYYMMDD ...]
默认最近4个交易日。东财涨停+炸板池取样本，新浪日K统计。
均价用典型价 (h+l+c)/3 近似（日K无分时VWAP，仅作统计近似，非真实成交均价）。
"""
import urllib.request, json, time, sys

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
DATES = sys.argv[1:] or ["20261223", "20261224", "20261225", "20261228"]

def get(url, retry=3):
    last = ""
    for _ in range(retry):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.sina.com.cn/"})
            return urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
        except Exception as e:
            last = str(e); time.sleep(1.0)
    return "ERR:" + last

def pool(date, kind):
    url = ("https://push2ex.eastmoney.com/getTopic%sPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt"
           "&Pageindex=0&pagesize=400&sort=fbt:asc&date=%s") % (kind, date)
    txt = get(url)
    if txt.startswith("ERR"): return []
    return (((json.loads(txt).get("data") or {}).get("pool")) or [])

def sym(code):
    return ("sh" if code[0] == "6" else "sz") + code

_kc = {}
def kline(code):
    if code in _kc: return _kc[code]
    txt = get("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
              "CN_MarketData.getKLineData?symbol=%s&scale=240&datalen=40" % sym(code))
    rows = []
    if not txt.startswith("ERR") and txt.strip():
        try: rows = json.loads(txt)
        except Exception: rows = []
    _kc[code] = rows; time.sleep(0.1)
    return rows

def avg(xs): return sum(xs)/len(xs) if xs else 0

records = []
for d in DATES:
    zt, zb = pool(d, "ZT"), pool(d, "ZB")
    m = {}
    for r in zt: m[r["c"]] = ("涨停", r.get("lbc", 0), r["n"], r.get("hybk", ""))
    for r in zb:
        if r["c"] not in m: m[r["c"]] = ("炸板", 0, r["n"], r.get("hybk", ""))
    print("%s 样本 %d（涨停%d 炸板%d）" % (d, len(m), len(zt), len(zb)))
    for code, (kind, lbc, name, hy) in m.items():
        rows = kline(code)
        if not rows: continue
        ds = [r["day"].replace("-", "") for r in rows]
        if d not in ds: continue
        i = ds.index(d)
        if i == 0: continue
        o,c,h,l = (float(rows[i][k]) for k in ("open","close","high","low"))
        pc = float(rows[i-1]["close"])
        gap=(o/pc-1)*100; cpct=(c/pc-1)*100; hpct=(h/pc-1)*100; lpct=(l/pc-1)*100
        open_ret=(c/o-1)*100
        tp=(h+l+c)/3; tp_ret=(c/tp-1)*100
        fade=(c/h-1)*100
        pos=(c-l)/max(1e-6,h-l)
        is_n=(l < o*0.985) and (c > o) and (pos >= 0.55)
        records.append(dict(date=d,code=code,name=name,kind=kind,lbc=lbc,hy=hy,
                            gap=gap,cpct=cpct,hpct=hpct,lpct=lpct,open_ret=open_ret,
                            tp_ret=tp_ret,fade=fade,pos=pos,is_n=is_n))

print("\n总有效样本 %d\n" % len(records))
bins=[("低开/平开<0",lambda x:x<0),("小高开0-2",lambda x:0<=x<2),
      ("黄金2-5",lambda x:2<=x<5),("谨慎5-8",lambda x:5<=x<8),("超高开>8",lambda x:x>=8)]
print("="*108)
print("%-14s%5s%9s%10s%10s%11s%9s%9s" % ("高开档","样本","平均收涨","开盘买","均价低吸","最高→收","开盘买亏","N字占比"))
for nm,fn in bins:
    g=[r for r in records if fn(r["gap"])]
    if not g: continue
    loss=100*len([r for r in g if r["open_ret"]<0])/len(g)
    nn=100*len([r for r in g if r["is_n"]])/len(g)
    print("%-14s%5d%8.2f%%%9.2f%%%9.2f%%%10.2f%%%8.0f%%%8.0f%%" % (
        nm,len(g),avg([r["cpct"] for r in g]),avg([r["open_ret"] for r in g]),
        avg([r["tp_ret"] for r in g]),avg([r["fade"] for r in g]),loss,nn))

hi=[r for r in records if r["gap"]>=2]
if hi:
    f3=100*len([r for r in hi if r["fade"]<-3])/len(hi)
    print("\n高开≥2%% 共%d只：盘中最高到收盘平均回撤%.2f%%，回撤>3%%占%.0f%%，开盘买平均%.2f%%" % (
        len(hi),avg([r["fade"] for r in hi]),f3,avg([r["open_ret"] for r in hi])))

ng=[r for r in records if r["is_n"]]; og=[r for r in records if not r["is_n"]]
print("N字回踩型 %d只：均价低吸 %+.2f%% / 开盘买 %+.2f%% / 收涨 %+.2f%%" % (
    len(ng),avg([r["tp_ret"] for r in ng]),avg([r["open_ret"] for r in ng]),avg([r["cpct"] for r in ng])))
print("非N字型 %d只：均价低吸 %+.2f%% / 开盘买 %+.2f%% / 收涨 %+.2f%%" % (
    len(og),avg([r["tp_ret"] for r in og]),avg([r["open_ret"] for r in og]),avg([r["cpct"] for r in og])))

json.dump(records,open("/tmp/fade_low_records.json","w"),ensure_ascii=False)

# 最近一日冲高回落明细（放宽：盘中冲高>=5% 但最高到收盘回落>4%，或高开>=2%回落>3%）
last=DATES[-1]
print(f"\n===== {last} 冲高回落代表个股 =====")
rows=[r for r in records if r["date"]==last and (
    (r["hpct"]>=5 and r["fade"]<=-4) or (r["gap"]>=2 and r["fade"]<=-3))]
for r in sorted(rows,key=lambda x:x["fade"]):
    print("%-7s%-7s[%s] 高开%5.1f 冲高%5.1f 收涨%5.1f 回落%5.1f 开盘买%6.1f %s" % (
        r["code"],r["name"],r["kind"],r["gap"],r["hpct"],r["cpct"],r["fade"],r["open_ret"],r["hy"]))
print(f"[saved /tmp/fade_low_records.json] 明细{len(rows)}只")
