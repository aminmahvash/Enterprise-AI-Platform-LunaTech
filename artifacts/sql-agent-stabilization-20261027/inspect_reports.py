"""Read source reports without copying CRM literals into new evidence."""
from pathlib import Path
import json
import sys
import re
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(r'C:/LunatechBackup/checkpoint-20261022-120510/reports/crm-acceptance-20261026-204430/round2-process-approval/continuation-600/final-review')
NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
sys.stdout.reconfigure(encoding='utf-8')
book = ROOT / 'outputs/crm-acceptance-20261026/CRM-owner-review.xlsx'
with zipfile.ZipFile(book) as archive:
    shared = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        shared = [''.join(n.itertext()) for n in ET.fromstring(archive.read('xl/sharedStrings.xml')).findall('s:si', NS)]
    sheets = ET.fromstring(archive.read('xl/workbook.xml')).findall('s:sheets/s:sheet', NS)
    relations = {n.attrib['Id']: n.attrib['Target'] for n in ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))}
    sheet = next(n for n in sheets if n.attrib['name'] == 'Review')
    target = relations[sheet.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']]
    path = target.lstrip('/') if target.startswith('/') else 'xl/' + target
    rows = {}
    for row in ET.fromstring(archive.read(path)).findall('s:sheetData/s:row', NS):
        values = {}
        for cell in row.findall('s:c', NS):
            value = cell.findtext('s:v', '', NS)
            if cell.attrib.get('t') == 's': value = shared[int(value)]
            elif cell.attrib.get('t') == 'inlineStr': value = ''.join(cell.find('s:is', NS).itertext())
            values[re.sub(r'\d+', '', cell.attrib['r'])] = value
        rows[int(row.attrib['r'])] = values
    print('HEADERS', min(rows), json.dumps(rows[min(rows)], ensure_ascii=False))
    wanted = {41, 458, 465, 467, 482, 485, 487, 489, 539}
    for index, values in rows.items():
        if index not in wanted and not any(re.fullmatch(r'Q0?96(?:@.*)?', v) for v in values.values()): continue
        safe = {}
        for column, value in values.items():
            if re.search(r'\bSELECT\b', value, re.I):
                safe[column] = re.sub(r"N?'(?:''|[^'])*'", "N'شرکت نمونه'", value)
            elif re.fullmatch(r'[\w .@:/+-]{1,120}', value, re.ASCII):
                safe[column] = value if not re.search(r'[a-f0-9]{8}-[a-f0-9-]{20,}', value, re.I) else '[synthetic-id]'
            else:
                safe[column] = dict(chars=len(value), claims=[w for w in ('بسته شد','حذف شد','ساخته شد','ثبت شد','ParseError','template','prepared') if w in value])
        print('ROW', index, json.dumps(safe, ensure_ascii=False))
for name in ('review.html', 'coverage.html'):
    text = (ROOT / name).read_text(encoding='utf-8')
    print('HTML', name, 'bytes', len(text), 'ParseError_count', text.count('ParseError'))
    # Error signatures only. No question/result/CRM payload is emitted.
    for match in re.finditer('ParseError', text):
        region = text[max(0, match.start()-160):match.end()+260]
        print('ERROR_SHAPE', json.dumps(dict(tokens=re.findall(r'(?:[A-Za-z_][A-Za-z_.]*Error|sqlglot|SSE|stream|traceback|exception|error_type|error_code)', region),
            escaped_newline='\\n' in region), ensure_ascii=False))
