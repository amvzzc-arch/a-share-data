#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
龙虎榜全景工具（体系 5.4 配套）
拉取指定日期全量龙虎榜营业部买卖明细，按个股聚合，识别机构/沪深股通/知名游资，
输出主板非ST个股的资金方向与重点票前五明细。

用法：
  python3 tools/lhb_panorama.py             # 最近交易日
  python3 tools/lhb_panorama.py 2026-12-29  # 指定日期
"""
import json, sys, time, re, urllib.request, urllib.parse

# 知名游资/席位关键词（标签: 关键词列表）
FAMOUS = {
    '章盟主': ['江苏路'],
    '作手新一': ['太平南路', '紫阳东路'],
    '赵老哥': ['绍兴', '银河证券绍兴'],
    '孙哥(溧阳路)': ['溧阳路'],
    '炒股养家': ['华鑫证券上海分公司', '宛平南路', '茅台路', '红宝石', '浦雪路', '华鑫证券有限责任公司上海分公司'],
    '上塘路': ['上塘路'],
    '桑田路': ['桑田路'],
    '方新侠': ['兴业证券陕西', '陕西分公司'],
    '呼家楼': ['呼家楼'],
    '成都系': ['成都北一环', '成都'],
    '炒新一族': ['武定路'],
    '量化(中金)': ['中国国际金融上海分公司', '中金上海'],
    '量化(华泰总部)': ['华泰证券股份有限公司总部'],
    '拉萨天团': ['东方财富证券拉萨', '拉萨团结', '拉萨东环'],
    '消闲派': ['华鑫证券深圳分公司'],
    '彩田路(溢价系)': ['彩田路', '文一西路', '湘江中路'],
    '安贞门': ['安贞门'],
    '知春路': ['知春路'],
    '国新北': ['国新证券股份有限公司北京分公司'],
}

def _get(url, retry=3):
    for _ in range(retry):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            d = json.load(urllib.request.urlopen(req, timeout=30))
            if d.get('success'):
                return d['result']['data']
        except Exception:
            time.sleep(2)
    return []

def _api(report, flt, page_size=1000):
    url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?sortColumns=SECURITY_CODE"
           "&sortTypes=1&pageSize=%d&pageNumber=1&reportName=%s&columns=ALL&source=WEB&client=WEB&filter=%s"
           % (page_size, report, urllib.parse.quote(flt)))
    return _get(url)

def seat_tag(dept):
    if '机构专用' in dept:
        return '机构'
    if '股通' in dept or '港股通' in dept:
        return '沪深股通'
    for tag, kws in FAMOUS.items():
        if any(k in dept for k in kws):
            return tag
    return ''

def main(td):
    summ = _api('RPT_BILLBOARD_DAILYDETAILS',
                "(TRADE_DATE>='%s')(TRADE_DATE<='%s')" % (td, td))
    # 按票聚合
    stocks = {}
    for r in summ:
        code = r['SECURITY_CODE']
        s = stocks.setdefault(code, {'name': r['SECURITY_NAME_ABBR'], 'expl': set(),
                                     'tids': set(), 'depts': {}})
        s['expl'].add(r['EXPLANATION'])
        s['tids'].add(r['TRADE_ID'])
    for code, s in stocks.items():
        for tid in s['tids']:
            for x in _api('RPT_BILLBOARD_DAILYDETAILSBUY', "(TRADE_ID=%s)" % tid, 50):
                d = s['depts'].setdefault(x['OPERATEDEPT_NAME'], {'buy': 0, 'sell': 0})
                d['buy'] += x.get('BUY') or 0
            time.sleep(0.15)
            for x in _api('RPT_BILLBOARD_DAILYDETAILSSELL', "(TRADE_ID=%s)" % tid, 50):
                d = s['depts'].setdefault(x['OPERATEDEPT_NAME'], {'buy': 0, 'sell': 0})
                d['sell'] += x.get('SELL') or 0
            time.sleep(0.15)

    # 仅主板非ST（沪深 60/000/001/002/003，排除ST、转债、B股、北交所）
    def is_main(code, name):
        if not re.match(r'^(60|000|001|002|003)', code):
            return False
        if 'ST' in name or 'B' in name and name.endswith('B'):
            return False
        return True

    rows = []
    for code, s in stocks.items():
        if not is_main(code, s['name']):
            continue
        tot_b = sum(v['buy'] for v in s['depts'].values())
        tot_s = sum(v['sell'] for v in s['depts'].values())
        inst_b = sum(v['buy'] for d, v in s['depts'].items() if '机构专用' in d)
        inst_s = sum(v['sell'] for d, v in s['depts'].items() if '机构专用' in d)
        tags = sorted({t for d in s['depts'] for t in [seat_tag(d)] if t and t not in ('机构', '沪深股通')})
        gt = sum((v['buy'] - v['sell']) for d, v in s['depts'].items() if '股通' in d)
        rows.append((code, s, tot_b - tot_s, inst_b - inst_s, gt, tags))
    rows.sort(key=lambda x: -x[2])

    w = lambda x: round(x / 10000)
    print('============ 主板非ST龙虎榜净买排序（万元）============')
    for code, s, net, inst, gt, tags in rows:
        up = '涨' if any('涨幅' in e or '涨幅偏离' in e for e in s['expl']) else '跌'
        print('%s %s[%s] 净%7d 机构净%7d 股通净%7d %s %s'
              % (code, s['name'], up, w(net), w(inst), w(gt), '|' + '/'.join(tags) if tags else '', ''))

    print('\n============ 重点票买卖明细（前5席位，万元）============')
    focus = [c for c in ['002197', '002491', '002045', '000066', '002212', '002439', '600271'] if c in stocks]
    for code in focus:
        s = stocks[code]
        print('\n----- %s %s -----' % (code, s['name']))
        items = sorted(s['depts'].items(), key=lambda kv: -(kv[1]['buy'] - kv[1]['sell']))
        for dept, v in items[:8]:
            tag = seat_tag(dept)
            print('  %-34s 买%7d 卖%7d 净%7d %s'
                  % (dept[:34], w(v['buy']), w(v['sell']), w(v['buy'] - v['sell']), ('[' + tag + ']') if tag else ''))

if __name__ == '__main__':
    d = sys.argv[1] if len(sys.argv) > 1 else time.strftime('%Y-%m-%d')
    print('龙虎榜全景日期：', d)
    main(d)
