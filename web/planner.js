import { key } from './common.js'

const days = '一二三四五六日'
const weekdays = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU']
// Match the room placeholders used by compare_plans and the Python planner.
const unknownRooms = new Set(['unknown', 'tba', 'tbd', 'n/a', '未知', '待定'])
const parts = value => (typeof value === 'string' ? value : '').split('|').map(s => s.trim())
const timePattern = /^(?:星期|周)?([一二三四五六日天])\s*(\d{1,2}):([0-5]\d)\s*[-–—]\s*(\d{1,2}):([0-5]\d)$/
const datePattern = /^(\d{4}-\d{2}-\d{2})\s*[-–—]\s*(\d{4}-\d{2}-\d{2})$/

// A single value applies to all slots. Never shift later values past a blank.
function aligned(values, count, i) {
  if (values.length === 1) return values[0]
  return values.length === count ? values[i] : ''
}

function csvSlots(row) {
  const times = parts(row.time)
  const dates = parts(row.dates)
  const rooms = parts(row.rooms)
  const count = times.length === 1 ? dates.length : times.length
  return Array.from({ length: count }, (_, i) => {
    const match = timePattern.exec(aligned(times, count, i))
    if (!match) return null
    const [, name, h1, m1, h2, m2] = match
    const range = datePattern.exec(aligned(dates, count, i))
    return {
      day: name === '天' ? 7 : days.indexOf(name) + 1,
      start: Number(h1) * 60 + Number(m1),
      end: Number(h2) * 60 + Number(m2),
      from: range?.[1], to: range?.[2], room: aligned(rooms, count, i),
    }
  })
}

// Use UTC calendar arithmetic and reject dates silently rolled over by Date.
function calendarDate(value) {
  if (typeof value !== 'string' || !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value)) return null
  const date = new Date(value + 'T00:00:00Z')
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value ? date : null
}

function meeting(item) {
  if (!item || typeof item !== 'object' || Array.isArray(item)) return null
  const { day, start, end, from, to } = item
  if (![day, start, end].every(Number.isInteger) ||
      day < 1 || day > 7 || start < 0 || start >= end || end >= 1440) return null
  const rawRoom = String(item.room || '').trim()
  const room = unknownRooms.has(rawRoom.toLowerCase()) ? '' : rawRoom
  const first = calendarDate(from), last = calendarDate(to)
  if (!first || !last || first > last) {
    return { day, start, end, room, from: '', to: '', first: '', last: '' }
  }

  // Keep the source range for display, but compare only actual occurrences.
  first.setUTCDate(first.getUTCDate() + (day - first.getUTCDay() + 7) % 7)
  last.setUTCDate(last.getUTCDate() - (last.getUTCDay() - day + 7) % 7)
  if (first > last) return null
  return { day, start, end, room, from, to,
    first: first.toISOString().slice(0, 10), last: last.toISOString().slice(0, 10) }
}

function schedule(row) {
  // Explicitly empty or malformed structured data must never revive stale CSV.
  const items = Object.hasOwn(row, 'meetings') ? row.meetings : csvSlots(row)
  const meetings = []
  if (!Array.isArray(items) || !items.length) return { meetings, unknown: true }
  let unknown = row.unknown_time === true
  const seen = new Set()
  for (const item of items) {
    const m = meeting(item)
    if (!m) {
      unknown = true
      continue
    }
    const key = JSON.stringify([m.day, m.start, m.end, m.room, m.first, m.last])
    if (!seen.has(key)) meetings.push(m)
    seen.add(key)
  }
  return { meetings, unknown }
}

export function parseMeetings(row) {
  return schedule(row).meetings.map(({ first, last, ...slot }) => slot)
}

function timeConflict(a, b) {
  let possible = ''
  for (const x of a.meetings) {
    for (const y of b.meetings) {
      if (x.day !== y.day || x.end <= y.start || y.end <= x.start) continue
      const weekday = '周' + days[x.day - 1]
      if (!x.first || !y.first) possible = weekday + '上课时间可能冲突（日期待核）'
      else if (x.first <= y.last && y.first <= x.last) return weekday + '上课时间冲突'
    }
  }
  return possible
}

function kindOf(type) {
  const kind = String(type ?? '').trim().toUpperCase()
  if (['TUTORIAL', '辅导', '辅导班', '辅导课'].includes(kind)) return 'TUT'
  if (['LECTURE', '讲课', '讲授'].includes(kind)) return 'LEC'
  return kind
}

function unitsOf(value) {
  if (typeof value !== 'string' && typeof value !== 'number') return null
  const match = /^(\d+)(?:\.(\d+))?\s*(?:学分|units?|credits?)?$/i.exec(String(value).trim())
  if (!match) return null
  const whole = match[1].replace(/^0+(?=\d)/, '')
  const fraction = (match[2] || '').replace(/0+$/, '')
  const units = fraction ? whole + '.' + fraction : whole
  return Number.isFinite(Number(units)) ? units : null
}

const courseCode = row => String(row.code ?? '').toUpperCase().replace(/\s+/g, '')
const component = row => ({ number: row.number, kind: kindOf(row.type), pairing: row.pairing })

function groupCourses(rows) {
  const groups = new Map()
  for (const row of rows) {
    const code = courseCode(row)
    if (!groups.has(code)) groups.set(code, [])
    groups.get(code).push({ ...component(row), units: unitsOf(row.units) })
  }
  return groups
}

function courseCredits(groups) {
  let total = 0n, places = 0
  const unknownCredits = []
  for (const [code, group] of groups) {
    const values = new Set(group.map(s => s.units).filter(v => v !== null))
    if (values.size > 1) values.delete('0')
    if (values.size !== 1 || (values.has('0') && group.some(s => s.kind !== 'TUT' && s.units === null))) {
      unknownCredits.push(code)
      continue
    }
    // Sum decimal strings at a common scale, converting to Number only once.
    const [whole, fraction = ''] = values.values().next().value.split('.')
    if (fraction.length > places) {
      total *= 10n ** BigInt(fraction.length - places)
      places = fraction.length
    }
    total += BigInt(whole + fraction.padEnd(places, '0'))
  }
  return { credits: Number(`${total}e-${places}`), unknownCredits }
}

function knownRule(rule) {
  if (rule?.status !== 'known') return false
  const { min_select: low, max_select: high, class_numbers: numbers } = rule
  return Number.isInteger(low) && Number.isInteger(high) && 0 <= low && low <= high &&
    Array.isArray(numbers) && numbers.every(n => typeof n === 'string' && n.length > 0)
}

function* pairs(items) {
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) yield [items[i], items[j]]
  }
}

const allowedNumbers = rule => knownRule(rule) ? new Set(rule.class_numbers) : null

function checkPairing(code, group, conflict, warnings, allowedFor = allowedNumbers) {
  const mains = group.filter(s => s.kind !== 'TUT')
  const tutorials = group.filter(s => s.kind === 'TUT')
  if (!mains.length) warnings.push(code + ' 只选了辅导班，缺少主班。')
  for (const [a, b] of pairs(mains)) {
    if (a.kind === b.kind) conflict(a, b, '同一课程的同类主班重复选择')
    else warnings.push(code + ' 多种教学组件的组合要求待核。')
  }
  for (const main of mains) {
    const rule = main.pairing
    const label = code + ' 班号 ' + main.number
    const allowed = allowedFor(rule)
    if (!allowed) {
      warnings.push(label + ' 的辅导班配对未知，请核实。')
      continue
    }
    for (const tut of tutorials) {
      if (!allowed.has(tut.number)) conflict(main, tut, '该辅导班不在主班允许的配对范围内')
    }
    if (tutorials.length < rule.min_select) {
      warnings.push(label + ' 须选至少 ' + rule.min_select + ' 个辅导班。')
    }
    if (tutorials.length > rule.max_select) {
      conflict(main, tutorials[rule.max_select], '该主班最多可选 ' + rule.max_select + ' 个辅导班')
    }
  }
}

function uniqueRows(rows) {
  const selected = new Map()
  for (const row of rows) selected.set(row.number, row)
  return [...selected.values()]
}

// Alternative sections share credits. They are never a proposed plan.
export function creditSummary(rows) {
  return courseCredits(groupCourses(uniqueRows(rows)))
}

// Scope caches to one snapshot and one selection. Preserve the first match in
// plan order and the pairing-before-time reason order of analyse([row, other]).
export function createSectionCheck(selected) {
  const checked = new WeakMap(), rules = new Map()
  const allowedFor = rule => {
    if (!rules.has(rule)) rules.set(rule, allowedNumbers(rule))
    return rules.get(rule)
  }
  const picked = new Set(selected.map(key))
  const others = selected.map(row => {
    const slots = schedule(row)
    checked.set(row, { unknown: slots.unknown, hasMeetings: !!slots.meetings.length, clash: '' })
    return { row, code: courseCode(row), part: component(row), slots }
  })
  function clash(row, slots) {
    if (picked.has(key(row))) return ''
    const code = courseCode(row)
    for (const other of others) {
      if (row.number === other.row.number) continue
      const reasons = []
      if (code === other.code) {
        checkPairing(code, [component(row), other.part],
          (a, b, reason) => reasons.push(reason), [], allowedFor)
      }
      const time = timeConflict(slots, other.slots)
      if (time) reasons.push(time)
      if (reasons.length) return other.row.code + ' ' + reasons.join('，')
    }
    return ''
  }
  return row => {
    if (!checked.has(row)) {
      const slots = schedule(row)
      checked.set(row, { unknown: slots.unknown, hasMeetings: !!slots.meetings.length, clash: clash(row, slots) })
    }
    return checked.get(row)
  }
}

export function analyse(rows) {
  const selected = uniqueRows(rows)
  const groups = groupCourses(selected)
  const { credits, unknownCredits } = courseCredits(groups)
  const sections = selected.map(row => ({ number: row.number, ...schedule(row) }))
  const unknown = sections.filter(s => s.unknown).map(s => s.number)
  const unknownDates = sections.filter(s => s.meetings.some(m => !m.first)).map(s => s.number)
  const warnings = []
  if (selected.length) warnings.push('仅核对课表，选课资格、先修要求和实时余位均未核实。')
  if (unknown.length) warnings.push('上课时间缺失或无效：' + unknown.join('、'))
  if (unknownDates.length) warnings.push('教学日期待核：' + unknownDates.join('、'))
  if (sections.some(s => s.meetings.some(m => !m.room))) {
    warnings.push('部分教室未知，通勤次数仅统计已知的换教室安排。')
  }
  if (unknownCredits.length) warnings.push('学分缺失或不一致，未计入合计：' + unknownCredits.join('、'))

  const conflicts = new Map()
  function conflict(left, right, reason) {
    const a = left.number, b = right.number
    const key = JSON.stringify([a, b].sort())
    const existing = conflicts.get(key)
    if (existing) existing.reason += '，' + reason
    else conflicts.set(key, { a, b, reason })
  }
  for (const [code, group] of groups) checkPairing(code, group, conflict, warnings)
  for (const [a, b] of pairs(sections)) {
    const reason = timeConflict(a, b)
    if (reason) conflict(a, b, reason)
  }
  return { credits, unknownCredits, conflicts: [...conflicts.values()], unknown, unknownDates, warnings }
}

function escapeText(value) {
  return value.replace(/\\/g, '\\\\').replace(/\r\n?|\n/g, '\\n').replace(/[,;]/g, '\\$&')
}

// RFC 5545 folds at 75 octets, including the continuation space.
function fold(line) {
  const encoder = new TextEncoder()
  let result = ''
  let bytes = 0
  for (const char of line) {
    const size = encoder.encode(char).length
    if (bytes + size > 75) {
      result += '\r\n '
      bytes = 1
    }
    result += char
    bytes += size
  }
  return result
}

function clock(minutes) {
  const pad = n => String(n).padStart(2, '0')
  return pad(Math.floor(minutes / 60)) + pad(minutes % 60) + '00'
}

// Merge overlapping weekly runs for one room without filling gaps between terms.
function calendarMeetings(row) {
  const dated = schedule(row).meetings.filter(m => m.first)
  const runs = []
  const latest = new Map()
  for (const m of dated.sort((a, b) => a.first.localeCompare(b.first) || a.room.localeCompare(b.room))) {
    const key = JSON.stringify([m.day, m.start, m.end, m.room])
    const previous = latest.get(key)
    if (!previous || previous.last < m.first) {
      runs.push(m)
      latest.set(key, m)
    } else if (m.last > previous.last) {
      previous.last = m.last
      previous.to = m.to
    }
  }
  return runs
}

export function toICS(rows) {
  const lines = [
    'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//CUHKSZ//Course Planner//ZH',
    'BEGIN:VTIMEZONE', 'TZID:Asia/Shanghai', 'BEGIN:STANDARD',
    'DTSTART:19920101T000000', 'TZOFFSETFROM:+0800', 'TZOFFSETTO:+0800',
    'END:STANDARD', 'END:VTIMEZONE',
  ]
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
  for (const row of uniqueRows(rows)) {
    const summary = [row.code, row.title, row.section].filter(Boolean).join(' ')
    const emitted = new Set()
    for (const m of calendarMeetings(row)) {
      const date = m.first.replaceAll('-', '')
      const base = [row.code, row.number, date, m.start, m.end].map(encodeURIComponent).join('/')
      // Preserve existing UIDs unless another room shares the same start.
      const uid = base + (emitted.has(base) ? '/' + encodeURIComponent(m.room) : '') + '@cuhksz-planner.local'
      emitted.add(base)
      // 23:59:59 on the inclusive final day in Shenzhen, expressed in UTC.
      const until = m.to.replaceAll('-', '') + 'T155959Z'
      lines.push(
        'BEGIN:VEVENT', 'UID:' + uid, 'DTSTAMP:' + stamp,
        'DTSTART;TZID=Asia/Shanghai:' + date + 'T' + clock(m.start),
        'DTEND;TZID=Asia/Shanghai:' + date + 'T' + clock(m.end),
        'RRULE:FREQ=WEEKLY;BYDAY=' + weekdays[m.day - 1] + ';UNTIL=' + until,
        'SUMMARY:' + escapeText(summary),
        'LOCATION:' + escapeText(m.room),
        'END:VEVENT',
      )
    }
  }
  lines.push('END:VCALENDAR')
  return lines.map(fold).join('\r\n') + '\r\n'
}

// Assign one width to each connected cluster, including chains of overlaps.
export function placeMeetings(group) {
  const positioned = []
  let cluster = [], ends = []
  function finish() {
    for (const item of cluster) positioned.push({...item, width:100 / ends.length})
    cluster = []
    ends = []
  }
  for (const m of [...group].sort((a,b)=>a.start-b.start)) {
    if (ends.every(end=>end<=m.start)) finish()
    let col = ends.findIndex(end=>end<=m.start)
    if (col===-1) col=ends.length
    ends[col] = m.end
    cluster.push({...m,col})
  }
  finish()
  return positioned
}

export function diffSections(old, current) {
  const changes = []
  const fields = {title:'名称',section:'班次',type:'类型',teachers:'教师',rooms:'教室',time:'时间',dates:'日期',
    units:'学分',status:'状态',capacity:'容量',enrolled:'已选',requirements:'选课要求'}
  for (const [k,r] of current) {
    const prior = old.get(k)
    const diff = prior ? Object.keys(fields).filter(f=>r[f]!==prior[f]).map(f=>
      fields[f]+' '+(prior[f]||'未知')+' → '+(r[f]||'未知')) : ['新增']
    if (diff.length) changes.push([k,diff.join(' · ')])
  }
  for (const k of old.keys()) if (!current.has(k)) changes.push([k,'本期快照中未找到'])
  return changes
}

export function quality(rows) {
  let missingTime = 0, missingCapacity = 0, over = 0, unavailable = 0
  // Catalog coverage needs one usable value across alternative sections.
  // A zero-unit tutorial alone cannot supply a missing main's credits.
  let missingUnits = 0
  for (const group of groupCourses(rows).values()) {
    const hasMain = group.some(s => s.kind !== 'TUT')
    const known = group.some(s => s.units !== null && (!hasMain || s.kind !== 'TUT' || s.units !== '0'))
    if (!known) missingUnits++
  }
  for (const r of rows) {
    if (schedule(r).unknown) missingTime++
    if (!r.capacity || !r.enrolled) missingCapacity++
    else if (Number(r.enrolled)>Number(r.capacity)) over++
    if (r.status!=='open') unavailable++
  }
  return { missingTime, missingCapacity, over, unavailable, missingUnits }
}
