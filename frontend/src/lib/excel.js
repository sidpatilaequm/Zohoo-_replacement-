const esc = v => String(v ?? '')
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;')

/**
 * Download an array of rows as a formatted Excel (.xls) workbook.
 * Numeric values are written as Excel Number cells with #,##0.00 formatting;
 * headers are styled bold with a dark-green background.
 */
export function downloadExcel(rows, head, filename, sheetName = 'Report') {
  const widths = head.map((h, i) => {
    const maxLen = Math.max(
      String(h).length,
      ...rows.map(r => String(r[i] ?? '').length)
    )
    return Math.min(48, Math.max(10, maxLen + 4))
  })

  const colsXml = widths.map(w => `<Column ss:Width="${w * 6.5}"/>`).join('')
  const headXml = `<Row ss:Height="22">${head.map(h =>
    `<Cell ss:StyleID="hdr"><Data ss:Type="String">${esc(h)}</Data></Cell>`
  ).join('')}</Row>`

  const bodyXml = rows.map(r =>
    `<Row>${r.map(v => {
      if (v !== '' && v !== null && v !== undefined && typeof v === 'number' && !Number.isNaN(v)) {
        return `<Cell ss:StyleID="num"><Data ss:Type="Number">${v}</Data></Cell>`
      }
      if (typeof v === 'string' && /^-?\d+(\.\d+)?$/.test(v.trim()) && v.trim().length < 15) {
        return `<Cell ss:StyleID="num"><Data ss:Type="Number">${Number(v.trim())}</Data></Cell>`
      }
      return `<Cell ss:StyleID="txt"><Data ss:Type="String">${esc(v)}</Data></Cell>`
    }).join('')}</Row>`
  ).join('')

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
 <Styles>
  <Style ss:ID="hdr">
   <Font ss:Bold="1" ss:Color="#FFFFFF" ss:Size="10"/>
   <Interior ss:Color="#12211C" ss:Pattern="Solid"/>
   <Alignment ss:Vertical="Center"/>
  </Style>
  <Style ss:ID="txt">
   <Font ss:Size="10"/>
   <Alignment ss:Vertical="Center"/>
  </Style>
  <Style ss:ID="num">
   <Font ss:Size="10"/>
   <NumberFormat ss:Format="#,##0.00"/>
   <Alignment ss:Horizontal="Right" ss:Vertical="Center"/>
  </Style>
 </Styles>
 <Worksheet ss:Name="${esc(sheetName.slice(0, 31))}">
  <Table>${colsXml}${headXml}${bodyXml}</Table>
 </Worksheet>
</Workbook>`

  const outName = filename.replace(/\.csv$/i, '.xls')
  const url = URL.createObjectURL(new Blob([xml], { type: 'application/vnd.ms-excel' }))
  const a = document.createElement('a')
  a.href = url
  a.download = outName.endsWith('.xls') ? outName : `${outName}.xls`
  a.click()
  URL.revokeObjectURL(url)
}
