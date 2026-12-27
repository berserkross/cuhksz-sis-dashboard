import test from 'node:test'
import assert from 'node:assert/strict'
import { diffPanel } from '../web/versions.js'

const base = {groups:{weekly:1, timing:0, details:26}, total:27, limit:25, offset:0, comparable:false}
const slot = {day:1,start:0,end:60,room:'<north>',from:'2040-01-01',to:'2040-04-30'}
const change = {kind:'changed',group:'weekly',code:'PAP1001H',number:'0001',
  fields:['meetings','status','pairing','enrolled'],
  before:{meetings:[slot],status:null,pairing:{status:'unknown'},enrolled:'0'},
  after:{meetings:[{...slot,day:2}],status:'open',enrolled:'1',
    pairing:{status:'known',min_select:1,max_select:1,class_numbers:['0002']}}}

test('差异显示保留零点、零人数、日期范围及配对，把输入和教室作为文本',()=>{
  const html = diffPanel({...base,changes:[change]},'weekly','<test>')
  for (const text of ['周一 00:00–01:00','周二 00:00–01:00','2040-01-01 至 2040-04-30',
    '未知','开放','<span>0</span>','讲辅配对待核','必选 1 个辅导班','&lt;north&gt;','&lt;test&gt;',
    'data-group="weekly" aria-pressed="true"','单侧记录不代表停开']) assert.ok(html.includes(text), text)
  assert.doesNotMatch(html, /<test>|<north>|"day":/)
})

test('分类计数、无匹配和分页不受本页大小影响',()=>{
  const html = diffPanel({...base,offset:25,changes:[change]},'','')
  assert.match(html,/全部 <b>27/)
  assert.match(html,/data-offset="25" data-shift="-25" >/)
  assert.match(html,/data-offset="25" data-shift="25" disabled/)
  assert.doesNotMatch(html,/data-group="timing"/)
  const empty = diffPanel({...base,total:0,changes:[]},'timing','0001')
  assert.match(empty,/没有匹配差异/)
  assert.match(empty,/data-group="timing" aria-pressed="true"/)
  assert.doesNotMatch(empty,/data-shift/)
})

test('只在来源范围可比时提示疑似消失，单侧名称转义',()=>{
  const item = {kind:'only_before',group:'before_only',number:'0002',code:'PAP1001H',title:'<item>'}
  const html = diffPanel({...base,changes:[item]},'','')
  assert.match(html,/仅基准可见/)
  assert.match(html,/&lt;item&gt;/)
  assert.doesNotMatch(html,/疑似消失/)
  const comparable = diffPanel({...base,comparable:true,changes:[{...item,kind:'removed'}]},'','')
  assert.match(comparable,/疑似消失/)
})
