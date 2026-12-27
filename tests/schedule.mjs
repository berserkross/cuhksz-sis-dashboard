import test from 'node:test'
import assert from 'node:assert/strict'
import { optionsFor, pairingText, timeFilter, schedulePanel, proposals, report, minutes, hhmm } from '../web/schedule.js'

const meeting=(day,start,end)=>({day,start,end,from:'2042-01-01',to:'2042-06-30'})
const cls={code:'PAP1001H', number:'0001', type:'LEC', section:'L01', meetings:[meeting(1,540,630),meeting(4,780,845)]}
const k='PAP1001H/0001'
const index=new Map([[k,cls]])
const analysis={status:'review',credits:3,early:0,freeDays:5,commutes:0,conflicts:[],warnings:[],score:100}

test('筛选在同一时段上核对日期和边界，不把部分待定班忽略',()=>{
  assert.ok(timeFilter(cls,1,600,660))
  assert.ok(!timeFilter(cls,1,630,720))
  assert.ok(!timeFilter(cls,1,780,845))
  assert.ok(timeFilter(cls,4,780,845))
  assert.ok(!timeFilter(cls,0,840,800))
  assert.ok(timeFilter({...cls,unknown_time:true},-1,0,1440))
  assert.ok(timeFilter({...cls,meetings:[]},0,0,1440))
  assert.equal(minutes('00:05'),5)
  assert.equal(minutes('',1440),1440)
  assert.equal(hhmm(570),'09:30')
})

test('必选、可选、无需和未知不混淆',()=>{
  const text=(a,b)=>pairingText({...cls,pairing:{status:'known',min_select:a,max_select:b,class_numbers:['0002']}})
  assert.match(text(1,1),/必选 1 .*#0002/)
  assert.match(text(0,1),/可选至多 1/)
  assert.match(text(0,0),/无须/)
  assert.match(pairingText(cls),/待核/)
  assert.match(pairingText({...cls,type:'TUT'}),/核对主班/)
})

test('兼容没有偏好的老方案，候选和教学班去重',()=>{
  const plan={items:[k],options:{...optionsFor(),locks:[k],candidates:['PAP1001H','ZZZ2002']}}
  assert.deepEqual(optionsFor({items:[k]}).preferences,{early:540,gap:10,freeDays:2})
  const view=schedulePanel({name:'A',index,plan})
  assert.match(view,/已锁定 1 班/)
  assert.match(view,/未收录/)
  assert.equal(view.match(/class="planChip/g).length,2)
  assert.match(schedulePanel({name:'B',index,plan:{items:[]}}),/id="solve" disabled/)
})

test('部分组合不能采用，超时和穷举无解分别显示',()=>{
  const row={analysis,items:[k]}
  const result={status:'partial',warnings:['<unsafe>'],plans:[row]}
  const partial=proposals(result,index,'A')
  assert.match(partial,/data-adopt="0" disabled/)
  assert.match(partial,/&lt;unsafe&gt;/)
  assert.match(partial,/0001/)
  assert.match(proposals({...result,status:'timeout',truncated:true},index,'B'),/搜索超时/)
  assert.match(proposals({...result,status:'infeasible',plans:[]},index,'A'),/穷举无解/)
  assert.doesNotMatch(report({...analysis,conflicts:[{a:'0001',b:'0003',reason:'<unsafe>'}]}),/<unsafe>/)
})
