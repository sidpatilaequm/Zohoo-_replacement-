const BASE = import.meta.env.VITE_API_URL || '/api'

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status }
}

function readDetail(data, fallback) {
  const d = data && data.detail
  if (Array.isArray(d)) return d.map(x => x.msg || JSON.stringify(x)).join('; ')
  if (typeof d === 'string') return d
  return fallback
}

export async function req(path, { method = 'GET', body, token, tenantId } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  if (tenantId) headers['X-Tenant-Id'] = String(tenantId)
  let res
  try {
    res = await fetch(BASE + path, { method, headers, body: body ? JSON.stringify(body) : undefined })
  } catch {
    throw new ApiError('Cannot reach the API. Is the backend running on port 8000?', 0)
  }
  if (res.status === 204) return null
  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!res.ok) throw new ApiError(readDetail(data, res.statusText), res.status)
  return data
}
export function exchangeMicrosoftCode(code) {
  return req('/auth/microsoft/exchange', {
    method: 'POST',
    body: { code },
  })
}
export function makeApi(token, tenantId) {
  const call = (p, o = {}) => req(p, { ...o, token, tenantId })
  return {
    me: () => call('/auth/me'),
    states: () => call('/states'),
    uoms: () => call('/uoms'),
    perms: () => call('/perms'),

    signatories: () => call('/signatories'),
    addSignatory: (b) => call('/signatories', { method: 'POST', body: b }),
    editSignatory: (id, b) => call(`/signatories/${id}`, { method: 'PUT', body: b }),
    delSignatory: (id) => call(`/signatories/${id}`, { method: 'DELETE' }),
    sigSettings: (b) => call('/signatories/settings', { method: 'PUT', body: b }),

    customers: () => call('/customers'),
    lookupGstin: (gstin) => call(`/gstin/lookup/${encodeURIComponent(gstin)}`),
    addCustomer: (b) => call('/customers', { method: 'POST', body: b }),
    customerLogo: (id, logo) => call(`/customers/${id}/logo`, { method: 'PUT', body: { logo } }),
    editCustomer: (id, b) => call(`/customers/${id}`, { method: 'PUT', body: b }),
    delCustomer: (id) => call(`/customers/${id}`, { method: 'DELETE' }),
    // ---- additional customer/vendor addresses ----
    addresses: (kind, partyId) => {
      const party = kind === 'customer' ? 'customer' : 'vendor'
      return call(`/parties/${party}/${partyId}/addresses`)
    },
    addAddress: (kind, partyId, body) => {
      const party = kind === 'customer' ? 'customer' : 'vendor'
      return call(`/parties/${party}/${partyId}/addresses`, {
        method: 'POST',
        body
      })
    },
    editAddress: (id, body) =>
      call(`/addresses/${id}`, { method: 'PUT', body }),
    delAddress: (id) =>
      call(`/addresses/${id}`, { method: 'DELETE' }),




    vendors: () => call('/vendors'),
    addVendor: (b) => call('/vendors', { method: 'POST', body: b }),
    editVendor: (id, b) => call(`/vendors/${id}`, { method: 'PUT', body: b }),
    vendorLogo: (id, logo) => call(`/vendors/${id}/logo`, { method: 'PUT', body: { logo } }),
    delVendor: (id) => call(`/vendors/${id}`, { method: 'DELETE' }),

    materials: () => call('/materials'),
    addMaterial: (b) => call('/materials', { method: 'POST', body: b }),
    editMaterial: (id, b) => call(`/materials/${id}`, { method: 'PUT', body: b }),
    delMaterial: (id) => call(`/materials/${id}`, { method: 'DELETE' }),
    hsnRates: (id) => call(`/hsn/${id}/rates`),

    /** opts: { customerId, start, end } narrow the list to one customer and/or dates. */
    invoices: (docType, opts = {}) => {
      const q = new URLSearchParams()
      if (docType) q.set('doc_type', docType)
      if (opts.customerId) q.set('customer_id', opts.customerId)
      if (opts.start) q.set('start', opts.start)
      if (opts.end) q.set('end', opts.end)
      const qs = q.toString()
      return call('/invoices' + (qs ? `?${qs}` : ''))
    },
    invoiceNextNo: (docType, docDate) => call(`/invoices/next-no?doc_type=${docType}`
      + (docDate ? `&doc_date=${encodeURIComponent(docDate)}` : '')),
    checkInvoiceNo: (docType, docNo, docDate, excludeId) => call(
      `/invoices/check-no?doc_type=${docType}&doc_no=${encodeURIComponent(docNo)}`
      + (docDate ? `&doc_date=${encodeURIComponent(docDate)}` : '')
      + (excludeId ? `&exclude_id=${excludeId}` : '')),
    invoice: (id) => call(`/invoices/${id}`),
    addInvoice: (b) => call('/invoices', { method: 'POST', body: b }),
    updateInvoice: (id, b) => call(`/invoices/${id}`, { method: 'PUT', body: b }),

    convert: (id, docDate, docNo, override = false) => {
      const q = new URLSearchParams()
      if (docDate) q.set('doc_date', docDate)
      if (docNo) q.set('doc_no', docNo)
      if (override) q.set('override', 'true')
      const qs = q.toString()
      return call(`/invoices/${id}/convert${qs ? `?${qs}` : ''}`, { method: 'POST' })
    },

    cancelInvoice: (id, reason) => call(`/invoices/${id}/cancel`, { method: 'POST', body: { reason } }),
    delInvoice: (id, reason = 'Deleted by user') =>
      call(`/invoices/${id}?reason=${encodeURIComponent(reason)}`, { method: 'DELETE' }),
    setInvoiceReminder: (id, b) => call(`/invoices/${id}/reminder`, { method: 'PUT', body: b }),
    sendInvoiceReminder: (id) => call(`/invoices/${id}/reminder/send`, { method: 'POST' }),
    deletedInvoices: (docType = '', fy = '') => {
      const q = new URLSearchParams()
      if (docType && docType !== 'ALL') q.set('doc_type', docType)
      if (fy) q.set('fy', fy)
      const qs = q.toString()
      return call(`/invoices/deleted${qs ? `?${qs}` : ''}`)
    },
    deletedInvoiceDetail: (id) => call(`/invoices/deleted/${id}`),

    invoiceDocuments: (id) =>
      call(`/invoices/${id}/documents`),

    addInvoiceDocument: (id, file) =>
      upload(`/invoices/${id}/documents`, file, { token, tenantId }),

    vinvDocuments: (id) =>
      call(`/vendor-invoices/${id}/documents`),

    addVinvDocument: (id, file) =>
      upload(`/vendor-invoices/${id}/documents`, file, { token, tenantId }),

    poDocuments: (id) =>
      call(`/purchase-orders/${id}/documents`),

    addPoDocument: (id, file) =>
      upload(`/purchase-orders/${id}/documents`, file, { token, tenantId }),

    convertPo: (id, docNo, docDate) => {
      const q = new URLSearchParams()
      if (docNo) q.set('doc_no', docNo)
      if (docDate) q.set('doc_date', docDate)
      const qs = q.toString()
      return call(`/purchase-orders/${id}/convert${qs ? `?${qs}` : ''}`, { method: 'POST' })
    },

    delDocument: (id) =>
      call(`/documents/${id}`, { method: 'DELETE' }),

    openDocument: (id, inline = false) =>
      download(
        `/documents/${id}/file?inline=${inline ? 'true' : 'false'}`,
        { token, tenantId },
        inline
      ),

    pos: () => call('/purchase-orders'),
    po: (id) => call(`/purchase-orders/${id}`),
    addPo: (b) => call('/purchase-orders', { method: 'POST', body: b }),
    updatePo: (id, b) => call(`/purchase-orders/${id}`, { method: 'PUT', body: b }),
    delPo: (id) => call(`/purchase-orders/${id}`, { method: 'DELETE' }),

    vinvs: () => call('/vendor-invoices'),
    addVinv: (b) => call('/vendor-invoices', { method: 'POST', body: b }),
    extractCaps: () => call('/vendor-invoices/extract/capabilities'),
    extractVinv: (f) => upload('/vendor-invoices/extract', f, { token, tenantId }),

    // ---- PDF print-outs (variant: TRADING | NONTRADING, defaults to the org's type) ----
    printVariants: () => call('/print/variants'),
    printPdf: (kind, id, variant, inline, extra = '') => download(
      `/print/${kind}/${id}.pdf?variant=${variant || ''}`
      + (inline ? '&disposition=inline' : '') + extra, { token, tenantId }, inline),

    receipts: () => call('/receipts'),
    addReceipt: (b) => call('/receipts', { method: 'POST', body: b }),
    vendorPayments: () => call('/vendor-payments'),
    addVendorPay: (b) => call('/vendor-payments', { method: 'POST', body: b }),
    delPayment: (id) => call(`/payments/${id}`, { method: 'DELETE' }),

    org: () => call('/org'),
    saveOrg: (b) => call('/org', { method: 'PUT', body: b }),
    saveLogo: (l) => call('/org/logo', { method: 'PUT', body: { logo: l } }),
    saveSmtp: (b) => call('/org/smtp', { method: 'PUT', body: b }),
    checkSmtp: () => call('/org/smtp/check', { method: 'POST' }),
    testSmtp: (to) => call('/org/smtp/test', { method: 'POST', body: { to } }),
    emailDraft: (kind, id, variant) => call(
      `/email/draft?kind=${encodeURIComponent(kind)}&id=${encodeURIComponent(id)}${variant ? `&variant=${encodeURIComponent(variant)}` : ''}`
    ),
    emailSend: (b) => call('/email/send', { method: 'POST', body: b }),
    emailLog: (kind, id) => call(
      '/email/log' + (kind && id ? `?kind=${encodeURIComponent(kind)}&id=${encodeURIComponent(id)}` : '')
    ),

    groups: () => call('/groups'),
    addGroup: (b) => call('/groups', { method: 'POST', body: b }),
    editGroup: (id, b) => call(`/groups/${id}`, { method: 'PUT', body: b }),
    delGroup: (id) => call(`/groups/${id}`, { method: 'DELETE' }),
    licence: () => call('/licence'),
    users: () => call('/users'),
    addUser: (b) => call('/users', { method: 'POST', body: b }),
    setRole: (id, gid) => call(`/users/${id}/role`,
      { method: 'PUT', body: { user_id: id, group_id: gid } }),
    rejectPending: (id) => call(`/users/${id}/pending`, { method: 'DELETE' }),

    periods: () => call('/returns/periods'),
    gstr1: (p) => call(`/returns/gstr1?period=${p}`),
    gstr3b: (p) => call(`/returns/gstr3b?period=${p}`),
    recon: (p) => call(`/returns/reconciliation?period=${p}`),
    reconAB: (p) => call(`/returns/reconciliation/ab?period=${p}`),
    gstr1Portal: (p, fmt) => download(`/returns/gstr1/portal.${fmt}?period=${p}`, { token, tenantId }),
    gstr1SectionCsv: (s, p) => download(`/returns/gstr1/${s}.csv?period=${p}`, { token, tenantId }),
    upload3bJson: (p, f) => upload(`/registers/gstr3b/upload-json?period=${p}`, f, { token, tenantId }),
    upload3bCsv: (p, f) => upload(`/registers/gstr3b/upload-csv?period=${p}`, f, { token, tenantId }),


    receivables: (filters) => {
      const q = new URLSearchParams()
      if (filters?.financialYear) q.set('financial_year', filters.financialYear)
      if (filters?.dateRange) q.set('date_range', filters.dateRange)
      if (filters?.today) q.set('today', filters.today)
      return call('/returns/reports/receivables?' + q.toString())
    },
    payables: (filters) => {
      const q = new URLSearchParams()
      if (filters?.financialYear) q.set('financial_year', filters.financialYear)
      if (filters?.dateRange) q.set('date_range', filters.dateRange)
      if (filters?.today) q.set('today', filters.today)
      return call('/returns/reports/payables?' + q.toString())
    },
    margin: (filters) => {
      const q = new URLSearchParams()
      if (filters?.financialYear) q.set('financial_year', filters.financialYear)
      if (filters?.dateRange) q.set('date_range', filters.dateRange)
      if (filters?.today) q.set('today', filters.today)
      return call('/returns/reports/margin?' + q.toString())
    },


    financialYears: () => call('/returns/financial-years'),
    salesRanges: (today) =>
      call('/reports/sales/ranges' + (today ? `?today=${encodeURIComponent(today)}` : '')),
    salesReport: (params) => {
      const q = new URLSearchParams()
      q.set('group', params.group)
      q.set('range', params.range || 'this_month')
      if (params.today) q.set('today', params.today)
      if (params.start) q.set('start', params.start)
      if (params.end) q.set('end', params.end)
      if (params.compare) q.set('compare', 'true')
      return call(`/reports/sales?${q.toString()}`)
    },
    csvUrl: (s, p) => `${BASE}/returns/gstr1/${s}.csv?period=${p}`,

    // ---- reference masters ----
    designations: () => call('/designations'),
    addDesignation: (b) => call('/designations', { method: 'POST', body: b }),
    banks: () => call('/banks'),
    addBank: (b) => call('/banks', { method: 'POST', body: b }),
    hsn: () => call('/hsn'),
    addHsn: (b) => call('/hsn', { method: 'POST', body: b }),
    editHsn: (id, b) => call(`/hsn/${id}`, { method: 'PUT', body: b }),
    delHsn: (id) => call(`/hsn/${id}`, { method: 'DELETE' }),

    // ---- attributes ----
    attributes: () => call('/attributes'),
    addAttribute: (b) => call('/attributes', { method: 'POST', body: b }),
    editAttribute: (id, b) => call(`/attributes/${id}`, { method: 'PUT', body: b }),
    delAttribute: (id) => call(`/attributes/${id}`, { method: 'DELETE' }),

    // ---- inventory ----
    openPos: () => call('/grn/open-pos'),
    postGrn: (b) => call('/grn', { method: 'POST', body: b }),
    discrepancies: (st) => call('/discrepancies' + (st ? `?status=${st}` : '')),
    releaseDisc: (id) => call(`/discrepancies/${id}/release`, { method: 'POST' }),
    holdDisc: (id) => call(`/discrepancies/${id}/hold`, { method: 'POST' }),
    discInvoiceable: () => call('/discrepancies/invoiceable'),
    countSheet: () => call('/physical/sheet'),
    postCount: (b) => call('/physical', { method: 'POST', body: b }),
    counts: () => call('/physical'),
    stockSummary: () => call('/stock/summary'),
    stockBatches: () => call('/stock/batches'),
    stockMoves: () => call('/stock/movements'),

    // ---- ordering ----
    salesOrders: () => call('/sales-orders'),
    addSalesOrder: (b) => call('/sales-orders', { method: 'POST', body: b }),
    delSalesOrder: (id) => call(`/sales-orders/${id}`, { method: 'DELETE' }),
    suggestPicks: (id) => call(`/deliveries/suggest/${id}`),
    postDelivery: (b) => call('/deliveries', { method: 'POST', body: b }),
    deliveries: () => call('/deliveries'),

    // ---- registers and GST reconciliation ----
    invoiceRegister: (filters = {}) => {
      const q = new URLSearchParams()
      if (filters.financialYear) q.set('financial_year', filters.financialYear)
      if (filters.dateRange) q.set('date_range', filters.dateRange)
      if (filters.today) q.set('today', filters.today)
      const query = q.toString()
      return call('/registers/invoices' + (query ? `?${query}` : ''))
    },
    gstRegister: (p) => call('/registers/gst' + (p ? `?period=${p}` : '')),
    tdsRegister: (p) => call('/registers/tds' + (p ? `?period=${p}` : '')),
    registerCsv: (w, filters) => {
      const q = new URLSearchParams()
      if (filters && typeof filters === 'object') {
        if (filters.financialYear) q.set('financial_year', filters.financialYear)
        if (filters.dateRange) q.set('date_range', filters.dateRange)
        if (filters.today) q.set('today', filters.today)
      } else if (filters) {
        q.set('period', filters)
      }
      const query = q.toString()
      return `${BASE}/registers/${w}.csv` + (query ? `?${query}` : '')
    },
    gstSales: (p) =>
      call('/registers/gst-sales' + (p ? `?period=${encodeURIComponent(p)}` : '')),

    gstPurchases: (p) =>
      call('/registers/gst-purchases' + (p ? `?period=${encodeURIComponent(p)}` : '')),

    tdsReport: (p) =>
      call('/registers/tds-report' + (p ? `?period=${encodeURIComponent(p)}` : '')),
    upload3b: (b) => call('/registers/gstr3b', { method: 'POST', body: b }),
    compare3b: (p) => call(`/registers/gstr3b/compare?period=${p}`),
    template3bUrl: () => `${BASE}/registers/gstr3b/template.csv`,

    // ---- bank and card statements ----
    stmtAccounts: () => call('/statements/accounts'),
    addStmtAccount: (b) => call('/statements/accounts', { method: 'POST', body: b }),
    editStmtAccount: (id, b) => call(`/statements/accounts/${id}`, { method: 'PUT', body: b }),
    stmtAccountImpact: (id) =>
      call(`/statements/accounts/${id}/impact`),

    delStmtAccount: (id, confirm) =>
      call(
        `/statements/accounts/${id}` +
        (confirm ? `?confirm=${encodeURIComponent(confirm)}` : ''),
        { method: 'DELETE' }
      ),
    // opts (card statements only): { allocation: 'UNALLOCATED'|'COMPANY'|'PERSONAL', category }
    uploadStmt: (id, period, file, opts = {}) => {
      const q = new URLSearchParams({ period })
      if (opts.allocation && opts.allocation !== 'UNALLOCATED') {
        q.set('default_allocation', opts.allocation)
        if (opts.allocation === 'COMPANY' && opts.category) q.set('default_category', opts.category)
      }
      return upload(`/statements/accounts/${id}/upload?${q}`, file, { token, tenantId })
    },
    allocateAll: (id, period, b) =>
      call(`/statements/accounts/${id}/allocate-all?period=${encodeURIComponent(period)}`,
        { method: 'PUT', body: b }),
    attachables: (txnId) => call(`/statements/txns/${txnId}/attachables`),
    addTxnLink: (txnId, b) => call(`/statements/txns/${txnId}/links`, {
      method: 'POST',
      body: b
    }),
    delTxnLink: (id) => call(`/statements/links/${id}`, { method: 'DELETE' }),
    // v4.8 — TDS on an invoice attachment; tds null books the invoice balance
    setLinkTds: (id, tds) => call(`/statements/links/${id}/tds`, {
      method: 'PUT',
      body: tds == null ? {} : { tds }
    }),
    // v5.0 — TDS and GST withheld on an attachment after the fact
    setLinkWithheld: (id, b) => call(`/statements/links/${id}/tds`, { method: 'PUT', body: b }),
    // v5.0 — an invoice's payments, and attaching several bank lines to it at once
    invoicePayments: (linkType, id, period) =>
      call(`/statements/invoice-payments?link_type=${encodeURIComponent(linkType)}&id=${encodeURIComponent(id)}${period ? `&period=${encodeURIComponent(period)}` : ''}`),
    matchInvoicePayments: (b) => call('/statements/invoice-payments', { method: 'POST', body: b }),
    // v5.0 — statutory payments (government filings) and GST withheld registers
    govtPayments: (p) => call('/statements/govt-payments' + (p ? `?period=${encodeURIComponent(p)}` : '')),
    gstTdsRegister: (p) => call('/registers/gst-tds' + (p ? `?period=${encodeURIComponent(p)}` : '')),
    // v4.8 — directors who lend money to the company
    directors: () => call('/statements/directors'),
    addDirector: (b) => call('/statements/directors', { method: 'POST', body: b }),
    editDirector: (id, b) => call(`/statements/directors/${id}`, { method: 'PUT', body: b }),
    directorLoans: (period) =>
      call('/statements/director-loans' + (period ? `?period=${encodeURIComponent(period)}` : '')),

    // Supporting documents for a bank/card statement transaction
    stmtDocuments: (txnId) =>
      call(`/statements/txns/${txnId}/documents`),

    addStmtDocument: (txnId, file) =>
      upload(`/statements/txns/${txnId}/documents`, file, {
        token,
        tenantId
      }),

    stmtUploads: (id) => call(`/statements/accounts/${id}/uploads`),
    delStmtUpload: (id) => call(`/statements/uploads/${id}`, { method: 'DELETE' }),
    stmtTxns: (id, period) =>
      call(`/statements/accounts/${id}/txns?period=${encodeURIComponent(period)}`),
    allocateTxn: (id, b) =>
      call(`/statements/txns/${id}/allocate`, { method: 'PUT', body: b }),
    stmtCategories: () => call('/statements/categories'),
    stmtReconcile: (period) =>
      call(`/statements/reconcile?period=${encodeURIComponent(period)}`),
    expenseLedger: (period) =>
      call(`/statements/ledger?period=${encodeURIComponent(period)}`),

    // ---- employees ----
    employees: () => call('/employees'),
    addEmployee: (b) => call('/employees', { method: 'POST', body: b }),
    editEmployee: (id, b) => call(`/employees/${id}`, { method: 'PUT', body: b }),
    delEmployee: (id) => call(`/employees/${id}`, { method: 'DELETE' }),

    // ---- expense heads ----
    expenseHeads: () => call('/expense-heads'),
    addExpenseHead: (b) => call('/expense-heads', { method: 'POST', body: b }),
    addStandardHeads: () => call('/expense-heads/standard', { method: 'POST' }),
    editExpenseHead: (id, b) => call(`/expense-heads/${id}`, { method: 'PUT', body: b }),
    delExpenseHead: (id) => call(`/expense-heads/${id}`, { method: 'DELETE' }),

    // ---- financial statements, TDS projection, GST reconciliation (v5.4) ----
    finChart: () => call('/finance/chart'),
    finYears: () => call('/finance/years'),
    finYear: (fy) => call(`/finance/years/${encodeURIComponent(fy)}`),
    saveFinYear: (fy, b) => call(`/finance/years/${encodeURIComponent(fy)}`, { method: 'PUT', body: b }),
    clearFinYear: (fy) => call(`/finance/years/${encodeURIComponent(fy)}`, { method: 'DELETE' }),
    saveFinAssumptions: (fy, values) =>
      call(`/finance/assumptions/${encodeURIComponent(fy)}`, { method: 'PUT', body: { values } }),
    finMapping: () => call('/finance/mapping'),
    saveFinMapping: (b) => call('/finance/mapping', { method: 'PUT', body: b }),
    finJournals: (fy) => call(`/finance/journals?fy=${encodeURIComponent(fy)}`),
    addFinJournal: (b) => call('/finance/journals', { method: 'POST', body: b }),
    delFinJournal: (id) => call(`/finance/journals/${id}`, { method: 'DELETE' }),
    finStatements: (fy) => call(`/finance/statements?fy=${encodeURIComponent(fy)}`),
    finTds: (fy) => call(`/finance/tds-projection?fy=${encodeURIComponent(fy)}`),
    finGst: (fy) => call(`/finance/gst-reconciliation?fy=${encodeURIComponent(fy)}`),
    auditReconcile: (p) => call(p ? `/audit/reconcile?period=${encodeURIComponent(p)}` : '/audit/reconcile'),
    auditTxns: (p) => call(p ? `/audit/txns?period=${encodeURIComponent(p)}` : '/audit/txns'),

    // ---- master data templates ----
    templates: () => call('/templates'),
    templateUrl: (k) => `${BASE}/templates/${k}.csv`,
    templateDl: (k) => download(`/templates/${k}.csv`, { token, tenantId }),
    importCsv: (k, text) => call(`/templates/${k}/import`,
      { method: 'POST', body: { csv: text } }),

  }
}

export const signIn = (email, password) =>
  req('/auth/signin', { method: 'POST', body: { email, password } })
export const signUp = (body) => req('/auth/signup', { method: 'POST', body })
export const openTenants = () => req('/auth/tenants')
export const forgotPassword = (email) =>
  req('/auth/forgot-password', {
    method: 'POST',
    body: { email }
  })

export const resetPassword = (token, password) =>
  req('/auth/reset-password', {
    method: 'POST',
    body: { token, password }
  })

/** Fetch a binary (PDF) with the auth headers and hand it to the browser:
 *  inline=true opens it in a new tab, otherwise it is downloaded with the
 *  server's filename. Plain <a href> cannot carry the bearer token. */
export async function download(path, { token, tenantId } = {}, inline = false) {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  if (tenantId) headers['X-Tenant-Id'] = String(tenantId)
  const res = await fetch(BASE + path, { headers })
  if (!res.ok) {
    let msg = res.statusText
    try { msg = readDetail(JSON.parse(await res.text()), msg) } catch { /* not json */ }
    throw new ApiError(msg, res.status)
  }
  const blob = await res.blob()
  const cd = res.headers.get('content-disposition') || ''
  const m = /filename="?([^";]+)"?/.exec(cd)
  const name = m ? m[1] : 'document.pdf'
  const url = URL.createObjectURL(blob)
  if (inline) {
    window.open(url, '_blank', 'noopener')
  } else {
    const a = document.createElement('a')
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove()
  }
  setTimeout(() => URL.revokeObjectURL(url), 60000)
  return name
}

/** Multipart upload; the JSON helper cannot carry a file. */
export async function upload(path, file, { token, tenantId } = {}) {
  const fd = new FormData()
  fd.append('file', file)
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  if (tenantId) headers['X-Tenant-Id'] = String(tenantId)
  const res = await fetch(BASE + path, { method: 'POST', headers, body: fd })
  const text = await res.text()
  let data; try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!res.ok) {
    const d = data && data.detail
    throw new ApiError(Array.isArray(d) ? d.map(x => x.msg || x).join('; ')
      : (typeof d === 'string' ? d : res.statusText), res.status)
  }
  return data
}
