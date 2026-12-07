// The original merge function is preserved verbatim in merge.mjs.
// ExcelJS replaces the desktop-only workbook/render runtime, not the calculations.
import fs from 'node:fs/promises';
import path from 'node:path';
import ExcelJS from 'exceljs';
import {mergePolygonErrors} from './merge.mjs';
import {mergePolygonErrors as mergeQinling} from './merge-demo_a.mjs';

const [input, output] = process.argv.slice(2);
if (!input || !output) throw new Error('INPUT_OUTPUT_REQUIRED');
const report = JSON.parse(await fs.readFile(input, 'utf8'));
const workbook = new ExcelJS.Workbook();
workbook.calcProperties.fullCalcOnLoad = true;

function sheet(name, title, rows) {
  const ws = workbook.addWorksheet(name, {views: [{state: 'frozen', ySplit: 2, showGridLines: false}]});
  const headers = Object.keys(rows[0] || {'结果': ''});
  ws.mergeCells(1, 1, 1, Math.max(headers.length, 3));
  ws.getCell('A1').value = title;
  ws.getRow(2).values = headers;
  for (const row of rows) ws.addRow(headers.map(key => row[key] ?? null));
  if (!rows.length) ws.getCell('A3').value = '无错误记录';
  for (const n of [1, 2]) {
    ws.getRow(n).height = n === 1 ? 26 : 30;
    ws.getRow(n).eachCell(cell => {
      cell.fill = {type: 'pattern', pattern: 'solid', fgColor: {argb: n === 1 ? 'FF1F4E78' : 'FF5B9BD5'}};
      cell.font = {bold: true, color: {argb: 'FFFFFFFF'}};
      cell.alignment = {vertical: 'middle', horizontal: 'center', wrapText: true};
    });
  }
  headers.forEach((header, index) => {
    ws.getColumn(index + 1).width = Math.min(42, Math.max(14, header.length * 2));
    if (header.includes('综合指数') || header.includes('隶属度') || header === '差值') {
      for (let n = 3; n <= ws.rowCount; n++) ws.getCell(n, index + 1).numFmt = '0.0000000000';
    }
  });
  return ws;
}

const summary = sheet('汇总', '耕地质量等级评价单元一致性检查汇总', report['汇总']);
const count = report['综合指数一致性'].length;
const limit = Math.max(0, Number(report['导出设置']?.['综合指数逐图斑明细上限'] ?? 10000));
const end = 2 + report['汇总'].length;
summary.getCell('C2').value = '导出说明';
summary.mergeCells(3, 3, end, 3);
summary.getCell('C3').value = `综合指数错误共${count}条；Excel展开${Math.min(count, limit)}条；未展开${count - Math.min(count, limit)}条。完整结果保留在检查JSON中。`;
summary.getCell('C3').alignment = {wrapText: true, vertical: 'middle'};
summary.getColumn(3).width = 42;
summary.getColumn(1).width = 54;
const isLoess = Object.hasOwn(report, '原始指标范围异常');
const title = end + (isLoess ? 2 : 1);
summary.mergeCells(title, 1, title, 3);
summary.getCell(title, 1).value = '县域平均质量等级（面积加权）';
const h = title + 1;
const average = report['县域平均等级'][0];
summary.getRow(h).values = ['项目', '数值'];
summary.getRow(h + 1).values = ['分子（复算质量等级×耕地平差面积）', average['分子（复算质量等级×耕地平差面积）']];
summary.getRow(h + 2).values = ['耕地平差面积总和（平方米）', average['耕地平差面积总和（平方米）']];
summary.getRow(h + 3).values = ['平均等级', {formula: isLoess ? `IFERROR(B${h + 1}/B${h + 2},"")` : `B${h + 1}/B${h + 2}`, result: average['平均等级'] ?? ''}];
for (let n = h + 1; n <= h + 3; n++) summary.getCell(n, 2).numFmt = '0.0000';
sheet('错误图斑汇总', '各项一致性检查错误图斑汇总（每图斑一行）', (isLoess ? mergePolygonErrors : mergeQinling)(report));
sheet('土种质地多样性', '土种耕层质地多样性检查', report['土种质地多样性']);
await fs.mkdir(path.dirname(output), {recursive: true});
await workbook.xlsx.writeFile(output);
