import { $, api, esc, date, label, free } from './common.js'

export function bindOnline(current, load, toast) {
  const modal = $('live')
  let running = false, receipt
  const status = $('liveStatus'), preview = $('liveRows')
  const initial = status.textContent
  function clear() {
    receipt = null
    preview.replaceChildren()
  }
  $('sisBtn').onclick = ()=>{
    const {term,code} = current()
    clear()
    $('liveTerm').value = /^\d{4}$/.test(term) ? term : ''
    $('liveCode').value = /^[A-Za-z]{2,10}\s*\d{3,6}[A-Za-z]{0,3}$/.test(code) ? code.toUpperCase() : ''
    status.textContent = initial
    modal.showModal()
  }
  $('liveForm').oninput = ()=>{
    clear()
    status.textContent = '查询条件已更改，尚未查询。'
  }
  $('liveForm').onsubmit = e=>{e.preventDefault(); act('query')}
  modal.addEventListener('cancel',e=>{if(running) e.preventDefault()})
  modal.addEventListener('close',clear)
  modal.addEventListener('click', e=>{
    const control = e.target.closest('button[data-live]')
    if (control) act(control.dataset.live)
  })

  async function act(action) {
    if (running) return
    const payload = {action}
    if (action==='query') {
      payload.code = $('liveCode').value.trim()
      payload.term = $('liveTerm').value.trim()
      payload.career = $('career').value
    } else if (action==='apply') payload.receipt = receipt
    clear()
    running = true
    status.textContent = action==='query' ? '查询中，请先不要切换专用窗口里的页面…' : '正在处理…'
    modal.setAttribute('aria-busy','true')
    for (const control of modal.querySelectorAll('button,input,select')) control.disabled = true
    try {
      const response = await api('sis',payload)
      status.textContent = response.message
      if (response.saved) {
        await load(response.saved.id)
        modal.close()
        toast(response.saved.duplicate ? '数据未变化，已保留原版本' : '已保存为本机版本 #'+response.saved.id)
      } else if (response.rows) {
        const v = response.preview
        receipt = response.receipt
        preview.innerHTML = `<h3>${esc(response.rows[0].code)} · ${esc(response.rows[0].title)}</h3>
          <p>${esc(v.term)} · ${esc(date(v.observed))} · 共 ${v.total} 班 · 尚未保存</p>
          ${v.baseline?`<p>相对版本 #${v.baseline} · 新见 ${v.added} 班 · 字段变化 ${v.changed} 班</p>`:''}
          ${response.rows.map(r=>`<div class="revision"><div><strong>${esc(r.section)} · ${esc(r.type)}　#${esc(r.number)}</strong>
            <small>${esc(r.time||'时间待定')} · ${esc(r.rooms||'教室待定')}</small>
            <small>${esc(r.teachers||'教师待定')} · ${esc(r.dates||'日期待核')}</small></div>
            <div>${label(r)}<small>${free(r)==null?'余量未知':'余 '+free(r)+' / '+r.capacity}</small></div></div>`).join('')}
          <p>讲辅配对与选课资格需核实。${receipt ?
            (v.baseline?'合并只更新已查到的班次，其他班次保留原值。':'该学期尚无快照，保存后将标明单课范围。') :
            '存在较早数据或班号复用，本次只可查看。'}</p>
          ${receipt ? `<button class="primary" data-live="apply">${v.baseline?'增量同步至本机':'保存为单课快照'}</button>`:''}`
      }
    } catch(e) { status.textContent = e.message }
    finally {
      modal.removeAttribute('aria-busy')
      for (const control of modal.querySelectorAll('button,input,select')) control.disabled = false
      running = false
    }
  }
}
