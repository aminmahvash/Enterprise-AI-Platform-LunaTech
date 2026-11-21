import fs from 'node:fs/promises';
import {FileBlob, SpreadsheetFile} from '@oai/artifact-tool';

const dir = 'C:/Lunatech/review_out/dynamics-text2sql-20261110/qbank';
const state = JSON.parse(await fs.readFile(`${dir}/judged_state.json`, 'utf8'));
const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(`${dir}/CRM_Test_Questions_v2.xlsx`));
const sheet = wb.worksheets.getItem('سوالات');
sheet.getRange('R1:S1').values = [['علت', 'شاهد']];
const names = wb.worksheets.getItem('اسامی');
for (const [row, entry] of Object.entries(state.names || {})) {
  names.getRange(`C${row}:D${row}`).values = [[entry.full_name, entry.candidates]];
}
const ids = sheet.getRange('A2:A162').values;
for (let i = 0; i < ids.length; i++) {
  const item = state.judged_questions[String(ids[i][0])];
  if (!item) continue;
  const row = i + 2;
  sheet.getRange(`N${row}:S${row}`).values = [[
    item.reference || '', item.answer || '', item.result || '', item.note || '',
    item.cause || '', item.evidence || ''
  ]];
}
await wb.recalculate();
const out = await SpreadsheetFile.exportXlsx(wb);
await out.save(`${dir}/CRM_Test_Questions_v2-results.xlsx`);
console.log('results workbook exported');
