const { test } = require('node:test')
const assert = require('node:assert/strict')
const esbuild = require('esbuild')
const path = require('node:path')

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

test('owner gate renders no protected content before session validation', () => {
  const html = render('LocalOwnerGate.jsx', {}, 'SYNTHETIC_PRIVATE_CHILD')
  assert.match(html, /بررسی نشست/)
  assert.doesNotMatch(html, /SYNTHETIC_PRIVATE_CHILD/)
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
