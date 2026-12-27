import { $, api, query, esc, option } from './common.js'
import { parseMeetings, analyse } from './planner.js'

export function optionsFor(plan) {
  return plan?.options || {locks:[], candidates:[], preferences:{early:540,gap:10,freeDays:2}}
}

export const hhmm = n => [Math.floor(n/60), n%60].map(v=>String(v).padStart(2,'0')).join(':')
export function minutes(value, fallback) {
  if (!value) return fallback
  const [hour, minute] = value.split(':').map(Number)
  return hour*60+minute
}

// The day and time constraints must match the same meeting.
export function timeFilter(row, day, start, end) {
  if (day === -1) return !start && end===1440 && analyse([row]).unknown.length>0
  if (!day && !start && end===1440) return true
  return start < end && parseMeetings(row).some(m=>
    (!day || m.day===day) && m.start<end && start<m.end)
}

export function pairingText(row) {
  if (/^(?:TUT|tutorial|辅导班?|辅导课)$/i.test(row.type)) return '辅导班 · 请核对主班的允许范围'
  const rule=row.pairing
  if (rule?.status!=='known') return '讲辅配对待核'
  if (rule.max_select===0) return '无须辅导班'
  const limits=rule.min_select===rule.max_select ? rule.max_select : rule.min_select+'–'+rule.max_select
  const label=rule.min_select ? '必选 '+limits+' 个' : '可选至多 '+rule.max_select+' 个'
  return label+'辅导班 · '+rule.class_numbers.map(n=>'#'+n).join('、')
}

export const decisions = {
  feasible:'完整可行', review:'待核实', partial:'部分方案', timeout:'搜索超时', infeasible:'约束冲突'
}
const badge = status => `<span class="pill ${status==='feasible'?'open':status==='infeasible'?'closed':'waitlist'}">${decisions[status]||'待核实'}</span>`
const noteList = entries => entries.length
  ? '<ul class="planNotes">'+entries.map(t=>'<li>'+esc(t)+'</li>').join('')+'</ul>' : ''
const conflictText = c => '#'+c.a+' 与 #'+c.b+' · '+c.reason

export function report(result, label='按当前选择校验') {
  const {status, credits, early, freeDays, commutes, conflicts, warnings, score} = result
  const cautions=warnings.filter(s=>!s.startsWith('仅核对课表'))
  return `<div class="row reportTitle"><strong>${esc(label)}</strong>${badge(status)}</div>
    <div class="reportMetrics">
      <span><b>${credits}</b> 学分</span><span><b>${freeDays}</b> 空闲日</span>
      <span><b>${early}</b> 早课</span><span><b>${commutes}</b> 紧张通勤</span><span><b>${score}</b> 偏好分</span>
    </div>
    ${conflicts.map(c=>'<div class="warn">'+esc(conflictText(c))+'</div>').join('')}
    ${noteList(cautions)}
    <small>按已知时段计算，含周末。资格、先修要求和实时余位请另行核对。</small>`
}

function courseList(items, index) {
  return items.map(k=>{
    const r=index.get(k)
    return r ? `<button class="choiceCode" data-detail="${esc(k)}">${esc(r.code)} · ${esc(r.section)} <b>#${esc(r.number)}</b></button>` :
      '<span class="conflict">'+esc(k)+' 未收录</span>'
  }).join('') || '<small>暂未选班</small>'
}

export function proposals(result, index, name) {
  const status=result.status==='infeasible' ? '<span class="pill closed">穷举无解</span>' : badge(result.status)
  const more=result.truncated ? '只列出目前评分靠前的结果，未展示所有组合。' : ''
  const disabled = result.status==='partial'
  return `<div class="row reportTitle"><strong>生成 ${result.plans.length} 个组合</strong>${status}</div>
    ${more?'<p>'+more+'</p>':''}${noteList(result.warnings)}
    ${result.plans.map((p,i)=>`<div class="proposal">
      <div class="choiceList">${courseList(p.items,index)}</div>
      ${report(p.analysis, '组合 '+(i+1))}
      <button class="border" data-adopt="${i}" ${disabled||p.items.length>150?'disabled':''}>采用到方案 ${name}</button>
    </div>`).join('')}`
}

export async function copyNumbers(items, index, toast) {
  if (!items.length || items.some(k=>!index.has(k))) {
    toast('没有可复制的完整班号列表，请核对快照')
    return
  }
  const value=items.map(k=>index.get(k).number).join('\n')
  try {
    await navigator.clipboard.writeText(value)
    toast('已复制 '+items.length+' 个班号，每行一个')
  } catch {
    $('detail').innerHTML=`<div class="row"><h2>手动复制班号</h2><button class="close plain" aria-label="关闭">✕</button></div>
      <p>系统未允许直接复制，按 Ctrl+C 复制已选内容。</p>
      <textarea readonly rows="8" id="copyText" aria-label="班号列表"></textarea>`
    $('copyText').value=value
    $('detail').showModal()
    $('copyText').select()
  }
}

export function schedulePanel({name, plan, index}) {
  const {preferences:p, candidates, locks}=optionsFor(plan)
  const codes=new Set(plan.items.filter(k=>index.has(k)).map(k=>index.get(k).code))
  const available=new Set([...index.values()].map(r=>r.code))
  const chips=[...new Set([...codes, ...candidates])].map(c=>{
    const selected=codes.has(c), candidate=candidates.includes(c)
    const status=!available.has(c)?'未收录':selected?'已选':'候选'
    return `<span class="planChip ${selected?'selected':''}">${esc(c)} <small>${status}</small>
      ${candidate?`<button data-candidate="${esc(c)}" aria-label="移除候选 ${esc(c)}">×</button>`:''}</span>`
  }).join('')
  return `<div class="row schedHead"><h2>方案 ${name} · 排课</h2>
    <div class="inlineActions"><button class="border" id="planCopy" ${plan.items.length?'':'disabled'}>复制班号</button>
    <button class="primary" id="solve" ${chips?'':'disabled'}>生成组合</button></div></div>
    <div class="choiceList" id="candidateList">${chips || '<small>在开课页按课号加候选，或直接选择教学班。</small>'}
    <button class="plain" data-go="browse">＋ 添加候选</button></div>
    <small>生成范围含已选课程和候选课。已锁定 ${locks.length} 班，未锁的班次允许替换。配对未知时仅保留已锁的辅导班。</small>
    <details id="preferences">
      <summary>排课偏好 · ${hhmm(p.early)} 前算早课 · 换教室 ${p.gap} 分钟 · 空闲 ${p.freeDays} 天</summary>
      <form id="prefsForm" class="settings">
        <label>早课分界<input type="time" required id="early" value="${hhmm(p.early)}"></label>
        <label>通勤分钟<input type="number" min="0" max="1440" required id="gap" value="${p.gap}"></label>
        <label>每周空闲日<input type="number" min="0" max="7" required id="freeDays" value="${p.freeDays}"></label>
        <button class="border">保存偏好</button>
      </form>
      <small>满分 100 分，每次早课或换教室间隔过短扣 5 分，每少一天空闲扣 10 分。不满足偏好仍可排课。</small>
    </details>
    <div id="manualReport" role="status">${plan.items.length?'正在校验已选班次…':''}</div>
    <div class="inlineActions comparisons">
      <label>另一方案 <select id="otherPlan">${['A','B','C'].filter(n=>n!==name).map(n=>option(n,n)).join('')}</select></label>
      <button class="border" id="comparePlans">并排比较</button>
      <button class="plain" id="duplicatePlan">复制到该方案</button>
    </div>
    <div id="solution" role="status"></div>`
}

export function bindSchedule({id,name,plan,plans,index},save,toast) {
  const options=optionsFor(plan)
  const target=$('solution'), manual=$('manualReport')
  const task=action=>api('planning',{id,action,items:plan.items,options})
  const rhs=()=>$('otherPlan').value
  const other=()=>plans[rhs()] || {items:[],revision:0}
  let sequence=0, dirty=false
  const showError=(node,e)=>{ if (node.isConnected) node.textContent=e.message }
  if (plan.items.length) task('analyse').then(data=>{
    if (manual.isConnected) manual.innerHTML=report(data)
  }).catch(e=>showError(manual,e))

  $('prefsForm').onsubmit=e=>{
    e.preventDefault()
    const preferences={early:minutes($('early').value,540), gap:+$('gap').value, freeDays:+$('freeDays').value}
    save(plan.items,{...options,preferences},name,'已更新方案 '+name+' 的偏好')
  }
  $('prefsForm').oninput=()=>{
    dirty=true
    sequence++
    target.replaceChildren()
    $('solve').disabled=$('comparePlans').disabled=$('duplicatePlan').disabled=true
    $('prefsForm').querySelector('button').textContent='保存后重新校验'
  }
  $('planCopy').onclick=()=>copyNumbers(plan.items,index,toast)
  $('otherPlan').onchange=()=>{
    sequence++
    target.replaceChildren()
  }
  $('duplicatePlan').onclick=()=>{
    const dest=rhs(), previous=other()
    if (optionsFor(previous).locks.length) return toast('目标方案有锁班，请先在该方案中解锁')
    if (plan.items.some(k=>!index.has(k))) return toast('存在未收录的班次，不能复制整套方案')
    if (previous.revision && !confirm('用方案 '+name+' 的课程、锁班和偏好覆盖本机方案 '+dest+'？')) return
    save(plan.items, options, dest, '已复制到本机方案 '+dest)
  }

  function pending(title) {
    target.textContent=title
    return ++sequence
  }
  const valid=seq=>target.isConnected && seq===sequence
  $('comparePlans').onclick=async()=>{
    const label=rhs(), second=other()
    const seq=pending('正在比较…')
    const combined=[...plan.items,...second.items]
    if (combined.some(k=>!index.has(k))) {
      target.textContent='部分班次在当前快照中缺失，无法可靠比较。请切换版本或核对班次。'
      return
    }
    try {
      const numbers=xs=>xs.map(k=>index.get(k).number)
      const data=plan.items.length<=32 && second.items.length<=32
        ? await query('compare_plans',{snapshot_id:id,left:numbers(plan.items),right:numbers(second.items),...options.preferences})
        : {left:await task('analyse'),right:await api('planning',{id,action:'analyse',items:second.items,
          options:{...optionsFor(second),preferences:options.preferences}})}
      if (!valid(seq)) return
      target.innerHTML=`<h3>方案对照</h3><small>两栏统一按方案 ${name} 的偏好评分，未选班的候选课不计入。</small>
        <div class="compareGrid">${[[name,plan,data.left],[label,second,data.right]].map(([n,p,a])=>
          `<div class="proposal">${report(a,'方案 '+n)}<div class="choiceList">${courseList(p.items,index)}</div></div>`).join('')}</div>`
    } catch (e) { if (valid(seq)) showError(target,e) }
  }
  $('solve').onclick=async e=>{
    const seq=pending('正在组合候选班次，并逐一校验…')
    const button=e.currentTarget
    button.disabled=true
    try {
      const result=await task('solve')
      if (!valid(seq)) return
      target.innerHTML=proposals(result,index,name)
      target.querySelectorAll('[data-adopt]').forEach(b=>{
        b.onclick=()=>{
          if (!valid(seq)) return
          const chosen=result.plans[+b.dataset.adopt]
          const next=chosen.items
          if (!options.locks.every(k=>next.includes(k))) return toast('锁班未保留，未更改方案')
          const changed=plan.items.filter(k=>!next.includes(k))
          const note=changed.length?'替换 '+changed.join('、')+'。':''
          const check=chosen.analysis.status==='review'?'此组合仍有待核项。':''
          if (!confirm('采用这些班次到本机方案 '+name+'？'+note+check+'仅修改本机课表。')) return
          save(next, options, name, '已采用组合并保存至方案 '+name)
        }
      })
    } catch(e) { if (valid(seq)) showError(target,e) }
    finally { if (button.isConnected) button.disabled=dirty }
  }
}
