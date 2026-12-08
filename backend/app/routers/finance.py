"""Financial statements (v5.4): prior years as entered, this year from the
books, the year projected to its end, and the TDS and GST positions.

Screen permission: finstmt. Every figure is in rupees; the screen converts to
thousands or lakhs for display and entry.
"""
import json
from datetime import date, datetime
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, delete

from .. import models as M, finance as F
from ..deps import Ctx, need
from ..fy import fy_bounds, current_fy

router = APIRouter(prefix="/finance", tags=["finance"])


def _fy(ctx, fy: str) -> str:
    try:
        return F.clean_fy(ctx.tenant, fy)
    except ValueError:
        raise HTTPException(422, f"{fy!r} is not a financial year like 2026-27")


@router.get("/chart")
def chart(ctx: Ctx = Depends(need("finstmt"))):
    """The lines of the three statements, and where vendors and expense heads may be booked."""
    return F.chart()


# ----------------------------------------------------------- entered years
class YearIn(BaseModel):
    basis: str = Field(default="AUDITED", pattern="^(AUDITED|PROVISIONAL)$")
    notes: str | None = Field(default=None, max_length=400)
    # {line code: amount in rupees}; a line left out or blank is not kept
    values: dict[str, Decimal | None]


def _year_out(ctx, fy):
    y = F.load_year(ctx, fy)
    vals = F.load_values(ctx, fy)
    bs = F.bs_totals(vals)
    pl = F.pl_totals(vals)
    lo, hi = fy_bounds(ctx.tenant, fy)
    return {"fy": fy, "start": lo.isoformat(), "end": hi.isoformat(),
            "basis": y.basis if y else "AUDITED", "notes": y.notes if y else None,
            "entered": bool(vals), "values": {k: float(v) for k, v in vals.items()},
            "totals": {"assets": float(bs["assets"]), "liabilities": float(bs["liabilities"]),
                       "difference": float(bs["difference"]), "income": float(pl["income"]),
                       "expenses": float(pl["expenses"]), "pbt": float(pl["pbt"]), "pat": float(pl["pat"])},
            "updated_by": y.updated_by if y else None,
            "updated_at": y.updated_at.isoformat() if y and y.updated_at else None}


@router.get("/years")
def years(ctx: Ctx = Depends(need("finstmt"))):
    """The current financial year, and every year with entered figures."""
    cur = current_fy(ctx.tenant)
    labels = {r for (r,) in ctx.db.execute(ctx.scope(select(M.FinValue.fy), M.FinValue).distinct())}
    labels |= {cur, F.prev_fy(ctx.tenant, cur), F.prev_fy(ctx.tenant, F.prev_fy(ctx.tenant, cur))}
    entered = {r for (r,) in ctx.db.execute(ctx.scope(select(M.FinValue.fy), M.FinValue).distinct())}
    return [{"fy": l, "current": l == cur, "entered": l in entered}
            for l in sorted(labels, reverse=True)]


@router.get("/years/{fy}")
def get_year(fy: str, ctx: Ctx = Depends(need("finstmt"))):
    return _year_out(ctx, _fy(ctx, fy))


@router.put("/years/{fy}")
def save_year(fy: str, body: YearIn, ctx: Ctx = Depends(need("finstmt"))):
    """Keep a year's figures as typed from its signed accounts. The whole year
    is replaced, so a line cleared on screen is cleared here."""
    fy = _fy(ctx, fy)
    bad = sorted(k for k in body.values if k not in F.ALL_CODES)
    if bad:
        raise HTTPException(422, "Not a statement line: " + ", ".join(bad[:8]))
    ctx.db.execute(delete(M.FinValue).where(M.FinValue.tenant_id == ctx.tenant.id, M.FinValue.fy == fy))
    for code, amount in body.values.items():
        if amount is None:
            continue
        ctx.db.add(M.FinValue(tenant_id=ctx.tenant.id, fy=fy, line_code=code, amount=amount))
    y = F.load_year(ctx, fy)
    if not y:
        y = M.FinYear(tenant_id=ctx.tenant.id, fy=fy)
        ctx.db.add(y)
    y.basis, y.notes = body.basis, (body.notes or "").strip() or None
    y.updated_by, y.updated_at = ctx.user.name, datetime.utcnow()
    ctx.db.commit()
    return _year_out(ctx, fy)


@router.delete("/years/{fy}", status_code=204)
def clear_year(fy: str, ctx: Ctx = Depends(need("finstmt"))):
    """Remove a year's entered figures. Its assumptions and journals stay."""
    fy = _fy(ctx, fy)
    ctx.db.execute(delete(M.FinValue).where(M.FinValue.tenant_id == ctx.tenant.id, M.FinValue.fy == fy))
    ctx.db.commit()


# -------------------------------------------------------------- assumptions
class AssumptionsIn(BaseModel):
    # a key left out or null goes back to its default
    values: dict[str, Decimal | None]


@router.put("/assumptions/{fy}")
def save_assumptions(fy: str, body: AssumptionsIn, ctx: Ctx = Depends(need("finstmt"))):
    fy = _fy(ctx, fy)
    bad = sorted(k for k in body.values if k not in F.ASSUMPTION_KEYS)
    if bad:
        raise HTTPException(422, "Not an assumption: " + ", ".join(bad))
    for k, v in body.values.items():
        if v is None:
            continue
        if v < 0 and k not in ("revenue_growth_pct", "expense_growth_pct"):
            raise HTTPException(422, f"{F.ASSUMPTION_KEYS[k]} cannot be negative")
        if k.endswith("_pct") and abs(v) > 1000:
            raise HTTPException(422, f"{F.ASSUMPTION_KEYS[k]} is out of range")
        if k.endswith("_days") and v > 730:
            raise HTTPException(422, f"{F.ASSUMPTION_KEYS[k]} is out of range")
    y = F.load_year(ctx, fy)
    if not y:
        y = M.FinYear(tenant_id=ctx.tenant.id, fy=fy, basis="PROVISIONAL")
        ctx.db.add(y)
    y.assumptions = json.dumps({k: float(v) for k, v in body.values.items() if v is not None})
    y.updated_by, y.updated_at = ctx.user.name, datetime.utcnow()
    ctx.db.commit()
    return F.stored_assumptions(ctx, fy)


# ------------------------------------------------------------------ mapping
class MappingIn(BaseModel):
    vendors: dict[int, str | None] = {}
    heads: dict[int, str | None] = {}


@router.get("/mapping")
def mapping(ctx: Ctx = Depends(need("finstmt"))):
    """Which statement line each vendor's invoices and each expense head go to."""
    default = "COGS_PURCHASES" if ctx.tenant.company_type == "TRADING" else "MISC_EXP"
    vs = ctx.db.execute(ctx.scope(select(M.Vendor), M.Vendor).order_by(M.Vendor.name)).scalars()
    hs = ctx.db.execute(ctx.scope(select(M.ExpenseHead), M.ExpenseHead).order_by(M.ExpenseHead.exp_code)).scalars()
    return {"default_vendor_line": default,
            "vendors": [{"id": v.id, "code": v.code, "name": v.name, "fs_line": v.fs_line} for v in vs],
            "heads": [{"id": h.id, "exp_code": h.exp_code, "name": h.name, "fs_line": h.fs_line,
                       "guess": F.guess_line(h.name)} for h in hs]}


@router.put("/mapping")
def save_mapping(body: MappingIn, ctx: Ctx = Depends(need("finstmt"))):
    for model, items, what in ((M.Vendor, body.vendors, "vendor"), (M.ExpenseHead, body.heads, "expense head")):
        for pk, line in items.items():
            obj = ctx.get(model, pk)
            if not obj:
                raise HTTPException(404, f"No such {what}")
            if line and line not in F.MAPPABLE:
                raise HTTPException(422, f"{line} is not a line a {what} can be booked to")
            obj.fs_line = line or None
    ctx.db.commit()
    return mapping(ctx)


# ----------------------------------------------------------------- journals
class JournalIn(BaseModel):
    jdate: date
    dr_line: str
    cr_line: str
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    note: str | None = Field(default=None, max_length=200)


def _journal_out(j):
    return {"id": j.id, "jdate": j.jdate.isoformat(), "dr_line": j.dr_line, "dr_label": F.LABEL.get(j.dr_line),
            "cr_line": j.cr_line, "cr_label": F.LABEL.get(j.cr_line), "amount": float(j.amount),
            "note": j.note, "created_by": j.created_by}


@router.get("/journals")
def journals(fy: str = Query(...), ctx: Ctx = Depends(need("finstmt"))):
    lo, hi = fy_bounds(ctx.tenant, _fy(ctx, fy))
    rows = ctx.db.execute(ctx.scope(select(M.FinJournal), M.FinJournal)
                          .where(M.FinJournal.jdate >= lo, M.FinJournal.jdate <= hi)
                          .order_by(M.FinJournal.jdate, M.FinJournal.id)).scalars()
    return [_journal_out(j) for j in rows]


@router.post("/journals", status_code=201)
def add_journal(body: JournalIn, ctx: Ctx = Depends(need("finstmt"))):
    """A manual journal for what the documents cannot know."""
    ok = F.BS_CODES | F.PL_CODES
    for code in (body.dr_line, body.cr_line):
        if code not in ok:
            raise HTTPException(422, f"{code} is not a balance sheet or profit-and-loss line")
    if body.dr_line == body.cr_line:
        raise HTTPException(422, "Debit and credit cannot be the same line")
    j = M.FinJournal(tenant_id=ctx.tenant.id, jdate=body.jdate, dr_line=body.dr_line,
                     cr_line=body.cr_line, amount=body.amount,
                     note=(body.note or "").strip() or None, created_by=ctx.user.name)
    ctx.db.add(j)
    ctx.db.commit()
    return _journal_out(j)


@router.delete("/journals/{jid}", status_code=204)
def del_journal(jid: int, ctx: Ctx = Depends(need("finstmt"))):
    j = ctx.get(M.FinJournal, jid)
    if not j:
        raise HTTPException(404, "No such journal")
    ctx.db.delete(j)
    ctx.db.commit()


# ------------------------------------------------------------------ reports
@router.get("/statements")
def statements(fy: str = Query(...), as_of: date | None = None, ctx: Ctx = Depends(need("finstmt"))):
    """Balance sheet, profit and loss and cash flow: two earlier years as
    entered, this year to date from the books, and projected to year end."""
    return F.statements(ctx, _fy(ctx, fy), as_of)


@router.get("/tds-projection")
def tds_projection(fy: str = Query(...), as_of: date | None = None, ctx: Ctx = Depends(need("finstmt"))):
    """TDS to pay and TDS expected as credit, to date and projected."""
    return F.tds_projection(ctx, _fy(ctx, fy), as_of)


@router.get("/gst-reconciliation")
def gst_reconciliation(fy: str = Query(...), as_of: date | None = None, ctx: Ctx = Depends(need("finstmt"))):
    """GST liability against what has been paid, month by month."""
    return F.gst_reconciliation(ctx, _fy(ctx, fy), as_of)
