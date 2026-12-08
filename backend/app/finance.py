"""Financial statements built from the books (v5.4).

Three things live here.

1. The chart: the lines of a Schedule III balance sheet, a statement of
   profit and loss and an AS 3 cash flow statement. An earlier year's signed
   accounts are typed in against these lines (Financial Statements → Prior
   years) and are kept exactly as entered.

2. The engine. For the year in progress nothing is typed: every document on
   file is read as the double entry it stands for — a customer invoice debits
   receivables and credits revenue and output GST, a bank line attached to a
   vendor invoice debits payables and credits the bank, and so on. Each entry
   balances, so the balance sheet that falls out balances whenever the
   opening one does. The opening balances are the closing balance sheet of
   the year before. Nothing is stored: the statements are worked out again
   each time they are opened, so they always follow the documents.

   The year is then run on to its end at the rate seen so far ("projected"),
   with a handful of stated assumptions that can be changed.

3. Two statutory views over the same year: how much TDS is to be paid and
   how much is expected back as credit, and GST liability against what has
   actually been paid.

What the documents cannot know — depreciation, an accrual, interest on a tax
refund — goes in as a manual journal or an assumption, and every such figure
is listed under "Checks and notes" rather than hidden in a total.
"""
import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select, func

from . import models as M
from .fy import fy_bounds, fy_label
from .service import invoice_tax, vinv_tax, live_invoices, resolve_reg, settled
from .tax import q2

D0 = Decimal("0")
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def D(x) -> Decimal:
    return Decimal(str(x or 0))


def gd(d):
    return f"{d.day:02d}-{MON[d.month - 1]}-{d.year}" if d else ""


# ===================================================================== chart
# (code, label, side, group) — side L: equity and liabilities, A: assets
BS_LINES = [
    ("SHARE_CAPITAL", "Share capital", "L", "Shareholders' funds"),
    ("RESERVES", "Reserves and surplus", "L", "Shareholders' funds"),
    ("LT_BORROWINGS", "Long-term borrowings", "L", "Non-current liabilities"),
    ("DTL", "Deferred tax liabilities (net)", "L", "Non-current liabilities"),
    ("OTHER_NCL", "Other long-term liabilities", "L", "Non-current liabilities"),
    ("LT_PROVISIONS", "Long-term provisions", "L", "Non-current liabilities"),
    ("ST_BORROWINGS", "Short-term borrowings (incl. loans from directors)", "L", "Current liabilities"),
    ("TP_MSME", "Trade payables — micro and small enterprises", "L", "Current liabilities"),
    ("TP_OTHERS", "Trade payables — others", "L", "Current liabilities"),
    ("OCL_STATUTORY", "Other current liabilities — statutory dues payable", "L", "Current liabilities"),
    ("OCL_EMPLOYEE", "Other current liabilities — employee related payable", "L", "Current liabilities"),
    ("OCL_EXPENSES", "Other current liabilities — audit fee and expenses payable", "L", "Current liabilities"),
    ("OCL_CUST_ADV", "Other current liabilities — advance from customers", "L", "Current liabilities"),
    ("OCL_OTHER", "Other current liabilities — others", "L", "Current liabilities"),
    ("ST_PROVISIONS", "Short-term provisions", "L", "Current liabilities"),
    ("PPE", "Property, plant and equipment", "A", "Non-current assets"),
    ("INTANGIBLES", "Intangible assets", "A", "Non-current assets"),
    ("CWIP", "Capital work-in-progress", "A", "Non-current assets"),
    ("NC_INVESTMENTS", "Non-current investments", "A", "Non-current assets"),
    ("DTA", "Deferred tax assets (net)", "A", "Non-current assets"),
    ("LT_LOANS_ADV", "Long-term loans and advances", "A", "Non-current assets"),
    ("OTHER_NCA", "Other non-current assets", "A", "Non-current assets"),
    ("CUR_INVESTMENTS", "Current investments", "A", "Current assets"),
    ("INVENTORIES", "Inventories", "A", "Current assets"),
    ("TRADE_RECEIVABLES", "Trade receivables", "A", "Current assets"),
    ("CASH_BANK", "Cash and bank — balances with banks", "A", "Current assets"),
    ("CASH_HAND", "Cash and bank — cash on hand", "A", "Current assets"),
    ("STLA_ADV_TAX", "Loans and advances — advance income tax and TDS receivable (net of provision)", "A", "Current assets"),
    ("STLA_GOVT", "Loans and advances — balance with government authorities (GST)", "A", "Current assets"),
    ("STLA_OTHER", "Loans and advances — others", "A", "Current assets"),
    ("OCA_VENDOR_ADV", "Other current assets — advance to vendors", "A", "Current assets"),
    ("OCA_OTHER", "Other current assets — others", "A", "Current assets"),
    ("OCA_SUSPENSE", "Other current assets — unmatched bank and payment entries (suspense)", "A", "Current assets"),
]

# (code, label, kind, group) — kind I: income, E: expense, T: tax
PL_LINES = [
    ("REV_OPS", "Revenue from operations", "I", "Income"),
    ("OI_INTEREST", "Other income — interest", "I", "Income"),
    ("OI_OTHER", "Other income — miscellaneous", "I", "Income"),
    ("COGS_PURCHASES", "Purchases of stock-in-trade", "E", "Expenses"),
    ("INV_CHANGE", "Changes in inventories", "E", "Expenses"),
    ("EMP_BENEFITS", "Employee benefits expense", "E", "Expenses"),
    ("FINANCE_COSTS", "Finance costs", "E", "Expenses"),
    ("DEPRECIATION", "Depreciation and amortisation expense", "E", "Expenses"),
    ("SUBCONTRACT", "Sub-contracting expense", "E", "Other expenses"),
    ("LEGAL_PROF", "Legal and professional charges", "E", "Other expenses"),
    ("AUDIT_FEE", "Payment to auditor", "E", "Other expenses"),
    ("TRAVEL", "Travelling and conveyance", "E", "Other expenses"),
    ("ADVERTISING", "Advertisement and business promotion", "E", "Other expenses"),
    ("RATES_TAXES", "Rates and taxes", "E", "Other expenses"),
    ("REPAIRS", "Repair and maintenance", "E", "Other expenses"),
    ("BANK_CHARGES", "Bank charges", "E", "Other expenses"),
    ("COMMUNICATION", "Communication costs", "E", "Other expenses"),
    ("RENT", "Rent", "E", "Other expenses"),
    ("WEBSITE", "Website development", "E", "Other expenses"),
    ("COMMISSION", "Sales commission", "E", "Other expenses"),
    ("LICENSE", "License charges", "E", "Other expenses"),
    ("BAD_DEBTS", "Bad debts / advances written off", "E", "Other expenses"),
    ("MISC_EXP", "Miscellaneous expenses", "E", "Other expenses"),
    ("CURRENT_TAX", "Current tax", "T", "Tax expense"),
    ("DEFERRED_TAX", "Deferred tax", "T", "Tax expense"),
]

# (code, label, group) — inflows positive, outflows negative
CF_LINES = [
    ("CFO_PBT", "Profit / (loss) before tax", "Operating activities"),
    ("CFO_DEP", "Add: depreciation and amortisation", "Operating activities"),
    ("CFO_FIN_COST", "Add: finance costs", "Operating activities"),
    ("CFO_INT_INCOME", "Less: interest income", "Operating activities"),
    ("CFO_OTHER_NONCASH", "Other non-cash items and adjustments", "Operating activities"),
    ("CFO_WC_RECV", "(Increase) / decrease in trade receivables", "Operating activities"),
    ("CFO_WC_INV", "(Increase) / decrease in inventories", "Operating activities"),
    ("CFO_WC_LOANS", "(Increase) / decrease in loans, advances and other assets", "Operating activities"),
    ("CFO_WC_PAYABLES", "Increase / (decrease) in trade payables", "Operating activities"),
    ("CFO_WC_OTHER_LIAB", "Increase / (decrease) in other liabilities and provisions", "Operating activities"),
    ("CFO_TAX_PAID", "Income tax (paid) / refunded, incl. TDS", "Operating activities"),
    ("CFI_CAPEX", "Purchase of property, plant and equipment and intangibles", "Investing activities"),
    ("CFI_ASSET_SALE", "Proceeds from sale of assets", "Investing activities"),
    ("CFI_INVEST", "(Purchase) / sale of investments", "Investing activities"),
    ("CFI_INTEREST", "Interest received", "Investing activities"),
    ("CFF_SHARES", "Proceeds from issue of shares", "Financing activities"),
    ("CFF_BORROW", "Proceeds from / (repayment of) borrowings (net)", "Financing activities"),
    ("CFF_INTEREST", "Finance costs paid", "Financing activities"),
    ("CFF_DIVIDEND", "Dividends paid / other movements in reserves", "Financing activities"),
]

BS_CODES = {c for c, *_ in BS_LINES}
PL_CODES = {c for c, *_ in PL_LINES}
CF_CODES = {c for c, *_ in CF_LINES}
ALL_CODES = BS_CODES | PL_CODES | CF_CODES
BS_SIDE = {c: s for c, _, s, _ in BS_LINES}
PL_KIND = {c: k for c, _, k, _ in PL_LINES}
LABEL = {c: l for c, l, *_ in BS_LINES + PL_LINES + CF_LINES}

# Where a vendor's invoices or an expense head may be booked: an expense, or
# an asset when what was bought is capital or stock.
MAPPABLE = [c for c, _, k, _ in PL_LINES if k == "E" and c not in ("INV_CHANGE", "DEPRECIATION")] \
    + ["PPE", "INTANGIBLES", "INVENTORIES"]

# Engine-only accounts, folded into a balance sheet line when presented.
GST_NET, TDS_PAY, GSTTDS_PAY, STAT_OTHER = "~GST", "~TDS", "~GSTTDS", "~STAT"

_GUESS = [("TRAVEL", ("travel", "convey", "fuel", "cab", "taxi", "flight", "hotel", "lodg")),
          ("COMMUNICATION", ("phone", "telephone", "internet", "mobile", "communic", "broadband")),
          ("ADVERTISING", ("advert", "promotion", "marketing", "entertain")),
          ("RENT", ("rent", "lease")),
          ("REPAIRS", ("repair", "mainten")),
          ("LEGAL_PROF", ("legal", "profession", "consult")),
          ("AUDIT_FEE", ("audit",)),
          ("BANK_CHARGES", ("bank charge", "bank fee")),
          ("LICENSE", ("licen", "subscription", "software")),
          ("RATES_TAXES", ("rates", "taxes", "stamp", "roc")),
          ("EMP_BENEFITS", ("salary", "salaries", "staff welfare", "wages", "bonus")),
          ("SUBCONTRACT", ("sub-contract", "subcontract", "contractor", "outsourc")),
          ("COMMISSION", ("commission",)),
          ("WEBSITE", ("website", "hosting", "domain"))]


def guess_line(name: str) -> str:
    """The profit-and-loss line an expense head's name points to."""
    n = (name or "").lower()
    for code, keys in _GUESS:
        if any(k in n for k in keys):
            return code
    return "MISC_EXP"


def chart():
    return {
        "bs": [{"code": c, "label": l, "side": s, "group": g} for c, l, s, g in BS_LINES],
        "pl": [{"code": c, "label": l, "kind": k, "group": g} for c, l, k, g in PL_LINES],
        "cf": [{"code": c, "label": l, "group": g} for c, l, g in CF_LINES],
        "mappable": [{"code": c, "label": LABEL[c]} for c in MAPPABLE],
        "journal": [{"code": c, "label": LABEL[c], "stmt": "BS" if c in BS_CODES else "PL"}
                    for c, *_ in BS_LINES + PL_LINES],
    }


# ============================================================== pure helpers
def pl_totals(v: dict) -> dict:
    g = lambda c: D(v.get(c))  # noqa: E731
    income = sum((g(c) for c, _, k, _ in PL_LINES if k == "I"), D0)
    expenses = sum((g(c) for c, _, k, _ in PL_LINES if k == "E"), D0)
    other_exp = sum((g(c) for c, _, k, grp in PL_LINES if k == "E" and grp == "Other expenses"), D0)
    tax = sum((g(c) for c, _, k, _ in PL_LINES if k == "T"), D0)
    return {"income": income, "expenses": expenses, "other_expenses": other_exp,
            "pbt": income - expenses, "tax": tax, "pat": income - expenses - tax}


def bs_totals(v: dict) -> dict:
    g = lambda c: D(v.get(c))  # noqa: E731
    grp = defaultdict(lambda: D0)
    for c, _, _, group in BS_LINES:
        grp[group] += g(c)
    liab = sum((g(c) for c, _, s, _ in BS_LINES if s == "L"), D0)
    assets = sum((g(c) for c, _, s, _ in BS_LINES if s == "A"), D0)
    return {"groups": dict(grp), "liabilities": liab, "assets": assets, "difference": assets - liab,
            "cash": g("CASH_BANK") + g("CASH_HAND")}


def cf_totals(v: dict) -> dict:
    g = lambda c: D(v.get(c))  # noqa: E731
    out = {}
    for key, name in (("operating", "Operating activities"), ("investing", "Investing activities"),
                      ("financing", "Financing activities")):
        out[key] = sum((g(c) for c, _, grp in CF_LINES if grp == name), D0)
    out["net"] = out["operating"] + out["investing"] + out["financing"]
    return out


def derive_cash_flow(bs0: dict, bs1: dict, pl1: dict) -> dict:
    """An indirect (AS 3) cash flow from two balance sheets and the profit and
    loss between them. Whatever the lines cannot explain of the change in cash
    is put in "other non-cash items", so the statement always closes."""
    d = lambda *codes: sum((D(bs1.get(c)) - D(bs0.get(c)) for c in codes), D0)  # noqa: E731
    t = pl_totals(pl1)
    dep, fin, intinc = D(pl1.get("DEPRECIATION")), D(pl1.get("FINANCE_COSTS")), D(pl1.get("OI_INTEREST"))
    cf = {
        "CFO_PBT": t["pbt"], "CFO_DEP": dep, "CFO_FIN_COST": fin, "CFO_INT_INCOME": -intinc,
        "CFO_WC_RECV": -d("TRADE_RECEIVABLES"),
        "CFO_WC_INV": -d("INVENTORIES"),
        "CFO_WC_LOANS": -d("STLA_GOVT", "STLA_OTHER", "OCA_VENDOR_ADV", "OCA_OTHER", "OCA_SUSPENSE",
                           "LT_LOANS_ADV", "OTHER_NCA"),
        "CFO_WC_PAYABLES": d("TP_MSME", "TP_OTHERS"),
        "CFO_WC_OTHER_LIAB": d("OCL_STATUTORY", "OCL_EMPLOYEE", "OCL_EXPENSES", "OCL_CUST_ADV",
                               "OCL_OTHER", "ST_PROVISIONS", "LT_PROVISIONS", "OTHER_NCL"),
        "CFO_TAX_PAID": -(D(pl1.get("CURRENT_TAX")) + d("STLA_ADV_TAX")),
        "CFI_CAPEX": -(d("PPE", "INTANGIBLES", "CWIP") + dep),
        "CFI_ASSET_SALE": D0,
        "CFI_INVEST": -d("NC_INVESTMENTS", "CUR_INVESTMENTS"),
        "CFI_INTEREST": intinc,
        "CFF_SHARES": d("SHARE_CAPITAL"),
        "CFF_BORROW": d("LT_BORROWINGS", "ST_BORROWINGS"),
        "CFF_INTEREST": -fin,
        "CFF_DIVIDEND": d("RESERVES") - t["pat"],
    }
    cash = d("CASH_BANK", "CASH_HAND")
    cf["CFO_OTHER_NONCASH"] = cash - sum(cf.values(), D0)
    return cf


def prev_fy(tenant, fy: str) -> str:
    lo, _ = fy_bounds(tenant, fy)
    return fy_label(tenant, lo - timedelta(days=1))


def clean_fy(tenant, fy: str) -> str:
    """'FY2026-27' or '2026-27' -> the label this organisation uses."""
    lo, _ = fy_bounds(tenant, (fy or "").strip())
    return fy_label(tenant, lo)


# ================================================================== storage
def load_values(ctx, fy: str) -> dict:
    rows = ctx.db.execute(ctx.scope(select(M.FinValue), M.FinValue).where(M.FinValue.fy == fy)).scalars()
    return {r.line_code: D(r.amount) for r in rows}


def load_year(ctx, fy: str):
    return ctx.db.get(M.FinYear, (ctx.tenant.id, fy))


ASSUMPTION_KEYS = {
    "depreciation_annual": "Depreciation for the year (₹)",
    "tax_rate_pct": "Income-tax rate on profit (%)",
    "bf_loss": "Brought-forward tax losses set off against this year's profit (₹)",
    "revenue_growth_pct": "Growth in revenue over the run rate, for the rest of the year (%)",
    "expense_growth_pct": "Growth in expenses over the run rate, for the rest of the year (%)",
    "debtor_days": "Days customers take to pay (for the rest of the year)",
    "creditor_days": "Days taken to pay vendors (for the rest of the year)",
    "customer_tds_pct": "TDS customers deduct, as % of taxable value",
    "open_gst_payable": "Of opening statutory dues: GST payable (₹)",
    "open_tds_payable": "Of opening statutory dues: TDS payable (₹)",
}


def stored_assumptions(ctx, fy: str) -> dict:
    y = load_year(ctx, fy)
    try:
        raw = json.loads(y.assumptions) if y and y.assumptions else {}
    except ValueError:
        raw = {}
    return {k: raw[k] for k in ASSUMPTION_KEYS if raw.get(k) is not None}


# ================================================================== ledger
class Ledger:
    """Signed balances, debit positive. Every post is a balanced pair."""

    def __init__(self, opening=None):
        self.bal = defaultdict(lambda: D0)
        self.src = defaultdict(lambda: defaultdict(lambda: D0))
        for k, v in (opening or {}).items():
            if v:
                self.bal[k] += v
                self.src[k]["Opening balance"] += v

    def post(self, dr, cr, amount, source):
        amount = D(amount)
        if not amount:
            return
        self.bal[dr] += amount
        self.bal[cr] -= amount
        self.src[dr][source] += amount
        self.src[cr][source] -= amount

    def copy(self):
        other = Ledger()
        for k, v in self.bal.items():
            other.bal[k] = v
        for k, m in self.src.items():
            for s, v in m.items():
                other.src[k][s] = v
        return other

    # ---- presentation (natural signs) ----
    def pl(self) -> dict:
        return {c: (-self.bal[c] if k == "I" else self.bal[c]) for c, _, k, _ in PL_LINES}

    def bs(self) -> dict:
        out = {c: (self.bal[c] if s == "A" else -self.bal[c]) for c, _, s, _ in BS_LINES}
        gst = self.bal[GST_NET]                      # debit: credit in hand, credit: payable
        out["STLA_GOVT"] += max(gst, D0)
        out["OCL_STATUTORY"] += max(-gst, D0) - self.bal[TDS_PAY] - self.bal[GSTTDS_PAY] - self.bal[STAT_OTHER]
        out["RESERVES"] += pl_totals(self.pl())["pat"]
        return out

    def sources(self) -> dict:
        """{line: [{source, amount}]} in the line's natural sign."""
        fold = {GST_NET: None, TDS_PAY: "OCL_STATUTORY", GSTTDS_PAY: "OCL_STATUTORY", STAT_OTHER: "OCL_STATUTORY"}
        out = defaultdict(lambda: defaultdict(lambda: D0))
        for acct, m in self.src.items():
            line = acct
            if acct == GST_NET:
                line = "STLA_GOVT" if self.bal[GST_NET] > 0 else "OCL_STATUTORY"
            elif acct in fold:
                line = fold[acct]
            credit_normal = BS_SIDE.get(line) == "L" or PL_KIND.get(line) == "I"
            tag = {GST_NET: "GST: ", TDS_PAY: "TDS: ", GSTTDS_PAY: "GST TDS: ", STAT_OTHER: "Other dues: "}.get(acct, "")
            for s, v in m.items():
                out[line][tag + s] += -v if credit_normal else v
        return {line: [{"source": s, "amount": float(q2(v))} for s, v in sorted(m.items()) if abs(v) >= Decimal("0.005")]
                for line, m in out.items()}


def _opening_ledger(opening_bs: dict, a: dict):
    """The closing balance sheet of the year before, as signed balances."""
    op = {}
    for c, _, side, _ in BS_LINES:
        v = D(opening_bs.get(c))
        if v:
            op[c] = v if side == "A" else -v
    stat = D(opening_bs.get("OCL_STATUTORY"))
    gst_pay = min(max(D(a.get("open_gst_payable")), D0), stat)
    tds_pay = a.get("open_tds_payable")
    tds_pay = stat - gst_pay if tds_pay is None else min(max(D(tds_pay), D0), stat - gst_pay)
    op.pop("OCL_STATUTORY", None)
    govt = op.pop("STLA_GOVT", D0)
    op[GST_NET] = govt - gst_pay
    op[TDS_PAY] = -tds_pay
    op[STAT_OTHER] = -(stat - gst_pay - tds_pay)
    diff = sum(op.values(), D0)                     # nil when the opening sheet balances
    if diff:
        op["OCA_SUSPENSE"] = op.get("OCA_SUSPENSE", D0) - diff
    return op, diff, {"open_gst_payable": gst_pay, "open_tds_payable": tds_pay}


# ============================================================ reading the books
def _collect(ctx, lo: date, cut: date, led: Ledger):
    """Post every document dated lo..cut. Returns what the run rate needs."""
    db, tid = ctx.db, ctx.tenant.id
    f = {"rev": D0, "rev_gst": D0, "rev_gross": D0, "vexp": defaultdict(lambda: D0), "v_gst": D0,
         "v_gross": D0, "bankexp": defaultdict(lambda: D0), "cardexp": defaultdict(lambda: D0),
         "cust_tds": D0, "cust_settled": D0, "vend_tds": D0, "vend_settled": D0,
         "unmapped": defaultdict(lambda: D0), "capital": D0, "card_unallocated": D0,
         "bank_lines": 0, "invoices": 0, "vinvs": 0}
    default_line = "COGS_PURCHASES" if ctx.tenant.company_type == "TRADING" else "MISC_EXP"

    # ---- customer invoices: Dr receivables, Cr revenue and output GST
    for inv in db.execute(live_invoices(ctx).where(M.Invoice.doc_date >= lo, M.Invoice.doc_date <= cut)).scalars():
        t = invoice_tax(ctx, inv)
        led.post("TRADE_RECEIVABLES", "REV_OPS", t.taxable, "Customer invoices")
        led.post("TRADE_RECEIVABLES", GST_NET, t.tax, "Output GST on customer invoices")
        led.post("TRADE_RECEIVABLES", "MISC_EXP", t.rounded - t.taxable - t.tax, "Rounding on invoices")
        f["rev"] += t.taxable; f["rev_gst"] += t.tax; f["rev_gross"] += t.rounded; f["invoices"] += 1

    # ---- vendor invoices: Dr expense (or asset) and input GST, Cr payables
    ap_of = {}
    for vi in db.execute(ctx.scope(select(M.VendorInvoice), M.VendorInvoice)
                         .where(M.VendorInvoice.doc_date >= lo, M.VendorInvoice.doc_date <= cut)).scalars():
        t, v = vinv_tax(ctx, vi), vi.vendor
        ap = "TP_MSME" if v.msme_registered else "TP_OTHERS"
        line = v.fs_line if v.fs_line in MAPPABLE else None
        if not line:
            line = default_line
            f["unmapped"][v.name] += t.taxable
        led.post(line, ap, t.taxable, f"Vendor invoices — {v.name}")
        led.post(GST_NET, ap, t.tax, "Input GST on vendor invoices")
        led.post("MISC_EXP", ap, t.rounded - t.taxable - t.tax, "Rounding on invoices")
        f["vinvs"] += 1
        if line in PL_CODES:
            f["vexp"][line] += t.taxable; f["v_gst"] += t.tax; f["v_gross"] += t.rounded
        else:
            f["capital"] += t.taxable

    def _ap(vinv_id):
        if vinv_id not in ap_of:
            vi = db.get(M.VendorInvoice, vinv_id)
            ap_of[vinv_id] = "TP_MSME" if (vi and vi.vendor.msme_registered) else "TP_OTHERS"
        return ap_of[vinv_id]

    heads = {h.id: h for h in db.execute(ctx.scope(select(M.ExpenseHead), M.ExpenseHead)).scalars()}
    head_by_name = {h.name: h for h in heads.values()}

    def _head_line(h, name=None):
        if h is not None and h.fs_line in MAPPABLE:
            return h.fs_line
        return guess_line(h.name if h is not None else name)

    # ---- bank and card lines, with what each is attached to
    accts = {a.id: a for a in db.execute(ctx.scope(select(M.StmtAccount), M.StmtAccount)).scalars()}
    txns = db.execute(select(M.StmtTxn).where(M.StmtTxn.tenant_id == tid, M.StmtTxn.txn_date >= lo,
                                              M.StmtTxn.txn_date <= cut)).scalars().all()
    by_txn = defaultdict(list)
    if txns:
        for l in db.execute(select(M.StmtTxnLink).where(
                M.StmtTxnLink.tenant_id == tid,
                M.StmtTxnLink.txn_id.in_(select(M.StmtTxn.id).where(
                    M.StmtTxn.tenant_id == tid, M.StmtTxn.txn_date >= lo, M.StmtTxn.txn_date <= cut)))).scalars():
            by_txn[l.txn_id].append(l)
    linked_payments = {pid for (pid,) in db.execute(select(M.StmtTxnLink.payment_id).where(
        M.StmtTxnLink.tenant_id == tid, M.StmtTxnLink.payment_id.is_not(None)))}

    for t in txns:
        a = accts.get(t.account_id)
        if a is None:
            continue
        links = by_txn.get(t.id, [])
        attached = sum((D(l.amount) for l in links), D0)
        if a.kind == "CARD":
            # a director's own card: company spends are owed to the director
            for l in links:
                if l.link_type == "VEND_INV" and l.vinv_id:
                    ap = _ap(l.vinv_id)
                    led.post(ap, "ST_BORROWINGS", l.amount, "Vendor invoices paid on director cards")
                    led.post(ap, TDS_PAY, l.tds, "TDS deducted from vendors")
                    led.post(ap, GSTTDS_PAY, l.gst_tds, "GST withheld from vendors")
                    f["vend_tds"] += D(l.tds) + D(l.gst_tds)
                    f["vend_settled"] += D(l.amount) + D(l.tds) + D(l.gst_tds)
            if t.allocation == "COMPANY":
                rest = D(t.debit) - attached
                line = _head_line(head_by_name.get(t.category), t.category)
                led.post(line, "ST_BORROWINGS", rest, f"Director card spends — {t.category or 'Other'}")
                f["cardexp"][line] += rest
            elif t.allocation == "UNALLOCATED":
                f["card_unallocated"] += D(t.debit)
            continue

        f["bank_lines"] += 1
        credit = D(t.credit) > 0
        whole = D(t.credit) if credit else D(t.debit)

        def cash(acct, amount, source):
            if credit:
                led.post("CASH_BANK", acct, amount, source)
            else:
                led.post(acct, "CASH_BANK", amount, source)

        for l in links:
            amt = D(l.amount)
            if l.link_type == "CUST_INV":
                cash("TRADE_RECEIVABLES", amt, "Receipts from customers (bank)")
                led.post("STLA_ADV_TAX", "TRADE_RECEIVABLES", l.tds, "TDS deducted by customers")
                led.post(GST_NET, "TRADE_RECEIVABLES", l.gst_tds, "GST withheld by customers (GST TDS credit)")
                f["cust_tds"] += D(l.tds); f["cust_settled"] += amt + D(l.tds) + D(l.gst_tds)
            elif l.link_type == "VEND_INV":
                ap = _ap(l.vinv_id)
                cash(ap, amt, "Payments to vendors (bank)")
                led.post(ap, TDS_PAY, l.tds, "TDS deducted from vendors")
                led.post(ap, GSTTDS_PAY, l.gst_tds, "GST withheld from vendors")
                f["vend_tds"] += D(l.tds) + D(l.gst_tds)
                f["vend_settled"] += amt + D(l.tds) + D(l.gst_tds)
            elif l.link_type == "VEND_ADV":
                cash("OCA_VENDOR_ADV", amt, "Advances to vendors (bank)")
            elif l.link_type == "EMPLOYEE":
                if l.purpose == "SALARY":
                    cash("EMP_BENEFITS", amt, "Salaries paid (bank)")
                    f["bankexp"]["EMP_BENEFITS"] += amt
                elif l.purpose == "EXPENSE":
                    h = heads.get(l.expense_id)
                    line = _head_line(h)
                    cash(line, amt, f"Employee expenses — {h.name if h else 'Other'}")
                    f["bankexp"][line] += amt
                else:
                    cash("MISC_EXP", amt, "Refunds from employees (bank)")
                    f["bankexp"]["MISC_EXP"] -= amt
            elif l.link_type == "DIRECTOR_LOAN":
                cash("ST_BORROWINGS", amt, "Director loans received" if credit else "Director loans repaid")
            elif l.link_type == "GOVT":
                k = l.govt_kind
                if k == "GST":
                    cash(GST_NET, amt, "GST refunds (bank)" if credit else "GST paid (bank)")
                elif k == "ITAX" or (k == "TDS" and credit):
                    cash("STLA_ADV_TAX", amt, "Income-tax refunds (bank)" if credit else "Income tax paid (bank)")
                elif k == "TDS":
                    cash(TDS_PAY, amt, "TDS deposited (bank)")
                elif k in ("PF", "ESI"):
                    cash("EMP_BENEFITS", amt, f"{k} paid (bank)")
                    f["bankexp"]["EMP_BENEFITS"] += -amt if credit else amt
                else:
                    cash("RATES_TAXES", amt, "Other statutory payments (bank)")
                    f["bankexp"]["RATES_TAXES"] += -amt if credit else amt
        cash("OCA_SUSPENSE", whole - attached, "Bank lines not attached to anything")

    # ---- receipts and payments entered by hand (not posted from a statement)
    # With bank statements on file the bank moves only on a statement line, so
    # a hand entry waits in suspense until its line is attached. With none on
    # file, the hand entry is the bank movement.
    by_hand = "OCA_SUSPENSE" if f["bank_lines"] else "CASH_BANK"
    for p in db.execute(ctx.scope(select(M.Payment), M.Payment).where(
            M.Payment.pay_date >= lo, M.Payment.pay_date <= cut)).scalars():
        if p.id in linked_payments:
            continue
        amt, tds, gst = D(p.amount), D(p.tds), D(p.gst_tds)
        cash_acct = "CASH_HAND" if p.mode == "Cash" else by_hand
        if p.pay_type == "REC" and p.invoice_id:
            led.post(cash_acct, "TRADE_RECEIVABLES", amt, "Receipts entered by hand")
            led.post("STLA_ADV_TAX", "TRADE_RECEIVABLES", tds, "TDS deducted by customers")
            led.post(GST_NET, "TRADE_RECEIVABLES", gst, "GST withheld by customers (GST TDS credit)")
            f["cust_tds"] += tds; f["cust_settled"] += amt + tds + gst
        elif p.pay_type == "PAY" and p.vinv_id:
            ap = _ap(p.vinv_id)
            led.post(ap, cash_acct, amt, "Vendor payments entered by hand")
            led.post(ap, TDS_PAY, tds, "TDS deducted from vendors")
            led.post(ap, GSTTDS_PAY, gst, "GST withheld from vendors")
            f["vend_tds"] += tds + gst; f["vend_settled"] += amt + tds + gst
        elif p.pay_type == "PAY" and p.vendor_id:
            led.post("OCA_VENDOR_ADV", cash_acct, amt, "Advances to vendors entered by hand")

    # ---- manual journals
    for j in db.execute(ctx.scope(select(M.FinJournal), M.FinJournal).where(
            M.FinJournal.jdate >= lo, M.FinJournal.jdate <= cut)).scalars():
        if j.dr_line in ALL_CODES and j.cr_line in ALL_CODES:
            led.post(j.dr_line, j.cr_line, j.amount, f"Journal — {j.note or 'manual entry'}")
    f["by_hand_account"] = by_hand
    return f


def _tax(led: Ledger, a: dict, label: str):
    pbt = pl_totals(led.pl())["pbt"]
    taxable = max(pbt - D(a["bf_loss"]), D0)
    tax = q2(taxable * D(a["tax_rate_pct"]) / 100)
    led.post("CURRENT_TAX", "STLA_ADV_TAX", tax, label)
    return tax


def _project(led: Ledger, f: dict, a: dict, days_elapsed: int, days_left: int, days_year: int):
    """Run the year on to its end at the rate seen so far."""
    info = {"days_left": days_left}
    if days_left <= 0 or days_elapsed <= 0:
        return info
    k = Decimal(days_left) / Decimal(days_elapsed)
    gr = 1 + D(a["revenue_growth_pct"]) / 100
    ge = 1 + D(a["expense_growth_pct"]) / 100
    src = "Projected to year end"

    rev = q2(f["rev"] * k * gr)
    gst_out = q2(f["rev_gst"] * k * gr)
    led.post("TRADE_RECEIVABLES", "REV_OPS", rev, src)
    led.post("TRADE_RECEIVABLES", GST_NET, gst_out, src)

    purchases = D0
    for line, amt in f["vexp"].items():
        e = q2(amt * k * ge)
        led.post(line, "TP_OTHERS", e, src)
        purchases += e
    itc = q2(f["v_gst"] * k * ge)
    led.post(GST_NET, "TP_OTHERS", itc, src)
    for line, amt in f["bankexp"].items():
        led.post(line, "CASH_BANK", q2(amt * k * ge), src)
    for line, amt in f["cardexp"].items():
        led.post(line, "ST_BORROWINGS", q2(amt * k * ge), src)
    led.post("DEPRECIATION", "PPE", q2(D(a["depreciation_annual"]) * days_left / days_year),
             "Depreciation (assumption)")

    # collections: leave `debtor_days` of the projected billing outstanding
    ar = led.bal["TRADE_RECEIVABLES"]
    target = min(max(ar, D0), (rev + gst_out) / days_left * D(a["debtor_days"]))
    collect = q2(max(ar - target, D0))
    gross_share = (f["rev"] / f["rev_gross"]) if f["rev_gross"] else Decimal("0.85")
    tds_c = q2(collect * gross_share * D(a["customer_tds_pct"]) / 100)
    led.post("CASH_BANK", "TRADE_RECEIVABLES", collect - tds_c, src + " — collections")
    led.post("STLA_ADV_TAX", "TRADE_RECEIVABLES", tds_c, src + " — TDS by customers")

    # vendor payments: leave `creditor_days` of projected purchases unpaid
    ap = -(led.bal["TP_OTHERS"] + led.bal["TP_MSME"])
    target = min(max(ap, D0), (purchases + itc) / days_left * D(a["creditor_days"]))
    pay = q2(max(ap - target, D0))
    vend_rate = (f["vend_tds"] / f["vend_settled"]) if f["vend_settled"] else D0
    tds_v = q2(pay * vend_rate)
    msme = min(max(-led.bal["TP_MSME"], D0), pay)        # micro and small enterprises first
    for acct, part in (("TP_MSME", msme), ("TP_OTHERS", pay - msme)):
        if part > 0:
            t_part = q2(tds_v * part / pay)
            led.post(acct, "CASH_BANK", part - t_part, src + " — vendor payments")
            led.post(acct, TDS_PAY, t_part, src + " — TDS on vendor payments")

    # statutory dues: all but the last month's are deposited within the year
    months = max(Decimal(days_left) / Decimal("30.4375"), Decimal(1))
    gst_due = -led.bal[GST_NET]
    gst_keep = max((gst_out - itc) / months, D0)
    gst_pay = q2(max(gst_due - gst_keep, D0))
    led.post(GST_NET, "CASH_BANK", gst_pay, src + " — GST deposited")
    tds_due = -(led.bal[TDS_PAY] + led.bal[GSTTDS_PAY])
    tds_pay = q2(max(tds_due - tds_v / months, D0))
    led.post(TDS_PAY, "CASH_BANK", tds_pay, src + " — TDS deposited")

    info.update(revenue=rev, gst_out=gst_out, purchases=purchases, itc=itc, collections=collect,
                tds_by_customers=tds_c, vendor_payments=pay, tds_on_vendors=tds_v,
                gst_deposited=gst_pay, tds_deposited=tds_pay)
    return info


# ================================================================== the build
class Build:
    """Everything worked out for one financial year."""


def build(ctx, fy: str, as_of: date | None = None) -> Build:
    b = Build()
    tenant = ctx.tenant
    b.fy = fy = clean_fy(tenant, fy)
    b.lo, b.hi = fy_bounds(tenant, fy)
    today = as_of or date.today()
    b.cut = min(max(today, b.lo - timedelta(days=1)), b.hi)
    b.days_year = (b.hi - b.lo).days + 1
    b.days_elapsed = max((b.cut - b.lo).days + 1, 0)
    b.days_left = b.days_year - b.days_elapsed
    b.prev = prev_fy(tenant, fy)
    b.prev2 = prev_fy(tenant, b.prev)
    b.opening = load_values(ctx, b.prev)
    b.checks = []
    note = lambda level, text: b.checks.append({"level": level, "text": text})  # noqa: E731

    stored = stored_assumptions(ctx, fy)
    a = {"depreciation_annual": D(b.opening.get("DEPRECIATION")), "tax_rate_pct": Decimal("25.17"),
         "bf_loss": D0, "revenue_growth_pct": D0, "expense_growth_pct": D0,
         "open_gst_payable": D0, "open_tds_payable": None}
    a.update({k: (None if v is None else D(v)) for k, v in stored.items()})

    opening_bs = {c: v for c, v in b.opening.items() if c in BS_CODES}
    if not opening_bs:
        note("warn", f"No balance sheet has been entered for FY {b.prev}, so FY {fy} opens from nil. "
                     "Enter the earlier year under Prior years.")
    op, diff, split = _opening_ledger(opening_bs, a)
    a.update(split)
    if abs(diff) >= Decimal("0.5"):
        note("warn", f"The FY {b.prev} balance sheet as entered is out of balance by ₹{abs(diff):,.2f} "
                     "(rounding in the signed statements, usually). The difference is carried in suspense.")

    led = Ledger(op)
    f = _collect(ctx, b.lo, b.cut, led) if b.days_elapsed else None
    b.flows = f

    # observed days and rates, unless set
    ar_now = max(led.bal["TRADE_RECEIVABLES"], D0)
    ap_now = max(-(led.bal["TP_OTHERS"] + led.bal["TP_MSME"]), D0)
    obs = {}
    if f and b.days_elapsed:
        if f["rev_gross"]:
            obs["debtor_days"] = min(q2(ar_now / (f["rev_gross"] / b.days_elapsed)), Decimal(365))
        if f["v_gross"]:
            obs["creditor_days"] = min(q2(ap_now / (f["v_gross"] / b.days_elapsed)), Decimal(365))
        base = f["cust_settled"] * (f["rev"] / f["rev_gross"]) if f["rev_gross"] else D0
        if base and f["cust_tds"]:
            obs["customer_tds_pct"] = q2(f["cust_tds"] / base * 100)
    defaults = {"debtor_days": Decimal(45), "creditor_days": Decimal(45), "customer_tds_pct": Decimal(10)}
    b.assumption_source = {}
    for key, fallback in defaults.items():
        if a.get(key) is not None:
            b.assumption_source[key] = "set"
        elif key in obs:
            a[key] = obs[key]; b.assumption_source[key] = "observed this year"
        else:
            a[key] = fallback; b.assumption_source[key] = "default"
    b.assumptions, b.stored = a, stored

    # depreciation to date, then the projection branches off before tax
    led.post("DEPRECIATION", "PPE", q2(D(a["depreciation_annual"]) * b.days_elapsed / b.days_year),
             "Depreciation (assumption)")
    proj = led.copy()
    b.projection = _project(proj, f, a, b.days_elapsed, b.days_left, b.days_year) if f else {"days_left": b.days_left}
    b.tax_actual = _tax(led, a, "Provision for income tax (assumption)")
    b.tax_projected = _tax(proj, a, "Provision for income tax (assumption)")
    b.actual, b.projected = led, proj

    # ---- checks and notes
    if f:
        if f["unmapped"]:
            names = ", ".join(sorted(f["unmapped"], key=lambda n: -f["unmapped"][n])[:5])
            note("warn", f"{len(f['unmapped'])} vendor(s) are not mapped to a statement line, so "
                         f"₹{sum(f['unmapped'].values(), D0):,.2f} of their invoices sits under "
                         f"{LABEL['COGS_PURCHASES' if tenant.company_type == 'TRADING' else 'MISC_EXP']}: "
                         f"{names}{'…' if len(f['unmapped']) > 5 else ''}. Map them under Mapping.")
        sus = led.bal["OCA_SUSPENSE"] + diff
        if abs(sus) >= 1:
            note("warn", f"₹{abs(sus):,.2f} of bank lines and hand-entered payments is unmatched "
                         f"({'net money out' if sus > 0 else 'net money in'}) and sits in suspense. "
                         "Attach the lines on Bank Statements to clear it.")
        if f["card_unallocated"] >= 1:
            note("warn", f"₹{f['card_unallocated']:,.2f} of director-card spend is still unallocated "
                         "and is left out. Allocate it on Director Cards.")
        if not f["bank_lines"]:
            note("info", "No bank statement lines are on file for this year, so receipts and payments "
                         "entered by hand are taken as the bank movement.")
        if led.bal[TDS_PAY] > Decimal("0.5"):
            note("warn", f"TDS deposited exceeds TDS deducted in the books by ₹{led.bal[TDS_PAY]:,.2f} — "
                         "typically TDS on salaries or an earlier year's dues. Set the opening TDS payable "
                         "under Assumptions or pass a journal.")
        if tenant.company_type == "TRADING":
            note("info", "Purchases are expensed as bought. Closing stock is not valued here — pass a "
                         "journal (Dr Inventories, Cr Changes in inventories) for it.")
        if f["capital"]:
            note("info", f"₹{f['capital']:,.2f} of vendor invoices is capitalised (vendors mapped to an asset line).")
    note("info", "Salaries, PF/ESI and employee expenses are counted when paid from the bank, not when "
                 "earned. Opening employee payables stay as they were — pass a journal to clear them.")
    note("info", f"Depreciation is taken at ₹{D(a['depreciation_annual']):,.2f} for the year "
                 f"({'last year’s charge' if 'depreciation_annual' not in stored else 'as set'}), spread by days.")
    note("info", f"Income tax is provided at {D(a['tax_rate_pct'])}% of profit before tax"
                 + (f" after ₹{D(a['bf_loss']):,.2f} of brought-forward losses" if D(a["bf_loss"]) else "")
                 + ". Deferred tax is not worked out; pass a journal for it.")
    if b.days_left > 0 and b.days_elapsed < 60:
        note("warn", f"Only {b.days_elapsed} days of the year have run, so the projection rests on little.")
    if b.days_left > 0 and proj.bs()["CASH_BANK"] < 0:
        note("warn", "The projection ends with a bank overdraft: at the current run rate and payment "
                     "days the year needs funding. Check debtor and creditor days under Assumptions.")
    return b


def _f(x):
    return float(q2(D(x)))


def _rows(lines, valsets, totals_fn, layout):
    """Lines with headings and totals: [{type, code, label, values}]."""
    tots = [totals_fn(v) for v in valsets]
    out = []
    for item in layout:
        if item[0] == "head":
            out.append({"type": "head", "label": item[1]})
        elif item[0] == "group":
            for c, l, *rest in lines:
                if rest[-1] == item[1]:
                    out.append({"type": "line", "code": c, "label": l, "values": [_f(v.get(c)) for v in valsets]})
        else:
            label, fn = item[1], item[2]
            out.append({"type": "total", "label": label, "values": [_f(fn(t)) for t in tots],
                        "strong": len(item) > 3})
    return out


BS_LAYOUT = [
    ("head", "EQUITY AND LIABILITIES"),
    ("head", "Shareholders' funds"), ("group", "Shareholders' funds"),
    ("total", "Total shareholders' funds", lambda t: t["groups"]["Shareholders' funds"]),
    ("head", "Non-current liabilities"), ("group", "Non-current liabilities"),
    ("total", "Total non-current liabilities", lambda t: t["groups"]["Non-current liabilities"]),
    ("head", "Current liabilities"), ("group", "Current liabilities"),
    ("total", "Total current liabilities", lambda t: t["groups"]["Current liabilities"]),
    ("total", "TOTAL EQUITY AND LIABILITIES", lambda t: t["liabilities"], True),
    ("head", "ASSETS"),
    ("head", "Non-current assets"), ("group", "Non-current assets"),
    ("total", "Total non-current assets", lambda t: t["groups"]["Non-current assets"]),
    ("head", "Current assets"), ("group", "Current assets"),
    ("total", "Total current assets", lambda t: t["groups"]["Current assets"]),
    ("total", "TOTAL ASSETS", lambda t: t["assets"], True),
]
PL_LAYOUT = [
    ("head", "Income"), ("group", "Income"),
    ("total", "Total income", lambda t: t["income"], True),
    ("head", "Expenses"), ("group", "Expenses"),
    ("head", "Other expenses"), ("group", "Other expenses"),
    ("total", "Total other expenses", lambda t: t["other_expenses"]),
    ("total", "Total expenses", lambda t: t["expenses"], True),
    ("total", "Profit / (loss) before tax", lambda t: t["pbt"], True),
    ("head", "Tax expense"), ("group", "Tax expense"),
    ("total", "Profit / (loss) for the year", lambda t: t["pat"], True),
]
CF_LAYOUT = [
    ("head", "A. Cash flow from operating activities"), ("group", "Operating activities"),
    ("total", "Net cash from / (used in) operating activities", lambda t: t["operating"], True),
    ("head", "B. Cash flow from investing activities"), ("group", "Investing activities"),
    ("total", "Net cash from / (used in) investing activities", lambda t: t["investing"], True),
    ("head", "C. Cash flow from financing activities"), ("group", "Financing activities"),
    ("total", "Net cash from / (used in) financing activities", lambda t: t["financing"], True),
    ("total", "Net increase / (decrease) in cash and cash equivalents", lambda t: t["net"], True),
]


def statements(ctx, fy: str, as_of: date | None = None) -> dict:
    """The three statements side by side: two earlier years as entered, this
    year to date from the books, and this year projected to its end."""
    b = build(ctx, fy, as_of)
    v2, v1 = load_values(ctx, b.prev2), b.opening
    v3 = load_values(ctx, prev_fy(ctx.tenant, b.prev2))
    act_bs, act_pl = b.actual.bs(), b.actual.pl()
    pro_bs, pro_pl = b.projected.bs(), b.projected.pl()
    open_bs = {c: D(v1.get(c)) for c in BS_CODES}

    cf_note = {}

    def entered_cf(label, vals, before):
        if any(c in vals for c in CF_CODES):
            cf_note[label] = "as entered"
            return {c: D(vals.get(c)) for c in CF_CODES}
        if any(c in vals for c in BS_CODES) and any(c in before for c in BS_CODES):
            cf_note[label] = "derived from the two balance sheets"
            return derive_cash_flow(before, vals, vals)
        cf_note[label] = "not entered"
        return {}

    cf2, cf1 = entered_cf(b.prev2, v2, v3), entered_cf(b.prev, v1, v2)
    cf_act = derive_cash_flow(open_bs, act_bs, act_pl)
    cf_pro = derive_cash_flow(open_bs, pro_bs, pro_pl)

    def cash_rows(sets):
        opens = [bs_totals(o)["cash"] if o is not None else D0 for o, _ in sets]
        nets = [cf_totals(c)["net"] if c else D0 for _, c in sets]
        return [{"type": "total", "label": "Cash and cash equivalents at the beginning of the year",
                 "values": [_f(o) for o in opens]},
                {"type": "total", "label": "Cash and cash equivalents at the end of the year",
                 "values": [_f(o + n) for o, n in zip(opens, nets)], "strong": True}]

    done = b.days_left <= 0
    cols = [{"key": "prev2", "label": f"FY {b.prev2}", "sub": "entered" if v2 else "not entered", "entered": bool(v2)},
            {"key": "prev", "label": f"FY {b.prev}", "sub": "entered" if v1 else "not entered", "entered": bool(v1)},
            {"key": "actual", "label": f"FY {b.fy}", "sub": ("from the books" if done else f"books to {gd(b.cut)}")},
            {"key": "projected", "label": f"FY {b.fy}", "sub": "full year" if done else "projected to year end"}]
    bs_sets = [{c: D(v2.get(c)) for c in BS_CODES}, open_bs, act_bs, pro_bs]
    pl_sets = [{c: D(v2.get(c)) for c in PL_CODES}, {c: D(v1.get(c)) for c in PL_CODES}, act_pl, pro_pl]
    cf_sets = [cf2, cf1, cf_act, cf_pro]
    cf_rows = _rows(CF_LINES, cf_sets, cf_totals, CF_LAYOUT) + cash_rows(
        [(v3 if cf2 else None, cf2), (v2 if cf1 else None, cf1), (open_bs, cf_act), (open_bs, cf_pro)])

    a = b.assumptions
    f = b.flows or {}
    return {
        "fy": b.fy, "start": b.lo.isoformat(), "end": b.hi.isoformat(), "as_of": b.cut.isoformat(),
        "days_elapsed": b.days_elapsed, "days_left": b.days_left, "complete": done,
        "columns": cols,
        "bs": _rows(BS_LINES, bs_sets, bs_totals, BS_LAYOUT),
        "pl": _rows(PL_LINES, pl_sets, pl_totals, PL_LAYOUT),
        "cf": cf_rows, "cf_basis": cf_note,
        "balance_difference": [_f(bs_totals(s)["difference"]) for s in bs_sets],
        "sources": {"actual": b.actual.sources(), "projected": b.projected.sources()},
        "assumptions": {k: (None if a.get(k) is None else _f(a[k])) for k in ASSUMPTION_KEYS},
        "assumption_labels": ASSUMPTION_KEYS,
        "assumption_source": {**{k: ("set" if k in b.stored else "default") for k in ASSUMPTION_KEYS},
                              **b.assumption_source},
        "counts": {"invoices": f.get("invoices", 0), "vendor_invoices": f.get("vinvs", 0),
                   "bank_lines": f.get("bank_lines", 0)},
        "tax": {"actual": _f(b.tax_actual), "projected": _f(b.tax_projected)},
        "projection": {k: (_f(v) if isinstance(v, Decimal) else v) for k, v in b.projection.items()},
        "checks": b.checks,
    }


# ============================================================ GST reconciliation
HEADS = ("igst", "cgst", "sgst")


def _fy_months(lo: date, hi: date):
    out, y, m = [], lo.year, lo.month
    while date(y, m, 1) <= hi:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _next_month(period: str, day: int) -> date:
    y, m = int(period[:4]), int(period[5:7])
    return date(y + (m == 12), 1 if m == 12 else m + 1, day)


def _prev_month(d: date) -> str:
    y, m = (d.year - 1, 12) if d.month == 1 else (d.year, d.month - 1)
    return f"{y}-{m:02d}"


def _govt_by_period(ctx, kinds):
    """{period: {'paid', 'refund', 'rows'}} for statutory payments of these kinds."""
    out = defaultdict(lambda: {"paid": D0, "refund": D0, "rows": []})
    q = (select(M.StmtTxnLink, M.StmtTxn).join(M.StmtTxn, M.StmtTxn.id == M.StmtTxnLink.txn_id)
         .where(M.StmtTxnLink.tenant_id == ctx.tenant.id, M.StmtTxnLink.link_type == "GOVT",
                M.StmtTxnLink.govt_kind.in_(kinds)).order_by(M.StmtTxn.txn_date))
    for l, t in ctx.db.execute(q).all():
        period = l.govt_period or _prev_month(t.txn_date)
        side = "refund" if D(t.credit) > 0 else "paid"
        out[period][side] += D(l.amount)
        out[period]["rows"].append({"date": t.txn_date.isoformat(), "amount": _f(l.amount), "side": side,
                                    "challan_ref": l.challan_ref, "for_month": period, "bank_ref": t.descr})
    return out


def _set_off(liab: dict, credit: dict) -> Decimal:
    """Use input credit against the month's liability in the order the law
    gives (CGST Act s.49, Rule 88A): IGST credit first — against IGST, then
    against CGST and SGST in whatever split leaves least to pay in cash —
    and only then CGST credit against CGST then IGST, and SGST credit against
    SGST then IGST. CGST credit never pays SGST, nor the other way round.
    Both dicts are changed in place. Returns the credit used."""
    used = D0

    def use(c, h, cap=None):
        nonlocal used
        x = min(credit[c], liab[h]) if cap is None else min(credit[c], liab[h], cap)
        credit[c] -= x; liab[h] -= x; used += x

    use("igst", "igst")
    # where a head's own credit will not cover it, IGST credit goes there first
    for h in ("cgst", "sgst"):
        use("igst", h, max(liab[h] - credit[h], D0))
    # IGST credit must be used up before CGST or SGST credit is touched
    for h in ("cgst", "sgst"):
        use("igst", h)
    for c in ("cgst", "sgst"):
        use(c, c)
        use(c, "igst")
    return used


def gst_reconciliation(ctx, fy: str, as_of: date | None = None) -> dict:
    """Month by month for the year: output GST, input credit, what had to be
    paid in cash after set-off, what was paid, and the difference."""
    fy = clean_fy(ctx.tenant, fy)
    lo, hi = fy_bounds(ctx.tenant, fy)
    today = as_of or date.today()
    months = _fy_months(lo, hi)
    zero = lambda: {h: D0 for h in HEADS}  # noqa: E731
    out_m = defaultdict(lambda: {"taxable": D0, **zero(), "count": 0})
    itc_m = defaultdict(lambda: {**zero(), "count": 0})
    for inv in ctx.db.execute(live_invoices(ctx).where(M.Invoice.doc_date >= lo, M.Invoice.doc_date <= hi)).scalars():
        t, m = invoice_tax(ctx, inv), str(inv.doc_date)[:7]
        out_m[m]["taxable"] += t.taxable; out_m[m]["count"] += 1
        for h in HEADS:
            out_m[m][h] += getattr(t, h)
    for vi in ctx.db.execute(ctx.scope(select(M.VendorInvoice), M.VendorInvoice)
                             .where(M.VendorInvoice.doc_date >= lo, M.VendorInvoice.doc_date <= hi)).scalars():
        t, m = vinv_tax(ctx, vi), str(vi.doc_date)[:7]
        if resolve_reg(vi.vendor, vi.gstin) is None or t.tax <= 0:
            continue                                   # no credit from an unregistered vendor
        itc_m[m]["count"] += 1
        for h in HEADS:
            itc_m[m][h] += getattr(t, h)
    # GST withheld by customers (GST TDS) comes into the cash ledger
    gtds_m = defaultdict(lambda: D0)
    for p in ctx.db.execute(ctx.scope(select(M.Payment), M.Payment).where(
            M.Payment.pay_type == "REC", M.Payment.gst_tds != 0,
            M.Payment.pay_date >= lo, M.Payment.pay_date <= hi)).scalars():
        gtds_m[str(p.pay_date)[:7]] += D(p.gst_tds)
    for l, t in ctx.db.execute(
            select(M.StmtTxnLink, M.StmtTxn).join(M.StmtTxn, M.StmtTxn.id == M.StmtTxnLink.txn_id)
            .where(M.StmtTxnLink.tenant_id == ctx.tenant.id, M.StmtTxnLink.link_type == "CUST_INV",
                   M.StmtTxnLink.payment_id.is_(None), M.StmtTxnLink.gst_tds != 0,
                   M.StmtTxn.txn_date >= lo, M.StmtTxn.txn_date <= hi)).all():
        gtds_m[str(t.txn_date)[:7]] += D(l.gst_tds)
    paid = _govt_by_period(ctx, ["GST"])
    filed = {r.period: r for r in ctx.db.execute(ctx.scope(select(M.Gstr3bUpload), M.Gstr3bUpload)).scalars()}

    opening = load_values(ctx, prev_fy(ctx.tenant, fy))
    a = stored_assumptions(ctx, fy)
    open_credit = D(opening.get("STLA_GOVT"))
    open_payable = min(max(D(a.get("open_gst_payable")), D0), D(opening.get("OCL_STATUTORY")))
    # the head of the opening credit is not known from a balance sheet; it is
    # treated as IGST credit, which may be used against any head
    credit = {"igst": open_credit, "cgst": D0, "sgst": D0}

    cur = f"{today.year}-{today.month:02d}"
    done = [m for m in months if m < cur]
    n = len(done)
    avg_out = {k: (sum((out_m[m][k] for m in done), D0) / n if n else D0) for k in ("taxable",) + HEADS}
    avg_itc = {h: (sum((itc_m[m][h] for m in done), D0) / n if n else D0) for h in HEADS}

    rows = []
    for m in months:
        projected = m > cur
        o = {k: (q2(avg_out[k]) if projected else out_m[m][k]) for k in ("taxable",) + HEADS}
        i = {h: (q2(avg_itc[h]) if projected else itc_m[m][h]) for h in HEADS}
        for h in HEADS:
            credit[h] += i[h]
        liab = {h: o[h] for h in HEADS}
        used = _set_off(liab, credit)
        cash = sum(liab.values(), D0)
        p = paid.get(m, {"paid": D0, "refund": D0, "rows": []})
        cash_paid = p["paid"] - p["refund"]
        gtds = gtds_m[m]
        balance = cash - cash_paid - gtds
        due = _next_month(m, 20)
        if projected:
            status = "Projected"
        elif cash < 1 and abs(cash_paid) < 1:
            status = "Nil — covered by credit" if sum(o[h] for h in HEADS) > 0 else "Nil"
        elif abs(balance) <= 1:
            status = "Paid"
        elif balance < -1:
            status = "Excess paid"
        elif m == cur:
            status = "In progress"
        elif cash_paid + gtds > 1:
            status = "Short paid"
        else:
            status = "Overdue" if due < today else "Due"
        fr = filed.get(m)
        f_out = (D(fr.out_igst) + D(fr.out_cgst) + D(fr.out_sgst)) if fr else None
        f_itc = (D(fr.itc_igst) + D(fr.itc_cgst) + D(fr.itc_sgst)) if fr else None
        out_tax = sum((o[h] for h in HEADS), D0)
        rows.append({
            "month": m, "projected": projected, "invoices": 0 if projected else out_m[m]["count"],
            "taxable": _f(o["taxable"]), "out_igst": _f(o["igst"]), "out_cgst": _f(o["cgst"]),
            "out_sgst": _f(o["sgst"]), "out_tax": _f(out_tax),
            "itc_igst": _f(i["igst"]), "itc_cgst": _f(i["cgst"]), "itc_sgst": _f(i["sgst"]),
            "itc": _f(sum(i.values(), D0)), "credit_used": _f(used), "cash_payable": _f(cash),
            "paid": _f(cash_paid), "gst_tds_credit": _f(gtds), "balance": _f(balance),
            "credit_carried": _f(sum(credit.values(), D0)), "due_date": due.isoformat(), "status": status,
            "filed": fr is not None,
            "filed_out_tax": None if f_out is None else _f(f_out),
            "filed_itc": None if f_itc is None else _f(f_itc),
            "books_vs_filed": None if f_out is None else _f((out_tax - sum(i.values(), D0)) - (f_out - f_itc)),
            "payments": p["rows"]})

    act = [r for r in rows if not r["projected"]]
    tot = lambda rs, k: _f(sum((D(r[k]) for r in rs), D0))  # noqa: E731
    other = [{"for_month": k, "paid": _f(v["paid"] - v["refund"])} for k, v in sorted(paid.items())
             if k not in months and any(lo.isoformat() <= r["date"] <= hi.isoformat() for r in v["rows"])]
    outstanding = [r for r in act if r["balance"] > 1 and r["month"] != cur]
    return {
        "fy": fy, "as_of": today.isoformat(), "rows": rows,
        "opening": {"credit": _f(open_credit), "payable": _f(open_payable)},
        "totals": {k: tot(act, k) for k in ("taxable", "out_tax", "itc", "credit_used", "cash_payable",
                                            "paid", "gst_tds_credit", "balance")},
        "summary": {
            "liability_to_date": tot(act, "out_tax"), "itc_to_date": tot(act, "itc"),
            "cash_payable_to_date": tot(act, "cash_payable"),
            "paid_to_date": _f(D(tot(act, "paid")) + D(tot(act, "gst_tds_credit"))),
            "still_to_pay": tot(outstanding, "balance"),
            "overdue": tot([r for r in outstanding if r["due_date"] < today.isoformat()], "balance"),
            "excess_paid": _f(-sum((D(r["balance"]) for r in act if r["balance"] < -1), D0)),
            "credit_in_hand": act[-1]["credit_carried"] if act else _f(open_credit),
            "projected_cash_payable": tot([r for r in rows if r["projected"]], "cash_payable"),
            "months_not_filed": [r["month"] for r in act if not r["filed"] and r["month"] != cur
                                 and (r["out_tax"] or r["itc"])],
        },
        "earlier_periods_paid": other,
        "notes": [
            "Liability is the output GST on live tax invoices; cancelled invoices and proformas are left out.",
            "Input credit is taken from vendor invoices recorded here (registered vendors charging GST), "
            "not from GSTR-2B. Tally it with 2B before relying on it.",
            "Set-off follows CGST Act s.49 and Rule 88A: IGST credit first, split between CGST and SGST to "
            "leave the least cash to pay. Unused credit is carried to the next month.",
            "Paid is what Bank Statements has attached as a GST payment for that month, less GST refunds. "
            "GST withheld by customers (GST TDS) counts as paid once it is in the cash ledger.",
            "The opening credit comes from 'balance with government authorities' in last year's balance "
            "sheet. Its head is not known, so it is used as IGST credit.",
            "Due date is the 20th of the following month (monthly GSTR-3B). Interest and late fee are not worked out.",
            "Future months are projected at the average of the completed months of this year.",
        ],
    }


# ================================================================ TDS projection
def _quarter_due(q: str) -> str:
    """When the deductor's quarterly statement is due, after which the credit shows in Form 26AS."""
    n, y = int(q[1]), int(q[3:7])
    return {1: date(y, 7, 31), 2: date(y, 10, 31), 3: date(y + 1, 1, 31), 4: date(y + 1, 5, 31)}[n].isoformat()


def tds_projection(ctx, fy: str, as_of: date | None = None) -> dict:
    """TDS both ways for the year: what we deduct and owe the government, and
    what customers deduct and we expect back as credit — to date, on what is
    still open, and projected to the year end."""
    from .routers.registers import tds_register, tds_report, _tds_due
    b = build(ctx, fy, as_of)
    fy, today = b.fy, as_of or date.today()
    reg = tds_register("FY" + fy, ctx)
    months = _fy_months(b.lo, b.hi)
    cur = f"{today.year}-{today.month:02d}"

    # ---------------- payable: deducted from vendors
    ded = defaultdict(lambda: {"tds": D0, "count": 0})
    for r in reg["rows"]:
        m = str(r["pay_date"])[:7]
        ded[m]["tds"] += D(r["tds"]); ded[m]["count"] += 1
    dep = _govt_by_period(ctx, ["TDS"])
    opening_payable = D(b.assumptions["open_tds_payable"])
    # the projected deductions are spread over the months still to come
    future = [m for m in months if m > cur]
    proj_total = D(b.projection.get("tds_on_vendors")) if b.days_left > 0 else D0
    proj_month = q2(proj_total / len(future)) if future else D0
    pay_rows = []
    for m in months:
        projected = m > cur
        d = proj_month if projected else ded[m]["tds"]
        p = dep.get(m, {"paid": D0, "refund": D0, "rows": []})
        deposited = p["paid"]
        bal = d - deposited
        due = _tds_due(m)
        if projected:
            status = "Projected"
        elif d < 1 and deposited < 1:
            status = "Nil"
        elif abs(bal) <= 1:
            status = "Deposited"
        elif bal < -1:
            status = "Excess deposited"
        elif deposited > 1:
            status = "Short deposited"
        else:
            status = "Overdue" if due < today else "Due"
        pay_rows.append({"month": m, "projected": projected, "count": 0 if projected else ded[m]["count"],
                         "deducted": _f(d), "deposited": _f(deposited), "balance": _f(bal),
                         "due_date": due.isoformat(), "status": status, "payments": p["rows"]})
    earlier = [{"for_month": kk, "deposited": _f(v["paid"])} for kk, v in sorted(dep.items())
               if kk not in months and any(b.lo.isoformat() <= r["date"] <= b.hi.isoformat() for r in v["rows"])]
    earlier_total = sum((D(e["deposited"]) for e in earlier), D0)
    pending = tds_report(None, ctx)["vendors"]["pending"]
    pending_total = sum((D(r["to_deduct"]) for r in pending), D0)
    act_pay = [r for r in pay_rows if not r["projected"]]
    deducted = sum((D(r["deducted"]) for r in act_pay), D0)
    deposited = sum((D(r["deposited"]) for r in act_pay), D0)
    proj_pay = proj_total
    by_section = defaultdict(lambda: D0)
    for r in reg["rows"]:
        by_section[r["section"] or "Not set"] += D(r["tds"])

    # ---------------- receivable: deducted by customers
    quarters = defaultdict(lambda: {"tds": D0, "received": D0, "count": 0})
    by_cust = defaultdict(lambda: {"tds": D0, "received": D0, "pan": None})
    for r in reg["customers"]:
        q = quarters[r["quarter"]]
        q["tds"] += D(r["tds"]); q["received"] += D(r["received"]); q["count"] += 1
        c = by_cust[r["customer"]]
        c["tds"] += D(r["tds"]); c["received"] += D(r["received"]); c["pan"] = r["pan"]
    received_to_date = sum((v["tds"] for v in quarters.values()), D0)

    # the rate each customer has been deducting at, from every receipt on file
    seen = defaultdict(lambda: {"tds": D0, "taxable": D0})
    taxes = {}

    def _tx(inv):
        if inv.id not in taxes:
            taxes[inv.id] = invoice_tax(ctx, inv)
        return taxes[inv.id]

    for p in ctx.db.execute(ctx.scope(select(M.Payment), M.Payment).where(
            M.Payment.pay_type == "REC", M.Payment.invoice_id.is_not(None))).scalars():
        inv = ctx.db.get(M.Invoice, p.invoice_id)
        if not inv or inv.status == "CANCELLED":
            continue
        t = _tx(inv)
        share = (t.taxable / t.rounded) if t.rounded else D0
        s = seen[inv.customer_id]
        s["tds"] += D(p.tds)
        s["taxable"] += (D(p.amount) + D(p.tds) + D(p.gst_tds)) * share
    default_rate = D(b.assumptions["customer_tds_pct"])
    legacy = {iid: D(v) for iid, v in ctx.db.execute(
        select(M.StmtTxnLink.invoice_id,
               func.sum(M.StmtTxnLink.amount + M.StmtTxnLink.tds + M.StmtTxnLink.gst_tds))
        .where(M.StmtTxnLink.tenant_id == ctx.tenant.id, M.StmtTxnLink.payment_id.is_(None),
               M.StmtTxnLink.invoice_id.is_not(None)).group_by(M.StmtTxnLink.invoice_id)).all()}
    open_rows = []
    for inv in ctx.db.execute(live_invoices(ctx).where(M.Invoice.doc_date <= b.cut)
                              .order_by(M.Invoice.doc_date)).scalars():
        t = _tx(inv)
        bal = t.rounded - settled(ctx, invoice_id=inv.id) - legacy.get(inv.id, D0)
        if bal <= Decimal("0.5"):
            continue
        s = seen[inv.customer_id]
        observed = s["taxable"] > 0 and s["tds"] > 0
        rate = q2(s["tds"] / s["taxable"] * 100) if observed else default_rate
        taxable_open = bal * (t.taxable / t.rounded) if t.rounded else D0
        open_rows.append({"invoice": inv.doc_no, "invoice_date": inv.doc_date.isoformat(),
                          "customer": inv.customer.name, "pan": inv.customer.pan,
                          "outstanding": _f(bal), "taxable_open": _f(taxable_open), "rate_pct": _f(rate),
                          "rate_basis": "this customer's past deductions" if observed else "assumed",
                          "expected_tds": _f(taxable_open * rate / 100)})
    on_open = sum((D(r["expected_tds"]) for r in open_rows), D0)
    # projected: TDS on the billing still to come this year
    proj_billing = D(b.projection.get("revenue"))
    proj_recv = q2(proj_billing * default_rate / 100)

    tax_year = b.tax_projected
    credit_year = received_to_date + on_open + proj_recv
    return {
        "fy": fy, "as_of": today.isoformat(), "days_left": b.days_left,
        "payable": {
            "opening": _f(opening_payable), "rows": pay_rows,
            "deducted_to_date": _f(deducted), "deposited_to_date": _f(deposited),
            "earlier_periods_deposited": earlier, "earlier_total": _f(earlier_total),
            "balance_to_deposit": _f(deducted - deposited + opening_payable - earlier_total),
            "overdue": _f(sum((D(r["balance"]) for r in act_pay if r["status"] == "Overdue"
                               or (r["status"] == "Short deposited" and r["due_date"] < today.isoformat())), D0)),
            "pending": pending, "pending_total": _f(pending_total),
            "projected": _f(proj_pay),
            "expected_for_year": _f(deducted + pending_total + proj_pay),
            "by_section": [{"section": s, "tds": _f(v)} for s, v in sorted(by_section.items())],
            "vendors_without_pan": reg["vendors_without_pan"],
        },
        "receivable": {
            "opening_advance_tax": _f(b.opening.get("STLA_ADV_TAX")),
            "to_date": _f(received_to_date),
            "by_quarter": [{"quarter": q, "tds": _f(v["tds"]), "received": _f(v["received"]), "count": v["count"],
                            "in_26as_by": _quarter_due(q)} for q, v in sorted(quarters.items(), key=lambda x: (x[0][3:], x[0][:2]))],
            "by_customer": [{"customer": c, "pan": v["pan"], "tds": _f(v["tds"]), "received": _f(v["received"])}
                            for c, v in sorted(by_cust.items())],
            "open_invoices": open_rows, "on_open_invoices": _f(on_open),
            "projected_billing": _f(proj_billing), "projected": _f(proj_recv),
            "rate_pct": _f(default_rate), "rate_basis": b.assumption_source.get("customer_tds_pct", "default"),
            "expected_for_year": _f(credit_year),
            "customers_without_pan": reg["customers_without_pan"],
        },
        "income_tax": {
            "estimated_tax_for_year": _f(tax_year), "tax_rate_pct": _f(b.assumptions["tax_rate_pct"]),
            "tds_credit_for_year": _f(credit_year),
            "net_payable": _f(tax_year - credit_year),
            "brought_forward_advance_tax": _f(b.opening.get("STLA_ADV_TAX")),
        },
        "notes": [
            "To pay — TDS deducted when paying vendors is deposited by the 7th of the next month "
            "(30 April for March). Deposited is what Bank Statements has attached as a TDS payment for that month.",
            "Still to deduct — unpaid vendor invoices of vendors with a TDS rate on the vendor master.",
            "To collect — TDS customers deducted is credit against the company's own income tax once it "
            "shows in Form 26AS; it is not received as money. Expected TDS on open invoices uses the rate each "
            "customer has deducted at before, and the assumed rate otherwise.",
            "Projected figures run the year on at the rate seen so far; change the assumptions under Assumptions.",
            "TDS on salaries (s.192) is not tracked here.",
        ],
    }
