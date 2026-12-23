from datetime import date, datetime, timedelta
from decimal import Decimal
import json
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from .. import models as M, schemas as S
from ..deps import Ctx, need, need_any
from ..service import (
    next_no,
    bump,
    doc_fy,
    invoice_no_taken,
    resolve_reg,
    build_lines,
    tracks_stock,
    invoice_tax,
    po_tax,
    vinv_tax,
    settled,
)
from ..tax import hsn_summary, in_words, q2, disc_amount

router = APIRouter(tags=["documents"])


def _party_address(ctx, address_id, party_kind, party_id):
    if not address_id:
        return None
    a = ctx.db.execute(
        ctx.scope(select(M.PartyAddress), M.PartyAddress)
        .where(
            M.PartyAddress.id == address_id,
            M.PartyAddress.party_kind == party_kind,
            M.PartyAddress.party_id == party_id,
            M.PartyAddress.active == True,
        )
    ).scalar_one_or_none()
    if not a:
        raise HTTPException(
            422,
            "Selected address does not belong to this party or is inactive"
        )
    return a


def _line_basis_inclusive(price_mode, inclusive):
    return (True if price_mode == "INCL"
            else False if price_mode == "EXCL" else inclusive)


def _check_discounts(body, resolved):
    """Discounts may not take more off than there is. Percentages are bounded
    by the schema; amounts are checked here against the line and the bill."""
    left = []
    for (n, m, qty, price, _d2, _incl), li in zip(resolved, body.lines):
        value = q2(qty * price)
        if li.disc_type == "AMT" and li.disc_value > value:
            raise HTTPException(
                422, f"Line {n}: discount {li.disc_value} is more than the line value {value}")
        left.append(value - disc_amount(value, li.disc_type, li.disc_value))
    after = sum(left, Decimal("0"))
    if body.disc_type == "AMT" and body.disc_value > after:
        raise HTTPException(
            422, f"Overall discount {body.disc_value} is more than the items total "
                 f"{after} after line discounts")
    if after - disc_amount(after, body.disc_type, body.disc_value) <= 0:
        raise HTTPException(422, "Discounts cannot bring the invoice to nil")


def _claim_no(ctx, body, kind, exclude_id=None, current=None):
    """The number this document will carry. A hand-typed number is kept as
    typed and must not already be used by the same kind of document in the
    same financial year. Blank means the next one in the series."""
    typed = body.doc_no
    if typed is None and current is not None:
        typed = current           # editing and the number was left alone
    if typed:
        clash = invoice_no_taken(ctx, body.doc_type, typed, body.doc_date, exclude_id)
        if clash:
            label = "Proforma" if body.doc_type == "PRO" else "Invoice"
            raise HTTPException(
                409, f"{label} {clash.doc_no} already exists in financial year "
                     f"{doc_fy(ctx, body.doc_date)} (dated {clash.doc_date}). "
                     f"Use another number, or leave it blank for the next in the series.")
        return typed, False
    return next_no(ctx, kind, body.doc_date), True


def tax_json(t):
    f = float
    return {"intra": t.intra, "taxable": f(t.taxable), "cgst": f(t.cgst), "sgst": f(t.sgst),
            "igst": f(t.igst), "tax": f(t.tax), "total": f(t.total), "rounded": f(t.rounded),
            "roundoff": f(t.roundoff), "words": in_words(t.rounded),
            # v4.6 — gross - discount = taxable, all without GST
            "gross": f(t.gross), "discount": f(t.discount),
            "line_discount": f(t.line_discount), "overall_discount": f(t.overall_discount),
            "disc_type": t.disc_type, "disc_value": f(t.disc_value),
            "lines": [{"line_no": L.line_no, "material_id": L.material_id, "code": L.code,
                       "descr": L.descr, "hsn": L.hsn,
                       "uom": L.uom, "qty": f(L.qty), "price": f(L.price), "amount": f(L.amount),
                       "cgst": f(L.cgst), "sgst": f(L.sgst), "igst": f(L.igst),
                       "rate": f(L.rate), "inclusive": L.inclusive,
                       "unit_rate": f(L.unit_rate), "value": f(L.value),
                       "discount": f(L.discount), "list_value": f(L.list_value),
                       "line_disc": f(L.line_disc), "overall_disc": f(L.overall_disc),
                       "disc_type": L.disc_type, "disc_value": f(L.disc_value),
                       "total": f(L.amount + L.cgst + L.sgst + L.igst)} for L in t.lines],
            "hsn": [{k: (f(v) if isinstance(v, Decimal) else v) for k, v in h.items()}
                    for h in hsn_summary(t)]}


# ============================================================== invoices
@router.get("/invoices")
def list_invoices(doc_type: str | None = None, customer_id: int | None = None,
                  start: date | None = None, end: date | None = None,
                  ctx: Ctx = Depends(need("saved"))):
    """Invoices and proformas, newest first. Optionally only one customer's, and
    only those dated from start to end (both inclusive)."""
    if doc_type is not None:
        doc_type = doc_type.upper()
        if doc_type not in ("TAX", "PRO"):
            raise HTTPException(422, "doc_type must be TAX or PRO")
        if doc_type == "PRO":
            ctx.require("proforma")

    q = ctx.scope(select(M.Invoice), M.Invoice)
    if doc_type:
        q = q.where(M.Invoice.doc_type == doc_type)
    elif "proforma" not in ctx.perms:
        q = q.where(M.Invoice.doc_type == "TAX")
    if customer_id is not None:
        q = q.where(M.Invoice.customer_id == customer_id)
    if start is not None:
        q = q.where(M.Invoice.doc_date >= start)
    if end is not None:
        q = q.where(M.Invoice.doc_date <= end)

    out = []
    for inv in ctx.db.execute(
        q.order_by(M.Invoice.doc_date.desc(), M.Invoice.id.desc())
    ).scalars():
        t = invoice_tax(ctx, inv)
        rec = settled(ctx, invoice_id=inv.id)
        out.append({
            "id": inv.id, "doc_no": inv.doc_no, "doc_type": inv.doc_type,
            "status": inv.status, "cancelled_on": inv.cancelled_on,
            "cancel_reason": inv.cancel_reason,
            "doc_date": inv.doc_date, "due_date": inv.due_date,
            "customer": inv.customer.name, "customer_id": inv.customer_id,
            "customer_email": inv.customer.email,
            "gstin": inv.gstin, "pos_state": inv.pos_state, "po_no": inv.po_no,
            "po_date": inv.po_date, "fy": inv.fy,
            "renewal_date": inv.renewal_date,
            "reminder_days": inv.reminder_days,
            "reminder_email": inv.reminder_email,
            "reminder_sent_at": inv.reminder_sent_at,
            "gross": float(t.gross), "discount": float(t.discount),
            "lines_count": len(t.lines),
            "taxable": float(t.taxable), "tax": float(t.tax),
            "total": float(t.rounded), "received": float(rec),
            "outstanding": (
                float(t.rounded - rec)
                if inv.doc_type == "TAX" and inv.status == "ACTIVE" else None
            ),
            "intra": t.intra,
            "converted_from": inv.converted_from,
            "converted_to": inv.converted_to,
            "converted_to_id": inv.converted_to_id,
            "converted_on": inv.converted_on,
        })
    return out


@router.get("/invoices/next-no")
def invoice_next_no(doc_type: str = "TAX", doc_date: date | None = None,
                    ctx: Ctx = Depends(need("invoice"))):
    kind = {"TAX": "invoice", "PRO": "proforma"}.get(doc_type.upper())
    if not kind:
        raise HTTPException(422, "doc_type must be TAX or PRO")
    if kind == "proforma":
        ctx.require("proforma")
    return {"doc_no": next_no(ctx, kind, doc_date), "fy": doc_fy(ctx, doc_date)}


@router.get("/invoices/check-no")
def invoice_check_no(doc_no: str, doc_type: str = "TAX", doc_date: date | None = None,
                     exclude_id: int | None = None, ctx: Ctx = Depends(need("invoice"))):
    """Whether a hand-typed number is free in its financial year."""
    doc_type = doc_type.upper()
    if doc_type not in ("TAX", "PRO"):
        raise HTTPException(422, "doc_type must be TAX or PRO")
    clash = invoice_no_taken(ctx, doc_type, doc_no, doc_date, exclude_id)
    return {"doc_no": doc_no.strip(), "fy": doc_fy(ctx, doc_date),
            "available": clash is None,
            "taken_by": ({"id": clash.id, "doc_date": clash.doc_date,
                          "customer": clash.customer.name} if clash else None)}


@router.get("/invoices/deleted")
def list_deleted_invoices(
    doc_type: str | None = None,
    fy: str | None = None,
    ctx: Ctx = Depends(need_any("saved", "proforma", "invoice"))
):
    """Retrieve history of all deleted invoices."""
    q = select(M.DeletedInvoice).where(M.DeletedInvoice.tenant_id == ctx.tenant.id)
    if doc_type and doc_type != "ALL":
        q = q.where(M.DeletedInvoice.doc_type == doc_type)
    if fy:
        fy_clean = fy.replace("FY", "").strip()
        q = q.where(M.DeletedInvoice.fy == fy_clean)
    q = q.order_by(M.DeletedInvoice.deleted_at.desc())
    rows = ctx.db.execute(q).scalars().all()
    return [
        {
            "id": r.id,
            "original_invoice_id": r.original_invoice_id,
            "doc_no": r.doc_no,
            "doc_type": r.doc_type,
            "doc_date": r.doc_date,
            "fy": r.fy,
            "customer": r.customer_name,
            "customer_code": r.customer_code,
            "customer_gstin": r.customer_gstin,
            "po_no": r.po_no,
            "taxable": float(r.taxable_amount),
            "cgst": float(r.cgst_amount),
            "sgst": float(r.sgst_amount),
            "igst": float(r.igst_amount),
            "tax": float(r.cgst_amount + r.sgst_amount + r.igst_amount),
            "total": float(r.total_amount),
            "deleted_by": r.deleted_by_name,
            "deleted_at": r.deleted_at.isoformat() if r.deleted_at else None,
            "reason": r.deletion_reason,
            "snapshot": json.loads(r.snapshot_json) if r.snapshot_json else None,
        }
        for r in rows
    ]


@router.get("/invoices/deleted/{did}")
def get_deleted_invoice_detail(did: int, ctx: Ctx = Depends(need_any("saved", "proforma", "invoice"))):
    """Retrieve full snapshot details of a deleted invoice."""
    r = ctx.db.execute(
        select(M.DeletedInvoice).where(
            M.DeletedInvoice.id == did,
            M.DeletedInvoice.tenant_id == ctx.tenant.id
        )
    ).scalar_one_or_none()
    if not r:
        raise HTTPException(404, "Deleted invoice record not found")
    return {
        "id": r.id,
        "original_invoice_id": r.original_invoice_id,
        "doc_no": r.doc_no,
        "doc_type": r.doc_type,
        "doc_date": r.doc_date,
        "fy": r.fy,
        "customer": r.customer_name,
        "customer_code": r.customer_code,
        "customer_gstin": r.customer_gstin,
        "po_no": r.po_no,
        "taxable": float(r.taxable_amount),
        "cgst": float(r.cgst_amount),
        "sgst": float(r.sgst_amount),
        "igst": float(r.igst_amount),
        "total": float(r.total_amount),
        "deleted_by": r.deleted_by_name,
        "deleted_at": r.deleted_at.isoformat() if r.deleted_at else None,
        "reason": r.deletion_reason,
        "snapshot": json.loads(r.snapshot_json),
    }


@router.get("/invoices/{iid}")
def get_invoice(iid: int, ctx: Ctx = Depends(need("saved"))):
    inv = ctx.get(M.Invoice, iid)
    if not inv:
        raise HTTPException(404, "No such invoice")
    t, c, o = invoice_tax(ctx, inv), inv.customer, ctx.tenant
    return {
    "invoice": {
        "id": inv.id,
        "doc_no": inv.doc_no,
        "doc_type": inv.doc_type,
        "customer_id": inv.customer_id,
        "doc_date": inv.doc_date,
        "due_date": inv.due_date,
        "po_no": inv.po_no,
        "po_date": inv.po_date,
        "gstin": inv.gstin,
        "pos_state": inv.pos_state,
        "pos_manual": inv.pos_manual,
        "bill_addr_id": inv.bill_addr_id,
        "ship_addr_id": inv.ship_addr_id,
        "price_mode": inv.price_mode,
        "reverse_chg": inv.reverse_chg,
        "subject": inv.subject,
        "instructions": inv.instructions,
        "fy": inv.fy,
        "status": inv.status,
        "disc_type": inv.disc_type,
        "disc_value": float(inv.disc_value or 0),
        "converted_from": inv.converted_from,
        "converted_to": inv.converted_to,
        "converted_to_id": inv.converted_to_id,
        "converted_from_id": ctx.db.execute(
            ctx.scope(select(M.Invoice.id), M.Invoice)
            .where(M.Invoice.converted_to_id == inv.id)).scalars().first(),
        "cancel_reason": inv.cancel_reason,
        "cancelled_on": inv.cancelled_on,
        "lines": [
            {
                "line_no": line.line_no,
                "disc_type": line.disc_type,
                "disc_value": float(line.disc_value or 0),
                "material_id": line.material_id,
                "qty": float(line.qty),
                "price": float(line.price),
                "descr2": line.descr2,
                "price_inclusive": line.price_inclusive,
                "sgst_pct": float(line.sgst_pct or 0),
                "cgst_pct": float(line.cgst_pct or 0),
                "igst_pct": float(line.igst_pct or 0),
                "rate_label": line.rate_label,
            }
            for line in sorted(inv.lines, key=lambda x: x.line_no)
        ],
    },

    "pos_manual": inv.pos_manual,
            "supplier": {"name": o.name, "gstin": o.gstin, "pan": o.pan, "addr": o.addr,
                         "city": o.city, "state": o.state_code, "pin": o.pin,
                         "bank": o.bank, "logo": o.logo},
            "customer": {"name": c.name, "code": c.code, "email": c.email,
                         "party_type": c.party_type,
                         "bill": {"addr": c.bill_addr, "city": c.bill_city,
                                  "state": c.bill_state, "pin": c.bill_pin},
                         "ship": {"addr": c.bill_addr if c.ship_same else c.ship_addr,
                                  "city": c.bill_city if c.ship_same else c.ship_city,
                                  "state": c.bill_state if c.ship_same else c.ship_state,
                                  "pin": c.bill_pin if c.ship_same else c.ship_pin},
                                "ship_same": c.ship_same},
                                "subject": inv.subject,
                                "instructions": inv.instructions,
                                "totals": tax_json(t),
                                "received": float(settled(ctx, invoice_id=inv.id)),
                                "payment": {
                                "bank_name": c.bank_name,
                                "bank_ifsc": c.bank_ifsc,
                                "bank_account": c.bank_account,
                                "terms": c.payment_terms,
                                "term_days": c.payment_term_days,
                            }
    }

@router.post("/invoices", status_code=201)
def add_invoice(body: S.InvoiceIn, ctx: Ctx = Depends(need("invoice"))):
    c = ctx.get(M.Customer, body.customer_id)
    if not c:
        raise HTTPException(422, "No such customer in this organisation")
    reg = resolve_reg(c, body.gstin)
    if c.party_type == "B2B" and reg is None:
        raise HTTPException(422, "A B2B customer must be billed under a GSTIN")
    if c.party_type == "B2C" and body.gstin:
        raise HTTPException(422, "A B2C invoice cannot carry a recipient GSTIN")
    bill_addr = _party_address(ctx, body.bill_addr_id, "CUSTOMER", c.id)
    ship_addr = _party_address(ctx, body.ship_addr_id, "CUSTOMER", c.id)

    if body.pos_state:
        state = ctx.db.get(M.State, body.pos_state)
        if not state:
            raise HTTPException(422, "Invalid place of supply state")
        pos = body.pos_state
        pos_manual = True
    else:
        pos = (
            bill_addr.state_code if bill_addr
            else (reg.state_code if reg else c.bill_state)
        )
        pos_manual = False

    if bill_addr and bill_addr.addr_type not in ("BILLING", "BOTH"):
        raise HTTPException(422, "Selected address cannot be used for billing")
    if ship_addr and ship_addr.addr_type not in ("SHIPPING", "BOTH"):
        raise HTTPException(422, "Selected address cannot be used for shipping")

    range_kind = "proforma" if body.doc_type == "PRO" else "invoice"
    resolved = build_lines(ctx, body.lines)
    _check_discounts(body, resolved)
    doc_no, auto_no = _claim_no(ctx, body, range_kind)
    stock = tracks_stock(ctx)

    if stock:
        for i, m, qty, _, _, _inclusive in resolved:
            if qty > m.stock_qty:
                raise HTTPException(
                    422,
                    f"Line {i}: quantity {qty} exceeds stock of {m.stock_qty}"
                )

    inv = M.Invoice(
        tenant_id=ctx.tenant.id,
        created_by_user_id=ctx.user.id,
        doc_no=doc_no,
        doc_type=body.doc_type,
        doc_date=body.doc_date,
        fy=doc_fy(ctx, body.doc_date),
        disc_type=body.disc_type,
        disc_value=body.disc_value or 0,
        due_date=body.due_date or (
            body.doc_date + timedelta(days=c.payment_term_days)
            if c.payment_term_days > 0
            else None
        ),
        customer_id=c.id,
        gstin=reg.gstin if reg else None,
        pos_state=pos,
        pos_manual=pos_manual,
        po_no=body.po_no,
        po_date=body.po_date,
        reverse_chg=body.reverse_chg,
        subject=(body.subject or "").strip() or None,
        instructions=(body.instructions or "").strip() or None,
        bill_addr_id=bill_addr.id if bill_addr else None,
        ship_addr_id=ship_addr.id if ship_addr else None,
        price_mode=body.price_mode,
    )

    ctx.db.add(inv)
    ctx.db.flush()
    for n, m, qty, price, d2, inclusive in resolved:
        rate = None
        requested_rate_id = body.lines[n - 1].hsn_rate_id

        if requested_rate_id:
            hsn = ctx.db.execute(
                ctx.scope(select(M.HsnCode), M.HsnCode)
                .where(
                    M.HsnCode.code == m.hsn,
                    M.HsnCode.active == True,
                )
            ).scalar_one_or_none()

            if not hsn:
                raise HTTPException(
                    422,
                    f"Line {n}: material HSN {m.hsn} is not active"
                )

            rate = ctx.db.execute(
                select(M.HsnRate)
                .join(M.HsnCode, M.HsnRate.hsn_id == M.HsnCode.id)
                .where(
                    M.HsnRate.id == requested_rate_id,
                    M.HsnRate.hsn_id == hsn.id,
                    M.HsnRate.active == True,
                    M.HsnCode.tenant_id == ctx.tenant.id,
                )
            ).scalar_one_or_none()

            if not rate:
                raise HTTPException(
                    422,
                    f"Line {n}: selected HSN rate belongs to a different code than material HSN {m.hsn}"
                )

        ctx.db.add(
            M.InvoiceLine(
                invoice_id=inv.id,
                line_no=n,
                material_id=m.id,
                qty=qty,
                price=price,
                descr2=d2,
                price_inclusive=_line_basis_inclusive(body.price_mode, inclusive),
                disc_type=body.lines[n - 1].disc_type,
                disc_value=body.lines[n - 1].disc_value or 0,
                sgst_pct=rate.sgst_pct if rate else None,
                cgst_pct=rate.cgst_pct if rate else None,
                igst_pct=rate.igst_pct if rate else None,
                rate_label=rate.label if rate else None,
            )
        )

        if body.doc_type == "TAX" and stock:
            m.stock_qty = m.stock_qty - qty

    if auto_no:
        bump(ctx, range_kind, body.doc_date, used=doc_no)
    ctx.db.commit()
    ctx.db.refresh(inv)
    return {"id": inv.id, "doc_no": inv.doc_no, "fy": inv.fy,
            "totals": tax_json(invoice_tax(ctx, inv))}


@router.put("/invoices/{iid}")
def update_invoice(iid: int, body: S.InvoiceIn,
                   ctx: Ctx = Depends(need("invoice"))):
    inv = ctx.get(M.Invoice, iid)
    if not inv:
        raise HTTPException(404, "No such invoice")

    if inv.status == "CANCELLED":
        raise HTTPException(409, "Cancelled invoices cannot be edited")
    if body.doc_type != inv.doc_type:
        raise HTTPException(409, "The document type cannot be changed while editing")

    payment_exists = ctx.db.execute(
        select(M.Payment.id).where(
            M.Payment.tenant_id == ctx.tenant.id,
            M.Payment.invoice_id == inv.id,
        ).limit(1)
    ).scalar_one_or_none()
    if payment_exists is not None or settled(ctx, invoice_id=inv.id) > Decimal("0"):
        raise HTTPException(
            409, "Invoices with payment history cannot be edited"
        )

    c = ctx.get(M.Customer, body.customer_id)
    if not c:
        raise HTTPException(422, "No such customer in this organisation")

    reg = resolve_reg(c, body.gstin)
    if c.party_type == "B2B" and reg is None:
        raise HTTPException(422, "A B2B customer must be billed under a GSTIN")
    if c.party_type == "B2C" and body.gstin:
        raise HTTPException(422, "A B2C invoice cannot carry a recipient GSTIN")

    bill_addr = _party_address(ctx, body.bill_addr_id, "CUSTOMER", c.id)
    ship_addr = _party_address(ctx, body.ship_addr_id, "CUSTOMER", c.id)

    if bill_addr and bill_addr.addr_type not in ("BILLING", "BOTH"):
        raise HTTPException(422, "Selected address cannot be used for billing")
    if ship_addr and ship_addr.addr_type not in ("SHIPPING", "BOTH"):
        raise HTTPException(422, "Selected address cannot be used for shipping")

    if body.pos_manual:
        if not body.pos_state or not ctx.db.get(M.State, body.pos_state):
            raise HTTPException(422, "Invalid place of supply state")
        pos, pos_manual = body.pos_state, True
    else:
        pos = (
            bill_addr.state_code if bill_addr
            else (reg.state_code if reg else c.bill_state)
        )
        pos_manual = False

    resolved = build_lines(ctx, body.lines)
    _check_discounts(body, resolved)
    range_kind = "proforma" if inv.doc_type == "PRO" else "invoice"
    new_no, auto_no = _claim_no(ctx, body, range_kind, exclude_id=inv.id,
                                current=inv.doc_no)
    stock = tracks_stock(ctx)

    old_qty = {}
    for line in inv.lines:
        old_qty[line.material_id] = (
            old_qty.get(line.material_id, Decimal("0")) + Decimal(str(line.qty))
        )

    new_qty = {}
    for _, material, qty, _, _, _ in resolved:
        new_qty[material.id] = new_qty.get(
            material.id, Decimal("0")
        ) + qty

    if stock and inv.doc_type == "TAX":
        for _, material, _, _, _, _ in resolved:
            available = Decimal(str(material.stock_qty)) + old_qty.get(
                material.id, Decimal("0")
            )
            if new_qty[material.id] > available:
                raise HTTPException(
                    422,
                    f"Insufficient stock for {material.code}: "
                    f"available {available}, required {new_qty[material.id]}"
                )

    # Validate every selected HSN rate before changing saved lines or stock.
    rates = []
    for n, material, _, _, _, _ in resolved:
        requested_rate_id = body.lines[n - 1].hsn_rate_id
        rate = None

        if requested_rate_id:
            hsn = ctx.db.execute(
                ctx.scope(select(M.HsnCode), M.HsnCode).where(
                    M.HsnCode.code == material.hsn,
                    M.HsnCode.active == True,
                )
            ).scalar_one_or_none()

            if not hsn:
                raise HTTPException(
                    422, f"Line {n}: material HSN {material.hsn} is not active"
                )

            rate = ctx.db.execute(
                select(M.HsnRate)
                .join(M.HsnCode, M.HsnRate.hsn_id == M.HsnCode.id)
                .where(
                    M.HsnRate.id == requested_rate_id,
                    M.HsnRate.hsn_id == hsn.id,
                    M.HsnRate.active == True,
                    M.HsnCode.tenant_id == ctx.tenant.id,
                )
            ).scalar_one_or_none()

            if not rate:
                raise HTTPException(
                    422,
                    f"Line {n}: selected HSN rate does not match "
                    f"material HSN {material.hsn}"
                )

        rates.append(rate)

    try:
        # Apply the net stock movement, restoring old quantities before
        # deducting the replacement quantities.
        if stock and inv.doc_type == "TAX":
            materials_by_id = {}
            for line in inv.lines:
                materials_by_id[line.material_id] = line.material
            for _, material, _, _, _, _ in resolved:
                materials_by_id[material.id] = material

            for material_id, material in materials_by_id.items():
                material.stock_qty = (
                    Decimal(str(material.stock_qty))
                    + old_qty.get(material_id, Decimal("0"))
                    - new_qty.get(material_id, Decimal("0"))
                )

        inv.doc_no = new_no
        inv.doc_date = body.doc_date
        inv.fy = doc_fy(ctx, body.doc_date)
        inv.disc_type = body.disc_type
        inv.disc_value = body.disc_value or 0
        inv.due_date = body.due_date or (
            body.doc_date + timedelta(days=c.payment_term_days)
            if c.payment_term_days > 0 else None
        )
        inv.customer_id = c.id
        inv.gstin = reg.gstin if reg else None
        inv.pos_state = pos
        inv.pos_manual = pos_manual
        inv.po_no = body.po_no
        inv.po_date = body.po_date
        inv.reverse_chg = body.reverse_chg
        inv.subject = (body.subject or "").strip() or None
        inv.instructions = (body.instructions or "").strip() or None
        inv.bill_addr_id = bill_addr.id if bill_addr else None
        inv.ship_addr_id = ship_addr.id if ship_addr else None
        inv.price_mode = body.price_mode

        inv.lines.clear()
        ctx.db.flush()

        for n, material, qty, price, descr, inclusive in resolved:
            rate = rates[n - 1]
            ctx.db.add(M.InvoiceLine(
                invoice_id=inv.id,
                line_no=n,
                material_id=material.id,
                qty=qty,
                price=price,
                descr2=descr,
                price_inclusive=_line_basis_inclusive(body.price_mode, inclusive),
                disc_type=body.lines[n - 1].disc_type,
                disc_value=body.lines[n - 1].disc_value or 0,
                sgst_pct=rate.sgst_pct if rate else None,
                cgst_pct=rate.cgst_pct if rate else None,
                igst_pct=rate.igst_pct if rate else None,
                rate_label=rate.label if rate else None,
            ))

        if auto_no:
            bump(ctx, range_kind, body.doc_date, used=new_no)

    except Exception:
        ctx.db.rollback()
        raise

    ctx.db.commit()
    ctx.db.refresh(inv)
    return {
        "id": inv.id,
        "doc_no": inv.doc_no,
        "totals": tax_json(invoice_tax(ctx, inv)),
    }


@router.post("/invoices/{iid}/convert")
def convert(iid: int, doc_no: str | None = None, doc_date: date | None = None,
            override: bool = False,
            ctx: Ctx = Depends(need("invoice"))):
    ctx.require("proforma")
    pro = ctx.get(M.Invoice, iid)
    if not pro:
        raise HTTPException(404, "No such invoice")
    if pro.doc_type != "PRO":
        raise HTTPException(409, "Only a proforma can be converted")

    stock = tracks_stock(ctx)

    if pro.converted_to_id:
        linked = ctx.get(M.Invoice, pro.converted_to_id)
        if linked:
            if not override:
                raise HTTPException(409, "This proforma has already been converted")
            # Override existing tax invoice
            if linked.status == "CANCELLED":
                raise HTTPException(409, f"Cannot override cancelled invoice {linked.doc_no}")
            if settled(ctx, invoice_id=linked.id) > 0:
                raise HTTPException(
                    409,
                    f"Invoice {linked.doc_no} has recorded receipts. Please reverse payments before overriding."
                )

            tax_date = doc_date or linked.doc_date
            if stock:
                for line in linked.lines:
                    line.material.stock_qty += line.qty
                for line in pro.lines:
                    if line.qty > line.material.stock_qty:
                        for l in linked.lines:
                            l.material.stock_qty -= l.qty
                        raise HTTPException(
                            422,
                            f"Insufficient stock for {line.material.code}: "
                            f"available {line.material.stock_qty}, required {line.qty}",
                        )
                for line in pro.lines:
                    line.material.stock_qty -= line.qty

            linked.doc_date = tax_date
            linked.fy = doc_fy(ctx, tax_date)
            linked.customer_id = pro.customer_id
            linked.gstin = pro.gstin
            linked.pos_state = pro.pos_state
            linked.pos_manual = pro.pos_manual
            linked.po_no = pro.po_no
            linked.po_date = pro.po_date
            linked.reverse_chg = pro.reverse_chg
            linked.subject = pro.subject
            linked.instructions = pro.instructions
            linked.bill_addr_id = pro.bill_addr_id
            linked.ship_addr_id = pro.ship_addr_id
            linked.price_mode = pro.price_mode
            linked.disc_type = pro.disc_type
            linked.disc_value = pro.disc_value or 0
            linked.due_date = pro.due_date

            linked.lines.clear()
            ctx.db.flush()

            for line in pro.lines:
                ctx.db.add(M.InvoiceLine(
                    invoice_id=linked.id,
                    line_no=line.line_no,
                    material_id=line.material_id,
                    qty=line.qty,
                    price=line.price,
                    descr2=line.descr2,
                    sgst_pct=line.sgst_pct,
                    cgst_pct=line.cgst_pct,
                    igst_pct=line.igst_pct,
                    rate_label=line.rate_label,
                    price_inclusive=line.price_inclusive,
                    disc_type=line.disc_type,
                    disc_value=line.disc_value or 0,
                ))

            pro.converted_on = date.today()
            ctx.db.commit()
            ctx.db.refresh(linked)
            return {
                "id": linked.id,
                "doc_no": linked.doc_no,
                "converted_from": pro.doc_no,
                "proforma_id": pro.id,
                "totals": tax_json(invoice_tax(ctx, linked)),
            }

    tax_date = doc_date or pro.doc_date
    doc_no = (doc_no or "").strip() or None
    if doc_no and len(doc_no) > 40:
        raise HTTPException(422, "A document number can be 40 characters at most")
    new_no = doc_no or next_no(ctx, "invoice", tax_date)
    clash = invoice_no_taken(ctx, "TAX", new_no, tax_date)
    if clash:
        raise HTTPException(
            409, f"Invoice {clash.doc_no} already exists in financial year "
                 f"{doc_fy(ctx, tax_date)}")

    stock = tracks_stock(ctx)
    if stock:
        for line in pro.lines:
            if line.qty > line.material.stock_qty:
                raise HTTPException(
                    422,
                    f"Insufficient stock for {line.material.code}: "
                    f"available {line.material.stock_qty}, required {line.qty}",
                )

    tax = M.Invoice(
        tenant_id=pro.tenant_id,
        doc_no=new_no,
        doc_type="TAX",
        doc_date=tax_date,
        fy=doc_fy(ctx, tax_date),
        created_by_user_id=ctx.user.id,
        disc_type=pro.disc_type,
        disc_value=pro.disc_value or 0,
        due_date=pro.due_date,
        customer_id=pro.customer_id,
        gstin=pro.gstin,
        pos_state=pro.pos_state,
        po_no=pro.po_no,
        po_date=pro.po_date,
        reverse_chg=pro.reverse_chg,
        converted_from=pro.doc_no,
        status="ACTIVE",
        subject=pro.subject,
        instructions=pro.instructions,
        bill_addr_id=pro.bill_addr_id,
        ship_addr_id=pro.ship_addr_id,
        pos_manual=pro.pos_manual,
        price_mode=pro.price_mode,
    )
    ctx.db.add(tax)
    ctx.db.flush()

    for line in pro.lines:
        ctx.db.add(M.InvoiceLine(
            invoice_id=tax.id,
            line_no=line.line_no,
            material_id=line.material_id,
            qty=line.qty,
            price=line.price,
            descr2=line.descr2,
            sgst_pct=line.sgst_pct,
            cgst_pct=line.cgst_pct,
            igst_pct=line.igst_pct,
            rate_label=line.rate_label,
            price_inclusive=line.price_inclusive,
            disc_type=line.disc_type,
            disc_value=line.disc_value or 0,
        ))
        if stock:
            line.material.stock_qty -= line.qty

    pro.converted_to = new_no
    pro.converted_to_id = tax.id
    pro.converted_on = date.today()

    pro_docs = ctx.db.execute(
        select(M.DocFile).where(
            M.DocFile.tenant_id == ctx.tenant.id,
            M.DocFile.invoice_id == pro.id,
        )
    ).scalars().all()
    for d in pro_docs:
        ctx.db.add(
            M.DocFile(
                tenant_id=ctx.tenant.id,
                invoice_id=tax.id,
                filename=d.filename,
                content_type=d.content_type,
                size_bytes=d.size_bytes,
                content=d.content,
                notes=d.notes,
                uploaded_by=d.uploaded_by,
            )
        )

    if not doc_no:
        bump(ctx, "invoice", tax_date, used=new_no)

    ctx.db.commit()
    ctx.db.refresh(tax)
    return {
        "id": tax.id,
        "doc_no": tax.doc_no,
        "converted_from": pro.doc_no,
        "proforma_id": pro.id,
        "totals": tax_json(invoice_tax(ctx, tax)),
    }


@router.post("/invoices/{iid}/cancel")
def cancel_invoice(iid: int, body: S.CancelIn, ctx: Ctx = Depends(need_any("saved", "invoice"))):
    """Cancel a tax invoice. The document stays on file (a GST document number must
    not be reused and GSTR-1 table 13 reports it as cancelled), but:

    - it drops out of every GST register, GSTR-1 and GSTR-3B, which reverses the
      output tax it carried;
    - stock issued on it comes back;
    - every receipt against it, including any TDS the customer had deducted, is
      reversed by a contra entry dated today that references the original, so
      the TDS receivable and the settlement position both return to nil.
    """
    inv = ctx.get(M.Invoice, iid)
    if not inv:
        raise HTTPException(404, "No such invoice")
    if inv.status == "CANCELLED":
        raise HTTPException(409, f"{inv.doc_no} is already cancelled")
    if inv.doc_type != "TAX":
        raise HTTPException(409, "A proforma is not a tax document; delete it instead")
    today = date.today()
    reversed_entries = []
    for p in ctx.db.execute(ctx.scope(select(M.Payment), M.Payment)
                            .where(M.Payment.invoice_id == inv.id)).scalars():
        if p.reverses_id or Decimal(str(p.amount)) + Decimal(str(p.tds)) + Decimal(str(p.gst_tds or 0)) == 0:
            continue
        r = M.Payment(tenant_id=ctx.tenant.id, pay_type="REC", pay_date=today,
                      invoice_id=inv.id, amount=-p.amount, tds=-p.tds,
                      gst_tds=-(p.gst_tds or 0), mode="Adjustment",
                      bank_ref=p.bank_ref, bank_acct=p.bank_acct, reverses_id=p.id,
                      narration=f"Reversal of RCPT/{p.id:05d} — {inv.doc_no} cancelled")
        ctx.db.add(r)
        reversed_entries.append({"receipt": f"RCPT/{p.id:05d}", "amount": float(p.amount),
                                 "tds": float(p.tds)})
    if tracks_stock(ctx):
        for l in inv.lines:
            l.material.stock_qty = l.material.stock_qty + l.qty
    t = invoice_tax(ctx, inv)
    inv.status, inv.cancelled_on = "CANCELLED", today
    inv.cancelled_by, inv.cancel_reason = ctx.user.name, body.reason
    ctx.db.commit()
    return {"id": inv.id, "doc_no": inv.doc_no, "status": inv.status,
            "gst_reversed": {"taxable": float(t.taxable), "cgst": float(t.cgst),
                             "sgst": float(t.sgst), "igst": float(t.igst)},
            "receipts_reversed": reversed_entries,
            "tds_reversed": float(sum(Decimal(str(r["tds"])) for r in reversed_entries)),
            "stock_restored": (
                [{"code": l.material.code, "qty": float(l.qty)} for l in inv.lines]
                if tracks_stock(ctx) else []
            )}


@router.delete("/invoices/{iid}", status_code=204)
def del_invoice(
    iid: int,
    reason: str | None = Query(None, description="Reason for deleting the invoice"),
    ctx: Ctx = Depends(need_any("saved", "proforma", "invoice"))
):
    actual_reason = (reason or "").strip()
    if not actual_reason:
        actual_reason = "Manual deletion"
    elif len(actual_reason) < 3:
        raise HTTPException(422, "Deletion reason must be at least 3 characters")

    inv = ctx.get(M.Invoice, iid)
    if not inv:
        raise HTTPException(404, "No such invoice")
    if inv.status != "CANCELLED" and settled(ctx, invoice_id=iid) > 0:
        raise HTTPException(409, "That invoice has receipts against it. Please cancel or reverse payments first.")

    if inv.doc_type == "PRO" and inv.converted_to_id:
        linked = ctx.get(M.Invoice, inv.converted_to_id)
        if linked:
            raise HTTPException(409, "Delete the linked tax invoice before deleting this proforma")

    if inv.doc_type == "TAX" and inv.converted_from:
        pro = ctx.db.execute(
            ctx.scope(select(M.Invoice), M.Invoice).where(
                M.Invoice.doc_type == "PRO",
                M.Invoice.converted_to_id == inv.id,
            ).limit(1)
        ).scalar_one_or_none()
        if pro:
            pro.converted_to = None
            pro.converted_to_id = None
            pro.converted_on = None

    if inv.doc_type == "TAX" and inv.status != "CANCELLED" and tracks_stock(ctx):
        for line in inv.lines:
            line.material.stock_qty += line.qty

    t = invoice_tax(ctx, inv)
    lines_data = []
    for line in inv.lines:
        lines_data.append({
            "line_no": line.line_no,
            "material_id": line.material_id,
            "material_code": line.material.code if line.material else None,
            "material_name": line.material.descr if line.material else None,
            "hsn": line.material.hsn if line.material else None,
            "qty": float(line.qty),
            "price": float(line.price),
            "descr2": line.descr2,
            "sgst_pct": float(line.sgst_pct) if line.sgst_pct is not None else None,
            "cgst_pct": float(line.cgst_pct) if line.cgst_pct is not None else None,
            "igst_pct": float(line.igst_pct) if line.igst_pct is not None else None,
            "rate_label": line.rate_label,
            "disc_type": line.disc_type,
            "disc_value": float(line.disc_value) if line.disc_value else 0,
            "price_inclusive": line.price_inclusive,
        })

    snapshot = {
        "id": inv.id,
        "doc_no": inv.doc_no,
        "doc_type": inv.doc_type,
        "doc_date": str(inv.doc_date),
        "due_date": str(inv.due_date) if inv.due_date else None,
        "fy": inv.fy,
        "status": inv.status,
        "cancelled_on": str(inv.cancelled_on) if inv.cancelled_on else None,
        "cancelled_by": inv.cancelled_by,
        "cancel_reason": inv.cancel_reason,
        "customer": {
            "id": inv.customer.id if inv.customer else None,
            "name": inv.customer.name if inv.customer else None,
            "code": inv.customer.code if inv.customer else None,
            "pan": inv.customer.pan if inv.customer else None,
            "bill_addr": inv.customer.bill_addr if inv.customer else None,
            "bill_city": inv.customer.bill_city if inv.customer else None,
            "bill_state": inv.customer.bill_state if inv.customer else None,
            "bill_pin": inv.customer.bill_pin if inv.customer else None,
        },
        "gstin": inv.gstin,
        "pos_state": inv.pos_state,
        "po_no": inv.po_no,
        "po_date": str(inv.po_date) if inv.po_date else None,
        "reverse_chg": inv.reverse_chg,
        "subject": inv.subject,
        "instructions": inv.instructions,
        "disc_type": inv.disc_type,
        "disc_value": float(inv.disc_value) if inv.disc_value else 0,
        "totals": {
            "taxable": float(t.taxable),
            "cgst": float(t.cgst),
            "sgst": float(t.sgst),
            "igst": float(t.igst),
            "total": float(t.rounded),
            "intra": t.intra,
        },
        "lines": lines_data,
        "created_by": inv.created_by.name if inv.created_by else None,
        "deleted_by": ctx.user.name,
        "deleted_at": datetime.utcnow().isoformat(),
        "deletion_reason": actual_reason,
    }

    del_entry = M.DeletedInvoice(
        tenant_id=ctx.tenant.id,
        original_invoice_id=inv.id,
        doc_no=inv.doc_no,
        doc_type=inv.doc_type,
        doc_date=inv.doc_date,
        fy=inv.fy,
        customer_id=inv.customer_id,
        customer_name=inv.customer.name if inv.customer else "Unknown",
        customer_code=inv.customer.code if inv.customer else None,
        customer_gstin=inv.gstin,
        po_no=inv.po_no,
        taxable_amount=t.taxable,
        cgst_amount=t.cgst,
        sgst_amount=t.sgst,
        igst_amount=t.igst,
        total_amount=t.rounded,
        deleted_by_user_id=ctx.user.id,
        deleted_by_name=ctx.user.name,
        deletion_reason=actual_reason,
        deleted_at=datetime.utcnow(),
        snapshot_json=json.dumps(snapshot),
    )
    ctx.db.add(del_entry)

    ctx.db.delete(inv)
    ctx.db.commit()


# ======================================================= purchase orders
@router.get("/purchase-orders")
def list_pos(ctx: Ctx = Depends(need_any("po", "vinv"))):
    out = []
    vi_by_po = {
        vi.po_id: vi
        for vi in ctx.db.execute(
            ctx.scope(select(M.VendorInvoice), M.VendorInvoice).where(
                M.VendorInvoice.po_id.is_not(None)
            )
        ).scalars()
    }
    for po in ctx.db.execute(ctx.scope(select(M.PurchaseOrder), M.PurchaseOrder)
                             .order_by(M.PurchaseOrder.doc_date.desc())).scalars():
        t = po_tax(ctx, po)
        vi = vi_by_po.get(po.id)
        out.append({"id": po.id, "doc_no": po.doc_no, "doc_date": po.doc_date,
                    "req_date": po.req_date, "vendor": po.vendor.name,
                    "vendor_id": po.vendor_id, "vendor_email": po.vendor.email,
                    "gstin": po.gstin, "status": po.status, "bill_addr": po.bill_addr,
                    "ship_addr": po.ship_addr,
                    "subject": po.subject, "payment_terms": po.payment_terms, "instructions": po.instructions,
                    "taxable": float(t.taxable),
                    "tax": float(t.tax), "total": float(t.rounded), "intra": t.intra,
                    "invoiced_doc_no": vi.doc_no if vi else None,
                    "invoiced_id": vi.id if vi else None,
                    "invoiced_our_no": vi.our_no if vi else None,
                    "lines": [{"material_id": l.material_id, "code": l.material.code,
                               "descr": l.material.descr, "qty": float(l.qty),
                               "price": float(l.price), "descr2": l.descr2} for l in po.lines]})
    return out


@router.post("/purchase-orders", status_code=201)
def add_po(body: S.PoIn, ctx: Ctx = Depends(need("po"))):
    v = ctx.get(M.Vendor, body.vendor_id)
    if not v:
        raise HTTPException(422, "No such vendor in this organisation")
    reg = resolve_reg(v, body.gstin)
    doc_no = body.doc_no or next_no(ctx, "po", body.doc_date)
    if ctx.db.execute(ctx.scope(select(M.PurchaseOrder), M.PurchaseOrder)
                      .where(M.PurchaseOrder.doc_no == doc_no)).scalar_one_or_none():
        raise HTTPException(409, f"Purchase order {doc_no} already exists")
    o = ctx.tenant
    bill = body.bill_addr or f"{o.name}\n{o.addr or ''}\n{o.city or ''} {o.pin or ''}\nGSTIN {o.gstin or ''}"
    po = M.PurchaseOrder(tenant_id=o.id, doc_no=doc_no, doc_date=body.doc_date,
                         req_date=body.req_date, vendor_id=v.id,
                         gstin=reg.gstin if reg else None, bill_addr=bill,
                         ship_same=body.ship_same,
                         ship_addr=bill if body.ship_same else body.ship_addr,
                         subject=body.subject or None,
                         payment_terms=body.payment_terms or (v.payment_terms if v else None),
                         instructions=body.instructions or None)
    ctx.db.add(po)
    ctx.db.flush()
    for n, m, qty, price, d2, _inclusive in build_lines(
        ctx, body.lines, use_cost=True
    ):
        ctx.db.add(M.PoLine(po_id=po.id, line_no=n, material_id=m.id, qty=qty, price=price, descr2=d2,))
    if not body.doc_no:
        bump(ctx, "po", body.doc_date)
    ctx.db.commit()
    ctx.db.refresh(po)
    return {"id": po.id, "doc_no": po.doc_no, "totals": tax_json(po_tax(ctx, po))}


@router.get("/purchase-orders/{pid}")
def get_po(pid: int, ctx: Ctx = Depends(need_any("po", "vinv"))):
    po = ctx.get(M.PurchaseOrder, pid)
    if not po:
        raise HTTPException(404, "No such purchase order")
    t = po_tax(ctx, po)
    return {
        "id": po.id, "doc_no": po.doc_no, "doc_date": po.doc_date,
        "req_date": po.req_date, "vendor": po.vendor.name,
        "vendor_id": po.vendor_id, "vendor_email": po.vendor.email,
        "gstin": po.gstin, "status": po.status, "bill_addr": po.bill_addr,
        "ship_same": po.ship_same, "ship_addr": po.ship_addr,
        "subject": po.subject, "payment_terms": po.payment_terms, "instructions": po.instructions,
        "taxable": float(t.taxable), "tax": float(t.tax),
        "total": float(t.rounded), "intra": t.intra,
        "lines": [{"material_id": l.material_id, "code": l.material.code,
                   "descr": l.material.descr, "qty": float(l.qty),
                   "price": float(l.price), "descr2": l.descr2} for l in po.lines]
    }


@router.put("/purchase-orders/{pid}")
def update_po(pid: int, body: S.PoIn, ctx: Ctx = Depends(need("po"))):
    po = ctx.get(M.PurchaseOrder, pid)
    if not po:
        raise HTTPException(404, "No such purchase order")
    if po.status == "INVOICED":
        raise HTTPException(409, "Invoiced purchase orders cannot be edited")

    has_grn = ctx.db.execute(
        select(M.StockLedger.id).where(M.StockLedger.po_id == po.id)
    ).scalar_one_or_none()
    if has_grn:
        raise HTTPException(409, "Purchase orders with goods receipts cannot be edited")

    v = ctx.get(M.Vendor, body.vendor_id)
    if not v:
        raise HTTPException(422, "No such vendor in this organisation")
    reg = resolve_reg(v, body.gstin)

    o = ctx.tenant
    bill = body.bill_addr or f"{o.name}\n{o.addr or ''}\n{o.city or ''} {o.pin or ''}\nGSTIN {o.gstin or ''}"

    po.vendor_id = v.id
    po.gstin = reg.gstin if reg else None
    po.doc_date = body.doc_date
    po.req_date = body.req_date
    po.bill_addr = bill
    po.ship_same = body.ship_same
    po.ship_addr = bill if body.ship_same else body.ship_addr
    po.subject = body.subject or None
    po.payment_terms = body.payment_terms or None
    po.instructions = body.instructions or None

    po.lines.clear()
    ctx.db.flush()

    for n, m, qty, price, d2, _inclusive in build_lines(
        ctx, body.lines, use_cost=True
    ):
        ctx.db.add(M.PoLine(po_id=po.id, line_no=n, material_id=m.id, qty=qty, price=price, descr2=d2))

    ctx.db.commit()
    ctx.db.refresh(po)
    return {"id": po.id, "doc_no": po.doc_no, "totals": tax_json(po_tax(ctx, po))}


@router.delete("/purchase-orders/{pid}", status_code=204)
def del_po(pid: int, ctx: Ctx = Depends(need("po"))):
    po = ctx.get(M.PurchaseOrder, pid)
    if not po:
        raise HTTPException(404, "No such purchase order")
    if po.status == "INVOICED":
        raise HTTPException(409, f"Purchase order {po.doc_no} is already invoiced and cannot be deleted")

    has_vinv = ctx.db.execute(
        select(M.VendorInvoice.id).where(M.VendorInvoice.po_id == po.id)
    ).scalar_one_or_none()
    if has_vinv:
        raise HTTPException(409, f"Purchase order {po.doc_no} is linked to a vendor invoice. Delete the vendor invoice first.")

    has_grn = ctx.db.execute(
        select(M.StockLedger.id).where(M.StockLedger.po_id == po.id)
    ).scalar_one_or_none()
    has_disc = ctx.db.execute(
        select(M.Discrepancy.id).where(M.Discrepancy.po_id == po.id)
    ).scalar_one_or_none()
    if has_grn or has_disc:
        raise HTTPException(409, f"Purchase order {po.doc_no} has goods receipts or discrepancy records. It cannot be deleted.")

    ctx.db.delete(po)
    ctx.db.commit()


# ======================================================= vendor invoices
@router.get("/vendor-invoices")
def list_vinv(ctx: Ctx = Depends(need_any("po", "vinv"))):
    out = []
    for vi in ctx.db.execute(ctx.scope(select(M.VendorInvoice), M.VendorInvoice)
                             .order_by(M.VendorInvoice.doc_date.desc())).scalars():
        t = vinv_tax(ctx, vi)
        paid = settled(ctx, vinv_id=vi.id)
        po = ctx.db.get(M.PurchaseOrder, vi.po_id) if vi.po_id else None
        out.append({"id": vi.id, "doc_no": vi.doc_no, "our_no": vi.our_no, "doc_date": vi.doc_date,
                    "due_date": vi.due_date, "vendor": vi.vendor.name,
                    "vendor_id": vi.vendor_id, "po_no": po.doc_no if po else None,
                    "taxable": float(t.taxable), "tax": float(t.tax),
                    "total": float(t.rounded), "paid": float(paid),
                    "outstanding": float(t.rounded - paid), "intra": t.intra})
    return out


@router.post("/vendor-invoices", status_code=201)
def add_vinv(body: S.VendorInvoiceIn, ctx: Ctx = Depends(need_any("po", "vinv"))):
    po = ctx.get(M.PurchaseOrder, body.po_id) if body.po_id else None
    if body.po_id and not po:
        raise HTTPException(422, "No such purchase order in this organisation")
    vid = po.vendor_id if po else body.vendor_id
    v = ctx.get(M.Vendor, vid)
    if not v:
        raise HTTPException(422, "No such vendor")
    if ctx.db.execute(ctx.scope(select(M.VendorInvoice), M.VendorInvoice).where(
            M.VendorInvoice.vendor_id == vid,
            M.VendorInvoice.doc_no == body.doc_no)).scalar_one_or_none():
        raise HTTPException(409, f"{v.name} already has an invoice numbered {body.doc_no}")
    if body.lines:
        resolved = [
            (n, m, qty, price, d2)
            for n, m, qty, price, d2, _inclusive
            in build_lines(ctx, body.lines, use_cost=True)
        ]

    elif po:
        resolved = [(l.line_no, l.material, l.qty, l.price, l.descr2)
                    for l in sorted(po.lines, key=lambda x: x.line_no)]
    else:
        raise HTTPException(422, "Give lines, or a purchase order to copy them from")

    due_date = body.due_date
    if due_date and due_date < body.doc_date:
        due_date = body.doc_date

    vi = M.VendorInvoice(
        tenant_id=ctx.tenant.id,
        doc_no=body.doc_no,
        doc_date=body.doc_date,
        due_date=due_date,
        vendor_id=vid,
        gstin=body.gstin or (po.gstin if po else None),
        po_id=body.po_id,
        our_no=next_no(ctx, "vinv", body.doc_date),
    )
    bump(ctx, "vinv", body.doc_date)

    ctx.db.add(vi)
    ctx.db.flush()

    for n, m, qty, price, d2 in resolved:
        ctx.db.add(
            M.VendorInvoiceLine(
                vinv_id=vi.id,
                line_no=n,
                material_id=m.id,
                qty=qty,
                price=price,
                descr2=d2,
            )
        )

        if tracks_stock(ctx):
            m.stock_qty = (m.stock_qty or Decimal(0)) + qty

    if po:
        po.status = "INVOICED"
        # Copy supporting documents from purchase order to purchase invoice
        try:
            po_docs = ctx.db.execute(
                select(M.DocFile).where(
                    M.DocFile.tenant_id == ctx.tenant.id,
                    M.DocFile.po_id == po.id,
                )
            ).scalars().all()
            for d in po_docs:
                ctx.db.add(
                    M.DocFile(
                        tenant_id=ctx.tenant.id,
                        vinv_id=vi.id,
                        filename=d.filename,
                        content_type=d.content_type,
                        size_bytes=d.size_bytes,
                        content=d.content,
                        notes=d.notes,
                        uploaded_by=d.uploaded_by,
                    )
                )
        except Exception:
            # Fallback in case po_id column migration is still propagating or doc_files has schema mismatch
            pass

    ctx.db.commit()
    ctx.db.refresh(vi)

    res = {
        "id": vi.id,
        "doc_no": vi.doc_no,
        "totals": tax_json(vinv_tax(ctx, vi)),
    }

    if po:
        pt, vt = po_tax(ctx, po), vinv_tax(ctx, vi)
        res["variance"] = {
            "po_taxable": float(pt.taxable),
            "invoice_taxable": float(vt.taxable),
            "difference": float(vt.taxable - pt.taxable),
        }

    return res


@router.post("/purchase-orders/{pid}/convert", status_code=201)
def convert_po(
    pid: int,
    doc_no: str | None = None,
    doc_date: date | None = None,
    ctx: Ctx = Depends(need_any("po", "vinv")),
):
    po = ctx.get(M.PurchaseOrder, pid)
    if not po:
        raise HTTPException(404, "No such purchase order")
    if po.status == "INVOICED":
        raise HTTPException(400, f"Purchase order {po.doc_no} has already been converted to an invoice")

    inv_date = doc_date or date.today()
    due = None
    if po.req_date and po.req_date >= inv_date:
        due = po.req_date
    elif po.vendor and getattr(po.vendor, "payment_term_days", None):
        due = inv_date + timedelta(days=po.vendor.payment_term_days)
    else:
        due = inv_date

    inv_no = (doc_no or "").strip() or next_no(ctx, "vinv", inv_date)
    body = S.VendorInvoiceIn(
        doc_no=inv_no,
        doc_date=inv_date,
        due_date=due,
        po_id=po.id,
        vendor_id=po.vendor_id,
        gstin=po.gstin,
        lines=[],
    )
    return add_vinv(body, ctx)


# ============================================================== payments
def _pay_rows(ctx, kind):
    out = []
    from_bank = {pid for (pid,) in ctx.db.execute(
        select(M.StmtTxnLink.payment_id).where(
            M.StmtTxnLink.tenant_id == ctx.tenant.id,
            M.StmtTxnLink.payment_id.is_not(None))).all()}
    for p in ctx.db.execute(ctx.scope(select(M.Payment), M.Payment)
                            .where(M.Payment.pay_type == kind)
                            .order_by(M.Payment.pay_date.desc())).scalars():
        if p.invoice_id:
            d = ctx.db.get(M.Invoice, p.invoice_id)
            party, doc = (d.customer.name, d.doc_no) if d else ("Customer", f"Invoice #{p.invoice_id}")
        elif p.vinv_id:
            d = ctx.db.get(M.VendorInvoice, p.vinv_id)
            party, doc = (d.vendor.name, d.doc_no) if d else ("Vendor", f"Bill #{p.vinv_id}")
        elif getattr(p, "vendor_id", None):
            v = ctx.db.get(M.Vendor, p.vendor_id)
            party, doc = (v.name if v else "Vendor"), "Advance / On Account"
        else:
            party, doc = "Direct", "Payment"
        out.append({"id": p.id, "pay_date": p.pay_date, "party": party, "doc": doc,
                    "reverses_id": p.reverses_id,
                    "amount": float(p.amount), "tds": float(p.tds),
                    "gst_tds": float(p.gst_tds or 0), "mode": p.mode,
                    "bank_ref": p.bank_ref, "bank_acct": p.bank_acct,
                    "narration": p.narration, "from_bank": p.id in from_bank})
    return out


@router.get("/receipts")
def receipts(ctx: Ctx = Depends(need("crec"))):
    return _pay_rows(ctx, "REC")


@router.get("/vendor-payments")
def vendor_payments(ctx: Ctx = Depends(need("vpay"))):
    return _pay_rows(ctx, "PAY")


def _make_payment(body: S.PaymentIn, ctx: Ctx):
    if body.pay_type == "REC":
        inv = ctx.get(M.Invoice, body.invoice_id)
        if not inv:
            raise HTTPException(422, "No such invoice")
        if inv.doc_type != "TAX":
            raise HTTPException(422, "A proforma cannot be settled; convert it to a tax invoice first")
        due = invoice_tax(ctx, inv).rounded - settled(ctx, invoice_id=inv.id)
    elif body.vinv_id:
        vi = ctx.get(M.VendorInvoice, body.vinv_id)
        if not vi:
            raise HTTPException(422, "No such vendor invoice")
        due = vinv_tax(ctx, vi).rounded - settled(ctx, vinv_id=vi.id)
    else:
        v = ctx.get(M.Vendor, body.vendor_id)
        if not v:
            raise HTTPException(422, "No such vendor")
        due = None
    withheld = body.tds + body.gst_tds
    if due is not None and body.amount + withheld > due + Decimal("0.50"):
        raise HTTPException(422,
            f"Amount {body.amount} plus TDS {body.tds}"
            + (f" plus GST withheld {body.gst_tds}" if body.gst_tds else "")
            + f" exceeds the outstanding {due}")
    p = M.Payment(tenant_id=ctx.tenant.id, **body.model_dump())
    ctx.db.add(p)
    ctx.db.commit()
    ctx.db.refresh(p)
    out_after = float(due - body.amount - withheld) if due is not None else 0.0
    return {"id": p.id, "outstanding_after": out_after}


@router.post("/receipts", status_code=201)
def add_receipt(body: S.PaymentIn, ctx: Ctx = Depends(need("crec"))):
    body.pay_type = "REC"
    return _make_payment(body, ctx)


@router.post("/vendor-payments", status_code=201)
def add_vendor_payment(body: S.PaymentIn, ctx: Ctx = Depends(need("vpay"))):
    body.pay_type = "PAY"
    return _make_payment(body, ctx)


@router.delete("/payments/{pid}", status_code=204)
def del_payment(pid: int, ctx: Ctx = Depends(need("crec"))):
    p = ctx.get(M.Payment, pid)
    if not p:
        raise HTTPException(404, "No such entry")
    # v4.9 — a receipt posted by attaching an invoice on Bank Statements goes
    # with that attachment; deleting it here would leave the two out of step.
    if ctx.db.execute(select(M.StmtTxnLink.id).where(
            M.StmtTxnLink.tenant_id == ctx.tenant.id,
            M.StmtTxnLink.payment_id == p.id)).first():
        what = "receipt" if p.pay_type == "REC" else "payment"
        raise HTTPException(
            409, f"This {what} was posted from the bank statement. Remove the invoice "
                 f"from its transaction on Bank Statements and the {what} goes with it.")
    ctx.db.delete(p)
    ctx.db.commit()


class ReminderIn(BaseModel):
    renewal_date: date | None = None
    reminder_days: int | None = Field(default=7, ge=0, le=365)
    reminder_email: str | None = Field(default=None, max_length=200)


@router.put("/invoices/{inv_id}/reminder")
def set_invoice_reminder(inv_id: int, body: ReminderIn, ctx: Ctx = Depends(need("invoice"))):
    inv = ctx.get(M.Invoice, inv_id)
    if not inv:
        raise HTTPException(404, "No such invoice")
    inv.renewal_date = body.renewal_date
    inv.reminder_days = body.reminder_days if body.renewal_date else None
    inv.reminder_email = (body.reminder_email or "").strip() or None
    if not body.renewal_date:
        inv.reminder_sent_at = None
    ctx.db.commit()
    return {
        "id": inv.id,
        "renewal_date": inv.renewal_date,
        "reminder_days": inv.reminder_days,
        "reminder_email": inv.reminder_email,
        "reminder_sent_at": inv.reminder_sent_at,
    }


@router.post("/invoices/{inv_id}/reminder/send")
def send_invoice_reminder(inv_id: int, ctx: Ctx = Depends(need("invoice"))):
    inv = ctx.get(M.Invoice, inv_id)
    if not inv:
        raise HTTPException(404, "No such invoice")
    to_addr = (inv.reminder_email or ctx.user.email or "").strip()
    if not to_addr:
        raise HTTPException(422, "Set a reminder email address first")
    from .. import mailer
    subj = f"Renewal Reminder: {inv.doc_no} ({inv.customer.name})"
    due_str = inv.renewal_date.isoformat() if inv.renewal_date else "upcoming"
    body = (
        f"Hello,\n\n"
        f"This is a renewal reminder for invoice {inv.doc_no} ({inv.customer.name}).\n"
        f"Renewal due date: {due_str}\n\n"
        f"Regards,\n{ctx.tenant.name}"
    )
    mailer.send_mail(ctx.tenant, [to_addr], subj, body)
    inv.reminder_sent_at = datetime.utcnow()
    ctx.db.commit()
    return {"sent_to": to_addr, "reminder_sent_at": inv.reminder_sent_at}
