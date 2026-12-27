import { esc, qty, date, formatName, subject, key, days } from './common.js'
import { analyse, parseMeetings, quality } from './planner.js'
import { optionsFor } from './schedule.js'

const states = [
  ['open','开放','#168675'], ['waitlist','候补','#d9902c'],
  ['closed','关闭','#8b6ad3'], ['unknown','未知','#dce1ec']
]

export function distribution(rows) {
  const subjects=new Map(), seen=new Set(), status={open:0,closed:0,waitlist:0,unknown:0}
  const daily=Array(7).fill(0)
  for (const r of rows) {
    const id=subject(r)
    if (!seen.has(r.code)) subjects.set(id,(subjects.get(id)||0)+1)
    seen.add(r.code)
    status[Object.hasOwn(status,r.status)?r.status:'unknown']++
    for (const day of new Set(parseMeetings(r).map(m=>m.day))) daily[day-1]++
  }
  const ranked=[...subjects].sort(([a,n],[b,m])=>m-n||a.localeCompare(b))
  return {ranked,daily,status}
}

function ring(status,total) {
  let cursor=0
  const sectors=states.map(([k,,color])=>{
    const first=cursor
    cursor+=status[k]*100/(total||1)
    return color+' '+first+'% '+cursor+'%'
  })
  return `<div class="statusChart">
    <div class="donut" aria-hidden="true" style="background:conic-gradient(${sectors.join(',')})">
      <div><b>${qty(total)}</b><small>个教学班</small></div></div>
    <div class="statusLegend">${states.map(([id,label,color])=>`<div><span><i style="background:${color}"></i>${label}</span><b>${qty(status[id])}</b></div>`).join('')}</div>
    </div>`
}

function planSummary(data,name,index) {
  const plan=data.plans[name]||{items:[]}
  const selected=plan.items.map(k=>index.get(k)).filter(Boolean)
  const stats=analyse(selected)
  const {locks,candidates}=optionsFor(plan)
  const missing=plan.items.length-selected.length
  return `<div class="planSummary">
    <div><strong>方案 ${name}</strong><small>${locks.length} 锁班 · ${candidates.length} 候选</small></div>
    <div><b>${selected.length}</b> 班<span>${stats.credits} 学分</span>
      <small class="${stats.conflicts.length||missing?'conflict':''}">${missing?missing+' 班未收录':stats.conflicts.length?stats.conflicts.length+' 项冲突或待核':selected.length?'查看约束与偏好':'尚未选班'}</small></div>
    <button class="plain" data-plan="${name}" aria-label="查看方案 ${name}">查看 →</button>
  </div>`
}

export function overview(data, meta, snapshots) {
  const rows=data.rows, index=new Map(rows.map(r=>[key(r),r]))
  const {ranked,daily,status}=distribution(rows), q=quality(rows)
  const latest=snapshots.filter(s=>s.term===data.term)
  const metrics=[
    [qty(meta.courses),'课程','去重课号'],
    [qty(rows.length),'教学班',qty(status.open)+' 班标为开放'],
    [qty(ranked.length),'有开课的学科',qty(meta.subjects.length)+' 个收录学科'],
    [qty(latest.length),'本学期版本','正在查看 #'+meta.id]
  ]
  const max=Math.max(1,...daily)
  const note=meta.complete?'仅统计此快照中收录的课程。':'此版本只覆盖部分范围，缺少记录不代表未开课。'
  return `<div class="statCards">${metrics.map(([n,label,hint])=>
      `<div class="panel"><span>${label}</span><b>${n}</b><small>${esc(hint)}</small></div>`).join('')}</div>
    <div class="reportGrid">
      <article class="panel">
        <div class="row"><h2>开课最多的学科</h2><button class="plain" data-go="browse">全部开课 →</button></div>
        <small>按课程数排序，点击学科查看班次。</small>
        <div class="ranked">${ranked.slice(0,7).map(([code,n])=>
          `<button data-subject="${esc(code)}"><strong>${esc(code)}</strong><span><i style="width:${100*n/ranked[0][1]}%"></i></span><b>${qty(n)}</b></button>`).join('')}</div>
      </article>
      <article class="panel">
        <div class="row"><h2>教学班状态</h2><button class="plain" data-openonly>查看开放 →</button></div>
        <small>以采集时的标记为准，实际余位请到 SIS 核对。</small>
        ${ring(status,rows.length)}
        <div class="checks"><span>时段待核 <b>${qty(q.missingTime)}</b></span><span>余量未知 <b>${qty(q.missingCapacity)}</b></span><span>课程学分缺失 <b>${qty(q.missingUnits)}</b></span></div>
      </article>
      <article class="panel">
        <h2>一周开课分布</h2><small>同班同日只算一次，点击星期查看当天班次。</small>
        <div class="daily">${daily.map((count,i)=>`<button data-day="${i+1}"><b>${qty(count)}</b>
          <span><i style="height:${count*100/max}%"></i></span>周${days[i]}</button>`).join('')}</div>
      </article>
      <article class="panel">
        <h2>本机方案</h2><small>各方案共用本学期的开课版本。学分只统计已知值。</small>
        ${['A','B','C'].map(n=>planSummary(data,n,index)).join('')}
      </article>
    </div>
    <article class="panel lastSnapshot"><div>
      <strong>${esc(data.term)} · ${formatName(meta)} · ${esc(meta.source)}</strong>
      <small>采集 ${esc(date(meta.observed))}　保存 ${esc(date(meta.created))}　${note}</small>
    </div><button class="border" data-go="history">查看版本差异</button></article>`
}
