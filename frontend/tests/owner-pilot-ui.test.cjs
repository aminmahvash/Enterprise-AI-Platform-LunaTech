const { test } = require('node:test')
const assert = require('node:assert/strict')
const esbuild = require('esbuild')
const path = require('node:path')

test('every settled owner answer displays its server trace and errors retain it', async () => {
  const {createPending,toError}=await import('../src/utils/messageState.js')
  const message=toError(createPending({requestId:'synthetic-request'}),{message:'خطای ساختگی',status:503,traceId:'abcdef123456'})
  assert.equal(message.meta.trace_id,'abcdef123456')
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all',messages:[message]})
  assert.match(html,/کد پیگیری/);assert.match(html,/abcdef123456/)
})

function render(component, props, child) {
  const source = `import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';
    import Component from ${JSON.stringify(path.resolve(__dirname, '../src/components', component))};
    export default function(props,child){return renderToStaticMarkup(React.createElement(Component,props,child))}`
  const build = esbuild.buildSync({ stdin: { contents: source, resolveDir: path.resolve(__dirname, '..'), loader: 'js' },
    bundle: true, write: false, platform: 'node', format: 'cjs', jsx: 'automatic', logLevel: 'silent' })
  const holder = { exports: {} }
  new Function('module', 'exports', 'require', build.outputFiles[0].text)(holder, holder.exports, require)
  return holder.exports.default(props, child)
}

test('exhausted provider retries show the busy message, trace and retry action', async () => {
  const { createPending, applyMeta, applyChunk, applyDone } = await import('../src/utils/messageState.js')
  const busy = 'سرویس هوش مصنوعی الان شلوغ است'
  const requestId = 'synthetic-retry'
  let msg = createPending({ requestId, requestSnapshot: { question: 'تعداد' } })
  const props = { selected: [], dateFilter: 'all', providerMode: 'gemini', model: 'fixture' }
  const waiting = render('ChatPanel.jsx', { ...props, messages: [{ ...msg, providerRetry: true }] })
  assert.match(waiting, /سرویس شلوغ است، در حال تلاش دوباره/)
  msg = applyMeta(msg, { request_id: requestId, kind: 'clarification',
    meta: { status: 'execution_failed', reason: 'provider_temporary', trace_id: 'abcdef123456' } })
  msg = applyChunk(msg, busy)
  msg = applyDone(msg, { request_id: requestId })
  const failed = render('ChatPanel.jsx', { ...props, messages: [msg] })
  assert.match(failed, new RegExp(busy))
  assert.match(failed, /تلاش دوباره/)
  assert.match(failed, /abcdef123456/)
  assert.doesNotMatch(failed, /پاسخ این درخواست آماده نشد/)
})

test('owner gate renders no protected content before session validation', () => {
  const html = render('LocalOwnerGate.jsx', {}, 'SYNTHETIC_PRIVATE_CHILD')
  assert.match(html, /بررسی نشست/)
  assert.doesNotMatch(html, /SYNTHETIC_PRIVATE_CHILD/)
})

test('admin catalog entry is visible only with server capability and has no fake dataset', () => {
  const props={sessions:[],activeSessionId:'synthetic',sidebarCollapsed:false,onNewChat(){},onOpenDetail(){}}
  assert.doesNotMatch(render('AppSidebar.jsx',{...props,catalogAdmin:false}),/کاتالوگ · ادمین/)
  assert.match(render('AppSidebar.jsx',{...props,catalogAdmin:true}),/کاتالوگ · ادمین/)
  const html=render('CatalogAdminPanel.jsx',{})
  assert.match(html,/در حال بارگذاری کاتالوگ/)
  assert.match(html,/فقط پیش‌نویس/)
  assert.doesNotMatch(html,/<tbody>/)
})

test('catalog starts with a simple select prepare confirm guide', () => {
  const html=render('CatalogAdminPanel.jsx',{})
  assert.match(html,/انتخاب منابع دستیار/)
  assert.match(html,/۱\. انتخاب جدول/);assert.match(html,/۲\. آماده‌سازی/);assert.match(html,/۳\. تأیید و فعال‌سازی/)
  assert.match(html,/تنظیمات پیشرفته اختیاری است/)
})

test('technical response reason is available in collapsed details only', () => {
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all',
    messages:[{role:'assistant',status:'clarify',content:'فیلتر را مشخص کنید.',meta:{status:'clarify',reason:'SYNTHETIC_TECHNICAL_CODE',query_executed:false}}]})
  assert.match(html,/<details[^>]*class="answer-reason[^>]*>[\s\S]*<summary>جزئیات فنی پاسخ<\/summary>[\s\S]*SYNTHETIC_TECHNICAL_CODE[\s\S]*<\/details>/)
  assert.doesNotMatch(html,/<details[^>]*\bopen(?:\s|=|>)/)
})

test('simple admin confirmation reviews before publishing and fails closed without retries', async () => {
  const { reviewAndPublishIncident }=await import('../src/utils/catalogActions.js')
  const draft={id:'synthetic-draft',entity:'incident',revision:1}
  const changes={columns:['IncidentId'],list_fields:['IncidentId'],detail_fields:['IncidentId'],relationships:[]}
  const calls=[]
  await reviewAndPublishIncident(async (path,body)=>{
    calls.push([path,body]);return path==='state'?{generation:7,drafts:{[draft.id]:{...draft,reviewed:true}}}:{}
  },draft,changes)
  assert.deepEqual(calls.map(x=>x[0]),['review','state','publish'])
  assert.deepEqual(calls[2][1],{generation:7,draft_id:draft.id})
  let writes=0
  await assert.rejects(reviewAndPublishIncident(async()=>{writes++},{...draft,entity:'account'},changes))
  assert.equal(writes,0)
  const failed=[]
  await assert.rejects(reviewAndPublishIncident(async path=>{failed.push(path);throw new Error('synthetic-storage-failure')},draft,changes))
  assert.deepEqual(failed,['review'])
})

test('public tokens before final metadata stay visible and terminal is not duplicated', async () => {
  const {createPending,applyChunk,applyMeta,applyDone,finalizeStream}=await import('../src/utils/messageState.js')
  let msg=createPending({requestId:'synthetic-progress'})
  msg=applyChunk(msg,'بخش اول ');assert.match(msg.content,/بخش اول/)
  msg=applyChunk(msg,'بخش دوم')
  msg=applyMeta(msg,{kind:'general',meta:{source_type:'general_chat',status:'done',intent:'GENERAL',query_executed:false}})
  msg=applyDone(msg,{status:'done'})
  msg=finalizeStream(msg,{doneReceived:true})
  assert.equal(msg.content,'بخش اول بخش دوم');assert.equal(msg.pending,false);assert.equal(msg.streaming,false)
})

test('interpreted prepared SQL does not claim there was no model call', () => {
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all',
    messages:[{role:'assistant',status:'done',provider:'system',model:'catalog',content:'فهرست ساختگی',meta:{status:'done',intent:'DATA',
      source_type:'prepared_sql',response_source:'prepared_sql',query_executed:true,interpretation_attempts:1,
      interpreter_provider:'Groq',interpreter_model:'fixture-model',llm_calls:1}}]})
  assert.match(html,/تفسیر درخواست با مدل/);assert.match(html,/Groq/);assert.match(html,/fixture-model/)
  assert.doesNotMatch(html,/بدون فراخوانی مدل/)
})

test('important clarification renders only bounded yes/no choices', () => {
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all',
    messages:[{role:'assistant',status:'clarify',content:'اولویت بالا؟',meta:{status:'clarify',confirmation_options:['بله','نه','UNTRUSTED_CHOICE']}}]})
  assert.match(html,/تأیید معنای مهم/);assert.match(html,/>بله<\/button>/);assert.match(html,/>نه<\/button>/)
  assert.doesNotMatch(html,/UNTRUSTED_CHOICE/)
})

test('catalog page search uses Persian guides and logical names without selecting or scanning sources', async () => {
  const { filterCatalogPage } = await import('../src/utils/catalogDisplay.js')
  const items = [{ id: 'incident', label: 'تیکت', logical_name: 'incident', source: 'Incident', catalog_status: 'active' },
    { id: 'account', label: 'شرکت', logical_name: 'account', source: 'Account', catalog_status: 'draft_only' }]
  assert.deepEqual(filterCatalogPage(items, 'تيكت').map(x => x.id), ['incident'])
  assert.deepEqual(filterCatalogPage(items, 'ACCOUNT', 'draft_only').map(x => x.id), ['account'])
  assert.deepEqual(filterCatalogPage(items, 'account', 'active'), [])
  assert.equal(items.length, 2)
  const html = render('CatalogAdminPanel.jsx', {})
  assert.match(html, /جستجو در همین صفحه کاتالوگ/)
  assert.match(html, /فقط روی صفحه بارگذاری‌شده/)
})

test('owner date controls stay visible but blocked; selected filter is preserved', () => {
  const html = render('FilterPanel.jsx', { ownerPilot: true, dateFilter: '7d', fileCount: 0, onChange() {} })
  const inputs = html.match(/<input[^>]+>/g)
  assert.equal(inputs.length, 5)
  for (const input of inputs) {
    if (/value="all"/.test(input)) assert.doesNotMatch(input, /disabled/)
    else assert.match(input, /disabled/)
    if (/value="7d"/.test(input)) assert.match(input, /checked/)
  }
  assert.match(html, /فیلتر قبلی شما هنوز انتخاب شده/)
  assert.match(html, /بدون اجرای SQL/)
})

test('other entrypoints keep their existing date options', () => {
  const html = render('FilterPanel.jsx', { ownerPilot: false, dateFilter: 'all', fileCount: 0, onChange() {} })
  for (const input of html.match(/<input[^>]+>/g)) assert.doesNotMatch(input, /disabled/)
})

test('long CRM text can be expanded safely and null is readable', () => {
  const html = render('ChatPanel.jsx', { selected: [], allFileCount: 0, busy: false,
    providerMode: 'custom', model: 'fixture', dateFilter: 'all',
    messages: [{ id: 'synthetic', role: 'assistant', status: 'done', content: 'نتیجه محدود',
      meta: { status: 'done', query_executed: true, row_count: 1 },
      table: { columns: ['description', 'owner'], column_labels: { description: 'شرح', owner: 'مالک' },
        rows: [{ description: 'شرح ساختگی '.repeat(40) + '<img src=x onerror=alert(1)>', owner: null }] } }] })
  assert.match(html, /<details class="cell-detail"/)
  assert.match(html, /متن کامل/)
  assert.match(html, /ثبت نشده/)
  assert.doesNotMatch(html, /<img src=x/)
  assert.match(html, /&lt;img/)
})

test('only the current clarification offers bounded role choices', () => {
  const message={role:'assistant',status:'done',content:'نقش نام؟',meta:{status:'clarify',clarification_options:['مشتری','مالک','نام رکورد','UNTRUSTED_CHOICE']}}
  const props={selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all'}
  const html=render('ChatPanel.jsx',{...props,messages:[message]})
  assert.match(html,/aria-label="انتخاب نقش نام"/)
  assert.match(html,/>مشتری<\/button>/)
  assert.match(html,/>مالک<\/button>/)
  assert.doesNotMatch(html,/UNTRUSTED_CHOICE/)
  const old=render('ChatPanel.jsx',{...props,messages:[message,{role:'user',content:'موضوع دیگر'}]})
  assert.doesNotMatch(old,/aria-label="انتخاب نقش نام"/)
})

test('owner names survive SSE settlement and render as bounded escaped choices', async () => {
  const {createPending,applyMeta,applyChunk,applyDone}=await import('../src/utils/messageState.js')
  let message=createPending({question:'SYNTHETIC',requestId:'synthetic-run'})
  const names=['SYNTHETIC_OWNER_ONE','<script>SYNTHETIC</script>','SYNTHETIC_OWNER_THREE','NOT_DISPLAYED']
  message=applyMeta(message,{request_id:'synthetic-run',kind:'clarification',meta:{status:'clarify',reason:'owner_name_confirmation',name_options:names}})
  message=applyChunk(message,'نام کامل مالک را انتخاب کنید')
  message=applyDone(message,{request_id:'synthetic-run'})
  const html=render('ChatPanel.jsx',{messages:[message],selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all'})
  assert.match(html,/انتخاب نام کامل مالک/);assert.match(html,/SYNTHETIC_OWNER_ONE/)
  assert.doesNotMatch(html,/<script>|NOT_DISPLAYED/)
  assert.deepEqual(message.meta.name_options,names)
})

test('provider failures are not labelled as a question needing clarification', async () => {
  const {settledStatus,STATUS}=await import('../src/utils/messageState.js')
  assert.equal(settledStatus({source_type:'conversation_agent',status:'generation_failed'},'clarification'),STATUS.ERROR)
  const html=render('ChatPanel.jsx',{messages:[{role:'assistant',status:'done',kind:'clarification',provider:'system',model:'context',
    content:'دریافت طرح مدل ناموفق بود',meta:{status:'generation_failed',code:'MODEL_TIMEOUT',llm_calls:1,query_executed:false}}],
    selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all'})
  assert.doesNotMatch(html,/تفسیر درخواست با مدل؛ نیاز به روشن‌سازی/)
  assert.match(html,/تفسیر درخواست با مدل ناموفق بود/)
})

test('owner model selector exposes configured choices and an honest local-service notice', () => {
  const html=render('OwnerModelPanel.jsx',{provider:'custom',model:'fixture-groq',
    choices:[{provider:'custom',id:'fixture-groq',available:true},{provider:'local',id:'fixture-local',available:false}],
    notice:'سرویس محلی در دسترس نیست',onChange(){}})
  assert.match(html,/fixture-groq/)
  assert.match(html,/<option[^>]*disabled[^>]*>local/)
  assert.match(html,/سرویس محلی در دسترس نیست/)
  assert.doesNotMatch(html,/type="password"|api_key|bootstrap/)
})

test('prepared owner success settles without retry/error controls; incomplete metadata still fails closed', async () => {
  const {createPending,applyMeta,applyChunk,applyDone,STATUS,sqlAgentFailed}=await import('../src/utils/messageState.js')
  const meta={source_type:'prepared_sql',status:'done',intent:'DATA',query_executed:true,row_count:1,
    answer_type:'count',response_source:'prepared_sql',template_id:'INCIDENT_OWNER_NAME_SQL'}
  let message=createPending({requestId:'synthetic-owner-contract'})
  message=applyMeta(message,{kind:'prepared_sql',provider:'system',model:'template',meta,
    table:{columns:['total_count'],rows:[{total_count:3}]}})
  message=applyChunk(message,'تعداد تیکت‌های این مالک: 3')
  message=applyDone(message,{status:'done',request_id:'synthetic-owner-contract'})
  assert.equal(message.status,STATUS.DONE)
  assert.equal(message.pending,false)
  assert.equal(message.streaming,false)
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'custom',
    model:'fixture',dateFilter:'all',messages:[message]})
  assert.match(html,/تعداد تیکت‌های این مالک: 3/)
  assert.doesNotMatch(html,/متن خام خطا|تلاش مجدد/)
  assert.equal(sqlAgentFailed({...meta,intent:undefined}),true)
  assert.equal(sqlAgentFailed({...meta,status:'execution_failed'}),true)
})

test('GENERAL_CHAT success, failure and incomplete streams settle honestly', async () => {
  const {createPending,applyMeta,applyChunk,applyDone,finalizeStream,settledStatus,STATUS}=await import('../src/utils/messageState.js')
  const make=status=>applyChunk(applyMeta(createPending({requestId:'synthetic-general'}),{
    kind:'general',provider:'custom',model:'fixture',meta:{source_type:'general_chat',route:'GENERAL_CHAT',
      intent:'GENERAL',status,query_executed:false}}),'راهنمای عمومی ساختگی')
  const success=applyDone(make('done'),{status:'done'})
  assert.equal(success.status,STATUS.DONE);assert.equal(success.pending,false);assert.equal(success.streaming,false)
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all',messages:[success]})
  assert.match(html,/پاسخ مدل؛ بدون داده CRM/);assert.doesNotMatch(html,/متن خام خطا|تلاش مجدد/)
  for (const status of ['generation_failed','timeout','pipeline_failed']) {
    const failed=applyDone(make(status),{status})
    assert.equal(failed.status,STATUS.ERROR);assert.equal(failed.pending,false);assert.equal(failed.streaming,false)
  }
  const partial=finalizeStream(make('done'),{doneReceived:false})
  assert.equal(partial.status,STATUS.ERROR)
  assert.equal(applyDone(partial,{status:'done'}).status,STATUS.ERROR)
  assert.equal(settledStatus({status:'cancelled'},'cancelled'),STATUS.CANCELLED)
})

test('general response shows actual Groq separately from requested SQL local model', () => {
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'local',model:'fixture-local',dateFilter:'all',messages:[{
    role:'assistant',status:'done',kind:'general',content:'راهنمای عمومی ساختگی',provider:'custom',model:'fixture-groq',
    requestSnapshot:{providerMode:'local',model:'fixture-local'},
    meta:{source_type:'general_chat',route:'GENERAL_CHAT',intent:'GENERAL',status:'done',query_executed:false,provider_service:'Groq'},
  }]})
  assert.match(html,/اجراشده: Groq/)
  assert.match(html,/fixture-groq/)
  assert.match(html,/انتخاب بخش SQL: local/)
  assert.match(html,/fixture-local/)
  assert.doesNotMatch(html,/تلاش مجدد|متن خام خطا/)
})

test('provider length stop is visibly incomplete, terminal and resumable only by the user', async () => {
  const {createPending,applyMeta,applyChunk,applyDone,finalizeStream,STATUS,isTerminal}=await import('../src/utils/messageState.js')
  const partial=applyChunk(applyMeta(createPending({requestId:'partial-fixture'}),{
    kind:'general',provider:'custom',model:'fixture-groq',meta:{source_type:'general_chat',status:'incomplete',
      intent:'GENERAL',query_executed:false,finish_reason:'length',can_continue:true}}),'متن عمومی نیمه‌تمام ساختگی')
  const done=applyDone(partial,{status:'incomplete'})
  assert.equal(done.status,'incomplete');assert.notEqual(done.status,STATUS.DONE)
  assert.equal(isTerminal(done.status),true);assert.equal(done.streaming,false)
  const html=render('ChatPanel.jsx',{selected:[],allFileCount:0,busy:false,providerMode:'custom',model:'fixture',dateFilter:'all',messages:[done]})
  assert.match(html,/پاسخ ناتمام/);assert.match(html,/ادامه بده/)
  assert.match(html,/متن عمومی نیمه‌تمام ساختگی/);assert.doesNotMatch(html,/متن خام خطا/)
  assert.equal(finalizeStream(partial,{doneReceived:false}).status,STATUS.ERROR)
})

test('owner model panel explains SQL-only selection and preserves the conversation controls', () => {
  const html=render('OwnerModelPanel.jsx',{choices:[],provider:'custom',model:'fixture',onChange(){}})
  assert.match(html,/انتخاب مدل مربوط به پرس‌وجوی داده است/)
  assert.match(html,/گفتگوی عمومی فعلاً با Groq/)
})
