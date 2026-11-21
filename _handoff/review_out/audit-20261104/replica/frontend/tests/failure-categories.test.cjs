const { test } = require('node:test');
const assert = require('node:assert/strict');
test('failure categories remain distinct and SQL failures settle as errors', async () => {
 const { failureCategoryLabel, settledStatus, showResultTable } = await import('../src/utils/messageState.js');
 const categories=['provider_error','invalid_plan','clarification','permission_denied','sql_error'];
 assert.equal(new Set(categories.map(error_category=>failureCategoryLabel({error_category}))).size,5);
 for(const error_category of ['permission_denied','sql_error']) assert.equal(settledStatus({status:'execution_failed',error_category},'clarification'),'error');
 assert.equal(failureCategoryLabel({error_category:'unknown'}),'');
 assert.equal(showResultTable({table:{columns:['Private'],rows:[{Private:'MUST_NOT_RENDER'}]},meta:{status:'execution_failed',error_category:'permission_denied',source_type:'semantic_tool'}}),false);
});
