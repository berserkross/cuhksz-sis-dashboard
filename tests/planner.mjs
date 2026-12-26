import test from 'node:test'
import assert from 'node:assert/strict'
import { parseMeetings, analyse, toICS } from '../web/planner.js'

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
  assert.deepEqual(analyse([]), { credits: 0, unknownCredits: [], conflicts: [], unknown: [] })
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

test('日历文本转义和 UTF-8 折行不会产生新属性或截断字符', () => {
  const title = '示例📚'.repeat(25) + ',甲;乙\\ 丙\r\nEND:VEVENT'
  const ics = toICS([row('1', { title, rooms: 'A,B;C\\D' })])
  assert.doesNotMatch(ics.replaceAll('\r\n', ''), /[\r\n]/)
  assert.ok(ics.split('\r\n').every(line => Buffer.byteLength(line) <= 75))
  const [event] = events(ics)
  assert.ok(event.includes('示例📚'.repeat(25) + '\\,甲\\;乙\\\\ 丙\\nEND:VEVENT A'))
  assert.ok(event.includes('LOCATION:A\\,B\\;C\\\\D'))
})
