#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
游资席位每日滚动跟踪台账（体系 5.5 配套）
- 拉全市场龙虎榜单日明细（剔除3日累计），按「每日快照」存储，再 rebuild 累计视图；
  同日可安全重跑（覆盖快照后重算），因此 15:10 先跑、晚间数据完整后重跑都会得到正确结果。
- 当前信号只由最近5个交易日（7自然日窗口）驱动；历史累计仅用于判断明面筹码是否兑现。
数据边界：仅龙虎榜上前5可见，未上榜/未进前5不可见，明面持仓为近似推断，非真实全部持仓。

用法：
  python3 tools/seat_tracker.py 2026-12-30
  python3 tools/seat_tracker.py            # 今天
  python3 tools/seat_tracker.py rebuild    # 仅由快照重建累计
"""
import json, os, sys, time, urllib.request, urllib.parse, datetime, re

ROOT = os.path.dirname(os.path.dirname(__file__))
LEDGER = os.path.join(ROOT, 'state', 'seat_tracker.json')
CODE_CACHE = os.path.join(ROOT, 'tools', '.seat_code_cache.json')
FRESH_DAYS, KEEP_DAILY = 7, 15
KLINE_CACHE = os.path.join(ROOT, 'state', '.kline_cache.json')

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


def is_3day(e):
    return ('三个交易日' in e) or ('连续3' in e) or ('连续 3' in e)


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
    """当日单日口径快照：{code:{name, seats:{tag:{buy,sell}}, inst:{buy,sell}, north:{buy,sell}}}"""
    c2t, raw = code2tag(), []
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


def load_ledger():
    if os.path.exists(LEDGER):
        return json.load(open(LEDGER, encoding='utf-8'))
    return {'daily': {}, 'stocks': {}, 'since': None, 'updated': None}


def _empty_agg(first):
    return {'buy': 0, 'sell': 0, 'net': 0, 'daily': [], 'first': first, 'last': first}


def rebuild(ledger):
    """由每日快照重建累计视图。"""
    stocks = {}
    for td in sorted(ledger['daily']):
        for code, st in ledger['daily'][td].items():
            g = stocks.setdefault(code, {'name': st['name'], 'seats': {},
                                        'inst': _empty_agg(td), 'north': _empty_agg(td),
                                        'last': None})
            g['name'], g['last'] = st['name'], td
            for tag, d in st['seats'].items():
                a = g['seats'].setdefault(tag, _empty_agg(td))
                a['buy'] += d['buy']; a['sell'] += d['sell']; a['net'] = a['buy'] - a['sell']
                a['last'] = td
                a['daily'].append({'d': td, 'b': d['buy'], 's': d['sell']})
                a['daily'] = a['daily'][-KEEP_DAILY:]
            for k in ('inst', 'north'):
                t = g[k]
                t['buy'] += st[k]['buy']; t['sell'] += st[k]['sell']; t['net'] = t['buy'] - t['sell']
                t['daily'].append({'d': td, 'b': st[k]['buy'], 's': st[k]['sell']})
                t['daily'] = t['daily'][-KEEP_DAILY:]
    ledger['stocks'] = stocks
    ds = sorted(ledger['daily'])
    ledger['since'] = ds[0] if ds else None
    ledger['updated'] = ds[-1] if ds else None


def _recent_net(agg, cutoff):
    return sum(r['b'] - r['s'] for r in agg['daily'] if r['d'] >= cutoff)


def score_stock(g, updated):
    upd = datetime.date.fromisoformat(updated)
    cutoff = (upd - datetime.timedelta(days=FRESH_DAYS)).isoformat()
    active = g['last'] >= cutoff
    rseat = {t: _recent_net(a, cutoff) for t, a in g['seats'].items()}
    buyers = [t for t, n in rseat.items() if n > 0]
    nb = len(buyers)
    rinst, rnorth = _recent_net(g['inst'], cutoff), _recent_net(g['north'], cutoff)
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
    D = d_str + 10
    total = A + B + C + D
    triple = any(t in PREMIUM_TAGS for t in buyers) and nb >= 2 and (inst_ok or north_ok)

    if not active:
        sig = '观察'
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
            'recent_net': recent_tot, 'cum_net': sum(a['net'] for a in g['seats'].values())}


def _ma(vals, n):
    return round(sum(vals[-n:]) / n, 2) if len(vals) >= n else None


def get_kline(code, asof):
    """日K（前复权，约45根），按交易日缓存。"""
    cache = json.load(open(KLINE_CACHE, encoding='utf-8')) if os.path.exists(KLINE_CACHE) else {}
    e = cache.get(code)
    if e and e.get('asof') == asof:
        return e['rows']
    pref = ('sh' if code[0] == '6' else 'sz') + code
    url = ('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,45,qfq' % pref)
    rows = []
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        d = json.load(urllib.request.urlopen(req, timeout=20))
        k = d['data'][pref]
        rows = k.get('qfqday') or k.get('day') or []
    except Exception:
        rows = []
    cache[code] = {'asof': asof, 'rows': rows}
    json.dump(cache, open(KLINE_CACHE, 'w', encoding='utf-8'), ensure_ascii=False)
    return rows


def analyze_position(code, asof):
    """位置/打法适配：尊重盘面，回答这只票该追涨、低吸还是博弈超跌反弹。"""
    rows = get_kline(code, asof)
    if not rows or len(rows) < 10:
        return None
    op = [float(r[1]) for r in rows]
    cl = [float(r[2]) for r in rows]
    hi = [float(r[3]) for r in rows]
    lo = [float(r[4]) for r in rows]
    vol = [float(r[5]) for r in rows]
    price, o, l, h = cl[-1], op[-1], lo[-1], hi[-1]
    hi20 = max(hi[-20:])
    dd = (hi20 - price) / hi20
    body_lo, body_hi = min(o, price), max(o, price)
    lower_shadow = (body_lo - l) / l if l > 0 else 0          # 下影线
    upper_shadow = (h - body_hi) / body_hi if body_hi > 0 else 0
    prev = cl[-2] if len(cl) > 1 else price
    chg = (price - prev) / prev if prev else 0
    is_yang = price > o
    avg5v = sum(vol[-6:-1]) / 5 if len(vol) >= 6 else 1
    volratio = vol[-1] / avg5v if avg5v > 0 else 1
    ma5, ma10, ma20 = _ma(cl, 5), _ma(cl, 10), _ma(cl, 20)
    base = cl[-21] if len(cl) >= 21 else cl[0]
    gain30 = (price - base) / base if base else 0
    stabilize = is_yang or lower_shadow >= 0.025              # 当日收阳或明显下影

    if dd >= 0.25 and stabilize:
        pos, play = '超跌反弹位', '超跌反弹低吸(企稳确认,严格止损不恋战)'
    elif dd >= 0.25:
        pos, play = '下跌中继', '不接飞刀/观望等止跌'
    elif dd >= 0.10 and stabilize:
        pos, play = '回踩低吸位', '回踩支撑/均价低吸'
    elif dd >= 0.10:
        pos, play = '回踩未企稳', '观望等企稳'
    elif upper_shadow >= 0.04 and volratio >= 1.3:
        pos, play = '高位风险位', '不追/防回落'
    elif price >= hi20 * 0.95 and upper_shadow < 0.03:
        pos, play = '强势/追涨位', '打板/扫板(弱势慎用,需强一致)'
    else:
        pos, play = '启动确认位', '启动确认低吸/扫板'

    return {'pos': pos, 'play': play, 'dd': round(dd * 100, 1),
            'chg': round(chg * 100, 2), 'is_yang': is_yang,
            'lower_shadow': round(lower_shadow * 100, 2), 'volratio': round(volratio, 2),
            'ma5': ma5, 'ma10': ma10, 'ma20': ma20,
            'support': l, 'press': hi20, 'gain30': round(gain30 * 100, 1)}


def enrich(ledger):
    """计算评分与位置/打法，挂到每只票并随台账持久化。"""
    asof = ledger['updated']
    for code, g in ledger['stocks'].items():
        sc = score_stock(g, asof)
        g['_score'] = sc
        if sc['active']:
            g['position'] = analyze_position(code, asof)
        else:
            g.pop('position', None)


def _wan(x):
    return round(x / 10000)


def seat_holdings_view(ledger):
    """买卖双向持仓反推（2026-12-30 拍板）。

    对每个重点席位，逐票列台账区间内累计买入/卖出/净额（万元），分三态：
      hold   仍持有：净>0 且净额占买入≥10%；
      closed 基本兑现：|净|/买入<10%，绝大部分筹码已卖出（买卖基本对冲）；
      reduce 净卖出：净<0 且占比≥10%，或窗口内仅见卖出（更早买入不可见）。
    数据边界：仅龙虎榜前5可见、且只统计台账区间（since 起）；窗口外的底仓与
    未上榜交易不可见，故"明面持仓"为近似推断，非席位真实全部持仓。
    """
    stocks = ledger['stocks']
    view = {}
    for tag in SEATS:
        hold, closed, reduce = [], [], []
        for code, g in stocks.items():
            if tag not in g['seats']:
                continue
            a = g['seats'][tag]
            b, s, n = a['buy'], a['sell'], a['net']
            if b == 0 and s == 0:
                continue
            rec = {'code': code, 'name': g['name'], 'buy': _wan(b),
                   'sell': _wan(s), 'net': _wan(n)}
            if b == 0 and s > 0:
                rec['note'] = '窗口内仅见卖出，更早底仓不可见'
                reduce.append(rec)
                continue
            ratio = abs(n) / b if b else 1.0
            if n > 0 and ratio >= 0.10:
                hold.append(rec)
            elif n < 0 and ratio >= 0.10:
                reduce.append(rec)
            else:
                closed.append(rec)
        hold.sort(key=lambda r: -r['net'])
        reduce.sort(key=lambda r: r['net'])
        closed.sort(key=lambda r: -r['buy'])
        view[tag] = {'style': SEATS[tag][0], 'hold': hold,
                     'closed': closed, 'reduce': reduce}
    return view


def three_day_view(td):
    """仅 3 日口径辅助视图（2026-12-31 拍板）。

    收集当日龙虎榜中“连续三个交易日”累计口径的记录，单独按票聚合，
    不混入单日累计（fetch_day 剔除的正是这部分）。重点席位打标签、
    非重点席位保留营业部全称；机构/北向单列。金额为 3 日累计、非单日。
    """
    raw = []
    for rpt, side in [('RPT_BILLBOARD_DAILYDETAILSBUY', 'buy'),
                      ('RPT_BILLBOARD_DAILYDETAILSSELL', 'sell')]:
        for x in api(rpt, "(TRADE_DATE>='%s')(TRADE_DATE<='%s')" % (td, td)):
            if is_3day(x['EXPLANATION']) and is_main(x['SECURITY_CODE']):
                raw.append((x, side))
    names = get_names(sorted({x['SECURITY_CODE'] for x, _ in raw}))
    out = {}
    for x, side in raw:
        code = x['SECURITY_CODE']; nm = names.get(code, code)
        if 'ST' in nm:
            continue
        stt = out.setdefault(code, {'name': nm, 'seats': {},
                                    'inst': {'buy': 0, 'sell': 0},
                                    'north': {'buy': 0, 'sell': 0}})
        amt = x.get('BUY') or x.get('SELL') or 0
        dept, dcode = x['OPERATEDEPT_NAME'], str(x['OPERATEDEPT_CODE'])
        if '机构专用' in dept:
            stt['inst'][side] += amt
        elif '股通' in dept:
            stt['north'][side] += amt
        else:
            tag = code2tag().get(dcode) or name2tag(dept)
            key = tag if tag else dept
            d = stt['seats'].setdefault(key, {'buy': 0, 'sell': 0, 'focus': bool(tag)})
            d[side] = max(d[side], amt)
    for code, stt in out.items():
        for d in stt['seats'].values():
            d['net'] = d['buy'] - d['sell']
        for k in ('inst', 'north'):
            stt[k]['net'] = stt[k]['buy'] - stt[k]['sell']
    return out


def _flow_timeline(daily):
    return [{'date': x['d'], 'buy': _wan(x['b']), 'sell': _wan(x['s'])}
            for x in daily]


def seat_detail_view(code, asof=None):
    """单票席位深度视图（2026-12-31 拍板）：买卖时间线 + 持仓反推 + 买入重叠度。

    时间精确到龙虎榜交易日（盘中时点龙虎榜不披露）；金额单位万元。
    """
    led = load_ledger()
    if code not in led['stocks']:
        return None
    g = led['stocks'][code]
    asof = asof or led['updated']
    sc = score_stock(g, asof)
    pos = analyze_position(code, asof)

    seats = []
    for tag, a in g['seats'].items():
        b, s, n = a['buy'], a['sell'], a['net']
        ratio = abs(n) / b if b else 1.0
        if b == 0 and s > 0:
            state = '净卖出（更早底仓不可见）'
        elif n > 0 and ratio >= 0.10:
            state = '仍持有'
        elif n < 0 and ratio >= 0.10:
            state = '净卖出'
        else:
            state = '基本兑现'
        seats.append({'tag': tag, 'style': SEATS[tag][0], 'first': a['first'],
                      'last': a['last'], 'buy': _wan(b), 'sell': _wan(s),
                      'net': _wan(n), 'state': state,
                      'timeline': _flow_timeline(a['daily'])})
    seats.sort(key=lambda x: -x['net'])

    def block(x):
        return {'buy': _wan(x['buy']), 'sell': _wan(x['sell']),
                'net': _wan(x['net']), 'timeline': _flow_timeline(x.get('daily', []))}

    day_buyers = {}
    for tag, a in g['seats'].items():
        for x in a['daily']:
            if x['b'] > 0:
                day_buyers.setdefault(x['d'], []).append(tag)
    overlap = [{'date': d, 'seats': sorted(tags), 'count': len(tags)}
               for d, tags in sorted(day_buyers.items())]

    return {'code': code, 'name': g['name'], 'score': sc, 'position': pos,
            'seats': seats, 'inst': block(g['inst']), 'north': block(g['north']),
            'buyer_count': len(sc['buyers']), 'buyers': sc['buyers'],
            'overlap': overlap, 'asof': asof}


def seat_portfolio_view(asof=None, lookback=5):
    """以席位为中心的当前持仓组合（2026-12-31 拍板）。

    修正旧口径把整个台账窗口（约 3 个月）净买>0 都算“仍持有”、严重高估当前持仓
    的问题：龙虎榜只披露前5，未上榜退出不可见，故以最近 lookback 个交易日有无
    上榜动作来区分——
      current 当前明面持仓：窗口内有动作且累计净买>0；
      exited  近期退出/兑现：窗口内有动作且净卖出或买卖对冲；
      近窗口无动作的更早记录不臆测是否仍持有（在 dormant 口径里只计数不展开）。
    另汇总 overlap：当前被 ≥2 个重点席位共同持有的票。金额单位万元。
    """
    led = load_ledger()
    asof = asof or led['updated']
    win = set(sorted(led['daily'].keys())[-lookback:])
    out = {}
    for tag in SEATS:
        current, exited, dormant = [], [], 0
        for code, g in led['stocks'].items():
            if tag not in g['seats']:
                continue
            a = g['seats'][tag]
            acted = [x for x in a['daily']
                     if x['d'] in win and (x['b'] > 0 or x['s'] > 0)]
            if not acted:
                if a['net'] > 0:
                    dormant += 1
                continue
            rec = {'code': code, 'name': g['name'], 'buy': _wan(a['buy']),
                   'sell': _wan(a['sell']), 'net': _wan(a['net']),
                   'last': a['last'],
                   'recent': [{'date': x['d'], 'buy': _wan(x['b']),
                               'sell': _wan(x['s'])} for x in acted]}
            (current if a['net'] > 0 else exited).append(rec)
        current.sort(key=lambda r: -r['net'])
        exited.sort(key=lambda r: r['net'])
        out[tag] = {'style': SEATS[tag][0], 'current': current,
                    'exited': exited, 'dormant': dormant}

    hold_map = {}
    for tag, d in out.items():
        for r in d['current']:
            hold_map.setdefault(r['code'], {'name': r['name'], 'seats': []})
            hold_map[r['code']]['seats'].append(tag)
    overlap = [{'code': c, 'name': v['name'], 'seats': sorted(v['seats']),
                'count': len(v['seats'])}
               for c, v in hold_map.items() if len(v['seats']) >= 2]
    overlap.sort(key=lambda x: (-x['count'], x['code']))
    return {'asof': asof, 'window': sorted(win),
            'seats': out, 'overlap': overlap}


def report(ledger):
    w = lambda x: round(x / 10000)
    rows = sorted(((c, g, g['_score']) for c, g in ledger['stocks'].items()),
                  key=lambda z: -z[2]['score'])
    print('台账 %s ~ %s ｜ 快照 %d 日 ｜ 个股 %d 只 ｜ 信号窗口=最近%d自然日\n'
          % (ledger['since'], ledger['updated'], len(ledger['daily']), len(rows), FRESH_DAYS))

    print('===== 各重点席位 · 买卖双向持仓反推（累计买/卖/净，万元）=====')
    hv = seat_holdings_view(ledger)
    for tag in SEATS:
        v = hv[tag]
        if not (v['hold'] or v['closed'] or v['reduce']):
            continue
        print('【%s·%s】仍持有 %d ｜ 基本兑现 %d ｜ 净卖出 %d'
              % (tag, v['style'], len(v['hold']), len(v['closed']), len(v['reduce'])))
        for r in v['hold']:
            print('   持 %s %s 买%d 卖%d 净%d' % (r['code'], r['name'], r['buy'], r['sell'], r['net']))
        for r in v['reduce']:
            extra = '（%s）' % r['note'] if r.get('note') else ''
            print('   减 %s %s 买%d 卖%d 净%d%s' % (r['code'], r['name'], r['buy'], r['sell'], r['net'], extra))
        if v['closed']:
            print('   兑 %s' % '、'.join('%s%s' % (r['code'], r['name']) for r in v['closed']))

    print('\n===== 当前活跃 · 合力股（席位评分 × 位置/打法，万元）=====')
    print('%-7s %-7s %4s %-6s %-9s %6s %-18s %-7s'
          % ('代码', '名称', '评分', '信号', '位置', '回撤%', '净买席位', '机构/北向'))
    detail = []
    for code, g, s in rows:
        if not s['active']:
            continue
        p = g.get('position')
        pos = p['pos'] if p else '-'
        dd = ('%s' % p['dd']) if p else '-'
        fl = ('机构' if s['inst'] else '') + ('/北向' if s['north'] else '')
        print('%-7s %-7s %4d %-6s %-9s %6s %-18s %-7s %s'
              % (code, g['name'][:7], s['score'], s['sig'], pos, dd,
                 '/'.join(s['buyers'])[:18], fl or '无', '★三重' if s['triple'] else ''))
        if p and s['sig'] in ('强跟随', '谨慎低吸'):
            detail.append((code, g, s, p))

    print('\n--- 强跟随/谨慎票 · 打法与关键价位（精确异动另跑 abnormal_monitor，板块成色核对公告）---')
    for code, g, s, p in detail:
        print('● %s %s（%s %d分）%s' % (code, g['name'], s['sig'], s['score'],
              '★三重确认' if s['triple'] else ''))
        print('   打法：%s' % p['play'])
        print('   支撑 %s / 压力 %s ｜ 30日累计 %s%% ｜ 当日 %s%% 下影%s%% 量比%s'
              % (p['support'], p['press'], p['gain30'], p['chg'], p['lower_shadow'], p['volratio']))
        print('   均线 MA5=%s MA10=%s MA20=%s' % (p['ma5'], p['ma10'], p['ma20']))

    stale = sum(1 for _, _, s in rows if not s['active'])
    print('\n观察（窗口内无上榜，明面筹码未确认兑现）：%d 只' % stale)


def main():
    args = sys.argv[1:]
    ledger = load_ledger()
    if not (args and args[0] == 'rebuild'):
        td = args[0] if args and args[0][0].isdigit() else datetime.date.today().isoformat()
        snap = fetch_day(td)
        ledger['daily'][td] = snap          # 覆盖快照，可安全重跑
        print('快照 %s：%d 只主板票' % (td, len(snap)))
    rebuild(ledger)
    enrich(ledger)
    json.dump(ledger, open(LEDGER, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    report(ledger)


if __name__ == '__main__':
    main()
