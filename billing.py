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
    applied_mem = min(subtotal, md)
    remaining_after_mem = max(0, subtotal - applied_mem)
    applied_vou = min(remaining_after_mem, vd)
    total = max(0, subtotal - applied_mem - applied_vou)
    return {
        "visit_fee": vf,
        "parts_cost": pc,
        "labor_cost": lc,
        "inspection_charge": ic,
        "other_charges": oc,
        "subtotal": subtotal,
        "membership_discount": applied_mem,
        "voucher_discount": applied_vou,
        "total": total,
    }


def compute_voucher_discount(voucher_row, eligible_amount):
    if not voucher_row or not voucher_row["is_active"] or eligible_amount <= 0:
        return 0
    if eligible_amount < int(voucher_row["min_bill"] or 0):
        return 0
    if voucher_row["discount_type"] == "percent":
        disc = round(eligible_amount * (int(voucher_row["discount_value"]) / 100.0))
        max_d = int(voucher_row["max_discount"] or 0)
        if max_d > 0:
            disc = min(disc, max_d)
        return min(eligible_amount, max(0, disc))
    return min(eligible_amount, max(0, int(voucher_row["discount_value"])))


def sync_voucher_used_count(conn, voucher_id):
    if not voucher_id:
        return
    cnt = conn.execute("SELECT COUNT(*) FROM voucher_redemptions WHERE voucher_id = ?", (voucher_id,)).fetchone()[0]
    conn.execute("UPDATE vouchers SET used_count = ? WHERE id = ?", (cnt, voucher_id))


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


def compute_membership_labor_discount(conn, user_id, labor_and_service_cost, fallback_discount=0):
    """Recalculate labor discount for active member when labor cost changes."""
    if not user_id:
        return max(0, int(fallback_discount or 0))
    u = conn.execute("SELECT membership_plan, membership_expires_at FROM users WHERE id = ?", (user_id,)).fetchone()
    if not u:
        return max(0, int(fallback_discount or 0))
    plan_id = u["membership_plan"] or "free"
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < datetime.now().strftime("%Y-%m-%d"):
        plan_id = "free"
    plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    plan_cfg = plans.get(plan_id, DEFAULT_MEMBERSHIP_PLANS["free"])
    discount_pct = int(plan_cfg.get("discount_pct", 0))
    return round(max(0, int(labor_and_service_cost or 0)) * (discount_pct / 100.0)) if discount_pct > 0 else 0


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


def get_user_membership_summary(conn, user_id):
    """Return full membership status, monthly free-visit balance, and pending subscription request."""
    plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    free_cfg = plans.get("free", DEFAULT_MEMBERSHIP_PLANS["free"])
    if not user_id:
        return {
            "effective_plan": "free",
            "plan_name": free_cfg.get("name", "Basic (Free)"),
            "discount_pct": 0,
            "free_visits_total": 0,
            "free_visits_used_this_month": 0,
            "free_visits_remaining": 0,
            "warranty_days": int(free_cfg.get("warranty_days", 3)),
            "expires_at": "",
            "is_expired": False,
            "pending_subscription": None,
        }

    u = conn.execute("SELECT membership_plan, membership_expires_at FROM users WHERE id = ?", (user_id,)).fetchone()
    raw_plan = (u["membership_plan"] if u else "free") or "free"
    exp = (u["membership_expires_at"] if u else "") or ""
    today_str = datetime.now().strftime("%Y-%m-%d")
    is_expired = bool(raw_plan != "free" and exp and exp[:10] < today_str)
    eff_plan = "free" if is_expired else raw_plan
    cfg = plans.get(eff_plan, free_cfg)

    month_prefix = datetime.now().strftime("%Y-%m")
    used_month = conn.execute(
        """
        SELECT COUNT(*) FROM bookings
        WHERE user_id = ? AND membership_free_visit_used = 1 AND status != 'CANCELLED' AND created_at LIKE ?
        """,
        (user_id, f"{month_prefix}%"),
    ).fetchone()[0]

    total_fv = int(cfg.get("free_visits", 0))
    rem_fv = max(0, total_fv - used_month)

    pending_sub = conn.execute(
        "SELECT * FROM membership_subscriptions WHERE user_id = ? AND status = 'PENDING_VERIFICATION' ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()

    return {
        "effective_plan": eff_plan,
        "stored_plan": raw_plan,
        "plan_name": cfg.get("name", eff_plan.title()),
        "discount_pct": int(cfg.get("discount_pct", 0)),
        "free_visits_total": total_fv,
        "free_visits_used_this_month": used_month,
        "free_visits_remaining": rem_fv,
        "warranty_days": int(cfg.get("warranty_days", 3)),
        "expires_at": exp[:10] if exp else "",
        "is_expired": is_expired,
        "pending_subscription": dict(pending_sub) if pending_sub else None,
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
    """
    Append an immutable quotation version + line items.
    - Workshop proposals stay in quotation_versions as PENDING_CUSTOMER without overwriting
      the customer's currently approved bill on bookings until explicit customer consent!
    - Admin audited corrections apply immediately and supersede any pending workshop quote.
    """
    approved_totals = compute_totals(
        booking_row["visit_fee"],
        booking_row["parts_cost"],
        booking_row["labor_cost"],
        booking_row["inspection_charge"],
        booking_row["other_charges"],
        booking_row["membership_discount"],
        booking_row["voucher_discount"],
    )
    previous_total = approved_totals["total"]

    visit_fee = int(booking_row["visit_fee"] or 0)
    pc = max(0, int(parts_cost or 0))
    lc = max(0, int(labor_cost or 0))
    ic = max(0, int(inspection_charge or 0))
    oc = max(0, int(other_charges or 0))

    mem_disc = compute_membership_labor_discount(
        conn,
        booking_row["user_id"],
        lc,
        fallback_discount=booking_row["membership_discount"],
    )

    voucher_disc = int(booking_row["voucher_discount"] or 0)
    if booking_row["voucher_code"]:
        v_row = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ?", (booking_row["voucher_code"].upper(),)).fetchone()
        if v_row:
            sub_before_v = max(0, visit_fee + pc + lc + ic + oc - mem_disc)
            voucher_disc = compute_voucher_discount(v_row, sub_before_v)
        else:
            voucher_disc = 0

    totals = compute_totals(
        visit_fee=visit_fee,
        parts_cost=pc,
        labor_cost=lc,
        inspection_charge=ic,
        other_charges=oc,
        membership_discount=mem_disc,
        voucher_discount=voucher_disc,
    )

    # Supersede any prior unapproved quote versions so only one version is pending at a time
    conn.execute(
        """
        UPDATE quotation_versions
        SET status = 'SUPERSEDED'
        WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')
        """,
        (booking_row["id"],),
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
         membership_discount, voucher_discount, new_total, reason, status, created_by_user_id, created_by_role,
         created_by_name, customer_consent_accepted, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            1 if is_admin_correction else 0,
            t,
        ),
    )
    qv_id = cur.lastrowid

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

    if is_admin_correction:
        new_booking_status = (
            "QUOTE_APPROVED" if booking_row["status"] == "QUOTE_PENDING_CUSTOMER" else booking_row["status"]
        )
        conn.execute(
            """
            UPDATE bookings
            SET current_quote_version = ?, parts_cost = ?, labor_cost = ?, inspection_charge = ?, other_charges = ?,
                membership_discount = ?, voucher_discount = ?, quote_note = ?, quote_status = 'APPROVED', status = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                next_ver,
                totals["parts_cost"],
                totals["labor_cost"],
                totals["inspection_charge"],
                totals["other_charges"],
                totals["membership_discount"],
                totals["voucher_discount"],
                reason,
                new_booking_status,
                t,
                booking_row["id"],
            ),
        )
        if booking_row["voucher_code"]:
            conn.execute(
                "UPDATE voucher_redemptions SET discount_applied = ? WHERE booking_id = ?",
                (totals["voucher_discount"], booking_row["id"]),
            )
    else:
        # Keep bookings' approved cost fields untouched until customer confirms updated consent!
        new_booking_status = "QUOTE_PENDING_CUSTOMER"
        conn.execute(
            """
            UPDATE bookings
            SET current_quote_version = ?, quote_note = ?, quote_status = 'PENDING_CUSTOMER', status = ?, updated_at = ?
            WHERE id = ?
            """,
            (next_ver, reason, new_booking_status, t, booking_row["id"]),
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


def approve_pending_quotation(conn, booking_row, actor_user_id, actor_name, note=""):
    """Promote the pending workshop quotation onto bookings after explicit customer consent."""
    qv = conn.execute(
        """
        SELECT * FROM quotation_versions
        WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')
        ORDER BY version_num DESC LIMIT 1
        """,
        (booking_row["id"],),
    ).fetchone()
    if not qv:
        return None

    t = now_iso()
    conn.execute(
        """
        UPDATE quotation_versions
        SET status = 'APPROVED', customer_consent_accepted = 1, customer_action_by = ?, customer_action_at = ?, customer_note = ?
        WHERE id = ?
        """,
        (actor_user_id, t, note, qv["id"]),
    )

    next_status = "CUSTOMER_CONFIRMATION_PENDING" if booking_row["otp_verified"] else "QUOTE_APPROVED"
    conn.execute(
        """
        UPDATE bookings
        SET current_quote_version = ?, visit_fee = ?, parts_cost = ?, labor_cost = ?, inspection_charge = ?, other_charges = ?,
            membership_discount = ?, voucher_discount = ?, quote_note = ?, quote_status = 'APPROVED', status = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            qv["version_num"],
            qv["visit_fee"],
            qv["parts_cost"],
            qv["labor_cost"],
            qv["inspection_charge"],
            qv["other_charges"],
            qv["membership_discount"],
            qv["voucher_discount"],
            qv["reason"],
            next_status,
            t,
            booking_row["id"],
        ),
    )
    if booking_row["voucher_code"]:
        conn.execute(
            "UPDATE voucher_redemptions SET discount_applied = ? WHERE booking_id = ?",
            (qv["voucher_discount"], booking_row["id"]),
        )

    conn.execute(
        """
        INSERT INTO booking_status_history (booking_id, from_status, to_status, changed_by_user_id, changed_by_role, changed_by_name, note, created_at)
        VALUES (?, ?, ?, ?, 'customer', ?, ?, ?)
        """,
        (
            booking_row["id"],
            booking_row["status"],
            next_status,
            actor_user_id,
            actor_name,
            f"Customer confirmed updated billing consent for V{qv['version_num']} (৳{qv['new_total']}) {note}".strip(),
            t,
        ),
    )
    log_audit(
        conn,
        actor_user_id,
        "customer",
        actor_name,
        "QUOTATION_CONSENT_APPROVED",
        "booking",
        booking_row["booking_code"],
        f"Approved V{qv['version_num']} total ৳{qv['new_total']}",
    )
    return qv
