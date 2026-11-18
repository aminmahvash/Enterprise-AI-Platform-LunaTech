const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const esbuild = require('esbuild')

// The browser dependency belongs to the test environment, not the application.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')

test('schema panel explains scope, shows progress, and retains failure evidence', async () => {
  const entry = `import React from 'react'; import {createRoot} from 'react-dom/client';
    import Panel from './src/components/SchemaBuilderPanel.jsx';
    createRoot(document.getElementById('root')).render(<Panel provider="gemini" model="synthetic" />);`
  const bundle = esbuild.buildSync({
    stdin: { contents: entry, resolveDir: path.resolve(__dirname, '..'), loader: 'jsx' },
    bundle: true, write: false, platform: 'browser', jsx: 'automatic',
    define: { 'import.meta.env': '{}' }, logLevel: 'silent',
  }).outputFiles[0].text
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  try {
    const page = await browser.newPage()
    const errors = []
    page.on('pageerror', error => errors.push(error.name))
    const origin = 'http://localhost'
    let outcome = 'pending'
    let finishBuild
    const columns = { RecordId: { type: 'uniqueidentifier', title: 'شناسه', selected: true } }
    const draft = {
      request_id: 'synthetic-success', draft_id: 'synthetic-draft', base_version: 14,
      structure: { columns, keys: { primary_attributes: [], indexes: [] }, unavailable: [], money: {} },
      proposal: { table_title: '', columns: {}, synonyms: [], default_columns: [], states: [], questions: [] },
      rejected: [], semantic_error: null,
    }
    const fulfill = (route, data, status = 200) => route.fulfill({
      status, contentType: 'application/json', body: JSON.stringify(data),
      headers: { 'x-trace-id': '123abc456def' },
    })
    await page.route(origin + '/**', async route => {
      const url = new URL(route.request().url())
      if (url.pathname === '/') return route.fulfill({
        contentType: 'text/html', body: '<div id="root"></div>',
      })
      if (url.pathname.endsWith('/versions')) return fulfill(route, {
        active: 14, sources: [], versions: [0, 14], history: [
          { version: 14, source_count: 9, previous_version: 0, added_sources: ['[dbo].[Added]'],
            removed_sources: [], utc: '2026-11-18T08:00:00Z' },
          { version: 0, source_count: 8, previous_version: null, added_sources: [], removed_sources: [] },
        ],
      })
      if (url.pathname.endsWith('/discover')) return fulfill(route, {
        request_id: 'synthetic-search', next_offset: null,
        items: ['PendingScope', 'ApprovedScope'].map(name => ({
          schema: 'dbo', name, access: 'column', approved: name === 'ApprovedScope', active: false,
        })),
      })
      if (url.pathname.endsWith('/columns')) return fulfill(route, { columns })
      assert.equal(url.pathname, '/api/schema/build-draft')
      if (outcome === 'pending') {
        await new Promise(resolve => { finishBuild = resolve })
        return fulfill(route, draft)
      }
      if (outcome === 'network') return route.abort('failed')
      return fulfill(route, { detail: outcome === 409 ? {
        message: 'سؤال‌های نمونه از سقف مجاز بیشتر است.', reason_code: 'proposal_too_long',
        field: 'questions', conflicting_table: null,
      } : 'عملیات ساختگی تأیید نشد.' }, outcome)
    })
    await page.goto(origin)
    await page.addScriptTag({ content: bundle })
    const panel = page.getByRole('region', { name: 'مدیریت اسکیما' })
    await panel.locator('.schema-version-active').waitFor()
    assert.match(await panel.locator('.schema-version-active').innerText(), /۹ جدول/)
    assert.equal(await panel.locator('.schema-history').getAttribute('open'), null)
    assert.equal(await panel.locator('.schema-steps li[aria-current="step"]').count(), 1)
    await panel.getByRole('button', { name: /dbo.PendingScope/ }).click()
    const build = panel.getByRole('button', { name: 'ساخت پیش‌نویس', exact: true })
    await panel.locator('#schema-build-reason').waitFor()
    assert.equal(await build.isDisabled(), true)
    assert.match(await panel.locator('#schema-build-reason').innerText(), /دامنه.*مالک/)
    await panel.getByRole('button', { name: /dbo.ApprovedScope/ }).click()
    await page.waitForFunction(() => !document.querySelector('.schema-builder button.btn-primary')?.disabled)
    await build.click()
    await page.getByText('در حال انجام… ساخت پیش‌نویس', { exact: true }).waitFor()
    assert.equal(await build.isDisabled(), true)
    finishBuild()
    await panel.getByText(/ساخت پیش‌نویس انجام شد.*synthetic-success/).waitFor()
    assert.match(await panel.getByRole('button', { name: /dbo.ApprovedScope/ }).innerText(), /پیش‌نویس/)
    for (outcome of [403, 409, 500, 'network']) {
      await build.click()
      await panel.getByRole('alert').waitFor()
      const message = await panel.getByRole('alert').innerText()
      assert.match(message, /کد پیگیری/)
      if (outcome !== 'network') assert.match(message, /123abc456def/)
      if (outcome === 409) {
        assert.match(message, /سؤال‌های نمونه/)
        assert.match(message, /questions/)
        assert.match(message, /proposal_too_long/)
        assert.doesNotMatch(message, /\[object Object\]/)
      }
      assert.equal(await build.isDisabled(), false)
    }
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})
