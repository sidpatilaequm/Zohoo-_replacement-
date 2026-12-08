import { useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../lib/auth'
import { useFy } from '../lib/fy'
import { Panel, Table, Tag, Alert, Field, useLoad, Loading, ErrorBox, useFlash } from '../components/ui'
import { gd, today } from '../lib/fmt'

/* v5.4 — Financial Statements.
 *
 * Prior years   the signed accounts of earlier years, typed in line by line
 * Statements    balance sheet, profit and loss and cash flow: two earlier
 *               years as entered, this year from the books, and this year
 *               projected to its end
 * Assumptions   what the projection rests on, and manual journals
 * Mapping       which statement line each vendor and expense head goes to
 * TDS           what is to be paid and what is expected back as credit
 * GST           liability against what has been paid, month by month
 *
 * Every amount is held in rupees. The unit picker only changes how amounts
 * are shown and typed. */

const UNITS = [
  { key: 1, label: '₹', name: 'rupees' },
  { key: 1000, label: '₹ thousands', name: 'thousands' },
  { key: 100000, label: '₹ lakhs', name: 'lakhs' },
]
const TABS = [
  ['stmt', 'Statements'], ['prior', 'Prior years'], ['assume', 'Assumptions and journals'],
  ['map', 'Mapping'], ['tds', 'TDS — to pay and to collect'], ['gst', 'GST reconciliation'],
]
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const ml = p => { const [y, m] = p.split('-'); return `${MON[+m - 1]} ${y}` }
const SEL = { padding: '7px 10px', border: '1px solid var(--line2)', borderRadius: 7 }

const prevFy = fy => { const y = parseInt(fy, 10) - 1; return fy.includes('-') ? `${y}-${String(y + 1).slice(-2)}` : String(y) }

function saveCsv(rows, file) {
  const text = rows.map(r => r.map(c => `"${String(c ?? '').replace(/"/g, '""')}"`).join(',')).join('\r\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob(['﻿' + text], { type: 'text/csv' }))
  a.download = file
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

/** Splits one CSV line, honouring quotes. */
function csvLine(line) {
  const out = []; let cur = ''; let q = false
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]
    if (q) { if (ch === '"' && line[i + 1] === '"') { cur += '"'; i++ } else if (ch === '"') q = false; else cur += ch }
    else if (ch === '"') q = true
    else if (ch === ',') { out.push(cur); cur = '' }
    else cur += ch
  }
  out.push(cur)
  return out.map(x => x.trim())
}

export default function FinancialStatements() {
  const { api } = useAuth()
  const top = useFy()
  const years = useLoad(() => api.finYears())
  const chart = useLoad(() => api.finChart())
  const [fy, setFy] = useState('')
  const [unit, setUnit] = useState(1000)
  const [tab, setTab] = useState('stmt')
  const [rev, setRev] = useState(0)          // bumped when something saved changes the statements

  useEffect(() => { setFy(top.fy || top.current) }, [top.fy, top.current])

  const u = UNITS.find(x => x.key === unit)
  const fmt = useMemo(() => {
    const f = n => {
      const v = Number(n || 0) / unit
      if (Math.abs(v) < 0.005) return '–'
      const s = Math.abs(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      return v < 0 ? `(${s})` : s
    }
    f.raw = n => Math.round(Number(n || 0) / unit * 100) / 100
    return f
  }, [unit])

  if (years.loading || chart.loading || !fy) return <Loading />
  if (years.error || chart.error) return <ErrorBox>{years.error || chart.error}</ErrorBox>

  const labels = [...new Set([fy, ...years.data.map(y => y.fy)])].sort().reverse()
  const ctx = { api, fy, unit, u, fmt, chart: chart.data, rev, bump: () => { setRev(x => x + 1); years.reload() } }

  return (<>
    <Panel title="Financial Statements" right={<>
      <span className="fine">Year</span>
      <select style={SEL} value={fy} onChange={e => setFy(e.target.value)} aria-label="Financial year">
        {labels.map(l => <option key={l} value={l}>FY {l}{years.data.find(y => y.fy === l)?.current ? ' (current)' : ''}</option>)}
      </select>
      <span className="fine">Show in</span>
      <select style={SEL} value={unit} onChange={e => setUnit(Number(e.target.value))} aria-label="Unit">
        {UNITS.map(x => <option key={x.key} value={x.key}>{x.label}</option>)}
      </select></>}>
      <span className="fine">Enter the last two years from the signed accounts under <b>Prior years</b>. FY {fy} is then
        built from the customer invoices, vendor invoices, bank lines and card spends on file, opening from
        FY {prevFy(fy)}’s closing balance sheet, and run on to the year end at the rate seen so far. Nothing here
        posts or files anything.</span>
    </Panel>
    <div className="tabs2 wrap2">
      {TABS.map(([k, l]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>)}
    </div>
    {tab === 'stmt' && <Statements {...ctx} goto={setTab} />}
    {tab === 'prior' && <PriorYears {...ctx} />}
    {tab === 'assume' && <Assumptions {...ctx} />}
    {tab === 'map' && <Mapping {...ctx} />}
    {tab === 'tds' && <TdsProjection {...ctx} />}
    {tab === 'gst' && <GstRecon {...ctx} />}
  </>)
}

/* ------------------------------------------------------------ statements */

function Checks({ checks }) {
  const warn = checks.filter(c => c.level === 'warn')
  const info = checks.filter(c => c.level !== 'warn')
  const [open, setOpen] = useState(false)
  return (<>
    {warn.length > 0 && <Alert kind="warn"><b>To look at</b>
      <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>{warn.map((c, i) => <li key={i}>{c.text}</li>)}</ul></Alert>}
    <div className="fine" style={{ margin: '0 2px 12px' }}>
      <button className="btn btn-sm" onClick={() => setOpen(o => !o)}>{open ? 'Hide' : 'Show'} how these figures are arrived at ({info.length})</button>
      {open && <ul style={{ margin: '8px 0 0', paddingLeft: 18, fontSize: 12, color: 'var(--muted)' }}>
        {info.map((c, i) => <li key={i}>{c.text}</li>)}</ul>}
    </div>
  </>)
}

function StatementTable({ title, rows, columns, sources, fmt, showEmpty, file, note }) {
  const [open, setOpen] = useState({})
  const shown = rows.filter(r => r.type === 'head' || showEmpty || r.strong || r.values.some(v => Math.abs(v) >= 0.005))
  // a heading with no lines under it says nothing
  const visible = shown.filter((r, i) => r.type !== 'head' || (shown[i + 1] && shown[i + 1].type !== 'total'
    && !(shown[i + 1].type === 'head' && shown[i + 2]?.type !== 'line' && shown[i + 2]?.type !== 'head')))
  const exportCsv = () => saveCsv([
    ['Particulars', ...columns.map(c => `${c.label} (${c.sub})`)],
    ...rows.filter(r => r.type !== 'line' || r.values.some(v => Math.abs(v) >= 0.005))
      .map(r => r.type === 'head' ? [r.label] : [r.label, ...r.values.map(fmt.raw)])], file)
  return (
    <Panel title={title} bodyless right={<button className="btn btn-sm" onClick={exportCsv}>Export CSV</button>}>
      <div className="scroll"><table className="fs">
        <thead><tr><th>Particulars</th>
          {columns.map(c => <th key={c.key} className={'r' + (c.key === 'projected' ? ' proj' : '')}>
            {c.label}<span className="sub">{c.sub}</span></th>)}</tr></thead>
        <tbody>
          {visible.map((r, i) => {
            if (r.type === 'head') return <tr key={i} className="fs-head"><td colSpan={columns.length + 1}>{r.label}</td></tr>
            const src = r.code && sources ? [['actual', sources.actual?.[r.code]], ['projected', sources.projected?.[r.code]]] : []
            const can = src.some(([, s]) => s && s.length)
            const cls = r.type === 'total' ? (r.strong ? 'fs-strong' : 'fs-total') : 'fs-line' + (can ? ' can' : '')
            return [
              <tr key={i} className={cls} onClick={can ? () => setOpen(o => ({ ...o, [r.code]: !o[r.code] })) : undefined}
                title={can ? 'Click to see where this figure comes from' : undefined}>
                <td>{r.label}{can && <span className="fine"> {open[r.code] ? '▾' : '▸'}</span>}</td>
                {r.values.map((v, j) => <td key={j} className={'r mono' + (columns[j].key === 'projected' ? ' proj' : '')
                  + (v < -0.005 ? ' neg' : '')}>{fmt(v)}</td>)}
              </tr>,
              ...(can && open[r.code] ? (() => {
                const names = [...new Set(src.flatMap(([, s]) => (s || []).map(x => x.source)))]
                return names.map(n => <tr key={i + n} className="fs-src"><td>{n}</td>
                  {columns.map(c => {
                    const hit = c.key === 'actual' || c.key === 'projected'
                      ? (sources[c.key]?.[r.code] || []).find(x => x.source === n) : null
                    return <td key={c.key} className="r mono">{hit ? fmt(hit.amount) : ''}</td>
                  })}</tr>)
              })() : []),
            ]
          })}
        </tbody>
      </table></div>
      {note && <div className="fine" style={{ padding: '8px 16px 12px' }}>{note}</div>}
    </Panel>)
}

function Statements({ api, fy, u, fmt, rev, goto }) {
  const s = useLoad(() => api.finStatements(fy), [fy, rev])
  const [showEmpty, setShowEmpty] = useState(false)
  if (s.loading) return <Loading />
  if (s.error) return <ErrorBox>{s.error}</ErrorBox>
  const d = s.data
  const [c2, c1] = d.columns
  const val = (key, label, col) => (d[key].find(r => r.label === label)?.values || [])[col] || 0
  const off = d.balance_difference.map((x, i) => [d.columns[i], x]).filter(([c, x], i) => i > 1 ? Math.abs(x) >= 1 : (c.entered && Math.abs(x) > 1000))
  return (<>
    {!c1.entered && <Alert kind="warn">FY {c1.label.slice(3)} has not been entered, so FY {d.fy} opens from nil.{' '}
      <button className="btn btn-sm" onClick={() => goto('prior')}>Enter prior years</button></Alert>}
    {c1.entered && !c2.entered && <Alert kind="warn">Only one earlier year is entered. Add {c2.label} under Prior years
      for a two-year comparison and a cash flow for {c1.label}.</Alert>}
    <Panel bodyless>
      <div className="kpis">
        <div className="kpi"><div className="k">Revenue — books to {gd(d.as_of)}</div>
          <div className="v">{fmt(val('pl', 'Total income', 2))}</div>
          <div className="s">{d.counts.invoices} invoices · {d.days_elapsed} days</div></div>
        <div className="kpi"><div className="k">Profit before tax — to date</div>
          <div className="v">{fmt(val('pl', 'Profit / (loss) before tax', 2))}</div>
          <div className="s">{d.counts.vendor_invoices} vendor invoices · {d.counts.bank_lines} bank lines</div></div>
        <div className="kpi ok"><div className="k">Revenue — {d.complete ? 'full year' : 'projected'}</div>
          <div className="v">{fmt(val('pl', 'Total income', 3))}</div>
          <div className="s">{d.complete ? 'year complete' : `${d.days_left} days still to run`}</div></div>
        <div className="kpi ok"><div className="k">Profit after tax — {d.complete ? 'full year' : 'projected'}</div>
          <div className="v">{fmt(val('pl', 'Profit / (loss) for the year', 3))}</div>
          <div className="s">tax provided {fmt(d.tax.projected)}</div></div>
        <div className="kpi ok"><div className="k">Cash at year end — {d.complete ? 'books' : 'projected'}</div>
          <div className="v">{fmt(val('cf', 'Cash and cash equivalents at the end of the year', 3))}</div>
          <div className="s">now {fmt(val('cf', 'Cash and cash equivalents at the end of the year', 2))}</div></div>
      </div>
      <div className="fine" style={{ padding: '0 16px 12px' }}>Amounts in {u.name}. Brackets are negative.
        Click a line to see what it is made of.{' '}
        <label style={{ marginLeft: 10 }}><input type="checkbox" checked={showEmpty}
          onChange={e => setShowEmpty(e.target.checked)} /> Show lines with no amount</label></div>
    </Panel>
    {off.length > 0 && <Alert kind="bad">{off.map(([c, x]) =>
      `${c.label} (${c.sub}): assets and liabilities differ by ₹${Math.abs(x).toLocaleString('en-IN')}`).join(' · ')}.
      Check the figures under Prior years.</Alert>}
    <Checks checks={d.checks} />
    <StatementTable title="Statement of profit and loss" rows={d.pl} columns={d.columns} sources={d.sources}
      fmt={fmt} showEmpty={showEmpty} file={`profit-and-loss-FY${d.fy}.csv`} />
    <StatementTable title="Balance sheet" rows={d.bs} columns={d.columns} sources={d.sources}
      fmt={fmt} showEmpty={showEmpty} file={`balance-sheet-FY${d.fy}.csv`}
      note={`FY ${d.fy} columns are as at ${gd(d.as_of)} and as projected at ${gd(d.end)}.`} />
    <StatementTable title="Cash flow statement (indirect method)" rows={d.cf} columns={d.columns}
      fmt={fmt} showEmpty={showEmpty} file={`cash-flow-FY${d.fy}.csv`}
      note={Object.entries(d.cf_basis).map(([k, v]) => `FY ${k}: ${v}`).join(' · ')
        + ` · FY ${d.fy}: worked out from the opening and closing balance sheets.`} />
  </>)
}

/* ------------------------------------------------------------ prior years */

function PriorYears({ api, fy, unit, u, fmt, chart, bump }) {
  const y1 = prevFy(fy), y2 = prevFy(y1)
  const cols = [y2, y1]
  const load = useLoad(() => Promise.all(cols.map(y => api.finYear(y))), [fy])
  const [vals, setVals] = useState({})
  const [meta, setMeta] = useState({})
  const [busy, setBusy] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [flash, show] = useFlash()
  const fileRef = useRef(null)
  const [fileUnit, setFileUnit] = useState(1000)

  useEffect(() => {
    if (!load.data) return
    setVals(Object.fromEntries(load.data.map(y => [y.fy, { ...y.values }])))
    setMeta(Object.fromEntries(load.data.map(y => [y.fy, { basis: y.basis, notes: y.notes || '', by: y.updated_by, at: y.updated_at, entered: y.entered }])))
    setDirty(false)
  }, [load.data])

  if (load.loading) return <Loading />
  if (load.error) return <ErrorBox>{load.error}</ErrorBox>

  const get = (y, c) => vals[y]?.[c]
  const set = (y, c, text) => {
    const n = parseFloat(text)
    setVals(v => ({ ...v, [y]: { ...v[y], [c]: Number.isFinite(n) ? Math.round(n * unit * 100) / 100 : undefined } }))
    setDirty(true)
  }
  const sum = (y, lines) => lines.reduce((t, l) => t + (Number(get(y, l.code)) || 0), 0)
  const L = chart.bs.filter(l => l.side === 'L'), A = chart.bs.filter(l => l.side === 'A')
  const inc = chart.pl.filter(l => l.kind === 'I'), exp = chart.pl.filter(l => l.kind === 'E'), tax = chart.pl.filter(l => l.kind === 'T')
  const cash = y => (Number(get(y, 'CASH_BANK')) || 0) + (Number(get(y, 'CASH_HAND')) || 0)

  const groups = lines => [...new Set(lines.map(l => l.group))].map(g => [g, lines.filter(l => l.group === g)])
  const input = (y, c) => (
    <input className="fs-in" type="number" step="any" aria-label={`${c} FY ${y}`}
      value={get(y, c) == null ? '' : fmt.raw(get(y, c))} onChange={e => set(y, c, e.target.value)} />)
  const lineRow = l => <tr key={l.code} className="fs-line"><td>{l.label}</td>
    {cols.map(y => <td key={y} className="r">{input(y, l.code)}</td>)}</tr>
  const headRow = t => <tr key={'h' + t} className="fs-head"><td colSpan={3}>{t}</td></tr>
  const totalRow = (t, fn, strong) => <tr key={'t' + t} className={strong ? 'fs-strong' : 'fs-total'}><td>{t}</td>
    {cols.map(y => <td key={y} className={'r mono' + (fn(y) < 0 ? ' neg' : '')}>{fmt(fn(y))}</td>)}</tr>
  const block = lines => groups(lines).flatMap(([g, ls]) => [headRow(g), ...ls.map(lineRow), totalRow(`Total ${g.toLowerCase()}`, y => sum(y, ls))])
  const thead = <thead><tr><th>Particulars</th>{cols.map(y => <th key={y} className="r">FY {y}<span className="sub">in {u.name}</span></th>)}</tr></thead>

  async function save() {
    setBusy(true)
    try {
      for (const y of cols) {
        const values = Object.fromEntries(Object.entries(vals[y] || {}).filter(([, v]) => v != null && Number.isFinite(v)))
        if (!Object.keys(values).length && !meta[y]?.entered) continue
        await api.saveFinYear(y, { basis: meta[y]?.basis || 'AUDITED', notes: meta[y]?.notes || null, values })
      }
      show('Saved. The statements now open from these figures.')
      load.reload(); bump()
    } catch (x) { show(x.message, 'bad') } finally { setBusy(false) }
  }

  function exportCsv() {
    const rows = [['#unit', u.name, `Amounts in ${u.name}. Liabilities, income and expenses positive; a deficit in reserves negative. Cash flow: inflows positive.`, ''],
      ['line_code', 'label', ...cols.map(y => `FY${y}`)]]
    for (const l of [...chart.bs, ...chart.pl, ...chart.cf]) {
      rows.push([l.code, l.label, ...cols.map(y => get(y, l.code) == null ? '' : fmt.raw(get(y, l.code)))])
    }
    saveCsv(rows, `financial-statements-FY${y2}-FY${y1}.csv`)
  }

  async function importCsv(file) {
    try {
      const lines = (await file.text()).replace(/^﻿/, '').split(/\r?\n/).filter(x => x.trim()).map(csvLine)
      let mult = fileUnit
      const meta0 = lines.find(r => r[0].toLowerCase() === '#unit')
      if (meta0) mult = { rupees: 1, thousands: 1000, lakhs: 100000 }[(meta0[1] || '').toLowerCase()] || fileUnit
      const head = lines.find(r => r[0].toLowerCase() === 'line_code')
      if (!head) throw new Error('The file needs a header row starting with line_code, label and then one column per year (FY2025-26).')
      const yearCols = head.map((h, i) => [h.replace(/^FY\s*/i, ''), i]).filter(([h, i]) => i >= 2 && cols.includes(h))
      if (!yearCols.length) throw new Error(`None of the year columns is FY${y2} or FY${y1}. Choose the year at the top so these are the two years before it.`)
      const known = new Set([...chart.bs, ...chart.pl, ...chart.cf].map(l => l.code))
      const next = { ...vals }; let n = 0; const unknown = []
      for (const r of lines) {
        if (r[0].startsWith('#') || r === head) continue
        if (!known.has(r[0])) { unknown.push(r[0]); continue }
        for (const [y, i] of yearCols) {
          const v = parseFloat((r[i] || '').replace(/,/g, ''))
          if (!Number.isFinite(v)) continue
          next[y] = { ...next[y], [r[0]]: Math.round(v * mult * 100) / 100 }; n++
        }
      }
      setVals(next); setDirty(true)
      show(`${n} figures read for ${yearCols.map(([y]) => 'FY ' + y).join(' and ')} (file in ${UNITS.find(x => x.key === mult).name}). `
        + (unknown.length ? `Skipped unknown lines: ${unknown.slice(0, 5).join(', ')}. ` : '') + 'Check the totals, then Save.')
    } catch (x) { show(x.message, 'bad') }
    if (fileRef.current) fileRef.current.value = ''
  }

  const diff = y => sum(y, A) - sum(y, L)
  const pbt = y => sum(y, inc) - sum(y, exp)
  const cfGroups = groups(chart.cf)
  const cfNet = y => sum(y, chart.cf)
  const cfEntered = y => chart.cf.some(l => get(y, l.code) != null)

  return (<>
    {flash}
    <Panel title={`Prior years — FY ${y2} and FY ${y1}`} right={<>
      <span className="fine">File amounts in</span>
      <select style={SEL} value={fileUnit} onChange={e => setFileUnit(Number(e.target.value))} aria-label="Unit of the file">
        {UNITS.map(x => <option key={x.key} value={x.key}>{x.label}</option>)}</select>
      <input ref={fileRef} type="file" accept=".csv,text/csv" style={{ display: 'none' }}
        onChange={e => e.target.files[0] && importCsv(e.target.files[0])} />
      <button className="btn btn-sm" onClick={() => fileRef.current.click()}>Import CSV</button>
      <button className="btn btn-sm" onClick={exportCsv}>Download as CSV</button>
      <button className="btn btn-sm btn-a" disabled={busy || !dirty} onClick={save}>{busy ? 'Saving…' : 'Save'}</button></>}>
      <div className="fine" style={{ marginBottom: 10 }}>Type the figures from the signed accounts, in {u.name} (change the
        unit at the top). Liabilities, income and expenses are entered as positive numbers; an accumulated deficit in
        reserves as a negative one. Leave a line blank if the accounts do not have it. FY {y1}’s balance sheet is what
        FY {fy} opens from. A file downloaded here can be filled in a spreadsheet and imported back; a unit named in the
        file itself is used over the one chosen above.</div>
      <div className="row">
        {cols.map(y => <Field key={y} label={`FY ${y} — these figures are`}
          hint={meta[y]?.by ? `Last saved by ${meta[y].by}${meta[y].at ? ' on ' + gd(meta[y].at) : ''}` : 'Not entered yet'}>
          <select value={meta[y]?.basis || 'AUDITED'} onChange={e => { setMeta(m => ({ ...m, [y]: { ...m[y], basis: e.target.value } })); setDirty(true) }}>
            <option value="AUDITED">Audited — from the signed accounts</option>
            <option value="PROVISIONAL">Provisional — not yet signed</option></select></Field>)}
        {cols.map(y => <Field key={'n' + y} label={`FY ${y} — note`}>
          <input value={meta[y]?.notes || ''} maxLength={400} placeholder="Auditor, date signed, UDIN…"
            onChange={e => { setMeta(m => ({ ...m, [y]: { ...m[y], notes: e.target.value } })); setDirty(true) }} /></Field>)}
      </div>
    </Panel>

    {cols.some(y => Math.abs(diff(y)) >= 0.5 && (sum(y, A) || sum(y, L))) && <Alert kind="warn">
      {cols.filter(y => Math.abs(diff(y)) >= 0.5 && (sum(y, A) || sum(y, L))).map(y =>
        `FY ${y}: total assets less total equity and liabilities is ₹${diff(y).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`).join(' · ')}.
      A few rupees is rounding in accounts printed in thousands and is carried in suspense; anything larger is a figure to recheck.</Alert>}

    <Panel title="Balance sheet" bodyless>
      <div className="scroll"><table className="fs">{thead}<tbody>
        {headRow('EQUITY AND LIABILITIES')}{block(L)}{totalRow('TOTAL EQUITY AND LIABILITIES', y => sum(y, L), true)}
        {headRow('ASSETS')}{block(A)}{totalRow('TOTAL ASSETS', y => sum(y, A), true)}
        {totalRow('Difference (should be nil)', diff)}
      </tbody></table></div>
    </Panel>

    <Panel title="Statement of profit and loss" bodyless>
      <div className="scroll"><table className="fs">{thead}<tbody>
        {headRow('Income')}{inc.map(lineRow)}{totalRow('Total income', y => sum(y, inc), true)}
        {groups(exp).flatMap(([g, ls]) => [headRow(g), ...ls.map(lineRow)])}
        {totalRow('Total expenses', y => sum(y, exp), true)}
        {totalRow('Profit / (loss) before tax', pbt, true)}
        {headRow('Tax expense')}{tax.map(lineRow)}
        {totalRow('Profit / (loss) for the year', y => pbt(y) - sum(y, tax), true)}
      </tbody></table></div>
    </Panel>

    <Panel title="Cash flow statement" bodyless>
      <div className="fine" style={{ padding: '10px 16px 0' }}>Optional. Inflows positive, outflows negative. If nothing is
        entered for a year, its cash flow is worked out from that year’s and the previous year’s balance sheets
        — so FY {y1} needs no entry once both balance sheets above are in.</div>
      <div className="scroll"><table className="fs">{thead}<tbody>
        {cfGroups.flatMap(([g, ls]) => [headRow(g), ...ls.map(lineRow), totalRow(`Net cash from / (used in) ${g.toLowerCase()}`, y => sum(y, ls))])}
        {totalRow('Net increase / (decrease) in cash', cfNet, true)}
        <tr className="fs-total"><td>Cash and bank per the balance sheet above</td>
          {cols.map(y => <td key={y} className="r mono">{fmt(cash(y))}</td>)}</tr>
        <tr className="fs-line"><td className="fine">Check: increase in cash and bank over the previous year’s balance sheet</td>
          {cols.map((y, i) => <td key={y} className="r mono fine">{i === 0 ? 'needs FY ' + prevFy(y2) : cfEntered(y)
            ? (Math.abs(cfNet(y) - (cash(y) - cash(y2))) < 0.5 * unit ? 'agrees' : `should be ${fmt(cash(y) - cash(y2))}`) : 'will be derived'}</td>)}</tr>
      </tbody></table></div>
    </Panel>
    <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginBottom: 20 }}>
      <button className="btn btn-a" disabled={busy || !dirty} onClick={save}>{busy ? 'Saving…' : 'Save both years'}</button>
    </div>
  </>)
}

/* ------------------------------------------------- assumptions and journals */

const A_ORDER = ['depreciation_annual', 'tax_rate_pct', 'bf_loss', 'revenue_growth_pct', 'expense_growth_pct',
  'debtor_days', 'creditor_days', 'customer_tds_pct', 'open_gst_payable', 'open_tds_payable']
const A_MONEY = new Set(['depreciation_annual', 'bf_loss', 'open_gst_payable', 'open_tds_payable'])

function Assumptions({ api, fy, unit, u, fmt, chart, rev, bump }) {
  const s = useLoad(() => api.finStatements(fy), [fy, rev])
  const j = useLoad(() => api.finJournals(fy), [fy, rev])
  const [form, setForm] = useState({})
  const [flash, show] = useFlash()
  const [jf, setJf] = useState({ jdate: today(), dr_line: '', cr_line: '', amount: '', note: '' })

  useEffect(() => {
    if (!s.data) return
    setForm(Object.fromEntries(A_ORDER.map(k => [k, s.data.assumption_source[k] === 'set'
      ? String(A_MONEY.has(k) ? fmt.raw(s.data.assumptions[k]) : s.data.assumptions[k]) : ''])))
  }, [s.data, unit]) // eslint-disable-line

  if (s.loading || j.loading) return <Loading />
  if (s.error || j.error) return <ErrorBox>{s.error || j.error}</ErrorBox>
  const d = s.data

  async function save() {
    const values = {}
    for (const k of A_ORDER) {
      const n = parseFloat(form[k])
      if (Number.isFinite(n)) values[k] = A_MONEY.has(k) ? Math.round(n * unit * 100) / 100 : n
    }
    try { await api.saveFinAssumptions(fy, values); show('Assumptions saved.'); bump() }
    catch (x) { show(x.message, 'bad') }
  }
  async function addJournal(e) {
    e.preventDefault()
    try {
      await api.addFinJournal({ ...jf, amount: Math.round(parseFloat(jf.amount) * unit * 100) / 100, note: jf.note || null })
      setJf(f => ({ ...f, amount: '', note: '' })); show('Journal added.'); bump()
    } catch (x) { show(x.message, 'bad') }
  }
  const eff = k => d.assumptions[k] == null ? '—' : A_MONEY.has(k) ? fmt(d.assumptions[k])
    : `${d.assumptions[k]}${k.endsWith('_pct') ? '%' : ' days'}`
  const lineOpts = [['BS', 'Balance sheet'], ['PL', 'Profit and loss']].map(([k, l]) =>
    <optgroup key={k} label={l}>{chart.journal.filter(x => x.stmt === k).map(x => <option key={x.code} value={x.code}>{x.label}</option>)}</optgroup>)

  return (<>
    {flash}
    <Panel title={`Assumptions for FY ${fy}`} right={<button className="btn btn-sm btn-a" onClick={save}>Save assumptions</button>}>
      <div className="fine" style={{ marginBottom: 10 }}>Leave a box empty to use the figure shown beneath it. Amounts are in {u.name}.</div>
      <div className="row">
        {A_ORDER.map(k => <Field key={k} label={d.assumption_labels[k].replace('(₹)', `(${u.label})`)}
          hint={`In use: ${eff(k)} — ${d.assumption_source[k]}`}>
          <input type="number" step="any" value={form[k] ?? ''} placeholder={A_MONEY.has(k) ? String(fmt.raw(d.assumptions[k] || 0)) : String(d.assumptions[k] ?? '')}
            onChange={e => setForm(f => ({ ...f, [k]: e.target.value }))} /></Field>)}
      </div>
    </Panel>
    <Panel title={`Manual journals — FY ${fy}`} bodyless>
      <div className="fine" style={{ padding: '10px 16px 0' }}>For what the documents cannot know: an accrual, a
        provision, interest on a tax refund, deferred tax, closing stock, salaries payable. Each journal debits one line
        and credits another. Amounts in {u.name}.</div>
      <form onSubmit={addJournal} className="row" style={{ padding: '12px 16px' }}>
        <Field label="Date"><input type="date" required value={jf.jdate} onChange={e => setJf({ ...jf, jdate: e.target.value })} /></Field>
        <Field label="Debit"><select required value={jf.dr_line} onChange={e => setJf({ ...jf, dr_line: e.target.value })}>
          <option value="">Choose a line…</option>{lineOpts}</select></Field>
        <Field label="Credit"><select required value={jf.cr_line} onChange={e => setJf({ ...jf, cr_line: e.target.value })}>
          <option value="">Choose a line…</option>{lineOpts}</select></Field>
        <Field label={`Amount (${u.label})`}><input type="number" step="any" min="0" required value={jf.amount}
          onChange={e => setJf({ ...jf, amount: e.target.value })} /></Field>
        <Field label="What it is for"><input maxLength={200} value={jf.note} onChange={e => setJf({ ...jf, note: e.target.value })} /></Field>
        <div className="f"><label>&nbsp;</label><button className="btn btn-a">Add journal</button></div>
      </form>
      <Table head={['Date', 'Debit', 'Credit', { label: 'Amount', align: 'r' }, 'For', 'By', '']} empty="No journals for this year.">
        {j.data.map(r => <tr key={r.id}><td className="mono">{gd(r.jdate)}</td><td>{r.dr_label}</td><td>{r.cr_label}</td>
          <td className="r mono">{fmt(r.amount)}</td><td>{r.note}</td><td className="fine">{r.created_by}</td>
          <td><button className="rm" title="Delete this journal" onClick={() => api.delFinJournal(r.id).then(bump).catch(x => show(x.message, 'bad'))}>×</button></td></tr>)}
      </Table>
    </Panel>
  </>)
}

/* ------------------------------------------------------------------ mapping */

function Mapping({ api, chart, bump }) {
  const m = useLoad(() => api.finMapping())
  const [v, setV] = useState({}), [h, setH] = useState({})
  const [flash, show] = useFlash()
  useEffect(() => {
    if (!m.data) return
    setV(Object.fromEntries(m.data.vendors.map(x => [x.id, x.fs_line || ''])))
    setH(Object.fromEntries(m.data.heads.map(x => [x.id, x.fs_line || ''])))
  }, [m.data])
  if (m.loading) return <Loading />
  if (m.error) return <ErrorBox>{m.error}</ErrorBox>
  const label = c => chart.mappable.find(x => x.code === c)?.label || c
  const opts = chart.mappable.map(x => <option key={x.code} value={x.code}>{x.label}</option>)
  const save = () => api.saveFinMapping({ vendors: v, heads: h })
    .then(() => { show('Mapping saved.'); m.reload(); bump() }).catch(x => show(x.message, 'bad'))
  const unmapped = m.data.vendors.filter(x => !v[x.id]).length
  return (<>
    {flash}
    <Panel title="Vendors — where their invoices are reported" bodyless
      right={<><span className="fine">{unmapped} of {m.data.vendors.length} not mapped</span>
        <button className="btn btn-sm btn-a" onClick={save}>Save mapping</button></>}>
      <div className="fine" style={{ padding: '10px 16px' }}>A vendor’s invoices (before GST) go to the line chosen here. Pick
        an asset line for a vendor who supplies equipment or stock and its invoices are capitalised instead of expensed.
        Unmapped vendors fall under “{label(m.data.default_vendor_line)}”.</div>
      <Table head={['Code', 'Vendor', 'Statement line']} empty="No vendors yet.">
        {m.data.vendors.map(x => <tr key={x.id}><td className="mono">{x.code}</td><td>{x.name}</td>
          <td><select style={SEL} value={v[x.id] || ''} onChange={e => setV({ ...v, [x.id]: e.target.value })}>
            <option value="">Not mapped — {label(m.data.default_vendor_line)}</option>{opts}</select></td></tr>)}
      </Table>
    </Panel>
    <Panel title="Expense heads — employee expenses and director-card spends" bodyless>
      <div className="fine" style={{ padding: '10px 16px' }}>Left on automatic, a head is placed by its name.</div>
      <Table head={['Expense ID', 'Head', 'Statement line']} empty="No expense heads yet.">
        {m.data.heads.map(x => <tr key={x.id}><td className="mono">{x.exp_code}</td><td>{x.name}</td>
          <td><select style={SEL} value={h[x.id] || ''} onChange={e => setH({ ...h, [x.id]: e.target.value })}>
            <option value="">Automatic — {label(x.guess)}</option>{opts}</select></td></tr>)}
      </Table>
    </Panel>
  </>)
}

/* ------------------------------------------------------------ TDS projection */

const statusKind = s => /Overdue|Short/.test(s) ? 'bad' : /^Due|In progress/.test(s) ? 'warn'
  : /Paid|Deposited|Nil/.test(s) ? 'ok' : 'no'

function Kpi({ k, v, s, kind }) {
  return <div className={'kpi' + (kind ? ' ' + kind : '')}><div className="k">{k}</div><div className="v">{v}</div>
    {s && <div className="s">{s}</div>}</div>
}

function TdsProjection({ api, fy, u, fmt, rev }) {
  const t = useLoad(() => api.finTds(fy), [fy, rev])
  if (t.loading) return <Loading />
  if (t.error) return <ErrorBox>{t.error}</ErrorBox>
  const { payable: p, receivable: r, income_tax: it } = t.data
  const exportCsv = () => saveCsv([
    [`TDS projection FY ${fy} as at ${t.data.as_of} — amounts in ${u.name}`],
    [], ['TDS TO PAY — deducted from vendors'],
    ['Month', 'Deductions', 'TDS deducted', 'Deposited', 'Balance', 'Deposit due by', 'Status'],
    ...p.rows.map(x => [ml(x.month), x.count, fmt.raw(x.deducted), fmt.raw(x.deposited), fmt.raw(x.balance), x.due_date, x.status]),
    ['Opening TDS payable', '', fmt.raw(p.opening)], ['Still to deduct on unpaid vendor invoices', '', fmt.raw(p.pending_total)],
    ['Balance to deposit now', '', fmt.raw(p.balance_to_deposit)], ['Expected for the year', '', fmt.raw(p.expected_for_year)],
    [], ['Still to deduct'], ['Vendor', 'Invoice', 'Date', 'Section', 'Rate %', 'Taxable', 'To deduct'],
    ...p.pending.map(x => [x.vendor, x.invoice, x.invoice_date, x.section, x.rate, fmt.raw(x.taxable), fmt.raw(x.to_deduct)]),
    [], ['TDS TO COLLECT — deducted by customers'], ['Quarter', 'Receipts', 'Received', 'TDS', 'In Form 26AS by'],
    ...r.by_quarter.map(x => [x.quarter, x.count, fmt.raw(x.received), fmt.raw(x.tds), x.in_26as_by]),
    [], ['Expected on open invoices'], ['Customer', 'Invoice', 'Date', 'Outstanding', 'Taxable part', 'Rate %', 'Expected TDS', 'Rate basis'],
    ...r.open_invoices.map(x => [x.customer, x.invoice, x.invoice_date, fmt.raw(x.outstanding), fmt.raw(x.taxable_open), x.rate_pct, fmt.raw(x.expected_tds), x.rate_basis]),
    [], ['Deducted to date', fmt.raw(r.to_date)], ['Expected on open invoices', fmt.raw(r.on_open_invoices)],
    ['Projected on billing still to come', fmt.raw(r.projected)], ['Expected TDS credit for the year', fmt.raw(r.expected_for_year)],
    [], ['Estimated income tax for the year', fmt.raw(it.estimated_tax_for_year)], ['Net tax payable / (refundable)', fmt.raw(it.net_payable)],
  ], `tds-projection-FY${fy}.csv`)
  return (<>
    <Panel title={`TDS to pay — deducted from vendors, owed to the government · FY ${fy}`} bodyless
      right={<button className="btn btn-sm" onClick={exportCsv}>Export CSV</button>}>
      <div className="kpis">
        <Kpi k="Deducted to date" v={fmt(p.deducted_to_date)} s={`opening payable ${fmt(p.opening)}`} />
        <Kpi k="Deposited to date" v={fmt(p.deposited_to_date)} s={p.earlier_total ? `plus ${fmt(p.earlier_total)} for earlier years` : 'TDS payments on Bank Statements'} />
        <Kpi k="Balance to deposit now" v={fmt(p.balance_to_deposit)} kind={p.balance_to_deposit > 1 ? 'warn' : 'ok'}
          s={p.overdue > 1 ? `${fmt(p.overdue)} is overdue` : 'nothing overdue'} />
        <Kpi k="Still to deduct" v={fmt(p.pending_total)} s={`${p.pending.length} unpaid vendor invoice(s)`} />
        <Kpi k="Projected, rest of year" v={fmt(p.projected)} s={`${t.data.days_left} days to run`} />
        <Kpi k="Expected for the year" v={fmt(p.expected_for_year)} kind="ok" s="deducted + to deduct + projected" />
      </div>
      <Table head={['Month', { label: 'Deductions', align: 'r' }, { label: 'TDS deducted', align: 'r' }, { label: 'Deposited', align: 'r' },
        { label: 'Balance', align: 'r' }, 'Deposit due by', 'Status', 'Challans']}>
        {p.rows.map(x => <tr key={x.month} style={x.projected ? { color: 'var(--muted)' } : {}}>
          <td>{ml(x.month)}</td><td className="r mono">{x.projected ? '' : x.count}</td>
          <td className="r mono">{fmt(x.deducted)}</td><td className="r mono">{fmt(x.deposited)}</td>
          <td className="r mono"><b>{fmt(x.balance)}</b></td><td className="mono">{gd(x.due_date)}</td>
          <td><Tag kind={statusKind(x.status)}>{x.status}</Tag></td>
          <td className="fine">{x.payments.map(y => `${gd(y.date)}${y.challan_ref ? ' · ' + y.challan_ref : ''}`).join(', ')}</td></tr>)}
      </Table>
      {p.vendors_without_pan.length > 0 && <div style={{ padding: '0 16px' }}><Alert kind="warn">No PAN on file for {p.vendors_without_pan.join(', ')}.
        Section 206AA requires a higher rate where the deductee has not given a PAN.</Alert></div>}
    </Panel>
    {p.pending.length > 0 && <Panel title="Still to deduct — unpaid vendor invoices of vendors with a TDS rate" bodyless>
      <Table head={['Vendor', 'Invoice', 'Date', 'Section', { label: 'Rate %', align: 'r' }, { label: 'Taxable', align: 'r' },
        { label: 'Deducted', align: 'r' }, { label: 'To deduct', align: 'r' }]}>
        {p.pending.map(x => <tr key={x.vendor + x.invoice}><td>{x.vendor}</td><td className="mono">{x.invoice}</td>
          <td className="mono">{gd(x.invoice_date)}</td><td>{x.section}</td><td className="r mono">{x.rate}</td>
          <td className="r mono">{fmt(x.taxable)}</td><td className="r mono">{fmt(x.deducted)}</td>
          <td className="r mono"><b>{fmt(x.to_deduct)}</b></td></tr>)}
      </Table></Panel>}

    <Panel title={`TDS to collect — deducted by customers, credit against income tax · FY ${fy}`} bodyless>
      <div className="kpis">
        <Kpi k="Deducted by customers to date" v={fmt(r.to_date)} s="claim once it shows in Form 26AS" />
        <Kpi k="Expected on open invoices" v={fmt(r.on_open_invoices)} s={`${r.open_invoices.length} invoice(s) outstanding`} />
        <Kpi k="Projected, rest of year" v={fmt(r.projected)} s={`${r.rate_pct}% of ${fmt(r.projected_billing)} billing (${r.rate_basis})`} />
        <Kpi k="Expected credit for the year" v={fmt(r.expected_for_year)} kind="ok" />
        <Kpi k="Estimated income tax for the year" v={fmt(it.estimated_tax_for_year)} s={`at ${it.tax_rate_pct}% on projected profit`} />
        <Kpi k={it.net_payable >= 0 ? 'Net tax still payable' : 'Net refund expected'} v={fmt(Math.abs(it.net_payable))}
          kind={it.net_payable > 1 ? 'warn' : 'ok'} s={`brought forward from earlier years: ${fmt(it.brought_forward_advance_tax)}`} />
      </div>
      <Table head={['Quarter', { label: 'Receipts', align: 'r' }, { label: 'Received', align: 'r' }, { label: 'TDS deducted', align: 'r' }, 'Should be in 26AS by']}
        empty="No customer has deducted TDS this year.">
        {r.by_quarter.map(x => <tr key={x.quarter}><td>{x.quarter}</td><td className="r mono">{x.count}</td>
          <td className="r mono">{fmt(x.received)}</td><td className="r mono"><b>{fmt(x.tds)}</b></td>
          <td className="mono">{gd(x.in_26as_by)}</td></tr>)}
      </Table>
      {r.customers_without_pan.length > 0 && <div style={{ padding: '0 16px' }}><Alert kind="warn">No PAN on file for {r.customers_without_pan.join(', ')} — needed to trace the credit in Form 26AS.</Alert></div>}
    </Panel>
    {r.by_customer.length > 0 && <Panel title="Deducted to date, by customer" bodyless>
      <Table head={['Customer', 'PAN', { label: 'Received', align: 'r' }, { label: 'TDS deducted', align: 'r' }]}>
        {r.by_customer.map(x => <tr key={x.customer}><td>{x.customer}</td><td className="mono">{x.pan || '—'}</td>
          <td className="r mono">{fmt(x.received)}</td><td className="r mono">{fmt(x.tds)}</td></tr>)}
      </Table></Panel>}
    <Panel title="Expected on invoices still outstanding" bodyless>
      <Table head={['Customer', 'Invoice', 'Date', { label: 'Outstanding', align: 'r' }, { label: 'Taxable part', align: 'r' },
        { label: 'Rate %', align: 'r' }, { label: 'Expected TDS', align: 'r' }, 'Rate from']} empty="No customer invoice is outstanding.">
        {r.open_invoices.map(x => <tr key={x.invoice + x.invoice_date}><td>{x.customer}</td><td className="mono">{x.invoice}</td>
          <td className="mono">{gd(x.invoice_date)}</td><td className="r mono">{fmt(x.outstanding)}</td>
          <td className="r mono">{fmt(x.taxable_open)}</td><td className="r mono">{x.rate_pct}</td>
          <td className="r mono"><b>{fmt(x.expected_tds)}</b></td><td className="fine">{x.rate_basis}</td></tr>)}
      </Table>
      <ul className="notes">{t.data.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
    </Panel>
  </>)
}

/* -------------------------------------------------------- GST reconciliation */

function GstRecon({ api, fy, u, fmt, rev }) {
  const g = useLoad(() => api.finGst(fy), [fy, rev])
  if (g.loading) return <Loading />
  if (g.error) return <ErrorBox>{g.error}</ErrorBox>
  const d = g.data, s = d.summary, T = d.totals
  const exportCsv = () => saveCsv([
    [`GST reconciliation FY ${fy} as at ${d.as_of} — amounts in ${u.name}`],
    ['Month', 'Taxable value', 'Output IGST', 'Output CGST', 'Output SGST', 'Output GST', 'Input credit', 'Credit used',
      'Payable in cash', 'Paid', 'GST TDS credit', 'Balance', 'Credit carried forward', 'Due by', 'Status',
      'GSTR-3B uploaded', 'Filed output GST', 'Filed input credit', 'Books less filed (net)', 'Challans'],
    ...d.rows.map(x => [ml(x.month) + (x.projected ? ' (projected)' : ''), fmt.raw(x.taxable), fmt.raw(x.out_igst), fmt.raw(x.out_cgst),
      fmt.raw(x.out_sgst), fmt.raw(x.out_tax), fmt.raw(x.itc), fmt.raw(x.credit_used), fmt.raw(x.cash_payable), fmt.raw(x.paid),
      fmt.raw(x.gst_tds_credit), fmt.raw(x.balance), fmt.raw(x.credit_carried), x.due_date, x.status, x.filed ? 'Yes' : 'No',
      x.filed_out_tax == null ? '' : fmt.raw(x.filed_out_tax), x.filed_itc == null ? '' : fmt.raw(x.filed_itc),
      x.books_vs_filed == null ? '' : fmt.raw(x.books_vs_filed), x.payments.map(p => `${p.date} ${p.challan_ref || ''}`).join('; ')]),
    ['Total to date', fmt.raw(T.taxable), '', '', '', fmt.raw(T.out_tax), fmt.raw(T.itc), fmt.raw(T.credit_used),
      fmt.raw(T.cash_payable), fmt.raw(T.paid), fmt.raw(T.gst_tds_credit), fmt.raw(T.balance)],
  ], `gst-reconciliation-FY${fy}.csv`)
  return (<>
    <Panel title={`GST — what is payable and what has been paid · FY ${fy}`} bodyless
      right={<button className="btn btn-sm" onClick={exportCsv}>Export CSV</button>}>
      <div className="kpis">
        <Kpi k="Output GST to date" v={fmt(s.liability_to_date)} s="on live tax invoices" />
        <Kpi k="Input credit to date" v={fmt(s.itc_to_date)} s={`opening credit ${fmt(d.opening.credit)}`} />
        <Kpi k="Payable in cash to date" v={fmt(s.cash_payable_to_date)} s="after setting credit off" />
        <Kpi k="Paid to date" v={fmt(s.paid_to_date)} kind="ok" s="GST payments on Bank Statements" />
        <Kpi k="Still to pay" v={fmt(s.still_to_pay)} kind={s.overdue > 1 ? 'bad' : s.still_to_pay > 1 ? 'warn' : 'ok'}
          s={s.overdue > 1 ? `${fmt(s.overdue)} is past its due date` : 'nothing overdue'} />
        {s.excess_paid > 1 && <Kpi k="Paid in excess" v={fmt(s.excess_paid)} kind="warn" s="check the month each challan is for" />}
        <Kpi k="Credit in hand" v={fmt(s.credit_in_hand)} s="carried to next month" />
        <Kpi k="Projected, rest of year" v={fmt(s.projected_cash_payable)} s="cash to keep aside" />
      </div>
      {s.months_not_filed.length > 0 && <div style={{ padding: '0 16px' }}><Alert kind="warn">
        No GSTR-3B has been uploaded for {s.months_not_filed.map(ml).join(', ')}, so those months are not compared with
        what was filed. Upload it on GST Returns.</Alert></div>}
      <Table head={['Month', { label: 'Taxable value', align: 'r' }, { label: 'Output GST', align: 'r' }, { label: 'Input credit', align: 'r' },
        { label: 'Credit used', align: 'r' }, { label: 'Payable in cash', align: 'r' }, { label: 'Paid', align: 'r' },
        { label: 'Balance', align: 'r' }, { label: 'Credit c/f', align: 'r' }, 'Due by', 'Status', { label: 'Books − filed', align: 'r' }]}>
        {[...d.rows.map(x => <tr key={x.month} style={x.projected ? { color: 'var(--muted)' } : {}}
          title={`IGST ${fmt(x.out_igst)} · CGST ${fmt(x.out_cgst)} · SGST ${fmt(x.out_sgst)}`
            + (x.payments.length ? ' — paid ' + x.payments.map(p => `${gd(p.date)} ${p.challan_ref || ''}`).join(', ') : '')}>
          <td>{ml(x.month)}</td><td className="r mono">{fmt(x.taxable)}</td><td className="r mono">{fmt(x.out_tax)}</td>
          <td className="r mono">{fmt(x.itc)}</td><td className="r mono">{fmt(x.credit_used)}</td>
          <td className="r mono"><b>{fmt(x.cash_payable)}</b></td>
          <td className="r mono">{fmt(x.paid + x.gst_tds_credit)}</td>
          <td className={'r mono' + (x.balance > 1 && !x.projected ? ' neg' : '')} style={x.balance > 1 && !x.projected ? { color: 'var(--red)' } : {}}><b>{fmt(x.balance)}</b></td>
          <td className="r mono">{fmt(x.credit_carried)}</td><td className="mono">{gd(x.due_date)}</td>
          <td><Tag kind={statusKind(x.status)}>{x.status}</Tag></td>
          <td className="r mono">{x.projected ? '' : x.books_vs_filed == null ? <span className="fine">not uploaded</span> : fmt(x.books_vs_filed)}</td></tr>),
        <tr key="tot" className="sr-total"><td>To date</td><td className="r mono">{fmt(T.taxable)}</td><td className="r mono">{fmt(T.out_tax)}</td>
          <td className="r mono">{fmt(T.itc)}</td><td className="r mono">{fmt(T.credit_used)}</td><td className="r mono">{fmt(T.cash_payable)}</td>
          <td className="r mono">{fmt(T.paid + T.gst_tds_credit)}</td><td className="r mono">{fmt(T.balance)}</td><td colSpan={4}></td></tr>]}
      </Table>
      {d.earlier_periods_paid.length > 0 && <div className="fine" style={{ padding: '10px 16px 0' }}>
        Also paid this year for earlier years: {d.earlier_periods_paid.map(x => `${ml(x.for_month)} ${fmt(x.paid)}`).join(' · ')}.</div>}
      <ul className="notes">{d.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
    </Panel>
  </>)
}
