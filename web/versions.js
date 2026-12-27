import { $, api, date, esc, formatName, option, query, qty } from './common.js'
import { quality } from './planner.js'

const coverage = labels => '<div class="coverage">' + labels.map(([n,label])=>
  `<div><b>${esc(qty(n))}</b><small>${label}</small></div>`).join('') + '</div>'
const warnings = list => list.map(w=>'<div class="warn">'+esc(w)+'</div>').join('')
const scope = m => ({legacy:'旧版索引', file:'文件覆盖', course:'单课', subject:'局部',
  term:'学期快照', merged:'增量合并'})[m.scope] || '待核'

export function importModes(view) {
  const modes = []
  if (view.duplicate) return [['version','打开已有版本 #'+view.duplicate]]
  if (view.auto_activate) modes.push(['version','保存为新版本并设为当前'])
  if (view.can_merge) modes.push(['merge','增量合并，保留本次未见的班次'])
  if (view.baseline && view.complete) modes.push(['archive','仅存档，保持当前版本'])
  return modes
}

export function fileData(file) {
  if (!file || !file.size) throw Error('请选择非空的 CSV 或 JSON 文件')
  if (file.size > 12*1024*1024) throw Error('文件超过 12 MiB')
  return new Promise((resolve,reject)=>{
    const reader = new FileReader()
    reader.onload = ()=>resolve(reader.result.split(',')[1])
    reader.onerror = ()=>reject(Error('文件无法读取，请重新选择'))
    reader.readAsDataURL(file)
  })
}

export function bindImports(load, toast) {
  const modal = $('importDialog'), form = $('importForm'), submit = $('upload')
  let pending = null, working = false
  const clear = ()=>{
    pending = null
    $('preview').replaceChildren()
    $('importError').textContent = ''
    submit.textContent = '预览数据'
    submit.disabled = false
  }
  $('importBtn').onclick = ()=>{
    if (working) return
    form.reset()
    clear()
    modal.showModal()
  }
  $('term').oninput = $('file').onchange = clear
  modal.addEventListener('cancel',e=>{ if (working) e.preventDefault() })
  modal.addEventListener('close',()=>{pending = null; form.reset()})
  form.onsubmit = async e=>{
    e.preventDefault()
    if (working) return
    working = true
    form.setAttribute('aria-busy','true')
    form.inert = true
    $('importError').textContent = ''
    try {
      if (!pending) {
        submit.textContent = '正在解析…'
        const payload = {term:$('term').value.trim(),file:await fileData($('file').files[0])}
        const v = await api('preview',payload)
        const modes = importModes(v)
        $('preview').innerHTML = `<div class="subhead">${esc(v.term)} · ${formatName(v)} · ${v.synthetic?'合成演示':scope(v)}</div>
          <p>${esc(v.source)} · ${qty(v.subjects)} 个学科 · ${qty(v.courses)} 门课程 · ${qty(v.total)} 班</p>
          ${v.baseline ? coverage([[v.added,'新见'],[v.changed,'字段不同'],[v.missing,'本次未见']]) : ''}
          ${warnings(v.warnings)}${modes.length ? '<label>保存方式<select id="mode">'+modes.map(o=>option(...o)).join('')+'</select></label>'
            : '<p>请先导入同学期的完整文件，再合并局部数据。</p>'}`
        pending = {payload, expected:v.baseline}
        submit.disabled = !modes.length
        submit.textContent = v.duplicate ? '打开版本' : '确认导入'
      } else {
        submit.textContent = '正在保存…'
        const {payload,expected} = pending
        const result = await api('import',{...payload,expected,mode:$('mode').value})
        await load(result.id)
        modal.close()
        toast(result.duplicate ? '已打开已有版本，未重复导入' :
          result.active ? '已保存并启用版本 #'+result.id : '已存档，当前版本保持不变')
      }
    } catch (e) {
      clear()
      $('importError').textContent = e.message
    } finally {
      form.inert = false
      form.removeAttribute('aria-busy')
      working = false
    }
  }
}

const fieldNames = {title:'课程名',section:'班次',code:'课号',type:'类型',teachers:'教师',rooms:'教室',
  time:'时间',dates:'日期',units:'学分',status:'状态',capacity:'容量',enrolled:'已选',requirements:'选课要求',
  pairing:'配对',meetings:'结构化时段',unknown_time:'待定时段'}
const show = value => value == null ? '未知' : typeof value === 'object' ? JSON.stringify(value) : String(value)
function changeLabel(change) {
  const kind = ({added:'新增',removed:'疑似消失',only_after:'仅目标可见',only_before:'仅基准可见',changed:'字段变化',reassigned:'班号已换课'})[change.kind]
  const rows = (change.fields || []).map(field=>`<dt>${esc(fieldNames[field] || field)}</dt>
      <dd>${esc(show(change.before[field]))} → ${esc(show(change.after[field]))}</dd>`).join('')
  const label = `<b>${esc(change.code)} · #${esc(change.number)}</b>　${kind}`
  return rows ? `<details class="change"><summary>${label} · ${change.fields.length} 项</summary><dl>${rows}</dl></details>` :
    `<div class="change">${label}</div>`
}

export function showHistory(data, snapshots, sid, load, toast, report, selected) {
  const panel = $('history')
  const all = snapshots.filter(s=>s.term===data.term)
  const meta = all.find(s=>s.id===sid), active = all.find(s=>s.active)
  const other = all.filter(s=>s.id!==sid)
  const q = quality(data.rows)
  const row = s => `<div class="revision ${s.id===sid?'viewing':''}">
    <div><strong>#${s.id} · ${formatName(s)}${s.active?' <span class="pill open">当前</span>':''}</strong>
      <small>${scope(s)} · ${qty(s.courses)} 门 · ${qty(s.total)} 班 · ${date(s.created)}</small></div>
    <div>${s.id!==sid?'<button data-browse="'+s.id+'" class="plain">查看</button>':'<span class="muted">查看中</span>'}
    ${s.active?'':`<button class="border" data-use="${s.id}">切换至此版本</button>`}</div></div>`
  panel.innerHTML = `<h2>${esc(data.term)} · 版本记录</h2>
    <p>查看历史版本不会切换当前版本。切换后同学期的方案保持不变，缺失的班号会单独提示。</p>
    <div class="versions">${all.map(row).join('')}</div>
    <h2>版本 #${sid} 的覆盖范围</h2>
    <p>${esc(meta.source)} · ${meta.subjects.length} 个学科 · ${scope(meta)} · 解析器 ${esc(meta.parser)}
    <br>采集 ${esc(date(meta.observed))} · 导入 ${date(meta.created)} · 摘要 ${meta.digest.slice(0,12)}
    ${meta.parent_id?' · 基于 #'+meta.parent_id:''}</p>
    ${coverage([[q.missingTime,'未排时间的班'],[q.missingUnits,'未标学分的课'],[q.missingCapacity,'余量未知的班'],[q.over,'人数超容量的班']])}
    ${warnings(meta.warnings)}
    <h2>对比两个版本</h2>
    ${other.length ? `<label>对比基准 <select id="baseline">${other.map(s=>option(s.id,'#'+s.id+' · '+formatName(s)+' · '+date(s.created))).join('')}</select></label> → #${sid}
      <div id="diff" aria-live="polite"></div>` : '<div class="empty">导入同学期第二份快照后即可比较</div>'}
    <h2>切换记录</h2><div id="events"></div>`
  panel.querySelectorAll('[data-browse]').forEach(b=>b.onclick=()=>load(+b.dataset.browse).catch(report))
  panel.querySelectorAll('[data-use]').forEach(b=>b.onclick=async()=>{
    const id = +b.dataset.use
    if (!confirm(`将 ${data.term} 的当前快照从 #${active.id} 切到 #${id}？已有方案会保留。`)) return
    panel.inert = true
    try {
      await api('activate',{id,expected:active.id})
      await load(id)
      toast('当前版本已切至 #'+id)
    } catch(e) { report(e) }
    finally { panel.inert = false }
  })
  const events = $('events')
  api('history').then(log=>{
    if (!events.isConnected) return
    events.innerHTML = log.filter(e=>e.term===data.term).slice(0,8).map(e=>
      `<div class="change">${date(e.created)}　${({migration:'旧版迁移',version:'新增版本',restore:'手动切换',merge:'增量合并',first_read:'首次单课'})[e.reason]}
      ${e.previous_id?'#'+e.previous_id+' → ':''}#${e.snapshot_id}</div>`).join('')
  }).catch(report)
  if (!other.length) return
  const select = $('baseline'), diff = $('diff')
  select.value = selected || other.find(s=>s.id<sid)?.id || other[0].id
  let sequence = 0
  async function compare(offset=0) {
    const request = ++sequence
    diff.textContent = '正在比较…'
    const result = await query('diff_snapshots',{before:+select.value,after:sid,offset,limit:25})
    if (request!==sequence || !diff.isConnected) return
    diff.innerHTML = `<p>${qty(result.total)} 个班次有差异。${result.comparable?'仅比较同一来源和声明范围。':'覆盖范围不同或未核实，单侧记录不代表停开。'}</p>
      ${result.changes.map(changeLabel).join('')}
      ${result.total>25 ? `<div class="pager"><button class="border" data-shift="-25" ${offset?'':'disabled'}>上一页</button>
        ${offset/25+1} / ${Math.ceil(result.total/25)}
        <button class="border" data-shift="25" ${offset+25>=result.total?'disabled':''}>下一页</button></div>`:''}`
    diff.querySelectorAll('[data-shift]').forEach(b=>b.onclick=()=>compare(offset+Number(b.dataset.shift)).catch(report))
  }
  select.onchange = ()=>compare().catch(report)
  compare().catch(report)
}
