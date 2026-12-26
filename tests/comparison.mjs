import test from 'node:test'
import assert from 'node:assert/strict'
import {placeMeetings, diffSections, quality} from '../web/planner.js'

test('clustered timetable columns do not cover one another', () => {
  const rows = [[60,90],[70,120],[95,130],[105,125],[130,200]]
    .map(([start,end])=>({start,end}))
  const placed=placeMeetings(rows)
  assert.deepEqual(placed.map(x=>x.col),[0,1,0,2,0])
  assert.deepEqual(placed.map(x=>x.width),[100/3,100/3,100/3,100/3,100])
})

test('diff ignores collection time, includes code reassignment and a real zero',()=>{
  const a = new Map([['X/1',{seen:'yesterday'}],['Y/2',{}],['Z/3',{capacity:''}]])
  const b = new Map([['X/1',{seen:'today'}],['A/2',{}],['Z/3',{capacity:'0'}]])
  assert.deepEqual(diffSections(a,b),[
    ['A/2','新增'],['Z/3','容量 未知 → 0'],['Y/2','本期快照中未找到']
  ])
})

test('quality distinguishes unknown from zero and counts missing units per course',()=>{
  assert.deepEqual(quality([
    {code:'X',time:'一 10:00–11:00',capacity:'0',enrolled:'1',status:'open',units:'0'},
    {code:'X',time:'?',capacity:'2',enrolled:'0',status:'closed'},
    {code:'Y',time:'?',capacity:'',enrolled:'0',status:'open'}
  ]),{missingTime:2,missingCapacity:1,over:1,unavailable:1,missingUnits:1})
})
