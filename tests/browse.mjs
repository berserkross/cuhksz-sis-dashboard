import test from 'node:test'
import assert from 'node:assert/strict'
import { createCourseList, findCourses, free, key } from '../web/common.js'
import { analyse, createSectionCheck, creditSummary, parseMeetings } from '../web/planner.js'
import { timeFilter } from '../web/schedule.js'

const slot = { day:1, start:540, end:600, from:'2040-01-01', to:'2040-05-30', room:'X' }
const section = (number, fields = {}) => ({
  code:'ZZ1000', title:'合成课程', number:String(number), type:'LEC', section:'L'+number,
  teachers:'演示甲', status:'open', units:'3', time:'周一 09:00-10:00', meetings:[slot], ...fields,
})

test('学分沿用班号末条去重、课号归一、零学分辅导班和精确小数规则', () => {
  const cases = [
    [],
    [section('01'), section('01',{units:'4'}), section('02',{code:'zz 1000',units:'04.00 units'})],
    [section(1,{units:''}), section(2,{type:'辅导班',units:0})],
    [section(1,{units:'0.10'}), section(2,{code:'YY2000',units:'0.2 学分'})],
    [section(1), section(2,{units:'?'}), section(3,{units:'0',type:'TUT'})],
    [section(1), section(2,{units:'4'}), section(3,{code:'YY2000',units:{}})],
  ]
  for (const rows of cases) {
    const {credits,unknownCredits} = analyse(rows)
    assert.deepEqual(creditSummary(rows), {credits,unknownCredits})
  }
  assert.deepEqual(creditSummary(cases[2]), {credits:0,unknownCredits:['ZZ1000']})
  assert.equal(creditSummary(cases[3]).credits, 0.3)
  assert.equal(creditSummary(cases[1]).credits, 4)
})

function referenceCheck(row, selected) {
  let clash = ''
  if (!selected.some(other => key(row) === key(other))) {
    for (const other of selected) {
      const first = analyse([row,other]).conflicts[0]
      if (first) {
        clash = other.code+' '+first.reason
        break
      }
    }
  }
  return {clash, unknown:!!analyse([row]).unknown.length, hasMeetings:!!parseMeetings(row).length}
}

test('逐行对照原判断，包括主辅顺序、重复班号、组合原因和部分未知时段', () => {
  const rows = [
    section('01',{pairing:{status:'known',min_select:0,max_select:0,class_numbers:[]}}),
    section('02',{type:'辅导课'}), section('03',{type:'Lecture'}),
    section('04',{type:'LAB',meetings:[null,slot]}),
    section('05',{code:'YY2000',meetings:[{...slot,from:''}]}),
    section('06',{code:'YY2000',meetings:[{...slot,start:600,end:660}]}),
    section('07',{code:'YY2000',meetings:[{...slot,from:'2041-01-01',to:'2041-03-01'}]}),
    section('08',{meetings:'bad'}), section('09',{unknown_time:true}),
    section('10',{code:'zz 1000',type:'TUTORIAL',meetings:[]}),
    section('01',{code:'YY2000'}), section('11',{pairing:{status:'known',class_numbers:null}}),
  ]
  for (const selected of [[], ...rows.map(r=>[r]), [rows[4],rows[0]], [rows[0],rows[1],rows[4]]]) {
    const check = createSectionCheck(selected)
    for (const row of [...rows, {...rows[0]}]) {
      assert.deepEqual(check(row), referenceCheck(row,selected))
      assert.equal(check(row), check(row))
    }
  }
  assert.match(createSectionCheck([rows[0]])(rows[1]).clash, /配对范围内，.*最多.*，周一上课时间冲突/)
})

test('班号展开、尾缀、教师与时段组合筛选、空结果和排序与原列表一致', () => {
  const rows = [
    section('001',{capacity:'12',enrolled:'4'}), section('002',{teachers:'乙',status:'closed'}),
    section('003',{code:'ZZ1000H',units:'4',capacity:'20',enrolled:'3',type:'TUT'}),
    section('004',{code:'AA2000',units:'2',meetings:[null,slot]}),
    section('005',{code:'ZZ3000',teachers:'',units:'',meetings:[]}),
  ]
  const browse = createCourseList(rows)
  assert.deepEqual(createCourseList([])({}),{list:[],count:0})
  assert.equal(browse({query:'不存在'}).count,0)
  assert.deepEqual(browse({query:'002',open:true}).list,[[rows[0]]])
  assert.deepEqual(browse({query:'zz 1000h',type:'TUT'}).list,[[rows[2]]])
  assert.deepEqual(browse({department:'ZZ',teacher:'  甲 '},r=>timeFilter(r,1,540,600)).list,
    [[rows[0]],[rows[2]]])
  for (const query of ['','演示 周一','ZZ','001','ZZ 1000H']) {
    for (const sort of ['units','free','code']) {
      const filtered = findCourses(rows,query)
      const groups = [...new Set(filtered.map(r=>r.code))].map(code=>filtered.filter(r=>r.code===code))
      const score = group => Math.max(...group.map(r=>sort==='free' ? free(r)??-Infinity : Number(r.units || -1)))
      groups.sort((a,b)=>(sort==='code'?0:score(b)-score(a)) || a[0].code.localeCompare(b[0].code))
      assert.deepEqual(browse({query,sort}), {list:groups,count:filtered.length})
    }
  }
})

test('两千门课及同课两千班，学分不读时段，筛选与展示共享一次行判断', t => {
  let reads = 0, ruleReads = 0
  const many = Array.from({length:2000}, (_,i) => ({
    ...section(i,{type:'TUT'}), get meetings() { reads++; return [slot] },
  }))
  const rows = many.concat(Array.from({length:2000},(_,i)=>section(i+2000,{code:'XX'+(1000+i)})))
  const start = performance.now()
  const browse = createCourseList(rows)
  const {list,count} = browse({sort:'units'})
  assert.equal(count,4000)
  assert.equal(list.length,2001)
  assert.deepEqual(creditSummary(list.at(-1)),{credits:3,unknownCredits:[]})
  assert.equal(reads,0)
  const allowed = many.map(r=>r.number)
  const selected = section('9999',{meetings:[],pairing:{
    status:'known',min_select:0,max_select:1,get class_numbers() { ruleReads++; return allowed },
  }})
  const check = createSectionCheck([selected])
  const visible = browse({query:'ZZ1000'},row=>!check(row).clash && !check(row).unknown)
  assert.equal(visible.count,2000)
  for (const row of visible.list[0]) assert.equal(check(row).hasMeetings,true)
  assert.equal(reads,2000)
  assert.ok(ruleReads<=2)
  t.diagnostic('单进程合成列表、学分与同课筛选 '+(performance.now()-start).toFixed(1)+' ms')
})

// Minimal in-memory page. Only the two read endpoints below have synthetic responses.
test('列表分帧可中断，筛选、翻页、切换方案与快照不会混入过期结果', async t => {
  const elements = new Map(), frames = [], events = {}
  function element(id) {
    if (!elements.has(id)) elements.set(id,{
      value:'', dataset:{}, addEventListener(){}, scrollIntoView(){}, replaceChildren(){},
      setAttribute(name,value){ this[name] = value }, removeAttribute(name){ delete this[name] },
    })
    return elements.get(id)
  }
  const results = element('results')
  Object.defineProperty(results,'innerHTML',{set(html) {
    this.headers = html
    this.children = Array.from(html.matchAll(/<article /g),()=>({
      html:'', insertAdjacentHTML(where,body) {
        assert.equal(where,'beforeend')
        this.html += body
      },
    }))
  }})
  const shown = () => results.children.flatMap(card=>[...card.html.matchAll(/data-detail="([^"]+)"/g)].map(m=>m[1]))
  const flush = () => {
    while (frames.length) frames.shift()()
    assert.equal(results['aria-busy'],undefined)
  }
  const rows = Array.from({length:1000},(_,i)=>section(i,{code:'AA1000',unknown_time:i===1}))
    .concat(Array.from({length:10},(_,i)=>section(2000+i,{code:'ZZ'+(1000+i)})))
  const snapshots = [1,2,3].map(id=>({
    id,term:'S'+id,active:id===1,subjects:[],total:[0,rows.length,1,0][id],synthetic:true,
  }))
  const responses = new Map([
    [1,{term:'S1',rows,plans:{B:{items:[key(rows[0])]}}}],
    [3,{term:'S3',rows:[],plans:{}}],
  ])
  let listing = []
  const globals = {
    document:{body:{dataset:{}},getElementById:element,querySelector:element,querySelectorAll:()=>[],
      addEventListener(name,fn){ events[name] = fn }},
    location:{hash:'#browse'}, window:{addEventListener(){}},
    requestAnimationFrame(fn){ frames.push(fn) },
    async fetch(url) {
      if (url==='/api/snapshots') return {ok:true,json:()=>listing}
      const match = /^\/api\/snapshot\?id=(\d+)$/.exec(url)
      assert.ok(match,'只允许内存合成快照')
      const data = await responses.get(Number(match[1]))
      return {ok:true,json:()=>data}
    },
  }
  for (const [name,value] of Object.entries(globals)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis,name)
    t.after(()=>previous ? Object.defineProperty(globalThis,name,previous) : delete globalThis[name])
    Object.defineProperty(globalThis,name,{value,configurable:true,writable:true})
  }
  const tick = () => new Promise(resolve=>setImmediate(resolve))
  const select = element('snapshot')
  function switchTo(id) {
    select.value = String(id)
    return select.onchange({target:select})
  }
  function click(dataset, parent='', textContent='') {
    const button = {dataset,textContent,parentElement:{id:parent},hasAttribute:()=>false,classList:{contains:()=>false}}
    events.click({target:{closest:()=>button}})
  }
  await import('../web/app.js')
  await tick()
  assert.match(element('error').textContent,/没有可用快照/)
  assert.equal(select.disabled,false)
  listing = snapshots
  await switchTo(1)
  assert.equal(element('error').hidden,true,element('error').textContent)
  assert.doesNotThrow(() => events.click({target:{closest:()=>({
    dataset:{live:'apply'}, parentElement:null, hasAttribute:()=>false, classList:{contains:()=>false}
  })}}))
  assert.equal(results.children.length,10)
  assert.ok(shown().length>0 && shown().length<1000)
  assert.equal(results['aria-busy'],'true')
  element('q').value = 'ZZ1009'
  element('q').oninput()
  flush()
  assert.deepEqual(shown(),['ZZ1009/2009'])
  element('clear').onclick()
  click({page:'1'})
  flush()
  assert.deepEqual(shown(),['ZZ1009/2009'])
  click({page:'-1'})
  flush()
  assert.deepEqual(shown(),rows.slice(0,-1).map(key))
  element('weekday').value = '-1'
  element('weekday').oninput()
  assert.deepEqual(shown(),['AA1000/1'])
  element('safe').checked = true
  element('safe').oninput()
  assert.deepEqual(shown(),[])
  element('weekday').value = ''
  element('weekday').oninput()
  click({},'plans','B')
  flush()
  assert.deepEqual(shown(),['AA1000/0'])
  click({},'plans','A')

  const late = Promise.withResolvers()
  responses.set(2,late.promise)
  const older = switchTo(2)
  await tick()
  assert.equal(Number(select.value),1)
  await switchTo(3)
  late.resolve({term:'S2',rows:[section(999)],plans:{}})
  await older
  flush()
  assert.equal(Number(select.value),3)
  assert.deepEqual(shown(),[])
  assert.match(results.headers,/没有符合条件/)
  assert.equal(element('count').textContent,'0 门课程 · 0 个教学班')

  const failure = Promise.withResolvers()
  responses.set(2,failure.promise)
  const stale = switchTo(2)
  await tick()
  await switchTo(1)
  failure.reject(Error('过期错误'))
  await stale
  assert.equal(element('error').hidden,true)
  for (const invalid of [
    {term:'S3',rows:[section(999)],plans:{}},
    {term:'S2',rows:[],plans:{}},
    {term:'S2',rows:[null],plans:{}},
    {term:'S2',rows:[section(999,{code:'ZZ1001" id="extra'})],plans:{}},
    {term:'S2',rows:[section(999,{number:'1" id="extra'})],plans:{}},
    {term:'S2',rows:[section(999)],plans:{A:{}}},
    {term:'S2',rows:[section(999)],plans:{B:{items:[],options:{}}}},
  ]) {
    responses.set(2,invalid)
    await switchTo(2)
    assert.match(element('error').textContent,/不符|不完整/)
    assert.equal(Number(select.value),1)
    assert.equal(select.disabled,false)
  }
  flush()
  assert.deepEqual(shown(),rows.slice(0,-1).map(key))
})
