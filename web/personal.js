import { $, api, esc } from './common.js'

const modules = {
  load: ['课业负荷变动', 'Course Load Change', '手动查询课业负荷变动申请，停在结果列表。'],
  late_drop: ['逾期退课', 'Late Course Drop', '手动查询逾期退课申请，停在结果列表。'],
  approval: ['审批流程', 'Approval Process', '打开目标申请的审批流程，停在审批记录列表。']
}

// Use fixed copy even for errors. Never echo a server message or exception.
const states = {
  idle: ['未查询', ''],
  reading: ['读取中', '请保持专用窗口中的页面不变。'],
  offline: ['未连接', '请先打开专用 Chrome 窗口。'],
  install: ['在线组件不可用', '请按项目说明准备在线组件。'],
  login: ['需登录或登录已过期', '请本人在专用 Chrome 完成登录和验证，再回到目标页面。'],
  ready: ['窗口已就绪', '请在专用 Chrome 手动进入目标页面。'],
  navigate: ['未找到目标页', '请打开对应的申请结果或审批流程。'],
  permission: ['无查看权限', '已停止读取，请在 SIS 核对权限。'],
  empty: ['明确无记录', 'SIS 当前页面明确提示没有匹配记录。'],
  limit: ['查询受限', '请缩小查询范围，或稍后手动再试。'],
  mismatch: ['模块不符', '请核对专用窗口中的页面和所选模块。'],
  schema: ['解析失败', '无法核实页面或摘要格式，未展示任何记录。'],
  partial: ['结果不完整', '请检查结果是否加载完毕、有无分页。'],
  busy: ['窗口正忙', '请等待正在进行的操作结束。'],
  timeout: ['读取超时', '请检查专用窗口，本次未自动重试。'],
  expired: ['已过期', '请在专用窗口核对登录状态和当前页面。'],
  closed: ['已断开', '专用窗口已关闭。'],
  failed: ['请求失败', '请检查本机服务，本次未自动重试。']
}

// Only the load grid has verified diagnostic codes. A code must agree with
// its legacy state and never supplies text, a column label or a field value.
const loadDiagnostics = {
  pagination: ['partial', '分页范围无法核实。请确认结果已加载完毕，且当前页包含全部记录。'],
  empty_unconfirmed: ['partial', '无法确认列表为空。请在课业负荷变动申请页手动搜索并核对结果。'],
  number_missing: ['partial', '缺少可核实的申请编号字段。'],
  status_missing: ['partial', '缺少可核实的审批状态字段。'],
  date_missing: ['partial', '缺少可核实的提交日期字段。'],
  number_ambiguous: ['schema', '申请编号列有歧义。请在 SIS 原页核对。'],
  status_ambiguous: ['schema', '审批状态列有歧义。请在 SIS 原页核对。'],
  date_ambiguous: ['schema', '提交日期列有歧义。请在 SIS 原页核对。'],
  number_unsupported: ['schema', '暂不支持当前申请编号格式。请在 SIS 原页核对。'],
  status_unsupported: ['schema', '暂不支持当前审批状态格式。请在 SIS 原页核对。'],
  date_unsupported: ['schema', '暂不支持当前提交日期格式。请在 SIS 原页核对。']
}

export function personalState(state) {
  const [title, hint] = typeof state === 'string' && Object.hasOwn(states, state)
    ? states[state] : states.schema
  return stateView(title, hint)
}

function stateView(title, hint) {
  return `<p class="personal-state"><span class="pill">${title}</span> ${hint}</p>`
}

// Match the canonical values in dashboard/applications.py, not raw SIS text.
const statuses = new Set(['已批准', '已拒绝', '待审批', '审批中', '已提交', '已退回', '已撤回', '已取消', '草稿', '未知'])

function fields(value, ...allowed) {
  return value !== null && typeof value === 'object' && Object.getPrototypeOf(value) === Object.prototype &&
    Object.keys(value).every(k => allowed.includes(k))
}

function responseState(response, module) {
  if (!fields(response, 'state', 'message', 'diagnostic') ||
      (Object.hasOwn(response, 'message') && typeof response.message !== 'string') ||
      ['idle', 'reading', 'failed'].includes(response.state)) return personalState('schema')
  if (Object.hasOwn(response, 'diagnostic')) {
    const reason = response.diagnostic
    if (module !== 'load' || typeof reason !== 'string' || !Object.hasOwn(loadDiagnostics, reason))
      return personalState('schema')
    const [state, hint] = loadDiagnostics[reason]
    if (response.state !== state) return personalState('schema')
    return stateView(states[state][0], hint)
  }
  return personalState(response.state)
}

function validRow(row) {
  if (!fields(row, 'status', 'date', 'masked')) return false
  if (!statuses.has(row.status) || typeof row.date !== 'string') return false
  if (Object.hasOwn(row, 'masked') && (typeof row.masked !== 'string' || !/^••••[0-9]{2}$/.test(row.masked))) return false
  if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}(?: (?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?)?$/.test(row.date)) return false
  const day = row.date.slice(0, 10)
  const time = Date.parse(day + 'T00:00:00Z')
  return !day.startsWith('0000') && Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === day
}

export function personalResult(module, response) {
  if (typeof module !== 'string' || !Object.hasOwn(modules, module)) return personalState('mismatch')
  if (response?.state !== 'success') return responseState(response, module)
  if (!fields(response, 'state', 'message', 'summary') ||
      (Object.hasOwn(response, 'message') && typeof response.message !== 'string')) return personalState('schema')
  const summary = response.summary
  if (!fields(summary, 'module', 'rows')) return personalState('schema')
  if (summary.module !== module) return personalState('mismatch')
  const {rows} = summary
  if (!Array.isArray(rows)) return personalState('schema')
  if (!rows.length) return personalState('partial')
  if (rows.length > 50) return personalState('limit')
  for (const row of rows) if (!validRow(row)) return personalState('schema')

  const dateLabel = module === 'approval' ? '审批时间' : '提交时间'
  return `<p class="personal-state"><span class="pill open">有记录</span> 本次共 ${rows.length} 条 · 按页面顺序</p>
    <div class="versions" role="list" aria-label="${modules[module][0]}摘要" tabindex="0">
      ${rows.map(row => `<div class="revision" role="listitem">
        <div><strong>${esc(row.status)}</strong>${row.masked ? `<small>申请号 ${esc(row.masked)}</small>` : ''}</div>
        <div><small>${dateLabel}</small><time>${esc(row.date)}</time></div>
      </div>`).join('')}
    </div>`
}

export function personalView() {
  return `<article class="panel tools personal-guide">
    <div class="row personal-row">
      <h2>我的申请 <small lang="en">My Application</small></h2>
      <button type="button" id="personal-clear" class="border">清空本页</button>
    </div>
    <p class="notice"><strong>只读 · 摘要尚未实机验证通过</strong>　课业负荷入口已核对，真实摘要未通过格式校验。其余模块的自动读取仅通过模拟测试。遇到不匹配请以 SIS 原页为准。</p>
    <ol class="personal-steps">
      <li>打开专用 Chrome，在窗口内自行登录 SIS 并完成验证。</li>
      <li>在 SIS 首页右侧的「主菜单」里，点左上角人像旁的 Personal Center，再点「我的申请」。</li>
      <li>查看课业负荷时，进入「课业负荷变动申请」，手动点「搜索」，等待结果列表加载完毕。初始空行不能说明没有申请。</li>
      <li>让专用窗口停在目标列表。回到这里，勾选对应模块并点击「读取一次」。每次都需重新同意。</li>
    </ol>
    <div class="row personal-row">
      <button type="button" class="primary" id="personal-open">打开专用 Chrome</button>
      <button type="button" class="border" id="personal-disconnect">断开并关闭专用窗口</button>
      <a href="https://registry.cuhk.edu.cn/en/page/338" target="_blank" rel="noopener noreferrer">校方审批流程说明 ↗</a>
    </div>
    <div id="personal-window" role="status"></div>
    <p class="note">不读取申请正文、身份信息或附件，完整申请编号不会离开 SIS 页面。不提交、撤销或审批申请，不自动查询或重试。仅在内存保留最近一次摘要。切离个人中心、离开页面或页面隐藏满 5 分钟时自动清空。清空本页不会断开窗口。</p>
    <details id="personal-demo" class="personal-demo">
      <summary>本机合成演示 · 无需连接 SIS</summary>
      <p class="note">以下为虚构的课业负荷变动样例，与本人申请无关。</p>
      ${personalResult('load', {state:'success', summary:{module:'load', rows:[
        {status:'待审批', date:'2040-03-12 09:30', masked:'••••08'},
        {status:'已退回', date:'2040-03-10'}
      ]}})}
    </details>
  </article>
  ${Object.entries(modules).map(([id, [name, english, hint]]) => `<article class="panel tools personal-module">
    <div class="row personal-row">
      <h2>${name}<small lang="en">${english}</small></h2>
      <p>${hint}</p>
    </div>
    <div class="row personal-row personal-controls">
      <label><input type="checkbox" autocomplete="off" id="personal-consent-${id}"> 我同意仅读取一次「${name}」摘要</label>
      <button type="button" class="primary" id="personal-read-${id}" aria-label="读取一次 · ${name}" aria-controls="personal-result-${id}" disabled>读取一次</button>
    </div>
    <div id="personal-result-${id}" role="status">${personalState('idle')}</div>
  </article>`).join('')}`
}

const hiddenLimit = 5 * 60 * 1000

export function bindPersonal(toast) {
  const root = $('personal')
  let cards = [], running = false, generation = 0
  let hiddenAt = null, timer

  function controls() {
    if (!cards.length) return
    $('personal-open').disabled = $('personal-disconnect').disabled = running
    for (const card of cards) {
      card.consent.disabled = running
      card.button.disabled = running || !card.consent.checked
    }
  }

  function reset() {
    if (!cards.length) return
    generation++ // An outstanding read must never repopulate a cleared page.
    $('personal-window').innerHTML = running ? personalState('busy') : ''
    $('personal-demo').open = false
    for (const card of cards) {
      card.consent.checked = false
      card.result.innerHTML = personalState('idle')
    }
    controls()
  }

  function visibility() {
    if (!cards.length) return
    if (document.hidden) {
      if (hiddenAt !== null) return
      hiddenAt = Date.now()
      timer = setTimeout(reset, hiddenLimit)
    } else {
      clearTimeout(timer)
      // Background timers may have been suspended.
      if (hiddenAt !== null && Date.now() - hiddenAt >= hiddenLimit) reset()
      hiddenAt = null
    }
  }

  async function act(action, card) {
    if (!cards.length || running || root.hidden || document.hidden || (card && !card.consent.checked)) return
    reset()
    running = true
    controls()
    const request = generation
    const target = card ? card.result : $('personal-window')
    const payload = card ? {action, module:card.id, consent:true} : {action}
    target.innerHTML = card ? personalState('reading') : '正在处理专用窗口…'
    try {
      const response = await api('sis', payload)
      if (request !== generation) return
      target.innerHTML = card ? personalResult(card.id, response) : responseState(response)
    } catch {
      if (request === generation) target.innerHTML = personalState('failed')
    } finally {
      running = false
      if (request !== generation && cards.length) $('personal-window').replaceChildren()
      controls()
    }
  }

  function show() {
    if (cards.length) return
    root.innerHTML = personalView()
    cards = Object.keys(modules).map(id => ({
      id, consent:$('personal-consent-'+id), button:$('personal-read-'+id), result:$('personal-result-'+id)
    }))
    for (const card of cards) {
      card.consent.onchange = () => {
        for (const other of cards) if (other !== card) other.consent.checked = false
        controls()
      }
      card.button.onclick = () => act('applications', card)
    }
    $('personal-open').onclick = () => act('open')
    $('personal-disconnect').onclick = () => act('disconnect')
    $('personal-clear').onclick = () => { reset(); toast('本页摘要和授权已清空') }
    reset()
    visibility()
  }

  function clear() {
    reset()
    clearTimeout(timer)
    hiddenAt = null
    cards = []
    root.replaceChildren()
  }

  window.addEventListener('pagehide', reset)
  document.addEventListener('visibilitychange', visibility)
  return {show, clear}
}
