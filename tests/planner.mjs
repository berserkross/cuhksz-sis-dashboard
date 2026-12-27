import test from 'node:test'
import assert from 'node:assert/strict'
import { parseMeetings, analyse, toICS, quality } from '../web/planner.js'

const term = '2027-01-11 – 2027-05-14'
const twice = '二 13:30–15:20 | 四 13:30–15:20'
function row(number, overrides = {}) {
  return {
    code: 'TEST' + number, title: '示例课', number, section: 'A', type: 'LEC',
    status: '', enrolled: '', capacity: '', teachers: '', rooms: 'R1',
    time: '二 13:30–15:20', dates: term, units: '3.0', seen: '', requirements: '',
    ...overrides,
  }
}

const events = ics => ics.replaceAll('\r\n ', '').split('\r\nBEGIN:VEVENT\r\n')
  .slice(1).map(chunk => chunk.split(/^END:VEVENT\r\n/m)[0])

test('共享日期，教室逐段对应，星期和起止分钟正确', () => {
  assert.deepEqual(parseMeetings(row('1', { time: twice, rooms: 'R1 | R2' })), [
    { day: 2, start: 810, end: 920, from: '2027-01-11', to: '2027-05-14', room: 'R1' },
    { day: 4, start: 810, end: 920, from: '2027-01-11', to: '2027-05-14', room: 'R2' },
  ])
})

test('空段不能导致日期或教室错位，已知时段仍参与分析', () => {
  const a = row('001', {
    time: '一 8:00-9:20 | ? ?–? | 日 16:00—17:00',
    dates: term + ' | | 2027-03-01 – 2027-03-07', rooms: 'R1 | | R3',
  })
  assert.deepEqual(parseMeetings(a), [
    { day: 1, start: 480, end: 560, from: '2027-01-11', to: '2027-05-14', room: 'R1' },
    { day: 7, start: 960, end: 1020, from: '2027-03-01', to: '2027-03-07', room: 'R3' },
  ])
  const result = analyse([a, row('002', { time: '日 16:50–17:50' })])
  assert.deepEqual(result.unknown, ['001'])
  assert.equal(result.conflicts.length, 1)
})

test('未知及无效时间按班号提示，不生成虚构时段', () => {
  const rows = ['', '? ?–?', '八 13:30–15:20', '一 08:60–09:10', '日 23:30–25:00',
    '五 13:00–13:00', '三 10:00–09:00'].map((time, i) => row(String(i), { time }))
  assert.deepEqual(rows.flatMap(parseMeetings), [])
  assert.deepEqual(analyse(rows).unknown, rows.map(r => r.number))
  assert.deepEqual(events(toICS(rows)), [])
})

test('单个时段可跨多个教学日期段，共用教室', () => {
  const dates = '2027-01-11 – 2027-01-20 | 2027-03-01 – 2027-03-10'
  const a = row('1', { dates })
  assert.deepEqual(parseMeetings(a).map(m => [m.from, m.to, m.room]), [
    ['2027-01-11', '2027-01-20', 'R1'], ['2027-03-01', '2027-03-10', 'R1'],
  ])
  assert.equal(events(toICS([a])).length, 2)
  assert.deepEqual(analyse([a, row('2', { dates: '2027-02-01 – 2027-02-28' })]).conflicts, [])
})

test('缺失、非法、倒序或无法对齐的日期均保留周课表，标记可能冲突，跳过导出', () => {
  for (const dates of ['', '? – ?', '2027-02-29 – 2027-03-03', '2027-05-01 – 2027-01-01',
    [term, term, term].join(' | ')]) {
    const a = row('1', { time: twice, dates })
    assert.deepEqual(parseMeetings(a).map(m => [m.from, m.to]), [['', ''], ['', '']])
    assert.match(analyse([a, row('2')]).conflicts[0].reason, /可能/)
    assert.deepEqual(events(toICS([a])), [])
  }
})

test('学分按课程计一次，保留零学分，缺失和矛盾值不猜测', () => {
  const rows = ['?', '0', '3.5', '3.50'].map((units, i) => row(String(i), {
    code: 'TEST', units, type: String(i), time: '? ?–?',
  }))
  rows.push(row('4', { units: '0' }), row('5', { units: '1 学分' }),
    row('6', { code: 'X', units: '' }), row('7', { code: 'X', units: '1-3' }),
    row('8', { code: 'Y', units: '2' }), row('9', { code: 'Y', units: '3' }))
  const { credits, unknownCredits } = analyse(rows)
  assert.equal(credits, 4.5)
  assert.deepEqual(unknownCredits, ['X', 'Y'])
  assert.deepEqual(analyse([]), {
    credits: 0, unknownCredits: [], conflicts: [], unknown: [], unknownDates: [], warnings: [],
  })
})

test('同课同类不同班单独提示，同课异类仍按正常时间判断', () => {
  const a = row('001')
  const b = row('002', { code: a.code, section: 'B', time: '三 10:00–11:00' })
  const c = row('003', { code: a.code, type: 'TUT', time: '五 10:00–11:00' })
  const { credits, conflicts } = analyse([a, b, c])
  assert.equal(credits, 3)
  assert.equal(conflicts.length, 1)
  assert.deepEqual([conflicts[0].a, conflicts[0].b], ['001', '002'])
  assert.match(conflicts[0].reason, /同类/)
  assert.deepEqual(analyse([a, a]).conflicts, [])
})

test('时间首尾相接不冲突，多次重叠只报一对班号', () => {
  const a = row('01', { time: twice })
  const b = row('02', { time: '二 15:20–16:20 | 四 12:00–13:30' })
  assert.deepEqual(analyse([a, b]).conflicts, [])
  const { conflicts } = analyse([a, row('03', { time: twice })])
  assert.equal(conflicts.length, 1)
  assert.deepEqual([conflicts[0].a, conflicts[0].b], ['01', '03'])
  assert.match(conflicts[0].reason, /时间冲突/)
})

test('日期首尾均包含，交集里必须有共同上课日', () => {
  const a = row('1', { dates: '2027-01-11 – 2027-01-19' })
  const b = row('2', { dates: '2027-01-19 – 2027-01-31' })
  assert.equal(analyse([a, b]).conflicts.length, 1)
  a.dates = '2027-01-11 – 2027-01-18'
  b.dates = '2027-01-18 – 2027-01-31'
  assert.deepEqual(analyse([a, b]).conflicts, [])
})

test('深圳时区周重复事件从正确星期开始，截止日包含当天，UID 稳定且不重复', () => {
  const a = row('01', { time: twice })
  const ics = toICS([a])
  assert.ok(ics.startsWith('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'))
  assert.ok(ics.endsWith('END:VCALENDAR\r\n'))
  assert.ok(ics.includes('BEGIN:VTIMEZONE\r\nTZID:Asia/Shanghai\r\n'))
  assert.equal(ics.match(/END:VEVENT/g).length, 2)
  const [tue, thu] = events(ics)
  assert.match(tue, /DTSTAMP:\d{8}T\d{6}Z\r\n/)
  assert.ok(tue.includes('DTSTART;TZID=Asia/Shanghai:20270112T133000\r\n'))
  assert.ok(tue.includes('DTEND;TZID=Asia/Shanghai:20270112T152000\r\n'))
  assert.ok(tue.includes('RRULE:FREQ=WEEKLY;BYDAY=TU;UNTIL=20270514T155959Z\r\n'))
  assert.ok(thu.includes('DTSTART;TZID=Asia/Shanghai:20270114T133000\r\n'))
  assert.ok(thu.includes('BYDAY=TH'))
  const uids = text => events(text).map(event => event.match(/^UID:(.+)$/m)[1])
  assert.equal(new Set(uids(ics)).size, 2)
  assert.deepEqual(uids(toICS([a, a])), uids(ics))
})

test('只导出有日期且区间内确有该星期的时段，闰日可用', () => {
  const a = row('1', { time: twice, dates: '2028-02-29 – 2028-02-29 | ?' })
  const b = row('2', { dates: '2027-01-13 – 2027-01-14' })
  const result = events(toICS([a, b]))
  assert.equal(result.length, 1)
  assert.ok(result[0].includes('20280229T133000'))
})

function slot(overrides = {}) {
  return { day: 1, start: 540, end: 600, from: '2030-01-07', to: '2030-01-28', room: 'R2', ...overrides }
}

function rule(class_numbers, min_select, max_select) {
  return { status: 'known', class_numbers, min_select, max_select }
}

test('结构化时间优先，混合待定保留已知冲突、周表和日历，输入保持不变', () => {
  const meeting = Object.freeze(slot({ room: ' R2 ', extra: 'ignored' }))
  const a = Object.freeze(row('001', { meetings: Object.freeze([meeting]), unknown_time: true }))
  const b = row('002', { meetings: [null, slot({ day: 8 }), slot()], unknown_time: false })
  assert.deepEqual(parseMeetings(a), [slot()])
  const result = analyse([a, b])
  assert.deepEqual(result.unknown, ['001', '002'])
  assert.deepEqual(result.unknownDates, [])
  assert.deepEqual(result.conflicts, [{ a: '001', b: '002', reason: '周一上课时间冲突' }])
  assert.equal(quality([a, b]).missingTime, 2)
  const [event] = events(toICS([a]))
  assert.match(event, /DTSTART;TZID=Asia\/Shanghai:20300107T090000/)
  assert.match(event, /LOCATION:R2\r\n/)
  assert.doesNotMatch(event, /20270112|LOCATION:R1/)
})

test('显式空表和异常时段不能回退到旧文本，未知时间不生成冲突或事件', () => {
  const bad = [null, [], {}, 'bad', undefined, [null], [slot({ day: true })], [slot({ day: 0 })],
    [slot({ day: '1' })], [slot({ start: -1 })], [slot({ start: 540.5 })],
    [slot({ end: 540 })], [slot({ end: 1440 })], [slot({ end: '600' })]]
  const rows = bad.map((meetings, i) => row(String(i), { meetings }))
  assert.deepEqual(rows.flatMap(parseMeetings), [])
  assert.deepEqual(analyse(rows).unknown, rows.map(r => r.number))
  assert.deepEqual(analyse(rows).conflicts, [])
  assert.deepEqual(events(toICS(rows)), [])
  assert.deepEqual(events(toICS([])), [])
})

test('无效教学日期只保留周表，已知区间内无该星期则连周表也不排', () => {
  for (const from of [null, '2030-1-07', '0000-01-01', '2030-02-29', '2030-02-01', '2030-01-07 ']) {
    const a = row('1', { meetings: [slot({ from })] })
    assert.deepEqual(parseMeetings(a), [slot({ from: '', to: '' })])
    const result = analyse([a, row('2', { meetings: [slot()] })])
    assert.deepEqual(result.unknownDates, ['1'])
    assert.deepEqual(result.unknown, [])
    assert.match(result.conflicts[0].reason, /可能/)
    assert.deepEqual(events(toICS([a])), [])
  }
  const a = row('3', { meetings: [slot({ from: '2030-01-08', to: '2030-01-13' })] })
  const b = row('4', { time: '一 9:00-10:00', dates: '2030-01-08 - 2030-01-13' })
  assert.deepEqual([a, b].flatMap(parseMeetings), [])
  assert.deepEqual(analyse([a, b]).unknown, ['3', '4'])
  assert.deepEqual(analyse([a, b]).conflicts, [])
  assert.deepEqual(events(toICS([a, b])), [])
})

test('共同教学日按实际星期判断，确定冲突优先于可能冲突', () => {
  const a = row('1', { meetings: [slot({ to: '2030-01-15' })] })
  const b = row('2', { meetings: [slot({ from: '2030-01-15' })] })
  assert.deepEqual(analyse([a, b]).conflicts, [])
  b.meetings = [slot({ start: 600, end: 660 })]
  assert.deepEqual(analyse([a, b]).conflicts, [])
  b.meetings = [slot({ from: null }), slot({ from: '2030-01-14' })]
  const result = analyse([a, b])
  assert.deepEqual(result.unknownDates, ['2'])
  assert.deepEqual(result.conflicts, [{ a: '1', b: '2', reason: '周一上课时间冲突' }])
})

test('相同实际起止日去重，不同日期段或教室保留，重复输入不重复导出', () => {
  const a = row('1', { meetings: [
    slot(), slot({ from: '2030-01-06', to: '2030-01-29', room: ' R2 ' }), slot(),
    slot({ from: '2030-02-04', to: '2030-02-11' }), slot({ room: 'R3' }),
  ] })
  assert.equal(parseMeetings(a).length, 3)
  const exported = events(toICS([a, a]))
  assert.equal(exported.length, 3)
  assert.equal(new Set(exported.map(e => e.match(/^UID:(.+)$/m)[1])).size, 3)
  assert.ok(exported.some(e => e.includes('LOCATION:R3')))
  assert.ok(exported.some(e => e.includes('20300204T090000')))
})

test('日期和教室缺失不从旧文本补齐，空教室不妨碍有日期的日历导出', () => {
  const a = row('01', { meetings: [slot({ room: null }), slot({ to: null, room: ' ' })] })
  assert.deepEqual(parseMeetings(a).map(m => [m.from, m.to, m.room]), [
    ['2030-01-07', '2030-01-28', ''], ['', '', ''],
  ])
  const result = analyse([a])
  assert.deepEqual(result.unknownDates, ['01'])
  assert.ok(result.warnings.some(w => w.includes('部分教室未知')))
  const calendar = events(toICS([a]))
  assert.equal(calendar.length, 1)
  assert.match(calendar[0], /LOCATION:\r\n/)
})

test('ICS 合并同教室重叠的周次，保留延长部分和中间停课周', () => {
  const a = row('1', { meetings: [
    slot({ from: '2030-01-21', to: '2030-02-04' }),
    slot({ to: '2030-01-14' }), slot(), slot({ from: '2030-02-18', to: '2030-02-25' }),
  ] })
  const calendar = events(toICS([a]))
  assert.equal(calendar.length, 2)
  assert.match(calendar[0], /DTSTART;TZID=Asia\/Shanghai:20300107T090000/)
  assert.match(calendar[0], /BYDAY=MO;UNTIL=20300204T155959Z/)
  assert.match(calendar[1], /DTSTART;TZID=Asia\/Shanghai:20300218T090000/)
  assert.match(calendar[1], /BYDAY=MO;UNTIL=20300225T155959Z/)
  assert.deepEqual(analyse([a, row('2', { meetings: [slot({
    from: '2030-02-11', to: '2030-02-11',
  })] })]).conflicts, [])
})

test('跨年区间周一至周日从各自的实际日期开始，午夜边界不跨日', () => {
  const dates = ['20291231', '20300101', '20300102', '20300103', '20300104', '20300105', '20300106']
  const names = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU']
  const meetings = dates.map((date, i) => slot({
    day: i + 1, start: 0, end: 1439, from: '2029-12-31', to: '2030-01-06',
  }))
  const calendar = events(toICS([row('1', { meetings })]))
  assert.equal(calendar.length, 7)
  for (const [i, event] of calendar.entries()) {
    assert.ok(event.includes('DTSTART;TZID=Asia/Shanghai:' + dates[i] + 'T000000'))
    assert.ok(event.includes('DTEND;TZID=Asia/Shanghai:' + dates[i] + 'T235900'))
    assert.ok(event.includes('BYDAY=' + names[i] + ';UNTIL=20300106T155959Z'))
  }
})

test('CSV 也保留混合待定标记，零个可选辅导班与配对未知分开处理', () => {
  const a = row('01', { unknown_time: true, units: '', pairing: rule([], 0, 0) })
  const t = row('02', { code: a.code, type: '辅导', units: '0', time: '三 8:00-9:00' })
  const result = analyse([a, t])
  assert.deepEqual(result.unknown, ['01'])
  assert.deepEqual(result.unknownDates, [])
  assert.match(result.conflicts[0].reason, /配对范围.*最多可选 0/)
  assert.ok(!result.warnings.some(w => w.includes('配对未知')))
  assert.equal(events(toICS([a])).length, 1)
  const data = quality([a, t])
  assert.equal(data.missingTime, 1)
  assert.equal(data.missingUnits, 1)
  const zeroMain = row('03', { code: a.code, units: '0', time: '四 10:00-11:00' })
  assert.equal(quality([a, zeroMain, t]).missingUnits, 0)
})

test('同课按规范课号和精确班号计算，零分辅导班不能补全主班学分', () => {
  const tut = row('01', { code: ' demo 1h ', type: ' Tutorial ', units: '0' })
  const main = row('1', { code: 'DEMO1H', units: '3.50 学分', pairing: rule(['01'], 1, 1) })
  for (const units of ['', '?', '1-3', '9'.repeat(400), null]) {
    const result = analyse([main, tut, { ...main, units }])
    assert.deepEqual(result.unknownCredits, ['DEMO1H'])
    assert.equal(result.credits, 0)
  }
  assert.equal(analyse([main, main, tut]).credits, 3.5)
  assert.deepEqual(analyse([{ ...main, units: '0' }, tut]).unknownCredits, [])
  assert.equal(analyse([row('2', { units: '0.1' }), row('3', { units: '0.2' })]).credits, 0.3)
})

test('已知配对按班号和上下限判断，多辅导班不误报重复，超限和越界合并', () => {
  const main = row('01', { code: 'DEMO', type: 'LECTURE', pairing: rule(['02', '03'], 1, 2) })
  const t = row('02', { code: 'demo', type: 'TUTORIAL', time: '三 9:00-10:00' })
  const u = row('03', { code: 'DE MO', type: '辅导班', time: '四 9:00-10:00' })
  assert.ok(analyse([main]).warnings.some(w => w.includes('至少 1')))
  assert.ok(analyse([t, u]).warnings.some(w => w.includes('缺少主班')))
  assert.deepEqual(analyse([main, t, u, t]).conflicts, [])
  const limited = { ...main, pairing: rule(['02'], 0, 1) }
  const { conflicts } = analyse([t, { ...u, time: main.time }, limited])
  assert.equal(conflicts.length, 1)
  assert.deepEqual([conflicts[0].a, conflicts[0].b], ['01', '03'])
  assert.match(conflicts[0].reason, /配对范围.*最多.*时间冲突/)
  assert.match(analyse([{ ...main, pairing: rule(['2'], 0, 1) }, t]).conflicts[0].reason, /配对范围/)
})

test('未知或损坏规则仅提示待核，主班别名合并重复与时间冲突', () => {
  const a = row('1', { code: 'DEMO', type: ' lecture ' })
  const t = row('2', { code: 'demo', type: '辅导课', time: '五 10:00-11:00' })
  for (const pairing of [undefined, null, { status: 'unknown' }, rule(['2'], 2, 1),
    rule([2], 0, 0), rule(null, 0, 0), rule([], false, 0), rule([], 0, 0.5)]) {
    const result = analyse([{ ...a, pairing }, t])
    assert.deepEqual(result.conflicts, [])
    assert.ok(result.warnings.some(w => w.includes('配对未知')))
  }
  const b = row('3', { code: 'D E M O', type: '讲授' })
  const { conflicts } = analyse([a, b, a])
  assert.equal(conflicts.length, 1)
  assert.match(conflicts[0].reason, /重复.*周二上课时间冲突/)
  const lab = { ...b, type: 'LAB', time: '五 10:00-11:00' }
  assert.deepEqual(analyse([a, lab]).conflicts, [])
  assert.ok(analyse([a, lab]).warnings.some(w => w.includes('组件')))
})

test('日历文本转义和 UTF-8 折行不会产生新属性或截断字符', () => {
  const title = '示例📚'.repeat(25) + ',甲;乙\\ 丙\r\nEND:VEVENT'
  const ics = toICS([row('1', { title, rooms: 'A,B;C\\D' })])
  assert.doesNotMatch(ics.replaceAll('\r\n', ''), /[\r\n]/)
  assert.ok(ics.split('\r\n').every(line => Buffer.byteLength(line) <= 75))
  const [event] = events(ics)
  assert.ok(event.includes('示例📚'.repeat(25) + '\\,甲\\;乙\\\\ 丙\\nEND:VEVENT A'))
  assert.ok(event.includes('LOCATION:A\\,B\\;C\\\\D'))
})
