import test from 'node:test'
import assert from 'node:assert/strict'
import { analyse, parseMeetings, toICS } from '../web/planner.js'

const slot = { day: 1, start: 480, end: 540, from: '2030-01-07', to: '2030-01-21', room: 'R1' }
const row = { number: '01', code: 'SIM1001', type: 'LEC', units: '3' }

test('未知教室占位符与空教室去重，不重复导出也不丢失待核提示', () => {
  for (const room of [' TBA ', 'tbd', 'Unknown', 'N/A', '未知', '待定']) {
    const first = { ...slot, room }
    const r = { ...row, meetings: [first, { ...slot, room: '' }] }
    assert.deepEqual(parseMeetings(r), [{ ...slot, room: '' }])
    assert.ok(analyse([{ ...row, meetings: [first] }]).warnings.some(w => w.includes('教室未知')))
    assert.equal(toICS([r]).match(/BEGIN:VEVENT/g).length, 1)
    assert.equal(first.room, room)
  }
})

test('周表保留不同来源日期段，同室同钟点重叠周次只导出一次', () => {
  const r = { ...row, meetings: [{ ...slot, from: '2030-01-14' }, { ...slot, to: '2030-01-14' }] }
  assert.equal(parseMeetings(r).length, 2)
  assert.deepEqual(analyse([r]).conflicts, [])
  assert.equal(toICS([r]).match(/BEGIN:VEVENT/g).length, 1)
})
