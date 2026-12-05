import json
from datetime import datetime
from db import DEFAULT_MEMBERSHIP_PLANS, get_setting, log_audit, normalize_phone, now_iso


def compute_totals(visit_fee, parts_cost, labor_cost, inspection_charge, other_charges, membership_discount, voucher_discount):
    """Calculate subtotal, discounts, and final net total strictly on the backend."""
    vf = max(0, int(visit_fee or 0))
    pc = max(0, int(parts_cost or 0))
    lc = max(0, int(labor_cost or 0))
    ic = max(0, int(inspection_charge or 0))
    oc = max(0, int(other_charges or 0))
    md = max(0, int(membership_discount or 0))
    vd = max(0, int(voucher_discount or 0))
    subtotal = vf + pc + lc + ic + oc
    total_discounts = min(subtotal, md + vd)
    total = max(0, subtotal - total_discounts)
    return {
        "visit_fee": vf,
        "parts_cost": pc,
        "labor_cost": lc,
        "inspection_charge": ic,
        "other_charges": oc,
        "subtotal": subtotal,
        "membership_discount": min(subtotal, md),
        "voucher_discount": max(0, total_discounts - min(subtotal, md)),
        "total": total,
    }


def compute_voucher_discount(voucher_row, eligible_amount):
    if not voucher_row or not voucher_row["is_active"] or eligible_amount <= 0:
        return 0
    if voucher_row["discount_type"] == "percent":
        disc = round(eligible_amount * (int(voucher_row["discount_value"]) / 100.0))
        max_d = int(voucher_row["max_discount"] or 0)
        if max_d > 0:
            disc = min(disc, max_d)
        return min(eligible_amount, max(0, disc))
    return min(eligible_amount, max(0, int(voucher_row["discount_value"])))


def validate_voucher(conn, code, subtotal, user_id=None, phone="", exclude_booking_id=None):
    """Validate voucher eligibility, expiry, minimum bill, global cap, and per-user cap."""
    clean_code = str(code or "").strip().upper()
    if not clean_code:
        return None, 0, "Voucher code required."

    v = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ? AND is_active = 1", (clean_code,)).fetchone()
    if not v:
        return None, 0, "Invalid or inactive voucher code."

    if v["expires_at"]:
        today_str = datetime.now().strftime("%Y-%m-%d")
        if v["expires_at"][:10] < today_str:
            return None, 0, "This voucher has expired."

    if subtotal < int(v["min_bill"] or 0):
        return None, 0, f"Minimum bill of ৳{v['min_bill']} required for {v['code']}."

    usage_limit = int(v["usage_limit"] or 0)
    if usage_limit > 0:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM voucher_redemptions WHERE voucher_id = ? AND booking_id != ?",
            (v["id"], exclude_booking_id or -1),
        ).fetchone()[0]
        if cnt >= usage_limit:
            return None, 0, "This voucher has reached its total usage limit."

    per_user_limit = int(v["per_user_limit"] or 0)
    if per_user_limit > 0:
        norm = normalize_phone(phone)
        if user_id:
            u_cnt = conn.execute(
                "SELECT COUNT(*) FROM voucher_redemptions WHERE voucher_id = ? AND user_id = ? AND booking_id != ?",
                (v["id"], user_id, exclude_booking_id or -1),
            ).fetchone()[0]
            if u_cnt >= per_user_limit:
                return None, 0, f"You have already used voucher {v['code']} the maximum number of times."
        elif norm:
            p_cnt = conn.execute(
                "SELECT COUNT(*) FROM voucher_redemptions WHERE voucher_id = ? AND phone_norm = ? AND booking_id != ?",
                (v["id"], norm, exclude_booking_id or -1),
            ).fetchone()[0]
            if p_cnt >= per_user_limit:
                return None, 0, f"This phone number has already used voucher {v['code']}."

    disc = compute_voucher_discount(v, subtotal)
    return v, disc, ""


def get_membership_benefits(conn, user_id, base_visit_fee, labor_and_service_cost):
    """Calculate free-visit eligibility (tracking monthly quota) and labor discount."""
    if not user_id:
        return {"plan_id": "free", "visit_fee": base_visit_fee, "free_visit_used": 0, "membership_discount": 0, "warranty_days": 3}

    u = conn.execute("SELECT membership_plan, membership_expires_at FROM users WHERE id = ?", (user_id,)).fetchone()
    if not u:
        return {"plan_id": "free", "visit_fee": base_visit_fee, "free_visit_used": 0, "membership_discount": 0, "warranty_days": 3}

    plan_id = u["membership_plan"] or "free"
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < datetime.now().strftime("%Y-%m-%d"):
        plan_id = "free"

    plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    plan_cfg = plans.get(plan_id, DEFAULT_MEMBERSHIP_PLANS["free"])

    month_prefix = datetime.now().strftime("%Y-%m")
    used_visits_month = conn.execute(
        """
        SELECT COUNT(*) FROM bookings
        WHERE user_id = ? AND membership_free_visit_used = 1 AND status != 'CANCELLED' AND created_at LIKE ?
        """,
        (user_id, f"{month_prefix}%"),
    ).fetchone()[0]

    free_visit_limit = int(plan_cfg.get("free_visits", 0))
    free_visit_used = 0
    final_visit_fee = int(base_visit_fee or 0)
    if final_visit_fee > 0 and free_visit_limit > 0 and used_visits_month < free_visit_limit:
        final_visit_fee = 0
        free_visit_used = 1

    discount_pct = int(plan_cfg.get("discount_pct", 0))
    mem_discount = round(max(0, int(labor_and_service_cost or 0)) * (discount_pct / 100.0)) if discount_pct > 0 else 0
    warranty_days = int(plan_cfg.get("warranty_days", 3))

    return {
        "plan_id": plan_id,
        "visit_fee": final_visit_fee,
        "free_visit_used": free_visit_used,
        "free_visits_remaining": max(0, free_visit_limit - used_visits_month - free_visit_used),
        "membership_discount": mem_discount,
        "warranty_days": warranty_days,
    }


def create_quotation_version(
    conn,
    booking_row,
    actor_user_id,
    actor_role,
    actor_name,
    parts_cost,
    labor_cost,
    inspection_charge,
    other_charges,
    reason,
    items=None,
    is_admin_correction=False,
):
    """Append an immutable quotation version + line items and update current booking pricing."""
    previous_total = (
        int(booking_row["visit_fee"] or 0)
        + int(booking_row["parts_cost"] or 0)
        + int(booking_row["labor_cost"] or 0)
        + int(booking_row["inspection_charge"] or 0)
        + int(booking_row["other_charges"] or 0)
        - int(booking_row["membership_discount"] or 0)
        - int(booking_row["voucher_discount"] or 0)
    )
    previous_total = max(0, previous_total)

    visit_fee = int(booking_row["visit_fee"] or 0)
    mem_disc = int(booking_row["membership_discount"] or 0)

    # Recalculate voucher discount if a voucher is currently attached
    voucher_disc = int(booking_row["voucher_discount"] or 0)
    if booking_row["voucher_code"]:
        v_row = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ?", (booking_row["voucher_code"].upper(),)).fetchone()
        if v_row:
            sub_before_v = max(0, visit_fee + int(parts_cost) + int(labor_cost) + int(inspection_charge) + int(other_charges) - mem_disc)
            voucher_disc = compute_voucher_discount(v_row, sub_before_v)

    totals = compute_totals(
        visit_fee=visit_fee,
        parts_cost=parts_cost,
        labor_cost=labor_cost,
        inspection_charge=inspection_charge,
        other_charges=other_charges,
        membership_discount=mem_disc,
        voucher_discount=voucher_disc,
    )

    last_ver = conn.execute(
        "SELECT COALESCE(MAX(version_num), 0) FROM quotation_versions WHERE booking_id = ?",
        (booking_row["id"],),
    ).fetchone()[0]
    next_ver = int(last_ver) + 1
    q_status = "ADMIN_CORRECTION" if is_admin_correction else "PENDING_CUSTOMER"
    t = now_iso()

    cur = conn.execute(
        """
        INSERT INTO quotation_versions
        (booking_id, version_num, previous_total, visit_fee, parts_cost, labor_cost, inspection_charge, other_charges,
         membership_discount, voucher_discount, new_total, reason, status, created_by_user_id, created_by_role, created_by_name, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            booking_row["id"],
            next_ver,
            previous_total,
            totals["visit_fee"],
            totals["parts_cost"],
            totals["labor_cost"],
            totals["inspection_charge"],
            totals["other_charges"],
            totals["membership_discount"],
            totals["voucher_discount"],
            totals["total"],
            reason,
            q_status,
            actor_user_id,
            actor_role,
            actor_name,
            t,
        ),
    )
    qv_id = cur.lastrowid

    # Save structured line items
    line_items = items if isinstance(items, list) and items else []
    if not line_items:
        if totals["visit_fee"] > 0:
            line_items.append({"item_type": "visit", "description": "Service Visit Charge", "amount": totals["visit_fee"]})
        if totals["inspection_charge"] > 0:
            line_items.append({"item_type": "inspection", "description": "Inspection Charge", "amount": totals["inspection_charge"]})
        if totals["parts_cost"] > 0:
            line_items.append({"item_type": "parts", "description": "Spare Parts", "amount": totals["parts_cost"]})
        if totals["labor_cost"] > 0:
            line_items.append({"item_type": "labor", "description": "Repair Labor", "amount": totals["labor_cost"]})
        if totals["other_charges"] > 0:
            line_items.append({"item_type": "other", "description": "Other Authorised Charges", "amount": totals["other_charges"]})

    for it in line_items:
        conn.execute(
            "INSERT INTO quotation_items (quotation_version_id, item_type, description, amount) VALUES (?, ?, ?, ?)",
            (
                qv_id,
                str(it.get("item_type", "other"))[:30],
                str(it.get("description", "Item"))[:200],
                max(0, int(it.get("amount") or 0)),
            ),
        )

    # Update booking snapshot & status (if not an admin silent adjustment on completed order)
    new_booking_status = booking_row["status"] if is_admin_correction else "QUOTE_PENDING_CUSTOMER"
    new_quote_status = q_status

    conn.execute(
        """
        UPDATE bookings
        SET current_quote_version = ?, parts_cost = ?, labor_cost = ?, inspection_charge = ?, other_charges = ?,
            voucher_discount = ?, quote_note = ?, quote_status = ?, status = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            next_ver,
            totals["parts_cost"],
            totals["labor_cost"],
            totals["inspection_charge"],
            totals["other_charges"],
            totals["voucher_discount"],
            reason,
            new_quote_status,
            new_booking_status,
            t,
            booking_row["id"],
        ),
    )

    if new_booking_status != booking_row["status"]:
        conn.execute(
            """
            INSERT INTO booking_status_history (booking_id, from_status, to_status, changed_by_user_id, changed_by_role, changed_by_name, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (booking_row["id"], booking_row["status"], new_booking_status, actor_user_id, actor_role, actor_name, f"Quotation V{next_ver}: {reason}", t),
        )

    log_audit(
        conn,
        actor_user_id,
        actor_role,
        actor_name,
        "QUOTATION_REVISED" if not is_admin_correction else "ADMIN_BILL_CORRECTION",
        "booking",
        booking_row["booking_code"],
        f"V{next_ver}: ৳{previous_total} -> ৳{totals['total']} | Reason: {reason}",
    )
    return next_ver, totals
