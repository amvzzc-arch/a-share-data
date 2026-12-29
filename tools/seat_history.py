#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
游资席位历史全量买卖侦查工具
按营业部代码从东财 datacenter 拉取近 N 月全部龙虎榜记录，
区分单日/3日口径，去重（同日同票多榜单金额一致），补证券简称，
输出逐席位时间线与汇总，并保存 JSON。

用法：
  python3 tools/seat_history.py                 # 近3月，全部重点席位
  python3 tools/seat_history.py 6               # 近6月
  python3 tools/seat_history.py 3 安贞门 章盟主  # 近3月，指定席位
"""
import json, sys, time, urllib.request, urllib.parse, os, datetime

# 监测席位（标签 -> 交易所全称）。彩田路为溢价系三席位。
SEAT_FULLNAME = {
    '安贞门': '国泰海通证券股份有限公司北京安贞门证券营业部',
    '知春路': '国泰海通证券股份有限公司北京知春路证券营业部',
    '彩田路': '华泰证券股份有限公司深圳彩田路证券营业部',
    '文一西路': '国泰海通证券股份有限公司杭州文一西路证券营业部',
    '湘江中路': '华泰证券股份有限公司长沙湘江中路证券营业部',
    '章盟主': '国泰海通证券股份有限公司上海长宁区江苏路证券营业部',
    '作手新一': '国泰海通证券股份有限公司南京太平南路证券营业部',
    '国新北': '国新证券股份有限公司北京分公司',
    '温州帮': '平安证券股份有限公司浙江分公司',
    '呼家楼': '中信证券股份有限公司北京呼家楼证券营业部',
    '陈小群': '中国银河证券股份有限公司大连黄河路证券营业部',
    '桑田路': '国盛证券股份有限公司宁波桑田路证券营业部',
}

CACHE = os.path.join(os.path.dirname(__file__), '.seat_code_cache.json')


def _get(url, retry=3):
    for _ in range(retry):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            d = json.load(urllib.request.urlopen(req, timeout=30))
            if d.get('success'):
                return d['result']['data']
            return []
        except Exception:
            time.sleep(1.5)
    return []


def _api(report, flt, page_size=500):
    url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?pageSize=%d&pageNumber=1"
           "&reportName=%s&columns=ALL&source=WEB&client=WEB&filter=%s"
           % (page_size, report, urllib.parse.quote(flt)))
    return _get(url)


def load_cache():
    if os.path.exists(CACHE):
        return json.load(open(CACHE, encoding='utf-8'))
    return {}


def save_cache(c):
    json.dump(c, open(CACHE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def resolve_code(tag, fullname, cache):
    if tag in cache:
        return cache[tag]
    # 近3月无统计时，依次回退近6月/近一年，仅用于解析代码
    for cyc in ('02', '03', '04'):
        rows = _api('RPT_BILLBOARD_OPERATEDEPT',
                    '(ORG_NAME="%s")(STATISTICSCYCLE="%s")' % (fullname, cyc), 5)
        if rows:
            code = str(rows[0]['OPERATEDEPT_CODE'])
            cache[tag] = code
            save_cache(cache)
            return code
    return None


def is_3day(expl):
    return ('三个交易日' in expl) or ('连续3' in expl) or ('连续 3' in expl)


def fetch_seat(code, start, end):
    """返回 (单日记录 dict, 3日记录 dict)，key=(date,stockcode)。"""
    day, d3 = {}, {}
    for rpt in ['RPT_BILLBOARD_DAILYDETAILSBUY', 'RPT_BILLBOARD_DAILYDETAILSSELL']:
        flt = "(OPERATEDEPT_CODE=%s)(TRADE_DATE>='%s')(TRADE_DATE<='%s')" % (code, start, end)
        for x in _api(rpt, flt, 500):
            b = x.get('BUY') or 0
            s = x.get('SELL') or 0
            key = (x['TRADE_DATE'][:10], x['SECURITY_CODE'])
            tgt = d3 if is_3day(x['EXPLANATION']) else day
            if key in tgt:  # 多榜单/买卖报表重复，取较大者（同口径金额一致）
                tgt[key]['buy'] = max(tgt[key]['buy'], b)
                tgt[key]['sell'] = max(tgt[key]['sell'], s)
            else:
                tgt[key] = {'buy': b, 'sell': s, 'expl': x['EXPLANATION']}
            time.sleep(0.05)
    return day, d3


def stock_names(codes):
    """腾讯批量取简称。"""
    out = {}
    pref = lambda c: ('sh' if c[0] == '6' else 'bj' if c[0] == '9' else 'sz') + c
    for i in range(0, len(codes), 40):
        batch = codes[i:i + 40]
        q = ','.join(pref(c) for c in batch)
        try:
            txt = urllib.request.urlopen(
                'https://qt.gtimg.cn/q=' + q, timeout=30).read().decode('gbk', 'ignore')
            for seg in txt.split(';'):
                if '~' in seg:
                    f = seg.split('~')
                    if len(f) > 2:
                        out[f[2]] = f[1]
        except Exception:
            pass
    return out


def main():
    months = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 3
    want = [a for a in sys.argv[2:]] if len(sys.argv) > 2 else list(SEAT_FULLNAME)
    end = datetime.date.today()
    start = (end - datetime.timedelta(days=30 * months + 5)).isoformat()
    cache = load_cache()
    result = {}
    allcodes = set()

    for tag in want:
        full = SEAT_FULLNAME[tag]
        code = resolve_code(tag, full, cache)
        if not code:
            print('\n##### %s：近3月无上榜/未解析到代码 #####'.center(40) % tag)
            continue
        day, d3 = fetch_seat(code, start, end.isoformat())
        result[tag] = {'code': code, 'day': [
            {'date': k[0], 'stock': k[1], **v} for k, v in sorted(day.items())],
            'd3': [{'date': k[0], 'stock': k[1], **v} for k, v in sorted(d3.items())]}
        allcodes |= {r['stock'] for r in result[tag]['day']} | {r['stock'] for r in result[tag]['d3']}
        print('已取 %s（code %s）：单日 %d 条，3日 %d 条' % (tag, code, len(day), len(d3)))

    names = stock_names(sorted(allcodes))
    w = lambda x: round(x / 10000)

    # 控制台输出
    for tag, r in result.items():
        print('\n==================== %s （code %s）====================' % (tag, r['code']))
        tb = sum(x['buy'] for x in r['day'])
        ts = sum(x['sell'] for x in r['day'])
        print('【单日汇总】累计买 %d 万 / 卖 %d 万 / 净 %d 万；上榜 %d 次、个股 %d 只'
              % (w(tb), w(ts), w(tb - ts), len(r['day']), len(set(x['stock'] for x in r['day']))))
        for x in r['day']:
            nm = names.get(x['stock'], '?')
            arrow = '净买' if x['buy'] >= x['sell'] else '净卖'
            print('  %s %s(%s) %s 买%6d 卖%6d 净%6d'
                  % (x['date'], nm, x['stock'], arrow, w(x['buy']), w(x['sell']), w(x['buy'] - x['sell'])))
        if r['d3']:
            print('  -- 3日榜（累计口径，不与单日累加）--')
            for x in r['d3']:
                print('  %s %s(%s) 买%6d 卖%6d 净%6d'
                      % (x['date'], names.get(x['stock'], '?'), x['stock'], w(x['buy']), w(x['sell']), w(x['buy'] - x['sell'])))

    # 保存 JSON
    outp = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'state',
                        'seat_history_%s.json' % end.isoformat())
    json.dump({'range': '%s~%s' % (start, end), 'names': names, 'seats': result},
              open(outp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\n已保存：', outp)


if __name__ == '__main__':
    main()
