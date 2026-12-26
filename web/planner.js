const days = '一二三四五六日'
const weekdays = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU']
const parts = value => (value ?? '').split('|').map(s => s.trim())
const timePattern = /^(?:星期|周)?([一二三四五六日天])\s*(\d{1,2}):([0-5]\d)\s*[-–—]\s*(\d{1,2}):([0-5]\d)$/
const datePattern = /^(\d{4}-\d{2}-\d{2})\s*[-–—]\s*(\d{4}-\d{2}-\d{2})$/

function validDate(value) {
  const date = new Date(value + 'T00:00:00Z')
  return Number.isFinite(date.getTime()) && date.toISOString().startsWith(value)
}

// A single value applies to all slots. Never shift later values past a blank.
function aligned(values, count, i) {
  if (values.length === 1) return values[0]
  return values.length === count ? values[i] : ''
}

function slots(row) {
  const times = parts(row.time)
  const dates = parts(row.dates)
  const rooms = parts(row.rooms)
  const count = times.length === 1 ? dates.length : times.length
  return Array.from({ length: count }, (_, i) => {
    const match = timePattern.exec(aligned(times, count, i))
    if (!match) return null
    const [, name, h1, m1, h2, m2] = match
    const start = Number(h1) * 60 + Number(m1)
    const end = Number(h2) * 60 + Number(m2)
    if (start >= end || end >= 1440) return null

    const day = name === '天' ? 7 : days.indexOf(name) + 1
    const range = datePattern.exec(aligned(dates, count, i))
    const known = range && validDate(range[1]) && validDate(range[2]) && range[1] <= range[2]
    return {
      day, start, end,
      from: known ? range[1] : '',
      to: known ? range[2] : '',
      room: aligned(rooms, count, i),
    }
  })
}

export function parseMeetings(row) {
  return slots(row).filter(Boolean)
}

// UTC arithmetic here operates on calendar dates, independently of the host zone.
function firstOnOrAfter(from, day) {
  const date = new Date(from + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() + (day - date.getUTCDay() + 7) % 7)
  return date.toISOString().slice(0, 10)
}

function overlap(a, b) {
  if (a.day !== b.day || a.end <= b.start || b.end <= a.start) return false
  if (!a.from || !b.from) return true
  const from = a.from > b.from ? a.from : b.from
  const to = a.to < b.to ? a.to : b.to
  return from <= to && firstOnOrAfter(from, a.day) <= to
}

function conflictReason(a, b) {
  if (a.row.code && a.row.code === b.row.code && a.row.type && a.row.type === b.row.type) {
    return '同一课程的同类班次，请核对是否重复选课'
  }
  let possible = ''
  for (const x of a.meetings) {
    for (const y of b.meetings) {
      if (!overlap(x, y)) continue
      const weekday = '周' + days[x.day - 1]
      if (x.from && y.from) return weekday + '上课时间冲突'
      possible = weekday + '上课时间可能冲突（日期未确定）'
    }
  }
  return possible
}

export function analyse(rows) {
  const courses = new Map()
  const unknown = new Set()
  const classes = rows.map(row => {
    const times = slots(row)
    if (times.includes(null)) unknown.add(row.number)
    if (!courses.has(row.code)) courses.set(row.code, new Set())
    const match = /^(\d+(?:\.\d+)?)\s*(?:学分|units?|credits?)?$/i.exec(row.units?.trim())
    if (match && Number.isFinite(Number(match[1]))) courses.get(row.code).add(Number(match[1]))
    return { row, meetings: times.filter(Boolean) }
  })

  let credits = 0
  const unknownCredits = []
  for (const [code, values] of courses) {
    // A zero-unit component can accompany a credit-bearing lecture.
    if (values.size > 1) values.delete(0)
    if (values.size === 1) credits += values.values().next().value
    else unknownCredits.push(code)
  }

  const conflicts = []
  for (let i = 0; i < classes.length; i++) {
    for (let j = i + 1; j < classes.length; j++) {
      const a = classes[i].row.number
      const b = classes[j].row.number
      if (a === b) continue
      const reason = conflictReason(classes[i], classes[j])
      if (reason) conflicts.push({ a, b, reason })
    }
  }
  return { credits, unknownCredits, conflicts, unknown: [...unknown] }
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

export function toICS(rows) {
  const lines = [
    'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//CUHKSZ//Course Planner//ZH',
    'BEGIN:VTIMEZONE', 'TZID:Asia/Shanghai', 'BEGIN:STANDARD',
    'DTSTART:19920101T000000', 'TZOFFSETFROM:+0800', 'TZOFFSETTO:+0800',
    'END:STANDARD', 'END:VTIMEZONE',
  ]
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
  const emitted = new Set()
  for (const row of rows) {
    const summary = [row.code, row.title, row.section].filter(Boolean).join(' ')
    for (const m of parseMeetings(row)) {
      if (!m.from || !m.to) continue
      const first = firstOnOrAfter(m.from, m.day)
      if (first > m.to) continue
      const date = first.replaceAll('-', '')
      const uid = [row.code, row.number, date, m.start, m.end].map(encodeURIComponent).join('/') + '@cuhksz-planner.local'
      if (emitted.has(uid)) continue
      emitted.add(uid)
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
  const codes = new Set(), known = new Set()
  for (const r of rows) {
    codes.add(r.code)
    if (r.units) known.add(r.code)
    if (!parseMeetings(r).length) missingTime++
    if (!r.capacity || !r.enrolled) missingCapacity++
    else if (Number(r.enrolled)>Number(r.capacity)) over++
    if (r.status!=='open') unavailable++
  }
  return {missingTime,missingCapacity,over,unavailable,missingUnits:codes.size-known.size}
}
