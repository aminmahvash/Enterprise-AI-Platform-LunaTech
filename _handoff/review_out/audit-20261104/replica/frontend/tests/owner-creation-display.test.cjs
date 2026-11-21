const {test}=require('node:test')
const assert=require('node:assert/strict')
globalThis.fetch=()=>{throw new Error('Network forbidden in this UI regression')}
test('source-approved timestamp display is supplied by server and not converted again',async()=>{
 const {tableCellText}=await import('../src/utils/messageState.js')
 const raw='2026-02-03T08:17:21',display='2026-02-03T11:47:21+03:30'
 const table={rows:[{CreatedOn:raw}],value_labels:{CreatedOn:{[raw]:display}}}
 assert.equal(tableCellText(table,'CreatedOn',raw),display)
 assert.equal(table.rows[0].CreatedOn,raw)
 assert.equal(tableCellText({},'CreatedOn',raw),raw)
 assert.equal(tableCellText({value_labels:{StateCode:{'0':'فعال'}}},'StateCode',0),'فعال')
 assert.equal(tableCellText({},'CreatedOn',null),'NULL')
})
