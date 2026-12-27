import { $, api, date, esc, option, qty } from './common.js'
import { fileData } from './versions.js'

const outline = {
  available:'大纲入口可见', unavailable:'当时无大纲', restricted:'大纲访问受限', unknown:'大纲状态待核'
}

export function versionHTML(v) {
  return `<section class="catVersion">
    <div class="tags"><strong>${esc(v.title)}</strong><span>${esc(v.units||'学分待核')}${v.units?' 学分':''}</span></div>
    <small>${v.version ? '版本 '+esc(v.version) : '未标明版本'} · ${v.effective ? esc(v.effective)+' 生效' : '生效时间未知'} · ${outline[v.outline]||outline.unknown}</small>
    <p>${esc(v.description||'暂无课程简介')}</p>
    <b>修读要求</b><p>${esc(v.requirements||'暂未收录，请查阅校方最新要求。')}</p>
    <small>${v.source==='file'?'本机文件':v.source==='offering'?'开课记录':'SIS 目录'} · 观察于 ${esc(date(v.checked_at))}</small>
  </section>`
}

const take = 12
export function bindCatalog(current, jump, toast) {
  let latest = 0, offset = 0, timer, scope, cache, draft
  const list = $('catRows'), modal = $('catDialog'), output = $('catOutput')
  async function show(reset=false) {
    const snapshot = current()
    if (!snapshot) return
    if (scope !== snapshot.id) {
      scope = snapshot.id
      $('catDemo').value = String(snapshot.synthetic)
      $('catSubject').value = ''
      reset = true
    }
    if (reset) offset = 0
    const gen = ++latest
    const subject = $('catSubject').value, q = $('catSearch').value.trim()
    const synthetic = $('catDemo').value==='true'
    list.setAttribute('aria-busy','true')
    try {
      const res = await api('catalog',{action:'browse', q, subject, limit:take, offset, synthetic})
      if (gen!==latest) return
      cache = res.rows
      $('catSubject').innerHTML = option('','全部学科') + res.subjects.map(s=>option(s,s)).join('')
      $('catSubject').value = subject
      $('catCoverage').textContent = res.coverage
      $('catCount').textContent = qty(res.total)+' 门课程'
      $('catBack').disabled = !offset
      $('catNext').disabled = offset+take >= res.total
      $('catPage').textContent = res.total ? (offset/take+1)+' / '+Math.ceil(res.total/take) : '0 / 0'
      list.innerHTML = res.rows.map((r,i)=>`<article class="catalogCard">
        <div class="row"><button class="details" data-catalog="${i}">${esc(r.display_code)}</button>
        <small>${r.versions.length ? r.versions.length+' 条目录记录' : '仅开课信息'}${r.units?' · '+esc(r.units)+' 学分':''}</small></div>
        <h3>${esc(r.title||'课程名称待核')}</h3>
        <p>${esc(r.description||r.requirements||'简介与要求暂未收录')}</p>
        <div class="tags">${r.terms.map(t=>`<button class="plain" data-offering="${esc(t)}" data-code="${r.code}">${esc(t)} 班次 ↗</button>`).join('')||'<small>已收录的学期均未见开课</small>'}
        <button class="border" data-catalog="${i}">查看详情</button></div></article>`).join('') ||
        '<div class="panel empty">没有匹配记录。可换一个范围，或导入目录文件。</div>'
    } catch (e) {
      if (gen===latest) {
        list.textContent = e.message
        $('catCount').textContent = '读取失败'
      }
    } finally {
      if (gen===latest) list.removeAttribute('aria-busy')
    }
  }

  list.onclick = e=>{
    const b=e.target.closest('button')
    if (!b || list.getAttribute('aria-busy')) return
    if (b.dataset.offering) return jump(b.dataset.offering,b.dataset.code)
    const r = cache[Number(b.dataset.catalog)]
    if (!r) return
    const versions = r.versions.length ? r.versions : [{...r, source:'offering'}]
    $('detail').innerHTML = `<div class="row"><h2>${esc(r.display_code)}</h2><button class="plain close" aria-label="关闭">✕</button></div>
      <p>${r.terms.length?'已见开课学期 '+r.terms.map(esc).join(' · '):'本机当前快照未见开课'}。版本按观察时间展示，学期适用性待核。</p>${versions.map(versionHTML).join('')}`
    $('detail').showModal()
  }
  $('catSearch').oninput = ()=>{
    clearTimeout(timer)
    latest++
    timer=setTimeout(()=>show(true),180)
  }
  $('catSubject').onchange = ()=>show(true)
  $('catDemo').onchange = ()=>{ $('catSubject').value=''; show(true) }
  $('catBack').onclick = ()=>{ offset=Math.max(0,offset-take); show() }
  $('catNext').onclick = ()=>{ offset+=take; show() }

  let running = false
  function clear() {
    output.replaceChildren()
    draft = null
    $('catSave').hidden = true
  }
  modal.oninput = clear
  modal.oncancel = e=>{ if(running) e.preventDefault() }
  modal.onclose = ()=>{clear(); $('catFile').value=''}
  $('catOpen').onclick = ()=>{
    clear()
    const code = $('catSearch').value.trim()
    $('catCode').value = /^[a-z]{2,10}\s*[0-9]{3,6}[a-z]{0,3}$/i.test(code) ? code.toUpperCase() : ''
    modal.showModal()
  }
  modal.onclick = async e=>{
    const action = e.target.closest('[data-cat-action]')?.dataset.catAction
    if (!action || running) return
    const pending = draft
    clear()
    running = true
    const controls = modal.querySelectorAll('button,input')
    for (const c of controls) c.disabled = true
    output.textContent = '正在处理…'
    try {
      if (action==='file') {
        const file = await fileData($('catFile').files[0])
        const view = await api('catalog',{action:'preview', file})
        draft = {file, digest:view.digest, synthetic:view.synthetic}
        output.textContent = (view.synthetic?'演示目录':'本机目录')+' · '+qty(view.courses)+' 门课 · '+qty(view.count)+' 条记录。已有版本保留。'
      } else if (action==='save' && pending) {
        const res = pending.file ? await api('catalog',{action:'import',file:pending.file,digest:pending.digest}) :
          await api('sis',{action:'apply',receipt:pending.receipt})
        const saved = pending.file ? res : res.catalog
        if (!saved) {output.textContent = res.message;return}
        modal.close()
        $('catDemo').value = String(!!pending.synthetic)
        $('catSubject').value = ''
        $('catSearch').value = pending.code||''
        await show(true)
        toast('目录新增 '+saved.added+' 条，更新观察时间 '+saved.updated+' 条')
      } else {
        const body = {action}
        if (action==='catalog') body.code = $('catCode').value.trim()
        const res = await api('sis',body)
        output.textContent = res.message
        if (res.entries) {
          draft = {receipt:res.receipt,code:res.entries[0].code}
          output.innerHTML = '<p>只读预览 · '+esc(draft.code)+'</p>'+res.entries.map(versionHTML).join('')
        }
      }
      $('catSave').hidden = !draft
    } catch (err) { output.textContent = err.message }
    finally {running=false; for (const c of controls) c.disabled = false}
  }
  return show
}
