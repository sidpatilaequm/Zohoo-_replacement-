import { useState, useEffect } from 'react'
import { useFy } from '../lib/fy'
import { useAuth } from '../lib/auth'
import {
  Panel,
  Table,
  useLoad,
  Loading,
  ErrorBox,
  FinancialYearPicker,
  DateRangePicker,
} from '../components/ui'
import { inr, gd } from '../lib/fmt'
import { downloadExcel } from '../lib/excel'
import GstFiling from '../components/GstFiling'
import SalesReport, { SALES_REPORTS } from '../components/SalesReport'

const REPORTS = [
  { key: 'crec', label: 'Customer outstanding — receivables' },
  { key: 'vpay', label: 'Vendor outstanding — payables' },
  { key: 'marg', label: 'Margin by material' },
  { key: 'gst', label: 'GST filing — GSTR-1 (A), GSTR-3B (B), A − B' },
  ...SALES_REPORTS,
]


export default function Reports() {
  const { api } = useAuth()
  const [kind, setKind] = useState('crec')
  const [q, setQ] = useState('')
  const [sort, setSort] = useState({ key: '', dir: 'asc' })
  const fys = useLoad(() => api.financialYears())

  // v5.0: opens on the year chosen at the top, and follows it
  const top = useFy()
  const [financialYear, setFinancialYear] = useState(top.param)
  useEffect(() => { setFinancialYear(top.param) }, [top.param])
  const [dateRange, setDateRange] = useState('')

  // Empty selection means all financial years.
  const years = fys.data || []
  const selectedYear = financialYear

  const localToday = () => {
    const d = new Date()
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  }

  const today = localToday()
  const filters = {
    financialYear: selectedYear,
    dateRange,
    today,
  }

  const rec = useLoad(
    () => api.receivables(filters),
    [selectedYear, dateRange, today]
  )
  const pay = useLoad(
    () => api.payables(filters),
    [selectedYear, dateRange, today]
  )
  const mar = useLoad(
    () => api.margin(filters),
    [selectedYear, dateRange, today]
  )

  if (kind.startsWith('sales_')) {
    return (
      <SalesReport
        kind={kind}
        selector={
          <select value={kind} onChange={e => setKind(e.target.value)}
            style={{ padding: '7px 10px', border: '1px solid var(--line2)', borderRadius: 7 }}>
            {REPORTS.map(r => (
              <option key={r.key} value={r.key}>{r.label}</option>
            ))}
          </select>
        }
      />
    )
  }

  const busy = fys.loading || rec.loading || pay.loading || mar.loading ||
    false

  if (busy) return <Loading />

  const anyErr = rec.error || pay.error || mar.error || fys.error
  if (anyErr) return <ErrorBox>{anyErr}</ErrorBox>

  function excel(rows, head, file, sheet) {
    downloadExcel(rows, head, file, sheet)
  }

  const toggleSort = key => setSort(s => s.key === key
    ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' }
    : { key, dir: 'asc' })
  const sortHead = (label, key, align) => ({
    label: <span style={{ cursor: 'pointer', userSelect: 'none' }} onClick={() => toggleSort(key)}>
      {label}{sort.key === key ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : ''}
    </span>,
    align,
  })
  const filterAndSort = (rows, fields) => {
    const term = q.trim().toLowerCase()
    let out = !term ? (rows || []) : (rows || []).filter(r =>
      fields.some(f => String(r[f] ?? '').toLowerCase().includes(term)))
    if (sort.key) {
      out = [...out].sort((a, b) => {
        const av = a[sort.key], bv = b[sort.key]
        if (av == null && bv == null) return 0
        if (av == null) return 1
        if (bv == null) return -1
        const cmp = (typeof av === 'number' && typeof bv === 'number')
          ? av - bv
          : String(av).localeCompare(String(bv), undefined, { numeric: true })
        return sort.dir === 'asc' ? cmp : -cmp
      })
    }
    return out
  }
  const recRows = filterAndSort(rec.data, ['customer', 'doc_no', 'doc_date', 'due_date'])
  const payRows = filterAndSort(pay.data, ['vendor', 'doc_no', 'doc_date', 'due_date'])
  const marRows = filterAndSort(mar.data, ['code', 'descr'])

  const download = () => {
    if (kind === 'crec') excel(recRows.map(r => [r.customer, r.doc_no, gd(r.doc_date),
    gd(r.due_date), r.total, r.received, r.outstanding]),
      ['Customer', 'Invoice', 'Date', 'Due', 'Total', 'Received', 'Outstanding'], 'receivables.xls', 'Receivables')
    else if (kind === 'vpay') excel(payRows.map(r => [r.vendor, r.doc_no, gd(r.doc_date),
    gd(r.due_date), r.total, r.paid, r.outstanding]),
      ['Vendor', 'Invoice', 'Date', 'Due', 'Total', 'Paid', 'Outstanding'], 'payables.xls', 'Payables')
    else excel(marRows.map(r => [r.code, r.descr, r.sold_qty, r.sales_value,
    r.bought_qty, r.purchase_value, r.margin, r.margin_pct]),
      ['Material', 'Description', 'Sold qty', 'Sales value', 'Bought qty',
        'Purchase value', 'Margin', 'Margin %'], 'margin.xls', 'Margin')
  }



  const picker = (
    <>
      <select value={kind} onChange={e => setKind(e.target.value)}
        style={{ padding: '7px 10px', border: '1px solid var(--line2)', borderRadius: 7 }}>
        {REPORTS.map(r => (
          <option key={r.key} value={r.key}>{r.label}</option>
        ))}
      </select>

      {kind !== 'gst' && (
        <>
          <FinancialYearPicker
            value={selectedYear}
            onChange={setFinancialYear}
            years={years}
          />
          <DateRangePicker
            value={dateRange}
            onChange={setDateRange}
          />
          <input
            placeholder="Filter / search..."
            value={q}
            onChange={e => setQ(e.target.value)}
            style={{ padding: '6px 10px', border: '1px solid var(--line2)', borderRadius: 7, minWidth: 160 }}
          />
          <button type="button" className="btn btn-sm"
            onClick={() => setSort({ key: kind === 'crec' ? 'customer' : kind === 'vpay' ? 'vendor' : 'code', dir: 'asc' })}>
            Sort A → Z
          </button>
          <button type="button" className="btn btn-sm"
            onClick={() => setSort({ key: kind === 'crec' ? 'customer' : kind === 'vpay' ? 'vendor' : 'code', dir: 'desc' })}>
            Sort Z → A
          </button>
        </>
      )}
    </>
  )


  if (kind === 'gst') return (<>
    <Panel title="Reports" right={picker}>
      <span className="fine">GSTR-1 is built from the tax invoices on file (cancelled ones excluded and
        reported in table 13) and downloads in the portal's upload formats. Upload the GSTR-3B you filed
        and the third panel shows A − B head by head.</span>
    </Panel>
    <GstFiling />
  </>)

  return (
    <Panel title="Reports" right={<>
      {picker}
      <button className="btn btn-sm" onClick={download}>Export Excel</button></>} bodyless>

      {kind === 'crec' && (
        <Table head={[sortHead('Customer', 'customer'), sortHead('Invoice', 'doc_no'), sortHead('Date', 'doc_date'), sortHead('Due', 'due_date'),
          sortHead('Total', 'total', 'r'), sortHead('Received', 'received', 'r'), sortHead('Outstanding', 'outstanding', 'r')]}
          empty="Nothing outstanding.">
          {recRows.map(r => (
            <tr key={r.doc_no}><td>{r.customer}</td><td className="mono">{r.doc_no}</td>
              <td className="mono">{gd(r.doc_date)}</td><td className="mono">{gd(r.due_date)}</td>
              <td className="r mono">{inr(r.total)}</td><td className="r mono">{inr(r.received)}</td>
              <td className="r mono"><b>{inr(r.outstanding)}</b></td></tr>))}
        </Table>)}

      {kind === 'vpay' && (
        <Table head={[sortHead('Vendor', 'vendor'), sortHead('Invoice', 'doc_no'), sortHead('Date', 'doc_date'), sortHead('Due', 'due_date'),
          sortHead('Total', 'total', 'r'), sortHead('Paid', 'paid', 'r'), sortHead('Outstanding', 'outstanding', 'r')]}
          empty="Nothing outstanding.">
          {payRows.map(r => (
            <tr key={r.doc_no}><td>{r.vendor}</td><td className="mono">{r.doc_no}</td>
              <td className="mono">{gd(r.doc_date)}</td><td className="mono">{gd(r.due_date)}</td>
              <td className="r mono">{inr(r.total)}</td><td className="r mono">{inr(r.paid)}</td>
              <td className="r mono"><b>{inr(r.outstanding)}</b></td></tr>))}
        </Table>)}

      {kind === 'marg' && (
        <Table head={[sortHead('Material', 'code'), sortHead('Description', 'descr'), sortHead('Sold', 'sold_qty', 'r'),
          sortHead('Sales value', 'sales_value', 'r'), sortHead('Bought', 'bought_qty', 'r'),
          sortHead('Purchase value', 'purchase_value', 'r'), sortHead('Margin', 'margin', 'r'),
          sortHead('Margin %', 'margin_pct', 'r')]} empty="No movement yet.">
          {marRows.map(r => (
            <tr key={r.code}><td className="mono"><b>{r.code}</b></td><td>{r.descr}</td>
              <td className="r mono">{r.sold_qty}</td><td className="r mono">{inr(r.sales_value)}</td>
              <td className="r mono">{r.bought_qty}</td><td className="r mono">{inr(r.purchase_value)}</td>
              <td className="r mono" style={r.margin < 0 ? { color: 'var(--red)' } : {}}>
                <b>{inr(r.margin)}</b></td>
              <td className="r mono">{r.margin_pct === null ? '—' : r.margin_pct + '%'}</td></tr>))}
        </Table>)}
    </Panel>
  )
}
