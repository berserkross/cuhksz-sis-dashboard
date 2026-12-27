import { analyse, createSectionCheck, creditSummary, parseMeetings, toICS, placeMeetings } from './planner.js'
import { $, esc, api, key, free, label, date, subject, days, option, qty, currentId, createCourseList, formatName } from './common.js'
import { bindImports, showHistory } from './versions.js'
import { bindOnline } from './online.js'
import { bindPersonal } from './personal.js'
import { overview } from './overview.js'
import { bindSchedule, schedulePanel, optionsFor, pairingText, timeFilter, minutes } from './schedule.js'

const palette = ['#5545ca','#12816d','#bd632b','#b23d7b','#2673b6','#748124']
const rowsPerFrame = 64
const route=()=>[...document.querySelectorAll('nav button')].find(b=>b.dataset.tab===location.hash.slice(1))?.dataset.tab || 'browse'
let snapshots = [], sid, data, index, page = 1, name = 'A', tab = route(), busy = false
let items, selected, stats, timer, loadId = 0
let courseList, checkSection, browseId = 0
const perPage = 10
const plan = () => data.plans[name] || {items:[], revision:0}

function error(e) {
  $('error').hidden = false
  $('error').textContent = e.message + '。请检查本机服务或重新载入。'
}

function toast(message) {
  clearTimeout(timer)
  $('toast').textContent = message
  $('toast').hidden = false
  timer = setTimeout(() => $('toast').hidden = true, 2800)
}

function reset() {
  for (const id of ['q','subject','type','weekday','teacher','starts','ends']) $(id).value = ''
  $('sort').value = 'code'
  $('open').checked = $('safe').checked = false
  page = 1
}

async function load(id) {
  const version = ++loadId
  const select = $('snapshot'), layout = document.querySelector('.layout')
  // Keep the selector on the displayed snapshot until the new one is ready.
  if (sid != null) select.value = sid
  select.disabled = $('importBtn').disabled = layout.inert = true
  try {
    const list = await api('snapshots')
    if (version !== loadId) return false
    const next = id ?? currentId(list)
    if (!next) throw Error('没有可用快照，请先导入数据')
    const meta = list.find(s=>s.id===next)
    if (!meta) throw Error('所选快照已不可用')
    const snapshot = await api('snapshot?id='+next)
    if (version !== loadId) return false
    showSnapshot(list, meta, snapshot)
    return true
  } catch (e) {
    if (version !== loadId) return false
    throw e
  } finally {
    if (version === loadId) {
      select.disabled = $('importBtn').disabled = busy
      layout.inert = false
    }
  }
}

function showSnapshot(list, meta, snapshot) {
  // Reject incomplete responses before changing the active data or controls.
  const invalidPlan = p => !Array.isArray(p?.items) || (p.options &&
    (!Array.isArray(p.options.locks) || !Array.isArray(p.options.candidates)))
  if (snapshot?.term !== meta.term || (snapshot?.id != null && snapshot.id !== meta.id) ||
      !Array.isArray(meta.subjects) || !Array.isArray(snapshot?.rows) || snapshot.rows.length !== meta.total ||
      !snapshot.plans || typeof snapshot.plans !== 'object' || Array.isArray(snapshot.plans) ||
      Object.values(snapshot.plans).some(invalidPlan))
    throw Error('快照数据与所选版本不符')
  const nextIndex = new Map(), numbers = new Set()
  for (const r of snapshot.rows) {
    if (typeof r?.code !== 'string' || !/^[A-Z]{2,10}[0-9]{3,6}[A-Z]{0,3}$/.test(r.code) ||
        typeof r.number !== 'string' || !/^[0-9]{1,7}$/.test(r.number) || numbers.has(r.number))
      throw Error('快照班次标识不完整或重复')
    numbers.add(r.number)
    nextIndex.set(key(r), r)
  }
  sid = meta.id
  data = snapshot
  snapshots = list
  index = nextIndex
  courseList = createCourseList(data.rows)
  $('snapshot').innerHTML = list.map(s=>option(s.id,s.term+' · #'+s.id+' · '+formatName(s)+(s.active?' · 当前':' · 存档'))).join('')
  $('snapshot').value = sid
  const scope=({legacy:'旧版索引',file:'文件范围',course:'单课',subject:'局部',term:'学期快照',merged:'增量合并'})[meta.scope] || '范围待核'
  const source=meta.synthetic?'合成示例':meta.identity==='browser'?'SIS 查询':formatName(meta)
  $('stamp').textContent = source+' · '+scope+' · '+meta.subjects.length+' 学科 · '+qty(meta.total)+' 班'
  $('stamp').title = meta.source+'，采集 '+date(meta.observed)
  $('coverageTag').textContent = meta.synthetic?'合成示例':!meta.active?'历史版本':meta.complete?'当前快照':'局部数据'
  $('coverageTag').className='pill '+(meta.synthetic||!meta.complete?'waitlist':meta.active?'open':'')
  $('updated').textContent='采集 '+date(meta.observed)+' · 保存 '+date(meta.created)
  for (const [field, title, get] of [['subject','全部学科',subject],['type','全部类型',r=>r.type]]) {
    $(field).innerHTML = option('',title) + [...new Set(data.rows.map(get))].sort().map(x => option(x,x)).join('')
  }
  $('weekday').innerHTML = option('','全部日期') + days.map((d,i) => option(i+1,'周'+d)).join('') + option(-1,'时间待定')
  $('error').hidden = true
  reset()
  render()
}

function row(r, on, locked) {
  const {clash:c, hasMeetings} = checkSection(r)
  const time = hasMeetings ? esc(r.time).replaceAll(' | ','<br>') : '时间待定'
  const left = free(r)
  const state = ['open','closed','waitlist'].includes(r.status) ? r.status : ''
  const cap = left == null ? '余量未知' : left < 0 ? '超额 '+(-left) : '余 '+left+' / '+r.capacity
  return `<div class="section ${on?'added':''}">
    <div><button class="details" data-detail="${key(r)}">${esc(r.section)} · ${esc(r.type)}</button><small>#${r.number}</small></div>
    <div class="times">${time}${c?'<small class="conflict">'+esc(c)+'</small>':''}</div>
    <div>${esc(r.teachers || '教师待定')}<small>${esc(r.rooms || '教室待定')}</small></div>
    <div><span class="pill ${state}">${label(r)}</span><small>${cap}</small></div>
    <button class="toggle ${on?'on':''}" aria-pressed="${on}" data-toggle="${key(r)}" ${locked?'disabled':''}
    aria-label="${on?'移出':'加入'}方案 ${r.code} ${esc(r.section)}" title="${on?'移出方案':'加入本地方案'}">${on?'✓':'+'}</button>
  </div>`
}

function browse() {
  if (tab !== 'browse') return
  const version = ++browseId
  const day = Number($('weekday').value), safe = $('safe').checked
  const start=minutes($('starts').value,0), end=minutes($('ends').value,1440)
  $('timeHint').textContent=start>=end?'结束时间须晚于开始时间':day<0 && (start || end<1440)?'待定时段无法按起止时间筛选':''
  const {list,count} = courseList({
    query:$('q').value, department:$('subject').value, type:$('type').value,
    teacher:$('teacher').value, open:$('open').checked, sort:$('sort').value,
  }, r => {
    if (day === -1) return !safe && !start && end === 1440 && checkSection(r).unknown
    if (!timeFilter(r,day,start,end)) return false
    if (!safe) return true
    const {clash,unknown} = checkSection(r)
    return !clash && !unknown
  })
  const total = Math.max(1, Math.ceil(list.length/perPage))
  page = Math.min(page,total)
  $('count').textContent = qty(list.length)+' 门课程 · '+qty(count)+' 个教学班'
  const results = $('results'), visible = list.slice((page-1)*perPage,page*perPage)
  const {locks,candidates} = optionsFor(plan())
  const picked = new Set(items), locked = new Set(locks)
  results.innerHTML = visible.map(rows => {
    const r = rows[0], calc = creditSummary(rows)
    const units = calc.unknownCredits.length ? '学分待核' : calc.credits+' 学分'
    const added = candidates.includes(r.code)
    return `<article class="panel"><div class="coursehead"><span class="code">${r.code}</span>
      <h3>${esc(r.title)}</h3><span class="units">${units}</span>
      <button class="candidate ${added?'kept':''}" data-candidate="${r.code}" aria-pressed="${added}" aria-label="${added?'移除候选':'加为候选'} ${r.code}">${added?'✓ 已候选':'＋ 候选'}</button></div>
      </article>`
  }).join('') || '<div class="empty panel"><strong>没有符合条件的教学班</strong>试试缩短关键词或重置筛选</div>'
  $('pages').innerHTML = total<2 ? '' : `<button data-page="-1" ${page===1?'disabled':''}>上一页</button>
    ${page} / ${total}<button data-page="1" ${page===total?'disabled':''}>下一页</button>`

  // Keep ten courses per page, but yield between batches of section nodes.
  // A new filter, page, plan or snapshot supersedes all pending frames.
  let group = 0, offset = 0
  function appendRows() {
    if (version !== browseId || tab !== 'browse') return
    let remaining = rowsPerFrame
    while (remaining && group < visible.length) {
      const rows = visible[group]
      const batch = rows.slice(offset,offset+remaining)
      results.children[group].insertAdjacentHTML('beforeend', batch.map(r =>
        row(r,picked.has(key(r)),locked.has(key(r)))).join(''))
      remaining -= batch.length
      offset += batch.length
      if (offset === rows.length) {
        group++
        offset = 0
      }
    }
    if (group < visible.length) {
      results.setAttribute('aria-busy','true')
      requestAnimationFrame(appendRows)
    } else results.removeAttribute('aria-busy')
  }
  appendRows()
}

function showDetail(k) {
  const r = index.get(k)
  if (!r) return toast('班次未收录，请核对当前快照')
  const course=data.courses?.[r.code]
  const components=(course?.components||[]).map(c=>
    (c.label||c.type)+(c.required===true?' · 必选':c.required===false?' · 可选':' · 待核')).join(' / ')
  const fields = [['班次',r.section+' · '+r.type+' · #'+r.number],['授课教师',r.teachers],['上课时间',r.time],
    ['教学日期',r.dates],['教室',r.rooms],['学分',r.units],['状态',label(r)],
    ['讲辅关系',pairingText(r)],['教学组件',components],
    ['课程说明',course?.description],
    ...(course?.sample?[['样本范围','静态详情取自 '+course.sample+'，其他班次的资格与日期需另核。']]:[]),
    ['已选 / 容量',(r.enrolled||'未知')+' / '+(r.capacity||'未知')],['选课要求',r.requirements],['采集时间',r.seen]]
  $('detail').innerHTML = `<div class="row"><h2>${r.code} · ${esc(r.title)}</h2>
    <button class="close plain" aria-label="关闭">✕</button></div><dl>${fields.map(([t,v])=>
      '<dt>'+t+'</dt><dd>'+esc(v || '未提供')+'</dd>').join('')}</dl>
    <div class="inlineActions"><button class="primary" data-toggle="${k}" ${optionsFor(plan()).locks.includes(k)?'disabled':''}>${items.includes(k)?'移出':'加入'}本地方案 ${name}</button>
    ${items.includes(k)?`<button class="border" data-pin="${k}">${optionsFor(plan()).locks.includes(k)?'解锁':'锁定'}此班</button>`:''}
    <button class="border" data-lookup="${r.code}">查课程目录</button></div>`
  $('detail').showModal()
}

async function save(items, options, n=name, message) {
  if (busy) return
  const target=data, current=target.plans[n] || {revision:0}
  busy=true
  $('snapshot').disabled=$('importBtn').disabled=$('sisBtn').disabled=true
  try {
    const {revision}=await api('plan',{id:sid,name:n,items,options,revision:current.revision})
    target.plans[n]={revision,items,options}
    if (target!==data) return
    $('detail').close()
    $('error').hidden=true
    render()
    toast(message || '方案 '+n+' 已在本机保存')
  } catch (e) {
    $('detail').close()
    error(e)
    toast(e.message)
  } finally {
    busy=false
    $('snapshot').disabled=$('importBtn').disabled=$('sisBtn').disabled=false
  }
}

const flipped=(list,k)=>list.includes(k)?list.filter(x=>x!==k):[...list,k]

function toggle(k) {
  if (optionsFor(plan()).locks.includes(k)) return toast('请先解锁该教学班')
  return save(flipped(items,k), optionsFor(plan()))
}

function pin(k) {
  if (!items.includes(k)) return
  const options=optionsFor(plan())
  return save(items, {...options,locks:flipped(options.locks,k)})
}

function candidate(code) {
  const options=optionsFor(plan())
  const candidates=flipped(options.candidates,code)
  if (candidates.length>32) return toast('候选课程最多 32 门')
  return save(items, {...options,candidates},name,code+(candidates.includes(code)?' 已加到候选':' 已移出候选'))
}

function color(r) {
  return palette[[...new Set(selected.map(x=>x.code))].indexOf(r.code)%palette.length]
}

function sidebar() {
  document.querySelectorAll('#plans button').forEach(b=>b.classList.toggle('active', b.textContent===name))
  const missing = items.filter(k=>!index.has(k))
  const metrics = [[new Set(selected.map(r=>r.code)).size,'课程'],[stats.credits,'已知学分'],[stats.conflicts.length,'冲突']]
  $('metrics').innerHTML = metrics.map(([n,t])=>'<div><b>'+n+'</b><small>'+t+'</small></div>').join('')
  const meetings = selected.flatMap(r=>parseMeetings(r).map(m=>({...m,r})))
  $('mini').innerHTML = days.map((d,i)=>'<div class="day">'+d+Array.from({length:7},(_,h)=>{
    const hit = meetings.find(m=>m.day===i+1 && m.start<(10+h*2)*60 && m.end>(8+h*2)*60)
    return '<div class="slot" style="background:'+(hit?color(hit.r):'')+'"></div>'
  }).join('')+'</div>').join('')
  const alerts = stats.conflicts.map(c=>'#'+c.a+' 与 #'+c.b+' · '+c.reason)
  if (stats.unknown.length) alerts.push('时间未定，冲突无法排除 · '+stats.unknown.join('、'))
  if (stats.unknownCredits.length) alerts.push('学分待核 · '+stats.unknownCredits.join('、'))
  if (meetings.some(m=>!m.from)) alerts.push('部分日期不明，日历将跳过对应时段')
  if (missing.length) alerts.push('部分快照班号缺失，未计入课表')
  if (selected.some(r=>r.status!=='open')) alerts.push('含未开放或状态未知的班次')
  const rules=stats.warnings.filter(v=>/辅导班|多种教学组件/.test(v))
  const {locks,candidates}=optionsFor(plan())
  $('warnings').innerHTML = alerts.map(a=>'<div class="warn">'+esc(a)+'</div>').join('')+
    (rules.length ? `<details class="rules" ${rules.length<3?'open':''}><summary>讲辅与组件 · ${rules.length} 项</summary>
      ${rules.map(w=>'<small>'+esc(w)+'</small>').join('')}</details>` : '')
  $('candidateCount').hidden=!candidates.length
  $('candidateCount').textContent='候选 '+candidates.length+' 门 · 生成组合 →'
  $('picked').innerHTML = items.map(k=>{
    const r = index.get(k), pinned=locks.includes(k)
    return `<div class="picked row"><div style="--mark:${r?color(r):'#aaa'}">
      ${r?'<button class="details" data-detail="'+k+'">'+r.code+' '+esc(r.section)+'</button><small>'+esc(r.title)+'</small>':esc(k)+' 已缺失'}
      </div><button class="pin ${pinned?'kept':''}" aria-pressed="${pinned}" aria-label="${pinned?'解锁':'锁定'} ${esc(k)}" data-pin="${esc(k)}">${pinned?'已锁':'锁定'}</button>
      <button class="plain" aria-label="移除 ${esc(k)}" data-toggle="${esc(k)}" ${pinned?'disabled':''}>✕</button></div>`
  }).join('') || '<div class="empty"><strong>从一个教学班开始</strong>点击 ＋ 加入方案，查看时间冲突</div>'
  $('calendar').disabled = !meetings.some(m=>m.from)
  $('view').textContent = tab==='week' ? '返回检索 →' : '查看周课表 →'
}
function weekly() {
  const meetings = selected.flatMap(r=>parseMeetings(r).map(m=>({...m,r})))
  const first = Math.floor(Math.min(480,...meetings.map(m=>m.start))/60)
  const end = Math.ceil(Math.max(1260,...meetings.map(m=>m.end))/60)
  const hours = Array.from({length:end-first},(_,i)=>'<div class="hour">'+(i+first)+':00</div>').join('')
  const tracks = days.map((d,i)=>{
    const group = placeMeetings(meetings.filter(m=>m.day===i+1))
    return '<div class="track">'+group.map(m=>{
      const width = m.width, duration = m.end-m.start
      const clock = n => String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0')
      const lines = [m.r.code, m.r.section+' · '+clock(m.start), m.room]
      const description = [m.r.code,m.r.section,'周'+d,clock(m.start)+'–'+clock(m.end),m.room,'点击查看班次'].filter(Boolean).join(' ')
      const visible = duration >= 50 ? 3 : duration >= 36 ? 2 : 1
      return `<button class="meeting" data-detail="${key(m.r)}" aria-label="${esc(description)}" title="${esc(description)}"
        style="top:${m.start-first*60}px;height:${duration}px;left:${m.col*width}%;width:${width}%;--mark:${color(m.r)}">
        ${lines.slice(0,visible).filter(Boolean).map(line=>`<span>${esc(line)}</span>`).join('')}</button>`
    }).join('')+'</div>'
  }).join('')
  const context={id:sid,name,plan:plan(),plans:data.plans,index}
  $('week').innerHTML = `<div class="panel schedPanel">${schedulePanel(context)}</div>
    <div class="panel timetable">
    <div class="row"><h2>方案 ${name} · 周课表</h2><button class="plain" id="exportWeek" ${meetings.some(m=>m.from)?'':'disabled'}>导出日历 ↓</button></div>
    <p>深圳时间 · 叠加所有教学周。点课块查看日期，假期与临时调课需另行确认。</p>
    ${!meetings.length?'<div class="empty">尚无可排入课表的时段</div>':''}
    <div class="scroll" role="region" aria-label="课程周视图" tabindex="0"><div class="weekgrid"><span></span>${days.map(d=>'<b>周'+d+'</b>').join('')}<div>${hours}</div>${tracks}</div></div></div>`
  $('exportWeek').onclick=()=>$('calendar').click()
  bindSchedule(context, save, toast)
}

const current = () => snapshots.find(s=>s.id===sid)
const personal = bindPersonal(toast)
let catalog
async function openCatalog(resetList=false) {
  try {
    if (!catalog) {
      const {bindCatalog} = await import('./catalog.js')
      catalog ||= bindCatalog(current, async (term, code)=>{
        const dest = snapshots.find(s=>s.active && s.term===term && s.synthetic===($('catDemo').value==='true'))
        if (!dest) return toast('未找到开课版本，请重新载入。')
        try {
          if (dest.id!==sid && !(await load(dest.id))) return
          if (tab!=='catalog' || dest.id!==sid) return
          tab='browse'
          reset()
          $('q').value=code
          render()
          scrollTo(0,0)
        } catch(e) {error(e)}
      }, toast)
    }
    await catalog(resetList)
  } catch (e) { error(e) }
}

function render(resetList=false) {
  if (!data) return
  items = plan().items
  selected = items.map(k=>index.get(k)).filter(Boolean)
  stats = analyse(selected)
  for (const button of document.querySelectorAll('nav button')) {
    const active = button.dataset.tab===tab
    button.classList.toggle('active',active)
    $(button.dataset.tab).hidden = !active
    if (active) {
      button.setAttribute('aria-current','page')
      $('heading').textContent=button.dataset.title
      $('english').textContent=button.dataset.en
      document.title=button.dataset.title+' · SIS Dashboard'
    } else button.removeAttribute('aria-current')
  }
  document.body.dataset.view=tab
  document.querySelector('aside').hidden=!['browse','week'].includes(tab)
  $('demoHelp').hidden=!(current().synthetic && ['overview','browse'].includes(tab))
  if (route()!==tab) history.pushState(null,'','#'+tab)
  if (tab==='overview') $('overview').innerHTML=overview(data,current(),snapshots)
  sidebar()
  if (tab==='personal') personal.show()
  else personal.clear()
  if (tab==='browse') {
    checkSection = createSectionCheck(selected)
    browse()
  }
  if (tab==='catalog') openCatalog(resetList)
  if (tab==='week') weekly()
  if (tab==='history') showHistory(data,snapshots,sid,load,toast,error)
}

document.addEventListener('click', e=>{
  const b = e.target.closest('button')
  if (!b) return
  if (b.classList.contains('close')) return b.closest('dialog').close()
  if (!data) return
  if (busy) return
  if (b.dataset.subject || b.dataset.day || b.hasAttribute('data-openonly') || b.dataset.plan) {
    if (b.dataset.plan) { name=b.dataset.plan; tab='week' }
    else {
      tab='browse'
      reset()
      if (b.dataset.subject) $('subject').value=b.dataset.subject
      if (b.dataset.day) $('weekday').value=b.dataset.day
      if (b.hasAttribute('data-openonly')) $('open').checked=true
    }
    render()
    scrollTo(0,0)
    return
  }
  if (b.dataset.candidate) return candidate(b.dataset.candidate)
  if (b.dataset.pin) return pin(b.dataset.pin)
  if (b.dataset.lookup) {
    $('detail').close()
    $('catSearch').value=b.dataset.lookup
    $('catDemo').value=String(current().synthetic)
    $('catSubject').value=''
    tab='catalog'
    render(true)
    scrollTo(0,0)
    return
  }
  if (b.dataset.toggle) return toggle(b.dataset.toggle)
  if (b.dataset.detail) return showDetail(b.dataset.detail)
  if (b.dataset.page) {
    page += Number(b.dataset.page)
    browse()
    $('browse').scrollIntoView()
  }
  if (b.parentElement?.id==='plans') {
    name = b.textContent
    render()
  }
  if (b.dataset.tab || b.dataset.go || b.id==='view') {
    tab = b.dataset.tab || b.dataset.go || (tab==='week'?'browse':'week')
    render()
    scrollTo(0,0)
  }
})

$('snapshot').onchange = e => load(Number(e.target.value)).catch(error)
for (const id of ['q','subject','type','weekday','teacher','starts','ends','open','safe','sort']) {
  $(id).oninput = ()=>{ page=1; if (data) browse() }
}
$('clear').onclick = ()=>{ reset(); if (data) browse() }
document.addEventListener('keydown',e=>{
  if (e.key==='/' && tab==='browse' && !document.querySelector('dialog[open]') && e.target.tagName!=='INPUT') {
    e.preventDefault()
    $('q').focus()
  }
})
window.addEventListener('popstate',()=>{
  tab=route()
  document.querySelectorAll('dialog[open]').forEach(d=>d.close())
  render()
  scrollTo(0,0)
})
$('demoImport').onclick=()=>$('importBtn').click()
bindImports(load,toast)
bindOnline(()=>({term:data?.term,code:$('q').value.trim()}),load,toast)
$('calendar').onclick = ()=>{
  const text = toICS(selected)
  if (!text.includes('BEGIN:VEVENT')) return toast('没有可导出的已知日期')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text],{type:'text/calendar;charset=utf-8'}))
  a.download = 'Plan-'+name+'.ics'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href), 10000)
  toast('已生成日历，仅含日期及时间可确定的时段')
}
load().catch(error)
