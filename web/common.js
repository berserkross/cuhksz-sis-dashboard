export const $ = id => document.getElementById(id)
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c])
export const key = r => r.code + '/' + r.number
export const subject = r => r.code.match(/^[A-Z]+/)[0]
export const free = r => r.capacity && r.enrolled ? Number(r.capacity) - Number(r.enrolled) : null
export const label = r => ({open:'开放', closed:'关闭', waitlist:'候补'})[r.status] || '未知'
export const days = [...'一二三四五六日']
export const option = (value, text) => '<option value="'+esc(value)+'">'+esc(text)+'</option>'
export const qty = n => n.toLocaleString('en-US')
export const formatName = m => ({csv:'CSV',static:'静态 JSON',v3:'v3 JSON'})[m.format] || '未知'
export const date = value => {
  if (!value) return '未知'
  if (/^\d{4}-\d\d-\d\d$/.test(value)) return value
  if (!/(?:Z|[+-][0-9]{2}:[0-9]{2})$/.test(value)) return value.slice(0,16).replace('T',' ')
  const stamp = new Date(value)
  if (!Number.isFinite(stamp.getTime())) return '未知'
  return new Date(stamp.getTime() + 8*3600*1000).toISOString().slice(0,16).replace('T',' ')
}

export async function api(path, body) {
  const result = await fetch('/api/'+path, {
    method:body ? 'POST' : 'GET', cache:'no-store', credentials:'omit', redirect:'error',
    ...(body ? {headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {})
  })
  const data = await result.json()
  if (!result.ok) throw Error(data.error || '本机服务请求失败')
  return data
}
export const query = (name,args) => api('query',{name,args})

export function currentId(list) {
  return list.filter(s=>s.active).sort((a,b)=>(b.activated || b.id)-(a.activated || a.id))[0]?.id
}

const searchText = r => [r.code,r.title,r.number,r.section,r.teachers,r.rooms,r.time].join(' ').toLowerCase()

export function findCourses(rows, input, textFor = searchText) {
  const q = input.trim().toLowerCase()
  if (!q) return rows
  const compact = q.replace(/\s/g,'')
  const anchor = /^\d+$/.test(q) && rows.find(r=>r.number===q)
  if (anchor) return rows.filter(r=>r.code===anchor.code)
  if (/^[a-z]+\d+[a-z]*$/.test(compact) && rows.some(r=>r.code.toLowerCase()===compact))
    return rows.filter(r=>r.code.toLowerCase()===compact)
  const words = q.split(/\s+/)
  return rows.filter(r=>{
    const text = textFor(r)
    return words.every(word=>text.includes(word))
  })
}

// Rows are immutable for the lifetime of a snapshot. Cache fuzzy-search text
// lazily, and compute each group's sort score once, even for very large groups.
export function createCourseList(rows) {
  const texts = new WeakMap()
  function textFor(row) {
    if (!texts.has(row)) texts.set(row, searchText(row))
    return texts.get(row)
  }
  return ({ query = '', department, type, open, teacher = '', sort = 'code' }, accept = () => true) => {
    const groups = new Map()
    const instructor = teacher.trim().toLowerCase()
    let count = 0
    for (const row of findCourses(rows, query, textFor)) {
      if (department && subject(row) !== department) continue
      if (type && row.type !== type) continue
      if (open && row.status !== 'open') continue
      if (instructor && !String(row.teachers ?? '').toLowerCase().includes(instructor)) continue
      if (!accept(row)) continue
      let group = groups.get(row.code)
      if (!group) {
        group = { code: row.code, rows: [], score: -Infinity }
        groups.set(row.code, group)
      }
      group.rows.push(row)
      if (sort !== 'code') {
        const score = sort === 'free' ? free(row) ?? -Infinity : Number(row.units || -1)
        group.score = Math.max(group.score, score)
      }
      count++
    }
    const list = [...groups.values()].sort((a, b) =>
      (sort === 'code' ? 0 : b.score - a.score) || a.code.localeCompare(b.code))
    return { list: list.map(group => group.rows), count }
  }
}
