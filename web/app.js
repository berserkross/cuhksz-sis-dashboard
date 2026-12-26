import { analyse, parseMeetings, toICS } from './planner.js'

const $ = id => document.getElementById(id)
const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c])
const key = r => r.code + '/' + r.number
const subject = r => r.code.match(/^[A-Z]+/)[0]
const free = r => r.capacity && r.enrolled ? Number(r.capacity) - Number(r.enrolled) : null
const label = r => ({open:'开放', closed:'关闭', waitlist:'候补'})[r.status] || '未知'
const days = [...'一二三四五六日']
const palette = ['#5545ca','#12816d','#bd632b','#b23d7b','#2673b6','#748124']
const option = (value, text) => '<option value="'+esc(value)+'">'+esc(text)+'</option>'
const date = value => value ? value.slice(0,16).replace('T',' ') : '未知'
const byId = rows => new Map(rows.map(r => [key(r),r]))
const slotText = r => parseMeetings(r).length ? esc(r.time).replaceAll(' | ','<br>') : '时间待定'
const qty = n => n.toLocaleString('en-US')
let snapshots = [], sid, data, index, page = 1, name = 'A', tab = 'browse', busy = false
let items, selected, stats, timer, loadId = 0, diffId = 0
const perPage = 10
const plan = () => data.plans[name] || {items:[], revision:0}

async function api(path, body) {
  const res = await fetch('/api/'+path, body ? {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
  } : {})
  const result = await res.json()
  if (!res.ok) throw Error(result.error || '本机服务请求失败')
  return result
}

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
  for (const id of ['q','subject','type','weekday']) $(id).value = ''
  $('sort').value = 'code'
  $('open').checked = $('safe').checked = false
  page = 1
}

async function load(id) {
  const version = ++loadId
  const list = await api('snapshots')
  const next = id || list[0].id
  const snapshot = await api('snapshot?id='+next)
  if (version !== loadId) return
  sid = next
  data = snapshot
  snapshots = list
  index = byId(data.rows)
  $('snapshot').innerHTML = list.map(s => option(s.id, s.term+' · #'+s.id+' · '+qty(s.courses)+' 门')).join('')
  $('snapshot').value = sid
  const seen = data.rows.map(r => r.seen).filter(Boolean).sort()
  $('stamp').textContent = data.term==='演示' ? '合成示例 · 仅供体验' :
    '数据采集于 '+date(seen.at(-1))+' 前后 · 非实时'
  for (const [field, title, get] of [['subject','全部学科',subject],['type','全部类型',r=>r.type]]) {
    $(field).innerHTML = option('',title) + [...new Set(data.rows.map(get))].sort().map(x => option(x,x)).join('')
  }
  $('weekday').innerHTML = option('','全部日期') + days.map((d,i) => option(i+1,'周'+d)).join('') + option(-1,'时间待定')
  $('error').hidden = true
  reset()
  render()
}

function clash(r) {
  if (items.includes(key(r))) return ''
  for (const other of selected) {
    const c = analyse([r,other]).conflicts[0]
    if (c) return other.code+' '+c.reason
  }
  return ''
}

function row(r) {
  const on = items.includes(key(r)), left = free(r), c = clash(r)
  const state = ['open','closed','waitlist'].includes(r.status) ? r.status : ''
  const cap = left == null ? '余量未知' : left < 0 ? '超额 '+(-left) : '余 '+left+' / '+r.capacity
  return `<div class="section ${on?'added':''}">
    <div><button class="details" data-detail="${key(r)}">${esc(r.section)} · ${esc(r.type)}</button><small>#${r.number}</small></div>
    <div class="times">${slotText(r)}${c?'<small class="conflict">'+esc(c)+'</small>':''}</div>
    <div>${esc(r.teachers || '教师待定')}<small>${esc(r.rooms || '教室待定')}</small></div>
    <div><span class="pill ${state}">${label(r)}</span><small>${cap}</small></div>
    <button class="toggle ${on?'on':''}" aria-pressed="${on}" data-toggle="${key(r)}"
    aria-label="${on?'移出':'加入'}方案 ${r.code} ${esc(r.section)}" title="${on?'移出方案':'加入本地方案'}">${on?'✓':'+'}</button>
  </div>`
}

function browse() {
  const query = $('q').value.trim().toLowerCase().split(/\s+/)
  const day = Number($('weekday').value)
  const filtered = data.rows.filter(r => {
    if ($('subject').value && subject(r)!==$('subject').value) return false
    if ($('type').value && r.type!==$('type').value) return false
    if ($('open').checked && r.status !== 'open') return false
    const hay = [r.code,r.title,r.number,r.section,r.teachers,r.rooms].join(' ').toLowerCase()
    if (!query.every(q => hay.includes(q))) return false
    if (day && (day===-1 ? parseMeetings(r).length : !parseMeetings(r).some(m=>m.day===day))) return false
    return !$('safe').checked || (!clash(r) && !analyse([r]).unknown.length)
  })
  const groups = new Map()
  for (const r of filtered) {
    if (!groups.has(r.code)) groups.set(r.code,[])
    groups.get(r.code).push(r)
  }
  const sort = $('sort').value
  const score = a => Math.max(...a.map(r => sort==='free' ? free(r)??-Infinity : Number(r.units || -1)))
  const list = [...groups.values()].sort((a,b) =>
    (sort==='code'?0:score(b)-score(a)) || a[0].code.localeCompare(b[0].code))
  const total = Math.max(1, Math.ceil(list.length/perPage))
  page = Math.min(page,total)
  $('count').textContent = qty(groups.size)+' 门课程 · '+qty(filtered.length)+' 个教学班'
  $('results').innerHTML = list.slice((page-1)*perPage,page*perPage).map(rows => {
    const r = rows[0], calc = analyse(rows)
    const units = calc.unknownCredits.length ? '学分待核' : calc.credits+' 学分'
    return `<article class="panel"><div class="coursehead"><span class="code">${r.code}</span>
      <h3>${esc(r.title)}</h3><span class="units">${units}</span></div>
      ${rows.map(row).join('')}</article>`
  }).join('') || '<div class="empty panel"><strong>没有符合条件的教学班</strong>试试缩短关键词或重置筛选</div>'
  $('pages').innerHTML = total<2 ? '' : `<button data-page="-1" ${page===1?'disabled':''}>上一页</button>
    ${page} / ${total}<button data-page="1" ${page===total?'disabled':''}>下一页</button>`
}

function showDetail(k) {
  const r = index.get(k)
  const fields = [['班次',r.section+' · '+r.type+' · #'+r.number],['授课教师',r.teachers],['上课时间',r.time],
    ['教学日期',r.dates],['教室',r.rooms],['学分',r.units],['状态',label(r)],
    ['已选 / 容量',(r.enrolled||'未知')+' / '+(r.capacity||'未知')],['选课要求',r.requirements],['采集时间',r.seen]]
  $('detail').innerHTML = `<div class="row"><h2>${r.code} · ${esc(r.title)}</h2>
    <button class="close plain" aria-label="关闭">✕</button></div><dl>${fields.map(([t,v])=>
      '<dt>'+t+'</dt><dd>'+esc(v || '未提供')+'</dd>').join('')}</dl>
    <button class="primary" data-toggle="${k}">${items.includes(k)?'移出':'加入'}本地方案 ${name}</button>`
  $('detail').showModal()
}

async function toggle(k) {
  if (busy) return
  const next = items.includes(k) ? items.filter(x=>x!==k) : [...items,k]
  const current = plan(), n = name, target = data
  busy = true
  $('snapshot').disabled = $('importBtn').disabled = true
  try {
    const {revision} = await api('plan',{id:sid,name:n,items:next,revision:current.revision})
    target.plans[n] = {revision, items:next}
    $('detail').close()
    render()
    toast('方案 '+n+' 已在本机保存')
  } catch (e) {
    $('detail').close()
    error(e)
  } finally {
    busy = false
    $('snapshot').disabled = $('importBtn').disabled = false
  }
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
  $('warnings').innerHTML = alerts.map(a=>'<div class="warn">'+esc(a)+'</div>').join('')
  $('picked').innerHTML = items.map(k=>{
    const r = index.get(k)
    return `<div class="picked row"><div style="--mark:${r?color(r):'#aaa'}">
      ${r?'<button class="details" data-detail="'+k+'">'+r.code+' '+esc(r.section)+'</button><small>'+esc(r.title)+'</small>':esc(k)+' 已缺失'}
      </div><button class="plain" aria-label="移除 ${esc(k)}" data-toggle="${esc(k)}">✕</button></div>`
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
    const group = meetings.filter(m=>m.day===i+1).sort((a,b)=>a.start-b.start)
    const cols = []
    for (const m of group) {
      let col = cols.findIndex(t=>t<=m.start)
      if (col===-1) col = cols.length
      cols[col] = m.end
      m.col = col
    }
    return '<div class="track">'+group.map(m=>{
      const concurrent = group.filter(o=>o.start<m.end && m.start<o.end)
      const width = 100/(1+Math.max(...concurrent.map(o=>o.col)))
      return `<button class="meeting" data-detail="${key(m.r)}" style="top:${m.start-first*60}px;height:${m.end-m.start}px;left:${m.col*width}%;width:${width}%;--mark:${color(m.r)}">
        ${m.r.code}<br>${esc(m.r.section)} · ${Math.floor(m.start/60)}:${String(m.start%60).padStart(2,'0')}<br>${esc(m.room)}</button>`
    }).join('')+'</div>'
  }).join('')
  $('week').innerHTML = `<h2>方案 ${name} · 周课表</h2><p>按深圳时间显示所有教学周。点课块核对具体日期，节假日与调课请另行确认。</p>
    ${!meetings.length?'<div class="empty">尚无可排入课表的时段</div>':''}
    <div class="scroll"><div class="weekgrid"><span></span>${days.map(d=>'<b>周'+d+'</b>').join('')}<div>${hours}</div>${tracks}</div></div>`
}

async function history(previous) {
  const tokenId = ++diffId
  const other = snapshots.filter(s=>s.term===data.term && s.id!==sid)
  $('history').innerHTML = '<h2>快照对比</h2><p>以同一学期的另一份快照为基准，查看当前快照中的新增、移除和字段变化。</p>'
  if (!other.length) {
    $('history').innerHTML += '<div class="empty">导入同学期的第二份 CSV 后即可对比</div>'
    return
  }
  const target = previous || other.find(s=>s.id<sid)?.id || other[0].id
  $('history').innerHTML += '<select id="baseline" aria-label="对比基准">'+other.map(s=>
    option(s.id,'基准 #'+s.id+' · 导入于 '+new Date(s.created).toLocaleString('zh-CN'))).join('')+'</select><div id="diff"></div>'
  $('baseline').value = target
  $('baseline').onchange = e=>history(Number(e.target.value)).catch(error)
  const old = byId((await api('snapshot?id='+target)).rows)
  if (tokenId!==diffId || tab!=='history') return
  const changes = []
  const fields = {title:'名称',section:'班次',type:'类型',teachers:'教师',rooms:'教室',time:'时间',dates:'日期',
    units:'学分',status:'状态',capacity:'容量',enrolled:'已选',requirements:'选课要求'}
  for (const [k,r] of index) {
    const prior = old.get(k)
    const diff = prior ? Object.keys(fields).filter(f=>r[f]!==prior[f]).map(f=>
      fields[f]+' '+(prior[f]||'未知')+' → '+(r[f]||'未知')) : ['新增']
    if (diff.length) changes.push([k,diff.join(' · ')])
  }
  for (const k of old.keys()) if (!index.has(k)) changes.push([k,'本期快照中未找到'])
  $('diff').innerHTML = '<p>'+changes.length+' 个教学班有变化</p>' + changes.map(([k,v])=>
    '<div class="change"><b>'+esc(k)+'</b>　'+esc(v)+'</div>').join('')
}

function render() {
  if (!data) return
  items = plan().items
  selected = items.map(k=>index.get(k)).filter(Boolean)
  stats = analyse(selected)
  for (const button of document.querySelectorAll('nav button')) {
    const active = button.dataset.tab===tab
    button.classList.toggle('active',active)
    $(button.dataset.tab).hidden = !active
    if (active) $('heading').textContent = button.textContent
  }
  sidebar()
  if (tab==='browse') browse()
  if (tab==='week') weekly()
  if (tab==='history') history().catch(error)
}

document.addEventListener('click', e=>{
  const b = e.target.closest('button')
  if (!b) return
  if (b.classList.contains('close')) return b.closest('dialog').close()
  if (!data) return
  if (b.dataset.toggle) return toggle(b.dataset.toggle)
  if (b.dataset.detail) return showDetail(b.dataset.detail)
  if (b.dataset.page) {
    page += Number(b.dataset.page)
    browse()
    $('browse').scrollIntoView()
  }
  if (b.parentElement.id==='plans') {
    name = b.textContent
    render()
  }
  if (b.dataset.tab || b.id==='view') {
    tab = b.dataset.tab || (tab==='week'?'browse':'week')
    render()
    scrollTo(0,0)
  }
})

$('snapshot').onchange = async e=>{
  const select = e.target
  select.disabled = true
  $('importBtn').disabled = true
  document.querySelector('.layout').inert = true
  try { await load(Number(select.value)) }
  catch (e) { select.value = sid; error(e) }
  finally {
    select.disabled = $('importBtn').disabled = false
    document.querySelector('.layout').inert = false
  }
}
for (const id of ['q','subject','type','weekday','open','safe','sort']) {
  $(id).oninput = ()=>{ page=1; if (data) browse() }
}
$('clear').onclick = ()=>{ reset(); if (data) browse() }
document.addEventListener('keydown',e=>{
  if (e.key==='/' && tab==='browse' && !document.querySelector('dialog[open]') && e.target.tagName!=='INPUT') {
    e.preventDefault()
    $('q').focus()
  }
})
$('importBtn').onclick = ()=>{
  $('importError').textContent = ''
  $('importForm').reset()
  $('importDialog').showModal()
}
$('importForm').onsubmit = async e=>{
  e.preventDefault()
  const file = $('file').files[0]
  e.submitter.disabled = true
  try {
    if (file.size>12*1024*1024) throw Error('文件超过 12 MiB')
    const csv = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
    const result = await api('import',{term:$('term').value.trim(),csv})
    await load(result.id)
    $('importDialog').close()
    toast('快照已保存到本机')
  } catch (err) { $('importError').textContent = err.message }
  finally { e.submitter.disabled = false }
}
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
