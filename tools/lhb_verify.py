#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
龙虎榜权威核查工具（体系 5.4 配套）
从东方财富 datacenter 拉取指定日期全量营业部买卖明细，按监测席位反查，
用于核对复盘卡席位数据，防止自媒体单一来源误报。

用法：
  python3 tools/lhb_verify.py                 # 核查最近交易日
  python3 tools/lhb_verify.py 2026-12-28      # 核查指定日期
输出：每个监测席位当日在全部龙虎榜个股上的买入/卖出/净额（万元），未上榜显式标注。
"""
import json, sys, time, urllib.request

SEATS = {
    '章盟主': ['长宁区江苏路'],
    '作手新一': ['太平南路', '紫阳东路'],
    '国新北': ['国新证券股份有限公司北京分公司'],
    '彩田路(溢价系)': ['彩田路', '文一西路', '湘江中路'],
    '安贞门': ['安贞门'],
    '知春路': ['知春路'],
    '温州帮(平安浙江)': ['平安证券股份有限公司浙江分公司'],
    '呼家楼': ['呼家楼'],
    '陈小群': ['黄河路'],
    '桑田路': ['桑田路'],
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
           % (page_size, report, urllib.request.quote(flt)))
    return _get(url)

def verify(trade_date):
    summ = _api('RPT_BILLBOARD_DAILYDETAILS',
                "(TRADE_DATE>='%s')(TRADE_DATE<='%s')" % (trade_date, trade_date))
    db = {}
    for r in summ:
        tid = r['TRADE_ID']
        buys = _api('RPT_BILLBOARD_DAILYDETAILSBUY', "(TRADE_ID=%s)" % tid, 50)
        time.sleep(0.2)
        sells = _api('RPT_BILLBOARD_DAILYDETAILSSELL', "(TRADE_ID=%s)" % tid, 50)
        time.sleep(0.2)
        code = r['SECURITY_CODE']
        db.setdefault(code, {'name': r['SECURITY_NAME_ABBR'], 'expl': r['EXPLANATION'], 'recs': {}})
        for x in buys + sells:
            db[code]['recs'].setdefault(x['OPERATEDEPT_NAME'], {'buy': 0, 'sell': 0})
            db[code]['recs'][x['OPERATEDEPT_NAME']]['buy'] += x.get('BUY') or 0
            db[code]['recs'][x['OPERATEDEPT_NAME']]['sell'] += x.get('SELL') or 0

    w = lambda x: round(x / 10000)
    for seat, kws in SEATS.items():
        print('\n===== %s =====' % seat)
        hit = False
        for code, info in db.items():
            for dept, v in info['recs'].items():
                if any(k in dept for k in kws):
                    hit = True
                    tag = '3日' if '三个交易日' in info['expl'] else '日 '
                    print("[%s] %s(%s) 买%6d 卖%6d 净%6d"
                          % (tag, info['name'], code, w(v['buy']), w(v['sell']), w(v['buy'] - v['sell'])))
        if not hit:
            print('当日未上榜（全量龙虎榜无匹配）')

if __name__ == '__main__':
    d = sys.argv[1] if len(sys.argv) > 1 else time.strftime('%Y-%m-%d')
    print('龙虎榜核查日期：', d)
    verify(d)
