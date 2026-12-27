import test from 'node:test'
import assert from 'node:assert/strict'
import { currentId, findCourses, date, esc } from '../web/common.js'
import { importModes } from '../web/versions.js'

const rows = [{code:'ZZ1001', number:'0001',teachers:'演示甲',time:'周一 09:00'},
  {code:'ZZ1001',number:'0002'}, {code:'ZZ1001H',number:'0101'}]

test('a section number expands its whole course without swallowing a suffix',()=>{
  for (const input of ['0001','zz 1001','ZZ1001'])
    assert.deepEqual(findCourses(rows,input),rows.slice(0,2))
  assert.deepEqual(findCourses(rows,'ZZ 1001h'),rows.slice(2))
  assert.deepEqual(findCourses(rows,'09:00 演示甲'),rows.slice(0,1))
  assert.equal(findCourses(rows,'').length,3)
})
test('a recent rollback wins over newer IDs and archives',()=>{
  assert.equal(currentId([{id:4,active:false},{id:3,active:true,activated:2},{id:1,active:true,activated:4}]),1)
})
test('stale copies can only be archived and duplicate imports reopen earlier versions',()=>{
  const modes = data=>importModes(data).map(v=>v[0])
  assert.deepEqual(modes({baseline:5, complete:true, stale:true}),['archive'])
  assert.deepEqual(modes({baseline:5, can_merge:true, complete:false}),['merge'])
  assert.deepEqual(modes({auto_activate:true, complete:true}),['version'])
  assert.deepEqual(modes({baseline:5, duplicate:4, complete:true}),['version'])
  assert.deepEqual(modes({baseline:0, complete:false}),[])
})
test('dates show local observation time and labels escape markup',()=>{
  assert.equal(date('2030-01-05T23:15:00+00:00'),'2030-01-06 07:15')
  assert.equal(date('2030-01-02'),'2030-01-02')
  assert.equal(esc('<script> & "'), '&lt;script&gt; &amp; &quot;')
})
