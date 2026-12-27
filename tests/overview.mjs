import test from 'node:test'
import assert from 'node:assert/strict'
import { distribution, overview } from '../web/overview.js'

const slot=(day,hour)=>({day,start:hour*60,end:hour*60+30})
const rows=[
  {code:'ZZZ1001',number:'0001',status:'open',meetings:[slot(1,9),slot(1,14),slot(4,9)]},
  {code:'ZZZ1001',number:'0002',status:'closed',meetings:[slot(4,11)]},
  {code:'ZZZ1001H',number:'0003',status:'waitlist',meetings:[]},
  {code:'ABC1002',number:'0004',status:'new',meetings:[]},
]
test('按学科数课、按状态数班，同一班同一天只占一项',()=>{
  assert.deepEqual(distribution(rows),{
    ranked:[['ZZZ',2],['ABC',1]],daily:[1,0,0,2,0,0,0],
    status:{open:1,waitlist:1,closed:1,unknown:1},
  })
  assert.deepEqual(distribution([]).ranked,[])
})

test('概览不混淆不同学期，显示缺失班次和局部范围并转义来源',()=>{
  const data={term:'Demo',rows,plans:{B:{items:['ZZZ1001/0009']}}}
  const meta={term:'Demo',id:3,courses:3,subjects:['ABC','ZZZ'],source:'<other>',complete:false}
  const html=overview(data,meta,[meta,{term:'Other'}])
  assert.match(html,/本学期版本<\/span><b>1<\/b>/)
  assert.match(html,/1 班未收录/)
  assert.match(html,/只覆盖部分范围/)
  assert.match(html,/&lt;other&gt;/)
  assert.doesNotMatch(html,/<other>|NaN|undefined/)
})
