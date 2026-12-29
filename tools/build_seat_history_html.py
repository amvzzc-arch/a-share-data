#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取 state/seat_history_*.json，生成可交互席位历史侦查 HTML。"""
import json, os, sys, glob, datetime

ROOT = os.path.dirname(os.path.dirname(__file__))
STYLE = {
    '彩田路': '溢价·锁仓系', '文一西路': '溢价·锁仓系', '湘江中路': '溢价·锁仓系',
    '安贞门': '砸盘王·隔日', '知春路': '砸盘王·隔日',
    '章盟主': '大体量·高频', '国新北': '大体量·高频',
    '陈小群': '快进快出', '温州帮': '广撒网·一日游',
    '作手新一': '综合·短线', '桑田路': '综合·短线',
}
HOLD = {'002197': '证通电子', '002491': '通鼎互联', '002045': '国光电器'}


def latest_json():
    fs = sorted(glob.glob(os.path.join(ROOT, 'state', 'seat_history_*.json')))
    return fs[-1]


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else latest_json()
    d = json.load(open(src, encoding='utf-8'))
    names, seats = d['names'], d['seats']

    overview = []
    for tag, r in seats.items():
        day = r['day']
        tb = sum(x['buy'] for x in day)
        ts = sum(x['sell'] for x in day)
        by = {}
        for x in day:
            by.setdefault(x['stock'], []).append(x['date'])
        flip = sum(1 for v in by.values() if len(v) >= 2)
        nstock = len(by)
        overview.append({
            'tag': tag, 'code': r['code'], 'buy': tb, 'sell': ts, 'net': tb - ts,
            'times': len(day), 'nstock': nstock,
            'flip': round(100 * flip / nstock) if nstock else 0,
            'style': STYLE.get(tag, '综合'),
        })
    overview.sort(key=lambda x: -x['net'])

    # 持仓专项
    hold_view = {}
    for code, nm in HOLD.items():
        rec = []
        for tag, r in seats.items():
            for x in r['day']:
                if x['stock'] == code:
                    rec.append({'date': x['date'], 'tag': tag,
                                'buy': x['buy'], 'sell': x['sell'], 'net': x['buy'] - x['sell']})
        hold_view[code] = {'name': nm, 'rec': sorted(rec, key=lambda z: z['date'])}

    payload = {'range': d['range'], 'names': names, 'overview': overview,
               'hold': hold_view,
               'seats': {tag: {'code': r['code'], 'style': STYLE.get(tag, '综合'),
                               'day': r['day'], 'd3': r['d3']} for tag, r in seats.items()}}
    data_js = json.dumps(payload, ensure_ascii=False)
    today = datetime.date.today().isoformat()

    html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>游资席位历史全量买卖侦查</title>
<style>
:root{--bg:#0d1117;--card:#161b22;--line:#2a313c;--tx:#e6edf3;--mut:#8b949e;--red:#f85149;--grn:#3fb950;--gold:#d29922;--blue:#58a6ff}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--tx);font-family:'Noto Sans SC',-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;font-size:13px;line-height:1.5;padding:22px;max-width:1280px;margin:0 auto}
h1{font-size:21px;font-weight:700;margin-bottom:4px}
.sub{color:var(--mut);font-size:12px;margin-bottom:16px}
.note{background:#1c2330;border:1px solid var(--line);border-left:3px solid var(--gold);border-radius:8px;padding:10px 14px;margin-bottom:20px;color:#c9d1d9;font-size:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:18px}
.card h2{font-size:15px;margin-bottom:12px;display:flex;align-items:center;gap:8px}
.search{width:100%;background:var(--bg);border:1px solid var(--line);border-radius:8px;color:var(--tx);padding:9px 12px;font-size:13px;margin-bottom:14px}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{padding:7px 8px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap}
th:first-child,td:first-child,th.l,td.l{text-align:left}
th{color:var(--mut);font-weight:500;cursor:pointer;user-select:none}
tbody tr:hover{background:#1c2330}
.red{color:var(--red)}.grn{color:var(--grn)}.gold{color:var(--gold)}.blue{color:var(--blue)}.mut{color:var(--mut)}
.tagpill{display:inline-block;background:#21304a;color:var(--blue);border-radius:20px;padding:1px 9px;font-size:11px}
.seat-head{display:flex;align-items:center;justify-content:space-between;cursor:pointer;user-select:none}
.seat-head h2{margin:0}
.seat-sum{color:var(--mut);font-size:12px}
.chev{transition:transform .2s;color:var(--mut)}
.seat.open .chev{transform:rotate(90deg)}
.seat-body{display:none;margin-top:14px}
.seat.open .seat-body{display:block}
.tabs{display:flex;gap:8px;margin-bottom:10px}
.tab{background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:5px 14px;cursor:pointer;font-size:12px;color:var(--mut)}
.tab.on{background:#21304a;color:var(--blue);border-color:var(--blue)}
.ovlink{cursor:pointer;color:var(--blue)}
.ovlink:hover{text-decoration:underline}
.hold-flag{font-size:11px;border-radius:6px;padding:2px 8px;margin-left:6px}
.flag-warn{background:#3a2222;color:var(--red)}
.flag-good{background:#16331f;color:var(--grn)}
.foot{color:var(--mut);font-size:11px;text-align:center;margin-top:24px;line-height:1.8}
</style></head><body>
<h1>游资席位历史全量买卖侦查</h1>
<div class="sub">数据区间 __RANGE__ ｜ 生成于 __TODAY__ ｜ 金额单位：万元（东财原始元值换算）</div>
<div class="note">
<b>口径说明：</b>① 数据来自东方财富龙虎榜营业部明细，按营业部代码跨日期回溯，已对「同日同票多榜单」重复记录去重；② <b>单日榜</b>为当日真实买卖、用于时间线与汇总，<b>3日榜</b>为累计口径、单独列示不与单日累加；③ 红=净买/正向，绿=净卖/负向；④ 本页仅为数据整理与跟踪，不构成投资建议。
</div>

<div class="card">
<h2>① 重点席位总览（按净买入排序，点击席位名查看明细）</h2>
<input class="search" id="globalSearch" placeholder="全局搜索：输入股票名称或代码，过滤下方全部时间线…">
<table id="ovTable"><thead><tr>
<th class="l">席位</th><th>风格</th><th>累计买</th><th>累计卖</th><th>净买入</th><th>上榜次数</th><th>个股数</th><th>隔日率</th>
</tr></thead><tbody></tbody></table>
</div>

<div class="card">
<h2>② 持仓三票 · 历史席位信号</h2>
<div id="holdBox"></div>
</div>

<div id="seatBox"></div>

<div class="foot">
数据来源：东方财富 datacenter 龙虎榜营业部明细（RPT_BILLBOARD_DAILYDETAILSBUY/SELL、RPT_BILLBOARD_OPERATEDEPT）<br>
证券简称经腾讯行情补全 ｜ 工具：tools/seat_history.py（取数）、tools/build_seat_history_html.py（生成）<br>
仅作信息整理与提醒，不构成投资建议；据此操作风险自担。
</div>

<script>
const DATA = __PAYLOAD__;
const W = v => Math.round(v/10000);
const fmt = v => v.toLocaleString('zh-CN');
const cls = v => v>0?'red':(v<0?'grn':'mut');
const arrow = v => v>0?'净买':'净卖';
let filterText = '';

// 总览
(function(){
  const tb = document.querySelector('#ovTable tbody');
  DATA.overview.forEach(o=>{
    const tr=document.createElement('tr');
    tr.innerHTML=`<td class="l"><span class="ovlink" data-seat="${o.tag}">${o.tag}</span></td>
      <td><span class="tagpill">${o.style}</span></td>
      <td>${fmt(W(o.buy))}</td><td>${fmt(W(o.sell))}</td>
      <td class="${cls(o.net)}">${fmt(W(o.net))}</td><td>${o.times}</td><td>${o.nstock}</td>
      <td class="${o.flip>=45?'gold':''}">${o.flip}%</td>`;
    tb.appendChild(tr);
  });
  tb.querySelectorAll('.ovlink').forEach(el=>el.onclick=()=>{
    const sec=document.getElementById('seat-'+el.dataset.seat);
    sec.classList.add('open'); sec.scrollIntoView({behavior:'smooth',block:'start'});
  });
})();

// 持仓
(function(){
  const box=document.getElementById('holdBox');
  Object.entries(DATA.hold).forEach(([code,h])=>{
    const tags=[...new Set(h.rec.map(r=>r.tag))];
    const div=document.createElement('div');
    let head=`<div style="margin:10px 0 6px"><b>${h.name}（${code}）</b></div>`;
    let rows=h.rec.map(r=>`<tr><td>${r.date}</td><td class="l">${r.tag}</td>
      <td>${fmt(W(r.buy))}</td><td>${fmt(W(r.sell))}</td>
      <td class="${cls(r.net)}">${fmt(W(r.net))}</td></tr>`).join('');
    div.innerHTML=head+`<table><thead><tr><th>日期</th><th class="l">席位</th><th>买</th><th>卖</th><th>净</th></tr></thead><tbody>${rows||'<tr><td colspan=5 class="mut">无重点席位单日上榜记录</td></tr>'}</tbody></table>`;
    box.appendChild(div);
  });
})();

// 各席位
function seatTable(rows){
  const nm=DATA.names;
  let shown=rows.filter(x=>{
    if(!filterText) return true;
    const n=nm[x.stock]||'';
    return n.includes(filterText)||x.stock.includes(filterText);
  });
  if(!shown.length) return '<div class="mut" style="padding:8px">无匹配记录</div>';
  return '<table><thead><tr><th>日期</th><th class="l">股票</th><th>方向</th><th>买</th><th>卖</th><th>净</th></tr></thead><tbody>'+
    shown.map(x=>{const net=x.buy-x.sell;return `<tr><td>${x.date}</td>
      <td class="l">${nm[x.stock]||'?'}<span class="mut"> ${x.stock}</span></td>
      <td class="${cls(net)}">${arrow(net)}</td><td>${fmt(W(x.buy))}</td><td>${fmt(W(x.sell))}</td>
      <td class="${cls(net)}">${fmt(W(net))}</td></tr>`;}).join('')+'</tbody></table>';
}

Object.entries(DATA.seats).forEach(([tag,s])=>{
  const tb=s.day.reduce((a,x)=>a+x.buy,0), ts=s.day.reduce((a,x)=>a+x.sell,0);
  const card=document.createElement('div');
  card.className='card seat'; card.id='seat-'+tag;
  card.innerHTML=`<div class="seat-head">
      <h2><span class="chev">▶</span>${tag} <span class="tagpill">${s.style}</span></h2>
      <span class="seat-sum">净 <b class="${cls(tb-ts)}">${fmt(W(tb-ts))}</b> 万 ｜ 买${fmt(W(tb))} / 卖${fmt(W(ts))} ｜ 单日${s.day.length}条</span>
    </div>
    <div class="seat-body">
      <div class="tabs"><div class="tab on" data-k="day">单日榜 ${s.day.length}</div>
      <div class="tab" data-k="d3">3日榜 ${s.d3.length}</div></div>
      <div class="tbl-day"></div><div class="tbl-d3" style="display:none"></div>
    </div>`;
  card.querySelector('.seat-head').onclick=()=>card.classList.toggle('open');
  const tabs=card.querySelectorAll('.tab');
  const dEl=card.querySelector('.tbl-day'), tEl=card.querySelector('.tbl-d3');
  dEl.innerHTML=seatTable(s.day); tEl.innerHTML=seatTable(s.d3);
  tabs.forEach(t=>t.onclick=()=>{
    tabs.forEach(z=>z.classList.remove('on')); t.classList.add('on');
    const isDay=t.dataset.k==='day';
    dEl.style.display=isDay?'block':'none'; tEl.style.display=isDay?'none':'block';
  });
  document.getElementById('seatBox').appendChild(card);
});

document.getElementById('globalSearch').addEventListener('input',e=>{
  filterText=e.target.value.trim();
  document.querySelectorAll('.seat').forEach(card=>{
    const tag=card.id.replace('seat-',''); const s=DATA.seats[tag];
    card.querySelector('.tbl-day').innerHTML=seatTable(s.day);
    card.querySelector('.tbl-d3').innerHTML=seatTable(s.d3);
  });
});
</script></body></html>"""

    html = (html.replace('__RANGE__', d['range']).replace('__TODAY__', today)
                .replace('__PAYLOAD__', data_js))
    out = os.path.join(ROOT, 'review', '席位历史侦查_%s.html' % today)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, 'w', encoding='utf-8').write(html)
    print('已生成：', out, '大小 %.1f KB' % (len(html.encode()) / 1024))


if __name__ == '__main__':
    main()
