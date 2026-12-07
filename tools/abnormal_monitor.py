#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
abnormal_monitor.py — 主板异动监管距离 / 严重异常波动窗口测算（2026-12-08 建）

口径（沪深《交易规则》2023修订 / 2026修订，主板一致；以交易所认定与公司公告为准）：
  异常波动：
    1) 连续3个交易日收盘涨跌幅偏离值累计达 ±20%（ST/*ST 为 ±12%）；
    2) 连续3个交易日日均换手率 / 前5个交易日日均换手率 ≥30倍，且3日累计换手≥20%。
  严重异常波动：
    1) 连续10个交易日内 4 次同向异常波动（深主板/沪主板；创业板3次，本脚本不处理）；
    2) 连续10个交易日偏离值累计 +100% / -50%；
    3) 连续30个交易日偏离值累计 +200% / -70%。
  偏离值累计（官方区间公式，几何口径，非每日算术和）：
    (个股期末收/期初前收 - 1) - (指数期末点/期初前点 - 1)
  对应分类指数：沪市 上证A股指数 sh000002；深市 深证A股指数 sz399107。
  异常/严重异常波动指标自交易所公布次一交易日或复牌之日起重新计算。

监控权重（2026-12-08 操盘手拍板）：
  主看 10 日 / 30 日「严重异常波动」距离（+100%/-50%、+200%/-70%、10日内4次），
  这才对应重点监控/停牌核查不确定性；3 日 ±20% 仅为例行异常波动公告口径，
  不主导风险定级与隔夜决策，只保留两件用途：①提示当晚是否大概率出异动公告；
  ②作为「10日内4次同向异常波动」的计数底层。输出中 3 日数据降级为末尾参考行。

重要边界：
  - “交易所重点监控 / 停牌核查实际持续多久”没有公开统一固定天数，脚本不预测到期日；
    只能算规则窗口（3/10/30日、10日4次）与滚动剩余，并以公司公告/复牌日为准。
  - 10日4次的“次数”在无公告日时用“触及阈值即重置”的行情状态机近似，可能与交易所按
    公布次日重置的正式计数相差1个交易日；正式次数以交易所异动公告为准。

用法：
  python3 abnormal_monitor.py                 # 默认读 state/state.json 持仓
  python3 abnormal_monitor.py --codes 600410,002197,603232
  python3 abnormal_monitor.py --codes 002361 --date 2025-12-29   # 历史回放校验
  python3 abnormal_monitor.py --json
"""
import argparse, json, os, sys, urllib.request, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE = os.path.join(ROOT, "state", "state.json")

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
INDEX = {"sh": "sh000002", "sz": "sz399107"}  # 上证A股指数 / 深证A股指数


def http(url, gbk=False, timeout=15):
    req = urllib.request.Request(url, headers=UA)
    raw = urllib.request.urlopen(req, timeout=timeout).read()
    return raw.decode("gbk", "ignore") if gbk else raw.decode("utf-8", "ignore")


def mkt(code):
    return "sh" if code[0] in "69" else "sz"


def kline(code, n=80, end=None):
    """不复权日K，返回 [{date,o,c,h,l,v}] 时间正序；end=YYYY-MM-DD 时截断到该日。"""
    sec = code if code.startswith(("sh", "sz")) else mkt(code) + code
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,%d,"
           % (sec, n))
    d = json.loads(http(url))
    node = (d.get("data") or {}).get(sec) or {}
    rows = node.get("day") or node.get("bfqday") or node.get("qfqday") or []
    out = []
    for r in rows:
        try:
            out.append({"date": r[0], "o": float(r[1]), "c": float(r[2]),
                        "h": float(r[3]), "l": float(r[4]), "v": float(r[5])})
        except Exception:
            continue
    if end:
        out = [x for x in out if x["date"] <= end]
    return out


def quote(codes):
    """实时：名称/现价/换手率/流通市值(亿)。失败返回{}。"""
    secs = ",".join((c if c.startswith(("sh", "sz")) else mkt(c) + c) for c in codes)
    try:
        txt = http("https://qt.gtimg.cn/q=" + secs, gbk=True)
    except Exception:
        return {}
    res = {}
    for line in txt.split(";"):
        if "~" not in line:
            continue
        f = line.split("~")
        if len(f) < 45:
            continue
        code = f[2]
        try:
            res[code] = {"name": f[1], "price": float(f[3] or 0),
                         "turn": float(f[38] or 0), "float_yi": float(f[44] or 0)}
        except Exception:
            continue
    return res


def ret(rows, i, n):
    """区间收益：第 i 日相对 i-n 收盘（期初前收）。i>=n。"""
    return rows[i]["c"] / rows[i - n]["c"] - 1.0


def align(stock, idx):
    imap = {x["date"]: x for x in idx}
    s, ix = [], []
    for x in stock:
        if x["date"] in imap:
            s.append(x)
            ix.append(imap[x["date"]])
    return s, ix


def count_3d_events(s, ix, thr):
    """滚动3日偏离上沿去重：每个交易日看最近3日官方区间偏离，偏离由阈值下方上穿
    （一段连续达标只记一次）记为一次同向异常波动事件。统计近10个交易日次数。
    比“任意起点累计后重置”更稳健，不随拉取K线长度变化。
    正式次数以交易所公告次日/复牌日重置后的认定为准，本结果为行情近似。
    返回 (近10日涨次数, 近10日跌次数, 最近上涨触发日, 最近下跌触发日)。"""
    up_ev, dn_ev = [], []
    prev_up = prev_dn = False
    for i in range(3, len(s)):
        d = (s[i]["c"] / s[i - 3]["c"] - 1) - (ix[i]["c"] / ix[i - 3]["c"] - 1)
        up, dn = d >= thr, d <= -thr
        if up and not prev_up:
            up_ev.append(i)
        if dn and not prev_dn:
            dn_ev.append(i)
        prev_up, prev_dn = up, dn
    last = len(s) - 1
    up10_idx = [i for i in up_ev if i >= last - 9]
    dn10_idx = [i for i in dn_ev if i >= last - 9]
    up10, dn10 = len(up10_idx), len(dn10_idx)
    last_up = s[up10_idx[-1]]["date"] if up10_idx else "近10日无"
    last_dn = s[dn10_idx[-1]]["date"] if dn10_idx else "近10日无"
    return up10, dn10, last_up, last_dn


def forecast_n(s, ix, n, thr, idx_chg=0.0):
    """指数明日涨跌幅 idx_chg 情景下，明日滚动 n 日窗口偏离达 +thr 所需个股涨幅。
    明日 n 日窗口的期初前收 = s[-n]（n=3 即原3日口径）。数据不足返回 None。"""
    if len(s) < n:
        return None
    c_base, i_base = s[-n]["c"], ix[-n]["c"]
    i_next = ix[-1]["c"] * (1 + idx_chg)
    # Cnext/c_base -1 - (i_next/i_base -1) = thr
    c_next = c_base * (1 + thr + (i_next / i_base - 1))
    return c_next / s[-1]["c"] - 1.0


def forecast_fast_within(s, ix, max_n, thr, idx_chg=0.0, min_n=1):
    """枚举明日加入后长度 min_n..max_n 的连续窗口，取达到 +thr 所需涨幅的最小值
    （最快触发口径）。严重异常的10日+100%可由不足10日的连续区间达成（神剑8日111.59%），
    故不能只看滚动10日。返回 (所需涨幅, 窗口长度) 或 (None, None)。"""
    best_need, best_len = None, None
    for n in range(min_n, max_n + 1):
        need = forecast_n(s, ix, n, thr, idx_chg)
        if need is None:
            continue
        if best_need is None or need < best_need:
            best_need, best_len = need, n
    return best_need, best_len


def forecast_tomorrow(s, ix, thr, idx_chg=0.0):
    """[已降级为例行公告参考] 明日触发3日+thr所需个股涨幅。"""
    return forecast_n(s, ix, 3, thr, idx_chg)


def analyze(code, end=None, q=None, reset_date=None):
    code = code[-6:]
    s = kline(code, 420, end)
    idx = kline(INDEX[mkt(code)], 420, end)
    s, ix = align(s, idx)
    if len(s) < 31:
        return {"code": code, "error": "K线不足(%d)" % len(s)}
    last = len(s) - 1
    d3 = ret(s, last, 3) - ret(ix, last, 3)
    d10 = ret(s, last, 10) - ret(ix, last, 10)
    d30 = ret(s, last, 30) - ret(ix, last, 30)
    # “连续10个交易日内偏离累计+100%”可由不足10日的连续区间达成（如神剑8日111.59%），
    # 枚举截至最新日、长度3..10的窗口取极值。
    any10 = [(n, ret(s, last, n) - ret(ix, last, n)) for n in range(3, 11)]
    n10_up, d10_up = max(any10, key=lambda x: x[1])
    n10_dn, d10_dn = min(any10, key=lambda x: x[1])

    name = (q or {}).get("name", "")
    is_st = ("ST" in name.upper()) if name else False
    thr3 = 0.12 if is_st else 0.20

    up10, dn10, last_up, last_dn = count_3d_events(s, ix, thr3)
    x_next3 = forecast_tomorrow(s, ix, thr3, 0.0)  # 已降级：仅例行公告参考
    # 主口径：明日指数平盘时，触及严重线所需的个股涨幅
    need10, need10_len = forecast_fast_within(s, ix, 10, 1.0, 0.0, min_n=1)
    need30 = forecast_n(s, ix, 30, 2.0, 0.0)

    # 换手异常（流通股本用最新流通市值/现价近似，历史短期股本不变）
    turn3 = ratio30 = None
    fi = (q or {}).get("float_yi")
    price0 = (q or {}).get("price") or s[-1]["c"]
    if fi and price0:
        float_sh = fi * 1e8 / price0
        vol3 = sum(x["v"] for x in s[-3:]) * 100
        turn3 = vol3 / float_sh
        if len(s) >= 8:
            prev5 = s[-8:-3]
            turn_prev = sum(x["v"] for x in prev5) * 100 / float_sh / 5
            ratio30 = (turn3 / 3) / turn_prev if turn_prev > 0 else None

    # 状态判定（行情口径，正式以公告为准）
    # 主口径=10日/30日严重异常波动与10日4次；3日仅例行公告，不主导定级。
    severe = (d10 >= 1.0 or d10 <= -0.5 or d30 >= 2.0 or d30 <= -0.7
              or d10_up >= 1.0 or d10_dn <= -0.5
              or up10 >= 4 or dn10 >= 4)
    routine3 = abs(d3) >= thr3 or (ratio30 is not None and ratio30 >= 30
                                   and turn3 is not None and turn3 >= 0.20)
    # 临近严重：距10日最强区间+100%≤10pct，或距30日+200%≤20pct，
    # 或10日内已3次同向异动，或明日平盘再涨≤5%即可能触10日严重线。
    near_severe = (not severe) and (
        d10_up >= 0.90 or d10_dn <= -0.45 or d30 >= 1.80 or d30 <= -0.65
        or up10 >= 3 or dn10 >= 3
        or (need10 is not None and 0 < need10 <= 0.05))
    if severe:
        level = "严重异常波动(行情口径)"
    elif near_severe:
        level = "临近严重异常线(重点监控/核查风险升)"
    elif routine3:
        level = "例行异常波动公告口径(3日,非严重监管)"
    else:
        level = "常规区间"

    # 窗口日期
    w3 = (s[-3]["date"], s[-1]["date"])
    w10 = (s[-10]["date"], s[-1]["date"])
    w30 = (s[-30]["date"], s[-1]["date"])

    reset_note = ""
    if reset_date:
        after = [x for x in s if x["date"] > reset_date]
        reset_note = "公告重置日%s后第%d个交易日" % (reset_date, len(after))

    return {
        "code": code, "name": name, "date": s[-1]["date"], "close": s[-1]["c"],
        "st": is_st, "thr3": thr3, "level": level,
        "dev3": d3, "dev10": d10, "dev30": d30,
        "n10_up": n10_up, "d10_up": d10_up, "n10_dn": n10_dn, "d10_dn": d10_dn,
        "gap3_up": thr3 - d3,                 # [例行公告] 距+3日异动还差（正=未到）
        "gap10_up": 1.0 - d10,                # 滚动10日距+100%
        "gap10_peak": 1.0 - d10_up,           # 10日内最强连续区间距+100%
        "gap30_up": 2.0 - d30,                # 滚动30日距+200%
        "up10": up10, "dn10": dn10,
        "last_up": last_up, "last_dn": last_dn,
        "tomorrow_need3": x_next3,            # [例行公告] 明日触3日所需涨幅
        "need10": need10, "need10_len": need10_len,  # 明日触10日+100%最快所需涨幅/窗口
        "need30": need30,                     # 明日触30日+200%所需涨幅
        "turn3": turn3, "ratio30": ratio30,
        "w3": w3, "w10": w10, "w30": w30,
        "reset_note": reset_note,
        "note": "行情按交易所公式近似，正式异动次数/监管期/停牌复牌以公司公告与交易所认定为准；重点监控无公开固定到期日。",
    }


def pct(x):
    return "—" if x is None else ("%+.1f%%" % (x * 100))


def print_human(r):
    if r.get("error"):
        print("%s  %s" % (r["code"], r["error"])); return
    print("=" * 72)
    print("%s %s  %s 收%.2f  [%s]%s" % (
        r["code"], r["name"], r["date"], r["close"], r["level"],
        ("  " + r["reset_note"]) if r["reset_note"] else ""))
    # —— 主口径：10日 / 30日严重异常波动 ——
    print("  [主]10日滚动偏离 %s（严重线+100%%/-50%%，距+100%%还差 %.1fpct）窗口%s~%s"
          % (pct(r["dev10"]), r["gap10_up"] * 100, r["w10"][0], r["w10"][1]))
    print("      10日内最强连续区间：%d日%s / %d日%s（任一达+100%%或-50%%即严重口径；距+100%% %.1fpct）"
          % (r["n10_up"], pct(r["d10_up"]), r["n10_dn"], pct(r["d10_dn"]),
             r["gap10_peak"] * 100))
    if r.get("need10") is not None:
        if r["need10"] <= 0:
            print("      → 已处/越过10日+100%严重区间（以公告为准）")
        else:
            print("      → 明日指数平盘，最快约再涨 %.1f%%（%d日窗口）触10日+100%%严重线"
                  % (r["need10"] * 100, r["need10_len"]))
    print("      近10日同向异动计数：涨%d次/跌%d次（主板10日内4次即严重）；最近上涨 %s / 下跌 %s"
          % (r["up10"], r["dn10"], r["last_up"], r["last_dn"]))
    print("  [主]30日滚动偏离 %s（严重线+200%%/-70%%，距+200%%还差 %.1fpct）窗口%s~%s"
          % (pct(r["dev30"]), r["gap30_up"] * 100, r["w30"][0], r["w30"][1]))
    if r.get("need30") is not None:
        if r["need30"] <= 0:
            print("      → 已处/越过30日+200%严重区间（以公告为准）")
        else:
            print("      → 明日指数平盘，约再涨 %.1f%% 触30日+200%%严重线" % (r["need30"] * 100))
    # —— 降级：3日例行异常波动公告参考（不主导监管定级） ——
    line3 = "  [例行公告参考]3日偏离 %s（±%.0f%%线，距上轨 %.1fpct）" % (
        pct(r["dev3"]), r["thr3"] * 100, r["gap3_up"] * 100)
    if r.get("tomorrow_need3") is not None:
        n3 = r["tomorrow_need3"]
        line3 += "；明日平盘%s" % ("已达线" if n3 <= 0 else "约+%.1f%%触公告线" % (n3 * 100))
    print(line3)
    if r["turn3"] is not None:
        print("      3日累计换手 %.1f%%、日均/前5日 %.1f倍（换手异常需≥20%%且≥30倍）"
              % (r["turn3"] * 100, r["ratio30"] or 0))
    print("  边界：%s" % r["note"])


def default_codes():
    try:
        st = json.load(open(STATE, encoding="utf-8"))
        ps = st.get("positions") or []
        return [p["code"] for p in ps if p.get("code")]
    except Exception:
        return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="")
    ap.add_argument("--date", default=None, help="回放截止日 YYYY-MM-DD")
    ap.add_argument("--reset-date", default=None, help="最近异动公告/指标重置日")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    codes = [c.strip() for c in a.codes.split(",") if c.strip()] or default_codes()
    if not codes:
        print("无代码：用 --codes 600410,... 或确认 state/state.json 持仓")
        sys.exit(1)
    q = quote(codes) if not a.date else {}
    rows = []
    for c in codes:
        try:
            r = analyze(c, a.date, q.get(c[-6:]), a.reset_date)
        except Exception as e:
            r = {"code": c, "error": str(e)}
        rows.append(r)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print_human(r)


if __name__ == "__main__":
    main()
