#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
游资席位每日滚动跟踪台账（体系 5.5 配套）
- 每个交易日拉全市场龙虎榜单日明细（剔除3日累计口径），按个股持续累计重点席位/机构明面买卖，
  同时保留每席位每日明细（最近15条）；幂等（已处理日期不重复入账）。
- 当前信号只由「最近5个交易日（7个自然日窗口）」动作驱动；历史累计仅用于判断明面筹码是否兑现。
- 输出各路资金「明面当前持仓」与「多席位重叠合力股」，按统一合力评分给三档信号。
数据边界：仅龙虎榜上前5可见部分，未上榜/未进前5不可见，明面持仓为近似推断，非真实全部持仓。

用法：
  python3 tools/seat_tracker.py backfill 2026-09-26 2026-12-29
  python3 tools/seat_tracker.py 2026-12-30
  python3 tools/seat_tracker.py
"""
import json, os, sys, time, urllib.request, urllib.parse, datetime, re

ROOT = os.path.dirname(os.path.dirname(__file__))
LEDGER = os.path.join(ROOT, 'state', 'seat_tracker.json')
CODE_CACHE = os.path.join(ROOT, 'tools', '.seat_code_cache.json')
FRESH_DAYS = 7          # 自然日窗口，约5个交易日
KEEP_DAILY = 15

# 标签 -> (风格, 名称关键词)
SEATS = {
    '彩田路': ('溢价型', ['彩田路']),
    '文一西路': ('溢价型', ['文一西路']),
    '湘江中路': ('溢价型', ['湘江中路']),
    '陈小群': ('格局锁仓型', ['黄河路']),
    '章盟主': ('大进大出型', ['江苏路']),
    '国新北': ('高频套利型', ['国新证券股份有限公司北京分公司']),
    '温州帮': ('高频套利型', ['平安证券股份有限公司浙江分公司']),
    '安贞门': ('砸盘隔日型', ['安贞门']),
    '知春路': ('砸盘隔日型', ['知春路']),
    '桑田路': ('砸盘隔日型', ['桑田路']),
    '作手新一': ('砸盘隔日型', ['太平南路', '紫阳东路']),
    '呼家楼': ('综合型', ['呼家楼']),
}
PREMIUM_TAGS = {'彩田路', '文一西路', '湘江中路', '陈小群'}


def http(url, retry=3):
    for _ in range(retry):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            d = json.load(urllib.request.urlopen(req, timeout=30))
            if d.get('success'):
                return d['result']['data']
        except Exception:
            time.sleep(1.5)
    return []


def api(report, flt, ps=500):
    url = ('https://datacenter-web.eastmoney.com/api/data/v1/get?pageSize=%d&pageNumber=1'
           '&reportName=%s&columns=ALL&source=WEB&client=WEB&filter=%s'
           % (ps, report, urllib.parse.quote(flt)))
    return http(url)


def is_3day(expl):
    return ('三个交易日' in expl) or ('连续3' in expl) or ('连续 3' in expl)


def load_ledger():
    if os.path.exists(LEDGER):
        return json.load(open(LEDGER, encoding='utf-8'))
    return {'since': None, 'updated': None, 'processed': [], 'stocks': {}}


def code2tag():
    m = {'10045035': '呼家楼'}
    if os.path.exists(CODE_CACHE):
        for tag, code in json.load(open(CODE_CACHE, encoding='utf-8')).items():
            m[str(code)] = tag
    return m


def name2tag(name):
    for tag, (_, kws) in SEATS.items():
        if any(k in name for k in kws):
            return tag
    return None


NAME_CACHE = os.path.join(ROOT, 'state', '.stock_names.json')


def get_names(codes):
    cache = json.load(open(NAME_CACHE, encoding='utf-8')) if os.path.exists(NAME_CACHE) else {}
    miss = [c for c in codes if c not in cache]
    pref = lambda c: ('sh' if c[0] == '6' else 'sz') + c
    for i in range(0, len(miss), 40):
        q = ','.join(pref(c) for c in miss[i:i + 40])
        try:
            txt = urllib.request.urlopen('https://qt.gtimg.cn/q=' + q, timeout=30).read().decode('gbk', 'ignore')
            for seg in txt.split(';'):
                f = seg.split('~')
                if len(f) > 2 and f[2]:
                    cache[f[2]] = f[1]
        except Exception:
            pass
    json.dump(cache, open(NAME_CACHE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return cache


def is_main(code):
    return bool(re.match(r'^(60|000|001|002|003)', code))


def fetch_day(td):
    """当日单日口径：{code:{name, seats:{tag:{buy,sell}}, inst:{buy,sell}, north:{buy,sell}}}"""
    c2t = code2tag()
    raw = []
    for rpt, side in [('RPT_BILLBOARD_DAILYDETAILSBUY', 'buy'),
                      ('RPT_BILLBOARD_DAILYDETAILSSELL', 'sell')]:
        for x in api(rpt, "(TRADE_DATE>='%s')(TRADE_DATE<='%s')" % (td, td)):
            if not is_3day(x['EXPLANATION']) and is_main(x['SECURITY_CODE']):
                raw.append((x, side))
    names = get_names(sorted({x['SECURITY_CODE'] for x, _ in raw}))
    out = {}
    for x, side in raw:
        code = x['SECURITY_CODE']
        nm = names.get(code, code)
        if 'ST' in nm:
            continue
        st = out.setdefault(code, {'name': nm, 'seats': {}, 'inst': {'buy': 0, 'sell': 0},
                                  'north': {'buy': 0, 'sell': 0}})
        amt = x.get('BUY') or x.get('SELL') or 0
        dept, dcode = x['OPERATEDEPT_NAME'], str(x['OPERATEDEPT_CODE'])
        if '机构专用' in dept:
            st['inst'][side] += amt
        elif '股通' in dept:
            st['north'][side] += amt
        else:
            tag = c2t.get(dcode) or name2tag(dept)
            if tag:
                d = st['seats'].setdefault(tag, {'buy': 0, 'sell': 0})
                d[side] = max(d[side], amt)
    return out


def _new_seat(td):
    return {'buy': 0, 'sell': 0, 'net': 0, 'daily': [], 'first': td, 'last': td}


def _push_daily(agg, td, b, s):
    agg['daily'].append({'d': td, 'b': b, 's': s})
    agg['daily'] = agg['daily'][-KEEP_DAILY:]


def apply_day(ledger, td, day):
    for code, st in day.items():
        g = ledger['stocks'].setdefault(
            code, {'name': st['name'], 'seats': {},
                   'inst': {'buy': 0, 'sell': 0, 'net': 0, 'daily': []},
                   'north': {'buy': 0, 'sell': 0, 'net': 0, 'daily': []}, 'last': None})
        g['name'], g['last'] = st['name'], td
        for tag, d in st['seats'].items():
            a = g['seats'].setdefault(tag, _new_seat(td))
            a['buy'] += d['buy']; a['sell'] += d['sell']; a['net'] = a['buy'] - a['sell']
            a['last'] = td
            _push_daily(a, td, d['buy'], d['sell'])
        for k in ('inst', 'north'):
            t = g[k]
            t['buy'] += st[k]['buy']; t['sell'] += st[k]['sell']; t['net'] = t['buy'] - t['sell']
            _push_daily(t, td, st[k]['buy'], st[k]['sell'])
    if td not in ledger['processed']:
        ledger['processed'].append(td)
    ledger['updated'] = td
    if ledger['since'] is None:
        ledger['since'] = td


def _recent_net(agg, cutoff):
    return sum(r['b'] - r['s'] for r in agg['daily'] if r['d'] >= cutoff)


def score_stock(g, updated):
    upd = datetime.date.fromisoformat(updated)
    cutoff = (upd - datetime.timedelta(days=FRESH_DAYS)).isoformat()
    active = g['last'] >= cutoff

    # 近期（窗口内）各席位净买
    rseat = {t: _recent_net(a, cutoff) for t, a in g['seats'].items()}
    buyers = [t for t, n in rseat.items() if n > 0]
    nb = len(buyers)
    rinst = _recent_net(g['inst'], cutoff)
    rnorth = _recent_net(g['north'], cutoff)
    inst_ok, north_ok = rinst > 0, rnorth > 0
    recent_tot = sum(rseat.values())

    A = {1: 8, 2: 16, 3: 23}.get(nb, 30) if nb else 0
    B = 0
    if any(SEATS[t][0] == '溢价型' for t in buyers): B += 12
    if any(SEATS[t][0] == '格局锁仓型' for t in buyers): B += 10
    if any(SEATS[t][0] in ('大进大出型', '高频套利型') for t in buyers): B += 5
    if any(SEATS[t][0] == '砸盘隔日型' for t in buyers): B += 3
    B = min(B, 20)
    C = 30 if (inst_ok and north_ok) else 18 if inst_ok else 12 if north_ok else 0
    d_str = 10 if recent_tot > 3e8 else 8 if recent_tot > 1e8 else 5 if recent_tot > 5e7 else 3
    D = d_str + 10  # 进入评分即视为窗口内活跃

    total = A + B + C + D
    triple = any(t in PREMIUM_TAGS for t in buyers) and nb >= 2 and (inst_ok or north_ok)

    if not active:
        sig = '观察'          # 窗口内无上榜，不确认当前筹码，不发跟随信号
    elif recent_tot < 0:
        sig = '规避'
    elif total >= 80 and triple:
        sig = '强跟随'
    elif total >= 65:
        sig = '谨慎低吸'
    else:
        sig = '规避'
    return {'score': total, 'sig': sig, 'active': active, 'buyers': buyers,
            'inst': inst_ok, 'north': north_ok, 'triple': triple,
            'recent_net': recent_tot, 'rinst': rinst, 'cum_net': sum(
                a['net'] for a in g['seats'].values())}


def report(ledger):
    w = lambda x: round(x / 10000)
    rows = sorted(((c, g, score_stock(g, ledger['updated'])) for c, g in ledger['stocks'].items()),
                  key=lambda z: -z[2]['score'])
    print('台账 %s ~ %s ｜ 个股 %d 只 ｜ 当前信号窗口=最近%d自然日\n'
          % (ledger['since'], ledger['updated'], len(rows), FRESH_DAYS))

    print('===== 各重点席位 · 当前明面持仓（窗口内仍活跃且累计净买>0，万元）=====')
    for tag in SEATS:
        holds = sorted(((c, g['seats'][tag]['net']) for c, g, s in rows
                       if s['active'] and tag in g['seats'] and g['seats'][tag]['net'] > 0),
                      key=lambda z: -z[1])
        if holds:
            print('【%s·%s】' % (tag, SEATS[tag][0]))
            for c, n in holds:
                print('   %s %s 累计净 %d' % (c, ledger['stocks'][c]['name'], w(n)))

    print('\n===== 当前活跃 · 重叠合力股（统一评分，万元）=====')
    print('%-7s %-7s %4s %-6s %-20s %-8s %8s %8s'
          % ('代码', '名称', '评分', '信号', '近期净买席位', '机构/北向', '近期净买', '累计净买'))
    for code, g, s in rows:
        if not s['active']:
            continue
        fl = ('机构' if s['inst'] else '') + ('/北向' if s['north'] else '')
        print('%-7s %-7s %4d %-6s %-20s %-8s %8d %8d %s'
              % (code, g['name'][:7], s['score'], s['sig'], '/'.join(s['buyers'])[:20],
                 fl or '无', w(s['recent_net']), w(s['cum_net']), '★三重' if s['triple'] else ''))

    stale = [(c, g['name']) for c, g, s in rows if not s['active']]
    print('\n观察（窗口内无上榜，明面筹码未确认兑现，不发当前信号）：%d 只，如 %s'
          % (len(stale), '、'.join(n for _, n in stale[:8])))


def main():
    args = sys.argv[1:]
    ledger = load_ledger()
    if args and args[0] == 'backfill':
        cur, end = datetime.date.fromisoformat(args[1]), datetime.date.fromisoformat(args[2])
        while cur <= end:
            td = cur.isoformat()
            if td not in ledger['processed']:
                day = fetch_day(td)
                apply_day(ledger, td, day)
                print('处理 %s：%d 只' % (td, len(day)))
            cur += datetime.timedelta(days=1)
    else:
        td = args[0] if args else datetime.date.today().isoformat()
        if td in ledger['processed']:
            print('%s 已入账，跳过' % td)
        else:
            apply_day(ledger, td, fetch_day(td))
    json.dump(ledger, open(LEDGER, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    report(ledger)


if __name__ == '__main__':
    main()
