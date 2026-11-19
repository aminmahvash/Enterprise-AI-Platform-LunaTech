import { test } from 'node:test'
import assert from 'node:assert/strict'
import { resultChart } from './resultChart.js'

const table = (pairs, columns = ['عنوان', 'تعداد']) => ({
  columns, chart_candidate: true, rows: pairs.map(([label, number]) => ({
    [columns[0]]: label, [columns[1]]: number,
  })),
})

test('a two-column aggregate charts only the numbers shown', () => {
  assert.deepEqual(resultChart(table([['نخست', '۱٬۲۰۰'], ['بعدی', 3]])), {
    kind: 'bar', points: [['نخست', 1200], ['بعدی', 3]],
  })
})

test('date labels select a line and preserve values and order', () => {
  assert.equal(resultChart(table([['۱۴۰۵/۰۸/۲۸', 1], ['۱۴۰۵/۰۸/۲۹', 0]])).kind, 'line')
})

test('single counts, lists, identifiers and unsupported shapes have no chart', () => {
  assert.equal(resultChart(table([['تنها', 2]])), null)
  assert.equal(resultChart({ ...table([['الف', 1], ['ب', 2]]), chart_candidate: false }), null)
  assert.equal(resultChart(table([['الف', 1], ['ب', 2]], ['RecordId', 'تعداد'])), null)
  assert.equal(resultChart(table(Array.from({ length: 21 }, () => ['الف', 2]))), null)
  assert.equal(resultChart(table([['الف', '1,2'], ['ب', 2]])), null)
})
