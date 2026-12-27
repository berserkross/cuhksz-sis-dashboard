import test from 'node:test'
import assert from 'node:assert/strict'
import { bindPersonal, personalResult, personalState, personalView } from '../web/personal.js'

const sample = {status:'待审批', date:'2040-02-29 23:59:59', masked:'••••03'}
const untrusted = '<svg onload="unexpected()">'
const success = (module, rows = [sample]) => ({state:'success', message:untrusted, summary:{module, rows}})

test('三个模块分别授权，初始未查，离线演示和官方说明有明确标识', () => {
  const view = personalView()
  assert.match(view, /只读.*尚未实机验证/)
  assert.match(view, /https:\/\/registry\.cuhk\.edu\.cn\/en\/page\/338/)
  assert.match(view, /<details[^>]*>\s*<summary>本机合成演示.*无需连接 SIS/)
  assert.equal(view.match(/未查询/g).length, 3)
  for (const id of ['load', 'late_drop', 'approval']) {
    assert.match(view, new RegExp(`<input [^>]*id="personal-consent-${id}"[^>]*>`))
    assert.match(view, new RegExp(`id="personal-read-${id}"[^>]*disabled`))
  }
  assert.doesNotMatch(view, /\bchecked\b|<form|type="submit"|<script/)
})

test('成功只展示完整的规范摘要，保留日期精度、顺序和可选掩码', () => {
  const rows = [sample, {status:'已批准', date:'2040-02-28 00:00'}, {status:'未知', date:'2040-02-27'}]
  for (const module of ['load', 'late_drop', 'approval']) {
    const html = personalResult(module, success(module, rows))
    assert.match(html, /有记录.*共 3 条/)
    assert.match(html, /待审批.*••••03[\s\S]*2040-02-29 23:59:59[\s\S]*已批准[\s\S]*2040-02-28 00:00[\s\S]*未知[\s\S]*2040-02-27/)
    assert.match(html, module === 'approval' ? /审批时间/ : /提交时间/)
    assert.equal(html.match(/申请号/g).length, 1)
    assert.doesNotMatch(html, /svg|unexpected/)
  }
  assert.match(personalResult('load', success('load', Array(50).fill(sample))), /共 50 条/)
})

test('未查询、明确无记录、权限、过期和其他失败可区分，原始消息不回显', () => {
  assert.match(personalState('idle'), /未查询/)
  const labels = {
    empty:'明确无记录', permission:'无查看权限', login:'需登录', expired:'已过期',
    schema:'解析失败', partial:'结果不完整', timeout:'超时', navigate:'未找到目标页',
    mismatch:'模块不符', offline:'未连接', install:'组件不可用', busy:'窗口正忙',
    limit:'查询受限', closed:'已断开', ready:'窗口已就绪'
  }
  for (const [state, label] of Object.entries(labels)) {
    const html = personalResult('load', {state, message:untrusted})
    assert.ok(html.includes(label), state)
    assert.equal(html.includes('明确无记录'), state === 'empty')
    assert.doesNotMatch(html, /svg|unexpected|有记录/)
  }
  assert.match(personalResult('load', success('load', [])), /结果不完整/)
  assert.match(personalResult('load', success('load', Array(51).fill(sample))), /查询受限/)
})

test('拒绝未知模块、错配、异常响应和多余字段，失败不能夹带结果', () => {
  for (const bad of ['constructor', '__proto__', untrusted, null, ['load']]) {
    assert.match(personalResult(bad, success(bad)), /模块不符/)
    assert.equal(personalResult('load', {state:bad}), personalState('schema'))
  }
  assert.match(personalResult('load', success('approval')), /模块不符/)
  const good = success('load')
  for (const response of [
    undefined, null, [], {}, {state:'success'}, success('load', {}), success('load', null),
    {state:'idle'}, {state:'reading'}, {state:'empty', message:[untrusted]}, {...good, message:{}},
    {...good, extra:untrusted}, {...good, summary:{...good.summary, extra:untrusted}},
    {...good, state:'empty'}, {...good, state:'permission'}
  ]) assert.equal(personalResult('load', response), personalState('schema'))
})

test('任意一行含恶意值、非规范日期、未脱敏号码或附件时拒绝整组', () => {
  for (const row of [
    null, [], {}, Object.create(sample), {...sample, attachment:untrusted}, {...sample, status:untrusted},
    {...sample, status:['已批准']}, {...sample, status:'approved'}, {...sample, status:'已批准\n'},
    ...['123456', '••••123', '••••０３', '••••03\n', untrusted, null, ['••••03']].map(masked => ({...sample, masked})),
    ...['2041-02-29', '2040-04-31', '2040-01-01 24:00', '2040-01-01 00:60',
      '2040-01-01 00:00:60', '2040-01-01Z', '0000-01-01', untrusted, [sample.date]].map(date => ({...sample, date}))
  ]) assert.equal(personalResult('load', success('load', [sample, row])), personalState('schema'))
})

// Only the control properties used by bindPersonal. No browser, server or real requests.
function page(t) {
  const nodes = new Map(), calls = [], notices = []
  const root = {
    set innerHTML(html) {
      nodes.clear()
      for (const [, id] of html.matchAll(/\bid="([^"]+)"/g)) {
        nodes.set(id, {checked:false, innerHTML:'', replaceChildren() { this.innerHTML = '' }})
      }
    },
    replaceChildren() { nodes.clear() }
  }
  const doc = new EventTarget(), win = new EventTarget()
  doc.getElementById = id => id === 'personal' ? root : nodes.get(id)
  globalThis.document = doc
  globalThis.window = win
  t.after(() => { delete globalThis.document; delete globalThis.window })
  let reply
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    calls.push([path, options.method, JSON.parse(options.body)])
    if (reply instanceof Error) throw reply
    const response = reply
    return {ok:true, json:() => response}
  })
  const controller = bindPersonal(value => notices.push(value))
  controller.show()
  const get = id => nodes.get('personal-' + id)
  function check(module) {
    const box = get('consent-' + module)
    box.checked = true
    box.onchange()
  }
  function click(id, response) {
    reply = response
    return get(id).onclick()
  }
  function hide(hidden) {
    doc.hidden = hidden
    doc.dispatchEvent(new Event('visibilitychange'))
  }
  return {controller, get, check, click, hide, win, calls, notices}
}

test('只在点击时发送指定 POST，勾选不能跨模块或复用，忙时不重复发送', async t => {
  const {controller, get, check, click, calls} = page(t)
  controller.show()
  await click('read-load')
  check('load')
  check('late_drop')
  assert.equal(get('consent-load').checked, false)
  assert.equal(get('read-load').disabled, true)
  await click('read-load')
  assert.deepEqual(calls, [])
  const reading = click('read-late_drop', success('late_drop'))
  assert.equal(get('consent-late_drop').checked, false)
  assert.equal(get('read-late_drop').disabled, true)
  assert.equal(get('open').disabled, true)
  await click('open', {state:'ready'})
  await reading
  assert.match(get('result-late_drop').innerHTML, /••••03/)
  await click('read-late_drop')
  assert.deepEqual(calls, [['/api/sis', 'POST', {action:'applications', module:'late_drop', consent:true}]])
})

test('打开、断开、切换模块和失败清空旧摘要，错误不泄露且不自动重试', async t => {
  const {get, check, click, calls} = page(t)
  await click('open', {state:'ready', message:untrusted})
  assert.match(get('window').innerHTML, /已就绪/)
  check('load')
  await click('read-load', success('load'))
  assert.match(get('result-load').innerHTML, /••••03/)
  check('approval')
  await click('read-approval', new Error(untrusted))
  assert.match(get('result-load').innerHTML, /未查询/)
  assert.equal(get('result-approval').innerHTML, personalState('failed'))
  await click('read-approval')
  check('approval')
  await click('read-approval', success('approval'))
  await click('disconnect', {state:'closed'})
  assert.match(get('window').innerHTML, /已断开/)
  assert.match(get('result-approval').innerHTML, /未查询/)
  assert.deepEqual(calls.map(call => call[2]), [
    {action:'open'}, {action:'applications', module:'load', consent:true},
    {action:'applications', module:'approval', consent:true},
    {action:'applications', module:'approval', consent:true}, {action:'disconnect'}
  ])
})

test('手动清空、离开分区和 pagehide 都撤销授权并丢弃在途响应', async t => {
  const {controller, get, check, click, win, notices} = page(t)
  for (const clear of [
    () => click('clear'), () => { controller.clear(); controller.show() },
    () => win.dispatchEvent(new Event('pagehide'))
  ]) {
    const pending = Promise.withResolvers()
    check('load')
    const reading = click('read-load', pending.promise)
    clear()
    assert.match(get('window').innerHTML, /窗口正忙/)
    pending.resolve(success('load'))
    await reading
    assert.equal(get('window').innerHTML, '')
    assert.equal(get('open').disabled, false)
    assert.doesNotMatch(get('result-load').innerHTML, /••••03|有记录/)
    assert.equal(get('read-load').disabled, true)
    check('load')
    clear()
    assert.equal(get('consent-load').checked, false)
  }
  assert.equal(notices.length, 2)
})

test('连续隐藏满五分钟清空，短暂隐藏保留，计时器被挂起时恢复仍检查时长', async t => {
  t.mock.timers.enable({apis:['Date', 'setTimeout'], now:1})
  const {get, check, click, hide, calls} = page(t)
  const limit = 300000
  check('load')
  await click('read-load', success('load'))
  hide(true)
  t.mock.timers.tick(limit - 1)
  hide(false)
  t.mock.timers.tick(limit)
  assert.match(get('result-load').innerHTML, /••••03/)
  check('approval')
  hide(true)
  t.mock.timers.tick(limit)
  assert.match(get('result-load').innerHTML, /未查询/)
  assert.equal(get('consent-approval').checked, false)
  hide(false)
  check('load')
  await click('read-load', success('load'))
  hide(true)
  t.mock.timers.setTime(Date.now() + limit + 1)
  hide(false)
  assert.match(get('result-load').innerHTML, /未查询/)
  assert.equal(calls.length, 2)
})

test('后台超时后在途响应不能恢复摘要，切回后仍需重新同意', async t => {
  t.mock.timers.enable({apis:['Date', 'setTimeout'], now:1})
  const {get, check, click, hide, calls} = page(t)
  const pending = Promise.withResolvers()
  check('approval')
  const reading = click('read-approval', pending.promise)
  hide(true)
  t.mock.timers.tick(300000)
  pending.resolve(success('approval'))
  await reading
  hide(false)
  assert.equal(get('result-approval').innerHTML, personalState('idle'))
  await click('read-approval')
  assert.equal(calls.length, 1)
})
