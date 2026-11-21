const esbuild = require('esbuild');
const path = require('path');
const fs = require('fs');

function render(component, props, child) {
  const source = `import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';
    import Component from ${JSON.stringify(path.resolve('C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend/src/components', component))};
    export default function(props,child){return renderToStaticMarkup(React.createElement(Component,props,child))}`;
  const build = esbuild.buildSync({
    stdin: { contents: source, resolveDir: 'C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/frontend', loader: 'js' },
    bundle: true, write: false, platform: 'node', format: 'cjs', jsx: 'automatic', logLevel: 'silent'
  });
  const holder = { exports: {} };
  new Function('module', 'exports', 'require', build.outputFiles[0].text)(holder, holder.exports, require);
  return holder.exports.default(props, child);
}

// 3 non-sensitive synthetic fixtures:
// 1. General greeting
const sample1 = {
  role: 'assistant', status: 'done', kind: 'general',
  content: 'سلام! چطور می‌تونم در زمینه فروش و تیکت‌های Dynamics CRM کمکتون کنم؟',
  provider: 'custom', model: 'llama-3.3-70b-versatile',
  requestSnapshot: { providerMode: 'local', model: 'qwen2.5:7b' },
  meta: {
    source_type: 'general_chat', route: 'GENERAL_CHAT', intent: 'GENERAL', status: 'done',
    query_executed: false, provider_service: 'Groq', trace_id: 'trc_gen_sample1',
    runtime_build_id: 'b97d89b153c3', service_port: 18004
  }
};

// 2. Extreme invoice query with table & currency
const sample2 = {
  role: 'assistant', status: 'done', kind: 'prepared_sql',
  content: 'بیشترین مبلغ فاکتور امسال ثبت شده است.',
  provider: 'system', model: 'catalog',
  table: {
    columns: ['InvoiceId', 'CustomerName', 'TotalAmount', 'CurrencyName'],
    column_labels: { CustomerName: 'نام مشتری', TotalAmount: 'مبلغ کل', CurrencyName: 'ارز' },
    rows: [{
      InvoiceId: '11111111-2222-3333-4444-555555555555',
      CustomerName: 'شرکت نمونه الف',
      TotalAmount: '150000000.0000',
      CurrencyName: 'IRR'
    }]
  },
  meta: {
    source_type: 'prepared_sql', status: 'done', query_executed: true,
    response_source: 'prepared_sql', trace_id: 'trc_inv_sample2',
    runtime_build_id: 'b97d89b153c3', service_port: 18004
  }
};

// 3. Ticket count query with date range
const sample3 = {
  role: 'assistant', status: 'done', kind: 'prepared_sql',
  content: 'در ماه آبان ۱۴۰۵، تعداد ۴۳ تیکت ثبت شده است.',
  provider: 'system', model: 'catalog',
  filterSnapshot: { key: 'this_month', label: 'آبان ۱۴۰۵' },
  meta: {
    source_type: 'prepared_sql', status: 'done', query_executed: true,
    response_source: 'prepared_sql', trace_id: 'trc_tkt_sample3',
    runtime_build_id: 'b97d89b153c3', service_port: 18004,
    effective_range: { start_shamsi: '1405/08/01', end_shamsi: '1405/08/30' }
  }
};

const mode = process.argv[2] || 'before';
const outPath = `C:/Lunatech/review_out/dynamics-sales-b-20261104/ui_samples_${mode}.json`;

const results = {
  sample1_html: render('ChatPanel.jsx', { selected: [], allFileCount: 0, busy: false, providerMode: 'local', model: 'qwen2.5:7b', dateFilter: 'all', messages: [sample1] }),
  sample2_html: render('ChatPanel.jsx', { selected: [], allFileCount: 0, busy: false, providerMode: 'custom', model: 'llama-3.3-70b-versatile', dateFilter: 'all', messages: [sample2] }),
  sample3_html: render('ChatPanel.jsx', { selected: [], allFileCount: 0, busy: false, providerMode: 'custom', model: 'llama-3.3-70b-versatile', dateFilter: 'all', messages: [sample3] })
};

fs.writeFileSync(outPath, JSON.stringify(results, null, 2), 'utf8');
console.log(`Saved ${mode} samples to ${outPath}`);
