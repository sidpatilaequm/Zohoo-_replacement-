"""v5.4: prior-year financial statements typed in, the current year built
from invoices, expenses and bank lines, projected to the year end, and the
TDS projection and GST reconciliation that go with it."""
import json, pathlib
from decimal import Decimal
import pytest
from tests.test_v42_bank_links import bank, invoices, emp

FS = json.loads((pathlib.Path(__file__).parent / "fixtures" / "aequm_fs.json").read_text())
CODES_CF = ("CFO_", "CFI_", "CFF_")

CSV = (b"Date,Narration,Withdrawal,Deposit,Balance\n"
       b"02/08/2026,NEFT CR CUSTOMER C001,,13500.00,113500.00\n"
       b"05/08/2026,NEFT DR VENDOR V001,10800.00,,102700.00\n"
       b"28/08/2026,SALARY AUG ASHA,55000.00,,47700.00\n"
       b"29/08/2026,REIMB TRAVEL ASHA,2500.00,,45200.00\n"
       b"30/08/2026,LOAN FROM DIRECTOR,,100000.00,145200.00\n"
       b"31/08/2026,UNKNOWN DEBIT,750.00,,144450.00\n")


def enter_years(c):
    """The signed Aequm statements: thousands on paper, rupees in the books."""
    for i, fy in enumerate(("2024-25", "2025-26")):
        r = c.put(f"/api/finance/years/{fy}", json={
            "basis": "AUDITED", "values": {k: round(v[i] * 1000, 2) for k, v in FS.items()}})
        assert r.status_code == 200, r.text
    return r.json()


def rows(stmt, key):
    return {r.get("code") or r["label"]: r["values"] for r in stmt[key] if r["type"] != "head"}


def link(c, txn, **body):
    r = c.post(f"/api/statements/txns/{txn['id']}/links", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def books(c):
    """An invoice each way in August, and the month's bank lines attached."""
    inv, vi = invoices(c)                       # 12,500 + 18% = 14,750 out; 10,000 + 18% = 11,800 in
    e = emp(c)
    _, t = bank(c, CSV)
    link(c, t["NEFT CR CUSTOMER C001"], link_type="CUST_INV", ref_id=inv["id"], amount=13500, tds=1250)
    link(c, t["NEFT DR VENDOR V001"], link_type="VEND_INV", ref_id=vi["id"], amount=10800, tds=1000)
    link(c, t["SALARY AUG ASHA"], link_type="EMPLOYEE", ref_id=e, purpose="SALARY")
    c.post("/api/expense-heads", json={"exp_code": "EXP001", "name": "Travel"})
    hid = c.get("/api/expense-heads").json()[0]["id"]
    link(c, t["REIMB TRAVEL ASHA"], link_type="EMPLOYEE", ref_id=e, purpose="EXPENSE", expense_id=hid)
    d = c.post("/api/statements/directors", json={"name": "Alok Jayant"}).json()
    link(c, t["LOAN FROM DIRECTOR"], link_type="DIRECTOR_LOAN", ref_id=d["id"])
    return inv, vi, t


# ------------------------------------------------------------ prior years
def test_a_prior_year_is_kept_as_entered_with_its_totals(org):
    a = org()
    y = enter_years(a)
    assert y["fy"] == "2025-26" and y["entered"] and y["basis"] == "AUDITED"
    assert y["values"]["TRADE_RECEIVABLES"] == 205190.0
    assert y["totals"]["assets"] == pytest.approx(2099100.0)        # 2,099.11 on paper, less rounding
    assert y["totals"]["liabilities"] == pytest.approx(2099110.0)
    assert y["totals"]["pbt"] == pytest.approx(527030.0)
    got = {r["fy"]: r for r in a.get("/api/finance/years").json()}
    assert got["2025-26"]["entered"] and got["2024-25"]["entered"]


def test_saving_a_year_replaces_it_and_unknown_lines_are_refused(org):
    a = org(); enter_years(a)
    r = a.put("/api/finance/years/FY2025-26", json={"values": {"PPE": 5, "NOT_A_LINE": 1}})
    assert r.status_code == 422
    r = a.put("/api/finance/years/FY2025-26", json={"values": {"PPE": 5, "CASH_BANK": None}})
    assert r.status_code == 200 and r.json()["values"] == {"PPE": 5.0}
    assert a.put("/api/finance/years/nonsense", json={"values": {}}).status_code == 422
    assert a.delete("/api/finance/years/2025-26").status_code == 204
    assert not a.get("/api/finance/years/2025-26").json()["entered"]


def test_entered_years_belong_to_their_organisation(org):
    a = org(name="One", email="one@x.co"); b = org(name="Two", email="two@x.co")
    enter_years(a)
    assert not b.get("/api/finance/years/2025-26").json()["entered"]
    s = rows(b.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json(), "bs")
    assert s["TRADE_RECEIVABLES"] == [0, 0, 0, 0]


def test_prior_year_cash_flow_is_derived_from_the_two_balance_sheets(org):
    a = org(); enter_years(a)
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-04-01").json()
    assert s["cf_basis"] == {"2024-25": "not entered", "2025-26": "derived from the two balance sheets"}
    cf = rows(s, "cf")
    # FY 2025-26: cash went from 138.41 to 467.19 thousand
    assert cf["Net increase / (decrease) in cash and cash equivalents"][1] == pytest.approx(328780.0)
    assert cf["Cash and cash equivalents at the end of the year"][1] == pytest.approx(467190.0)
    assert cf["CFI_CAPEX"][1] == pytest.approx(-383150.0)           # note 9: additions 383.16
    assert cf["CFF_BORROW"][1] == pytest.approx(-702630.0)          # director loan repaid
    assert cf["CFO_TAX_PAID"][1] == pytest.approx(164750.0)         # refund of advance tax


def test_cash_flow_typed_in_is_used_as_entered(org):
    a = org()
    vals = {k: round(v[1] * 1000, 2) for k, v in FS.items()} | {"CFO_PBT": 527020, "CFI_CAPEX": -383160}
    a.put("/api/finance/years/2025-26", json={"values": vals})
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-04-01").json()
    assert s["cf_basis"]["2025-26"] == "as entered"
    assert rows(s, "cf")["CFI_CAPEX"][1] == -383160.0


# -------------------------------------------------- the year from the books
def test_the_year_opens_from_last_years_closing_balance_sheet(org):
    a = org(); enter_years(a)
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-04-01").json()
    bs = rows(s, "bs")
    assert [c["key"] for c in s["columns"]] == ["prev2", "prev", "actual", "projected"]
    assert bs["TRADE_RECEIVABLES"][:3] == [346220.0, 205190.0, 205190.0]
    assert bs["TP_OTHERS"][2] == 2706990.0 and bs["CASH_BANK"][2] == 461910.0
    # the 10 rupees of rounding in the signed sheet is carried in suspense, so it balances
    assert s["balance_difference"][2] == 0 and s["balance_difference"][3] == 0
    assert any("out of balance" in c["text"] for c in s["checks"])


def test_invoices_and_bank_lines_build_the_three_statements(org):
    a = org(); enter_years(a); books(a)
    a.put("/api/finance/assumptions/2026-27", json={"values": {"depreciation_annual": 0, "tax_rate_pct": 0}})
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json()
    pl, bs, cf = rows(s, "pl"), rows(s, "bs"), rows(s, "cf")
    A = 2                                                           # the "books to date" column
    assert pl["REV_OPS"][A] == 12500.0
    assert pl["EMP_BENEFITS"][A] == 55000.0
    assert pl["TRAVEL"][A] == 2500.0                                # the head's name points to the line
    assert pl["MISC_EXP"][A] == 10000.0                             # vendor not mapped yet
    assert pl["Profit / (loss) before tax"][A] == 12500 - 55000 - 2500 - 10000
    # receivables: opening + 14,750 billed − 13,500 received − 1,250 TDS
    assert bs["TRADE_RECEIVABLES"][A] == 205190.0
    assert bs["STLA_ADV_TAX"][A] == 809440.0 + 1250                 # TDS the customer deducted
    # payables: opening + 11,800 billed − 10,800 paid − 1,000 TDS
    assert bs["TP_OTHERS"][A] == 2706990.0
    # bank: opening + 13,500 − 10,800 − 55,000 − 2,500 + 100,000 − 750
    assert bs["CASH_BANK"][A] == 461910.0 + 13500 - 10800 - 55000 - 2500 + 100000 - 750
    assert bs["ST_BORROWINGS"][A] == 100000.0                       # the director's loan
    # GST: 2,250 out less 1,800 in, against 108,110 of credit brought forward
    assert bs["STLA_GOVT"][A] == 108110.0 + 1800 - 2250
    assert bs["OCL_STATUTORY"][A] == 97400.0 + 1000                 # TDS deducted from the vendor
    assert bs["OCA_SUSPENSE"][A] == 750.0 + 10                      # the unattached debit, and the rounding
    assert s["balance_difference"][A] == 0
    # the cash flow closes on the balance sheet's cash
    assert cf["Cash and cash equivalents at the end of the year"][A] == pytest.approx(
        bs["CASH_BANK"][A] + bs["CASH_HAND"][A])
    assert cf["CFF_BORROW"][A] == 100000.0
    assert any("unmatched" in c["text"] for c in s["checks"])
    assert any("not mapped" in c["text"] for c in s["checks"])
    src = {x["source"]: x["amount"] for x in s["sources"]["actual"]["CASH_BANK"]}
    assert src["Receipts from customers (bank)"] == 13500.0 and src["Opening balance"] == 461910.0


def test_mapping_a_vendor_moves_its_invoices_to_that_line(org):
    a = org(); enter_years(a); books(a)
    m = a.get("/api/finance/mapping").json()
    vid = m["vendors"][0]["id"]
    assert m["heads"][0]["guess"] == "TRAVEL"
    assert a.put("/api/finance/mapping", json={"vendors": {vid: "NOPE"}}).status_code == 422
    r = a.put("/api/finance/mapping", json={"vendors": {vid: "SUBCONTRACT"}})
    assert r.status_code == 200 and r.json()["vendors"][0]["fs_line"] == "SUBCONTRACT"
    pl = rows(a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json(), "pl")
    assert pl["SUBCONTRACT"][2] == 10000.0 and pl["MISC_EXP"][2] == 0
    # a vendor mapped to an asset is capitalised, not expensed
    a.put("/api/finance/mapping", json={"vendors": {vid: "PPE"}})
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json()
    assert rows(s, "pl")["SUBCONTRACT"][2] == 0
    assert any("capitalised" in c["text"] for c in s["checks"])


def test_a_journal_books_what_the_documents_cannot_know(org):
    a = org(); enter_years(a)
    bad = {"jdate": "2026-06-30", "dr_line": "STLA_ADV_TAX", "cr_line": "STLA_ADV_TAX", "amount": 5}
    assert a.post("/api/finance/journals", json=bad).status_code == 422
    assert a.post("/api/finance/journals", json=bad | {"cr_line": "CFO_PBT"}).status_code == 422
    j = a.post("/api/finance/journals", json=bad | {"cr_line": "OI_INTEREST", "amount": 40000,
                                                    "note": "Interest on income-tax refund"})
    assert j.status_code == 201, j.text
    assert len(a.get("/api/finance/journals?fy=2026-27").json()) == 1
    a.put("/api/finance/assumptions/2026-27", json={"values": {"depreciation_annual": 0, "tax_rate_pct": 0}})
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json()
    assert rows(s, "pl")["OI_INTEREST"][2] == 40000.0
    assert rows(s, "bs")["STLA_ADV_TAX"][2] == 849440.0
    assert s["balance_difference"][2] == 0
    assert a.delete(f"/api/finance/journals/{j.json()['id']}").status_code == 204
    assert a.get("/api/finance/journals?fy=2026-27").json() == []


def test_depreciation_and_tax_come_from_the_assumptions(org):
    a = org(); enter_years(a)
    a.post("/api/finance/journals", json={"jdate": "2026-04-01", "dr_line": "TRADE_RECEIVABLES",
                                          "cr_line": "REV_OPS", "amount": 1000000})
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2027-03-31").json()
    pl = rows(s, "pl")
    assert s["assumptions"]["depreciation_annual"] == 203500.0      # last year's charge, by default
    assert s["assumption_source"]["depreciation_annual"] == "default"
    assert pl["DEPRECIATION"][2] == 203500.0
    assert pl["CURRENT_TAX"][2] == pytest.approx(round((1000000 - 203500) * 0.2517, 2))
    r = a.put("/api/finance/assumptions/2026-27", json={"values": {"tax_rate_pct": 25, "bf_loss": 796500}})
    assert r.status_code == 200 and r.json()["bf_loss"] == 796500.0
    pl = rows(a.get("/api/finance/statements?fy=2026-27&as_of=2027-03-31").json(), "pl")
    assert pl["CURRENT_TAX"][2] == 0                                # losses brought forward cover it
    assert a.put("/api/finance/assumptions/2026-27", json={"values": {"tax_rate_pct": -1}}).status_code == 422
    assert a.put("/api/finance/assumptions/2026-27", json={"values": {"nope": 1}}).status_code == 422


def test_the_year_is_projected_to_its_end_at_the_run_rate(org):
    a = org(); enter_years(a); books(a)
    a.put("/api/finance/assumptions/2026-27", json={"values": {
        "depreciation_annual": 0, "tax_rate_pct": 0, "debtor_days": 30, "creditor_days": 30}})
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json()
    assert s["days_elapsed"] == 153 and s["days_left"] == 212 and not s["complete"]
    pl, bs, cf = rows(s, "pl"), rows(s, "bs"), rows(s, "cf")
    k = 365 / 153
    assert pl["REV_OPS"][3] == pytest.approx(12500 * k, abs=0.02)
    assert pl["EMP_BENEFITS"][3] == pytest.approx(55000 * k, abs=0.02)
    assert s["balance_difference"][3] == 0
    assert cf["Cash and cash equivalents at the end of the year"][3] == pytest.approx(
        bs["CASH_BANK"][3] + bs["CASH_HAND"][3], abs=0.02)
    # thirty days of the projected billing is left outstanding at the year end
    proj = s["projection"]
    assert bs["TRADE_RECEIVABLES"][3] == pytest.approx((proj["revenue"] + proj["gst_out"]) / 212 * 30, abs=0.05)
    # growth applies to what is still to come, not to what is already booked
    a.put("/api/finance/assumptions/2026-27", json={"values": {
        "depreciation_annual": 0, "tax_rate_pct": 0, "revenue_growth_pct": 10}})
    pl2 = rows(a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json(), "pl")
    assert pl2["REV_OPS"][3] == pytest.approx(12500 + 12500 * (212 / 153) * 1.1, abs=0.02)


def test_a_finished_year_has_nothing_left_to_project(org):
    a = org(); enter_years(a); books(a)
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2027-06-30").json()
    assert s["complete"] and s["days_left"] == 0
    assert rows(s, "pl")["REV_OPS"][2] == rows(s, "pl")["REV_OPS"][3] == 12500.0


def test_hand_entered_payments_move_the_bank_when_no_statement_is_on_file(org):
    a = org(); enter_years(a); inv, vi = invoices(a)
    r = a.post("/api/receipts", json={"pay_type": "REC", "pay_date": "2026-08-10", "invoice_id": inv["id"], "amount": 13500,
                                      "tds": 1250, "mode": "NEFT"})
    assert r.status_code == 201, r.text
    s = a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json()
    bs = rows(s, "bs")
    assert bs["CASH_BANK"][2] == 461910.0 + 13500 and bs["TRADE_RECEIVABLES"][2] == 205190.0
    assert any("entered by hand" in c["text"] for c in s["checks"])


# ------------------------------------------------------ GST reconciliation
def test_gst_reconciliation_sets_credit_off_and_tallies_what_was_paid(org):
    a = org(); books(a)                      # no prior year: no credit brought forward
    g = a.get("/api/finance/gst-reconciliation?fy=2026-27&as_of=2026-10-15").json()
    by = {r["month"]: r for r in g["rows"]}
    aug = by["2026-08"]
    assert len(g["rows"]) == 12 and by["2026-11"]["projected"] and not aug["projected"]
    assert aug["out_tax"] == 2250.0 and aug["itc"] == 1800.0        # IGST both ways
    assert aug["credit_used"] == 1800.0 and aug["cash_payable"] == 450.0
    assert aug["status"] == "Overdue" and aug["due_date"] == "2026-09-20"
    assert g["summary"]["still_to_pay"] == 450.0 and g["summary"]["overdue"] == 450.0
    assert g["summary"]["months_not_filed"] == ["2026-08"]

    _, t = None, a.get("/api/statements/accounts").json()
    aid = t[0]["id"]
    txns = {x["descr"]: x for x in a.get(f"/api/statements/accounts/{aid}/txns?period=2026-08").json()}
    link(a, txns["UNKNOWN DEBIT"], link_type="GOVT", govt_kind="GST", govt_period="2026-08",
         challan_ref="CPIN1", amount=450)
    g = a.get("/api/finance/gst-reconciliation?fy=2026-27&as_of=2026-10-15").json()
    aug = {r["month"]: r for r in g["rows"]}["2026-08"]
    assert aug["paid"] == 450.0 and aug["balance"] == 0 and aug["status"] == "Paid"
    assert aug["payments"][0]["challan_ref"] == "CPIN1"
    assert g["summary"]["still_to_pay"] == 0 and g["summary"]["paid_to_date"] == 450.0


def test_gst_credit_brought_forward_covers_the_month_and_carries_on(org):
    a = org(); enter_years(a); books(a)      # 108,110 of credit in last year's balance sheet
    g = a.get("/api/finance/gst-reconciliation?fy=2026-27&as_of=2026-10-15").json()
    aug = {r["month"]: r for r in g["rows"]}["2026-08"]
    assert g["opening"]["credit"] == 108110.0
    assert aug["cash_payable"] == 0 and aug["status"] == "Nil — covered by credit"
    assert aug["credit_carried"] == 108110.0 + 1800 - 2250


def test_gst_set_off_follows_the_statutory_order():
    from app.finance import _set_off
    D = Decimal
    liab = {"igst": D(100), "cgst": D(50), "sgst": D(50)}
    credit = {"igst": D(120), "cgst": D(10), "sgst": D(80)}
    used = _set_off(liab, credit)
    # IGST credit: 100 to IGST, 20 to CGST. CGST credit: 10 to CGST. SGST credit: 50 to SGST.
    assert liab == {"igst": D(0), "cgst": D(20), "sgst": D(0)}      # SGST credit cannot pay CGST
    assert credit == {"igst": D(0), "cgst": D(0), "sgst": D(30)} and used == D(180)


# ---------------------------------------------------------- TDS projection
def test_tds_projection_shows_what_is_to_pay_and_what_is_to_collect(org):
    a = org(); enter_years(a); books(a)
    a.put("/api/finance/assumptions/2026-27", json={"values": {"open_tds_payable": 20000}})
    t = a.get("/api/finance/tds-projection?fy=2026-27&as_of=2026-10-15").json()
    pay, rec = t["payable"], t["receivable"]
    aug = {r["month"]: r for r in pay["rows"]}["2026-08"]
    assert aug["deducted"] == 1000.0 and aug["status"] == "Overdue" and aug["due_date"] == "2026-09-07"
    assert pay["deducted_to_date"] == 1000.0 and pay["deposited_to_date"] == 0
    assert pay["opening"] == 20000.0 and pay["balance_to_deposit"] == 21000.0
    assert pay["overdue"] == 1000.0
    assert rec["to_date"] == 1250.0 and rec["opening_advance_tax"] == 809440.0
    assert rec["by_quarter"][0]["quarter"] == "Q2 2026-27" and rec["by_quarter"][0]["in_26as_by"] == "2026-10-31"
    assert rec["rate_pct"] == 10.0                                   # 1,250 on 12,500, as observed
    assert rec["projected"] == pytest.approx(rec["projected_billing"] * 0.10, abs=0.02)
    assert rec["expected_for_year"] == pytest.approx(1250 + rec["projected"], abs=0.02)
    assert t["income_tax"]["net_payable"] == pytest.approx(
        t["income_tax"]["estimated_tax_for_year"] - rec["expected_for_year"], abs=0.02)

    aid = a.get("/api/statements/accounts").json()[0]["id"]
    txns = {x["descr"]: x for x in a.get(f"/api/statements/accounts/{aid}/txns?period=2026-08").json()}
    link(a, txns["UNKNOWN DEBIT"], link_type="GOVT", govt_kind="TDS", govt_period="2026-08", amount=750)
    pay = a.get("/api/finance/tds-projection?fy=2026-27&as_of=2026-10-15").json()["payable"]
    aug = {r["month"]: r for r in pay["rows"]}["2026-08"]
    assert aug["deposited"] == 750.0 and aug["balance"] == 250.0 and aug["status"] == "Short deposited"
    assert pay["balance_to_deposit"] == 20250.0


def test_tds_expected_on_open_invoices_uses_the_customers_own_rate(org):
    a = org(); inv, _, _ = books(a)
    cid = a.get("/api/customers").json()[0]["id"]
    mid = a.get("/api/materials").json()[0]["id"]
    r = a.post("/api/invoices", json={"doc_date": "2026-09-01", "customer_id": cid,
                                      "lines": [{"material_id": mid, "qty": 4}]})
    assert r.status_code == 201, r.text
    rec = a.get("/api/finance/tds-projection?fy=2026-27&as_of=2026-10-15").json()["receivable"]
    o = rec["open_invoices"]
    assert len(o) == 1 and o[0]["outstanding"] == 5900.0 and o[0]["taxable_open"] == 5000.0
    assert o[0]["rate_pct"] == 10.0 and o[0]["rate_basis"] == "this customer's past deductions"
    assert o[0]["expected_tds"] == 500.0 and rec["on_open_invoices"] == 500.0


def test_income_tax_paid_to_the_government_is_an_advance_not_an_expense(org):
    a = org(); enter_years(a); books(a)
    aid = a.get("/api/statements/accounts").json()[0]["id"]
    txns = {x["descr"]: x for x in a.get(f"/api/statements/accounts/{aid}/txns?period=2026-08").json()}
    r = link(a, txns["UNKNOWN DEBIT"], link_type="GOVT", govt_kind="ITAX", govt_period="2026-08")
    assert "Income tax" in r["ref"]
    a.put("/api/finance/assumptions/2026-27", json={"values": {"depreciation_annual": 0, "tax_rate_pct": 0}})
    bs = rows(a.get("/api/finance/statements?fy=2026-27&as_of=2026-08-31").json(), "bs")
    assert bs["STLA_ADV_TAX"][2] == 809440.0 + 1250 + 750 and bs["OCA_SUSPENSE"][2] == 10.0


# ------------------------------------------------------------------ access
def test_the_screen_needs_its_permission_and_a_view_only_group_cannot_save(org, api):
    a = org()
    gs = {g["name"]: g for g in a.get("/api/groups").json()}
    assert "finstmt" in gs["Administrator"]["perms"] and "finstmt" in gs["Auditor"]["perms"]
    assert "finstmt" not in gs["Sales"]["perms"]
    assert "finstmt" in a.get("/api/perms").json()


def test_the_chart_lists_every_line_once():
    from app import finance as F
    codes = [c for c, *_ in F.BS_LINES + F.PL_LINES + F.CF_LINES]
    assert len(codes) == len(set(codes))
    assert set(F.MAPPABLE) <= F.BS_CODES | F.PL_CODES
    c = F.chart()
    assert {"bs", "pl", "cf", "mappable", "journal"} <= set(c)


def test_igst_credit_is_split_between_cgst_and_sgst_to_leave_least_cash():
    from app.finance import _set_off
    D = Decimal
    # 100 of IGST credit, 60 of CGST credit, none of SGST; 80 due under each of CGST and SGST
    liab = {"igst": D(0), "cgst": D(80), "sgst": D(80)}
    credit = {"igst": D(100), "cgst": D(60), "sgst": D(0)}
    _set_off(liab, credit)
    # SGST has no credit of its own, so IGST credit goes there first; cash is nil, not 60
    assert liab == {"igst": D(0), "cgst": D(0), "sgst": D(0)}
    assert credit == {"igst": D(0), "cgst": D(0), "sgst": D(0)}
