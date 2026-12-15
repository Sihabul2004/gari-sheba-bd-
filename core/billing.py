from datetime import datetime
from core.db import (
    DEFAULT_COMMISSION_CONFIG,
    DEFAULT_DIAGNOSIS_CONFIG,
    DEFAULT_MEMBERSHIP_PLANS,
    DEFAULT_VISIT_FEES,
    VALID_COMMISSION_BASES,
    dhaka_now,
    get_setting,
    log_audit,
    normalize_phone,
    now_iso,
    parse_bdt_amount,
    parse_positive_qty,
)


def get_commission_config(conn):
    """Return platform configurable commission policy (never assumes hardcoded 10%)."""
    cfg = get_setting(conn, "commission_config", DEFAULT_COMMISSION_CONFIG)
    if not isinstance(cfg, dict):
        cfg = dict(DEFAULT_COMMISSION_CONFIG)
    try:
        rate = float(cfg.get("default_rate_pct", 0.0) or 0.0)
    except (TypeError, ValueError):
        rate = 0.0
    rate = max(0.0, min(50.0, round(rate, 2)))
    base = str(cfg.get("calculation_base") or "labor_and_parts").strip().lower()
    if base not in VALID_COMMISSION_BASES:
        base = "labor_and_parts"
    cycle = str(cfg.get("settlement_cycle") or "weekly").strip().lower()
    if cycle not in ("weekly", "biweekly", "monthly"):
        cycle = "weekly"
    return {
        "default_rate_pct": rate,
        "calculation_base": base,
        "settlement_cycle": cycle,
        "configured": bool(cfg.get("configured", False)),
    }


def resolve_shop_commission_rule(conn, shop_id=None):
    """Resolve effective (rate_pct, calculation_base) for a workshop at booking creation/acceptance."""
    cfg = get_commission_config(conn)
    rate = cfg["default_rate_pct"]
    base = cfg["calculation_base"]
    if shop_id:
        sh = conn.execute(
            "SELECT commission_rate_override FROM partner_shops WHERE id = ?",
            (shop_id,),
        ).fetchone()
        if sh and sh["commission_rate_override"] is not None:
            try:
                rate = max(0.0, min(50.0, round(float(sh["commission_rate_override"]), 2)))
            except (TypeError, ValueError):
                pass
    return rate, base


def compute_booking_commission(conn, booking_row, totals=None):
    """
    Compute MECH platform commission strictly using the booking's snapshotted rule
    (or current config if not yet snapshotted) so future rule changes never alter historical financials.
    Returns (commission_bdt, rate_pct, calc_base).
    """
    t_map = totals if totals is not None else compute_booking_approved_totals(booking_row)
    keys = booking_row.keys() if hasattr(booking_row, "keys") else booking_row

    snap_rate = booking_row["commission_rate_snapshot"] if "commission_rate_snapshot" in keys else None
    snap_base = booking_row["commission_base_snapshot"] if "commission_base_snapshot" in keys else ""

    if snap_rate is not None and str(snap_base or "").strip() in VALID_COMMISSION_BASES:
        rate = max(0.0, min(50.0, float(snap_rate)))
        base = str(snap_base).strip()
    else:
        shop_id = booking_row["assigned_shop_id"] if "assigned_shop_id" in keys else None
        rate, base = resolve_shop_commission_rule(conn, shop_id=shop_id)

    if rate <= 0:
        return 0, rate, base

    if base == "labor_only":
        eligible = int(t_map.get("labor_cost", 0) or 0)
    elif base == "parts_only":
        eligible = int(t_map.get("parts_cost", 0) or 0)
    elif base == "labor_and_parts":
        eligible = int(t_map.get("labor_cost", 0) or 0) + int(t_map.get("parts_cost", 0) or 0)
    else:
        eligible = int(t_map.get("total", 0) or 0)

    comm_bdt = max(0, int(round(eligible * (rate / 100.0))))
    comm_bdt = min(comm_bdt, int(t_map.get("total", 0) or 0))
    return comm_bdt, rate, base


def get_diagnosis_pricing(conn, vehicle_type, service_mode, zone):
    """Return disclosed visit_fee, diagnosis_fee, included_minutes, and inspection_scope for vehicle/mode/zone."""
    vtype = "car" if str(vehicle_type).lower() == "car" else "bike"
    smode = str(service_mode or "home").lower()
    if smode not in ("roadside", "home", "in_workshop"):
        smode = "home"
    zn = str(zone or "bashundhara").lower()

    diag_cfg = get_setting(conn, "diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
    visit_fees_cfg = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)

    veh_block = diag_cfg.get(vtype) or DEFAULT_DIAGNOSIS_CONFIG[vtype]
    mode_block = veh_block.get(smode) or DEFAULT_DIAGNOSIS_CONFIG[vtype][smode]
    zone_adj_map = diag_cfg.get("zone_adjustments") or DEFAULT_DIAGNOSIS_CONFIG["zone_adjustments"]
    zone_adj = max(0, int(zone_adj_map.get(zn, 0) or 0))

    raw_visit = mode_block.get("visit_fee")
    if raw_visit is None:
        raw_visit = (visit_fees_cfg.get(smode) or DEFAULT_VISIT_FEES[smode]).get(vtype, 0)
    base_visit = max(0, int(raw_visit or 0))
    visit_fee = 0 if smode == "in_workshop" else (base_visit + zone_adj if base_visit > 0 else 0)
    diagnosis_fee = max(0, int(mode_block.get("diagnosis_fee", 0) or 0))
    included_minutes = max(10, int(mode_block.get("included_minutes", 30) or 30))
    inspection_scope = str(mode_block.get("inspection_scope") or DEFAULT_DIAGNOSIS_CONFIG[vtype][smode]["inspection_scope"])

    return {
        "visit_fee": visit_fee,
        "diagnosis_fee": diagnosis_fee,
        "included_minutes": included_minutes,
        "inspection_scope": inspection_scope,
    }


def compute_totals(
    visit_fee=0,
    parts_cost=0,
    labor_cost=0,
    inspection_charge=0,
    other_charges=0,
    membership_discount=0,
    voucher_discount=0,
    diagnosis_fee=0,
    additional_visit_fee=0,
):
    """Calculate subtotal, discounts, and final net total strictly on the backend."""
    vf = max(0, int(visit_fee or 0))
    df = max(0, int(diagnosis_fee or 0))
    avf = max(0, int(additional_visit_fee or 0))
    pc = max(0, int(parts_cost or 0))
    lc = max(0, int(labor_cost or 0))
    ic = max(0, int(inspection_charge or 0))
    oc = max(0, int(other_charges or 0))
    md = max(0, int(membership_discount or 0))
    vd = max(0, int(voucher_discount or 0))

    subtotal = vf + df + avf + pc + lc + ic + oc
    applied_mem = min(subtotal, md)
    remaining_after_mem = max(0, subtotal - applied_mem)
    applied_vou = min(remaining_after_mem, vd)
    total = max(0, subtotal - applied_mem - applied_vou)
    return {
        "visit_fee": vf,
        "diagnosis_fee": df,
        "additional_visit_fee": avf,
        "parts_cost": pc,
        "labor_cost": lc,
        "inspection_charge": ic,
        "other_charges": oc,
        "subtotal": subtotal,
        "membership_discount": applied_mem,
        "voucher_discount": applied_vou,
        "total": total,
    }


def compute_booking_approved_totals(booking_row):
    """Compute the currently approved total directly from a booking row."""
    keys = booking_row.keys() if hasattr(booking_row, "keys") else booking_row
    return compute_totals(
        visit_fee=booking_row["visit_fee"],
        diagnosis_fee=booking_row["diagnosis_fee"] if "diagnosis_fee" in keys else 0,
        additional_visit_fee=booking_row["additional_visit_fee"] if "additional_visit_fee" in keys else 0,
        parts_cost=booking_row["parts_cost"],
        labor_cost=booking_row["labor_cost"],
        inspection_charge=booking_row["inspection_charge"] if "inspection_charge" in keys else 0,
        other_charges=booking_row["other_charges"] if "other_charges" in keys else 0,
        membership_discount=booking_row["membership_discount"] if "membership_discount" in keys else 0,
        voucher_discount=booking_row["voucher_discount"] if "voucher_discount" in keys else 0,
    )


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
    if len(clean_code) > 32 or not clean_code.replace("-", "").replace("_", "").isalnum():
        return None, 0, "Invalid voucher code format."

    v = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ? AND is_active = 1", (clean_code,)).fetchone()
    if not v:
        return None, 0, "Invalid or inactive voucher code."

    if v["expires_at"]:
        today_str = dhaka_now().strftime("%Y-%m-%d")
        if v["expires_at"][:10] < today_str:
            return None, 0, "This voucher has expired."

    if int(v["discount_value"] or 0) <= 0:
        return None, 0, "Invalid voucher discount configuration."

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


def orm_get_commission_config():
    from core.services import orm_get_setting
    cfg = orm_get_setting("commission_config", DEFAULT_COMMISSION_CONFIG)
    if not isinstance(cfg, dict):
        cfg = dict(DEFAULT_COMMISSION_CONFIG)
    try:
        rate = float(cfg.get("default_rate_pct", 0.0) or 0.0)
    except (TypeError, ValueError):
        rate = 0.0
    rate = max(0.0, min(50.0, round(rate, 2)))
    base = str(cfg.get("calculation_base") or "labor_and_parts").strip().lower()
    if base not in VALID_COMMISSION_BASES:
        base = "labor_and_parts"
    cycle = str(cfg.get("settlement_cycle") or "weekly").strip().lower()
    if cycle not in ("weekly", "biweekly", "monthly"):
        cycle = "weekly"
    return {
        "default_rate_pct": rate,
        "calculation_base": base,
        "settlement_cycle": cycle,
        "configured": bool(cfg.get("configured", False)),
    }


def orm_resolve_shop_commission_rule(shop_id=None):
    from core.models import PartnerShop
    cfg = orm_get_commission_config()
    rate = cfg["default_rate_pct"]
    base = cfg["calculation_base"]
    if shop_id:
        override = PartnerShop.objects.filter(id=shop_id).values_list("commission_rate_override", flat=True).first()
        if override is not None:
            try:
                rate = max(0.0, min(50.0, round(float(override), 2)))
            except (TypeError, ValueError):
                pass
    return rate, base


def orm_compute_booking_commission(booking_row, totals=None):
    t_map = totals if totals is not None else compute_booking_approved_totals(booking_row)
    keys = booking_row.keys() if hasattr(booking_row, "keys") else booking_row
    snap_rate = booking_row["commission_rate_snapshot"] if "commission_rate_snapshot" in keys else None
    snap_base = booking_row["commission_base_snapshot"] if "commission_base_snapshot" in keys else ""
    if snap_rate is not None and str(snap_base or "").strip() in VALID_COMMISSION_BASES:
        rate = max(0.0, min(50.0, float(snap_rate)))
        base = str(snap_base).strip()
    else:
        shop_id = booking_row["assigned_shop_id"] if "assigned_shop_id" in keys else None
        rate, base = orm_resolve_shop_commission_rule(shop_id=shop_id)
    if rate <= 0:
        return 0, rate, base
    if base == "labor_only":
        eligible = int(t_map.get("labor_cost", 0) or 0)
    elif base == "parts_only":
        eligible = int(t_map.get("parts_cost", 0) or 0)
    elif base == "labor_and_parts":
        eligible = int(t_map.get("labor_cost", 0) or 0) + int(t_map.get("parts_cost", 0) or 0)
    else:
        eligible = int(t_map.get("total", 0) or 0)
    comm_bdt = max(0, int(round(eligible * (rate / 100.0))))
    comm_bdt = min(comm_bdt, int(t_map.get("total", 0) or 0))
    return comm_bdt, rate, base


def orm_get_diagnosis_pricing(vehicle_type, service_mode, zone):
    from core.services import orm_get_all_settings
    vtype = "car" if str(vehicle_type).lower() == "car" else "bike"
    smode = str(service_mode or "home").lower()
    if smode not in ("roadside", "home", "in_workshop"):
        smode = "home"
    zn = str(zone or "bashundhara").lower()
    cfg = orm_get_all_settings({
        "diagnosis_config": DEFAULT_DIAGNOSIS_CONFIG,
        "visit_fees": DEFAULT_VISIT_FEES,
    })
    diag_cfg = cfg["diagnosis_config"]
    visit_fees_cfg = cfg["visit_fees"]
    veh_block = diag_cfg.get(vtype) or DEFAULT_DIAGNOSIS_CONFIG[vtype]
    mode_block = veh_block.get(smode) or DEFAULT_DIAGNOSIS_CONFIG[vtype][smode]
    zone_adj_map = diag_cfg.get("zone_adjustments") or DEFAULT_DIAGNOSIS_CONFIG["zone_adjustments"]
    zone_adj = max(0, int(zone_adj_map.get(zn, 0) or 0))
    raw_visit = mode_block.get("visit_fee")
    if raw_visit is None:
        raw_visit = (visit_fees_cfg.get(smode) or DEFAULT_VISIT_FEES[smode]).get(vtype, 0)
    base_visit = max(0, int(raw_visit or 0))
    visit_fee = 0 if smode == "in_workshop" else (base_visit + zone_adj if base_visit > 0 else 0)
    return {
        "visit_fee": visit_fee,
        "diagnosis_fee": max(0, int(mode_block.get("diagnosis_fee", 0) or 0)),
        "included_minutes": max(10, int(mode_block.get("included_minutes", 30) or 30)),
        "inspection_scope": str(mode_block.get("inspection_scope") or DEFAULT_DIAGNOSIS_CONFIG[vtype][smode]["inspection_scope"]),
    }


def orm_sync_voucher_used_count(voucher_id):
    from core.models import Voucher, VoucherRedemption
    if not voucher_id:
        return
    cnt = VoucherRedemption.objects.filter(voucher_id=voucher_id).count()
    Voucher.objects.filter(id=voucher_id).update(used_count=cnt)


def orm_compute_membership_labor_discount(user_id, labor_and_service_cost, fallback_discount=0):
    from core.models import User
    from core.services import orm_get_setting
    if not user_id:
        return max(0, int(fallback_discount or 0))
    u = User.objects.filter(id=user_id).values("membership_plan", "membership_expires_at").first()
    if not u:
        return max(0, int(fallback_discount or 0))
    plan_id = u["membership_plan"] or "free"
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < dhaka_now().strftime("%Y-%m-%d"):
        plan_id = "free"
    plans = orm_get_setting("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    plan_cfg = plans.get(plan_id, DEFAULT_MEMBERSHIP_PLANS["free"])
    discount_pct = int(plan_cfg.get("discount_pct", 0))
    return round(max(0, int(labor_and_service_cost or 0)) * (discount_pct / 100.0)) if discount_pct > 0 else 0


def orm_get_membership_benefits(user_id, base_visit_fee, labor_and_service_cost):
    from core.models import Booking, User
    from core.services import orm_get_setting
    if not user_id:
        return {"plan_id": "free", "visit_fee": base_visit_fee, "free_visit_used": 0, "membership_discount": 0, "warranty_days": 3}
    u = User.objects.filter(id=user_id).values("membership_plan", "membership_expires_at").first()
    if not u:
        return {"plan_id": "free", "visit_fee": base_visit_fee, "free_visit_used": 0, "membership_discount": 0, "warranty_days": 3}
    plan_id = u["membership_plan"] or "free"
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < dhaka_now().strftime("%Y-%m-%d"):
        plan_id = "free"
    plans = orm_get_setting("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    plan_cfg = plans.get(plan_id, DEFAULT_MEMBERSHIP_PLANS["free"])
    month_prefix = dhaka_now().strftime("%Y-%m")
    used_visits_month = (
        Booking.objects.filter(user_id=user_id, membership_free_visit_used=1, created_at__startswith=month_prefix)
        .exclude(status="CANCELLED")
        .count()
    )
    free_visit_limit = int(plan_cfg.get("free_visits", 0))
    free_visit_used = 0
    final_visit_fee = int(base_visit_fee or 0)
    if final_visit_fee > 0 and free_visit_limit > 0 and used_visits_month < free_visit_limit:
        final_visit_fee = 0
        free_visit_used = 1
    discount_pct = int(plan_cfg.get("discount_pct", 0))
    mem_discount = round(max(0, int(labor_and_service_cost or 0)) * (discount_pct / 100.0)) if discount_pct > 0 else 0
    return {
        "plan_id": plan_id,
        "visit_fee": final_visit_fee,
        "free_visit_used": free_visit_used,
        "free_visits_remaining": max(0, free_visit_limit - used_visits_month - free_visit_used),
        "membership_discount": mem_discount,
        "warranty_days": int(plan_cfg.get("warranty_days", 3)),
    }


def orm_approve_pending_quotation(booking_row, actor_user_id, actor_name, note=""):
    from core.models import Booking, BookingStatusHistory, QuotationVersion, VoucherRedemption
    from core.services import orm_log_audit

    qv = (
        QuotationVersion.objects.filter(
            booking_id=booking_row["id"],
            status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"),
        )
        .order_by("-version_num")
        .values()
        .first()
    )
    if not qv:
        return None
    t = now_iso()
    QuotationVersion.objects.filter(id=qv["id"]).update(
        status="APPROVED",
        customer_consent_accepted=1,
        customer_action_by=actor_user_id,
        customer_action_at=t,
        customer_note=note,
    )
    if booking_row["otp_verified"] or booking_row["repair_status"] == "REPAIR_COMPLETED":
        next_repair = "REPAIR_COMPLETED"
        next_status = "COMPLETED" if booking_row["payment_status"] == "PAID" else "REPAIR_COMPLETED"
    elif booking_row["repair_status"] == "SECOND_VISIT_APPROVAL_PENDING":
        next_repair = "SECOND_VISIT_SCHEDULED"
        next_status = "IN_PROGRESS"
    else:
        next_repair = "QUOTE_APPROVED"
        next_status = "IN_PROGRESS"

    Booking.objects.filter(id=booking_row["id"]).update(
        current_quote_version=qv["version_num"],
        visit_fee=qv["visit_fee"],
        diagnosis_fee=qv["diagnosis_fee"],
        additional_visit_fee=qv["additional_visit_fee"],
        parts_cost=qv["parts_cost"],
        labor_cost=qv["labor_cost"],
        inspection_charge=qv["inspection_charge"],
        other_charges=qv["other_charges"],
        membership_discount=qv["membership_discount"],
        voucher_discount=qv["voucher_discount"],
        quote_note=qv["reason"],
        quote_status="APPROVED",
        repair_status=next_repair,
        status=next_status,
        updated_at=t,
    )
    if booking_row["voucher_code"]:
        VoucherRedemption.objects.filter(booking_id=booking_row["id"]).update(discount_applied=qv["voucher_discount"])
    BookingStatusHistory.objects.create(
        booking_id=booking_row["id"],
        from_status=booking_row["status"],
        to_status=next_status,
        changed_by_user_id=actor_user_id,
        changed_by_role="customer",
        changed_by_name=actor_name,
        note=f"Customer approved Quotation V{qv['version_num']} (৳{qv['new_total']}) {note}".strip(),
        created_at=t,
    )
    orm_log_audit(
        actor_user_id,
        "customer",
        actor_name,
        "QUOTATION_CONSENT_APPROVED",
        "booking",
        booking_row["booking_code"],
        f"Approved V{qv['version_num']} total ৳{qv['new_total']}",
    )
    return qv


def orm_create_quotation_version(
    booking_row,
    actor_user_id,
    actor_role,
    actor_name,
    parts_cost=0,
    labor_cost=0,
    inspection_charge=0,
    other_charges=0,
    reason="",
    items=None,
    part_items=None,
    labor_items=None,
    additional_visit_fee=None,
    diagnosis_fee=None,
    is_admin_correction=False,
    for_second_visit=False,
):
    from django.db.models import Max
    from core.models import Booking, BookingStatusHistory, QuotationItem, QuotationVersion, Voucher, VoucherRedemption
    from core.services import orm_log_audit, orm_record_status_change

    approved_totals = compute_booking_approved_totals(booking_row)
    previous_total = approved_totals["total"]

    visit_fee = int(booking_row["visit_fee"] or 0)
    b_diag = int(booking_row.get("diagnosis_fee") or 0)
    b_add_visit = int(booking_row.get("additional_visit_fee") or 0)

    df = b_diag if diagnosis_fee is None else parse_bdt_amount(diagnosis_fee, "Diagnosis fee", max_val=100_000)
    avf = b_add_visit if additional_visit_fee is None else parse_bdt_amount(additional_visit_fee, "Additional visit/transport fee", max_val=200_000)
    ic = parse_bdt_amount(inspection_charge, "Inspection charge", max_val=200_000)
    oc = parse_bdt_amount(other_charges, "Other charges", max_val=500_000)

    structured_items, items_parts_sum, items_labor_sum = normalize_structured_quote_items(
        part_items=part_items,
        labor_items=labor_items,
        raw_items=items,
    )
    has_part_rows = bool(isinstance(part_items, list) and len(part_items) > 0) or any(x["item_type"] == "parts" for x in structured_items)
    has_labor_rows = bool(isinstance(labor_items, list) and len(labor_items) > 0) or any(x["item_type"] == "labor" for x in structured_items)

    pc = items_parts_sum if has_part_rows else parse_bdt_amount(parts_cost, "Parts cost", max_val=5_000_000)
    lc = items_labor_sum if has_labor_rows else parse_bdt_amount(labor_cost, "Labour charge", max_val=2_000_000)

    clean_reason = str(reason or "").strip()
    if not clean_reason or len(clean_reason) < 4:
        raise ValueError("Please provide a clear explanation for this quotation (at least 4 characters).")

    mem_disc = orm_compute_membership_labor_discount(
        booking_row["user_id"],
        lc,
        fallback_discount=booking_row["membership_discount"],
    )

    voucher_disc = int(booking_row["voucher_discount"] or 0)
    if booking_row["voucher_code"]:
        v_row = Voucher.objects.filter(code__iexact=booking_row["voucher_code"]).values().first()
        if v_row:
            sub_before_v = max(0, visit_fee + df + avf + pc + lc + ic + oc - mem_disc)
            voucher_disc = compute_voucher_discount(v_row, sub_before_v)
        else:
            voucher_disc = 0

    totals = compute_totals(
        visit_fee=visit_fee,
        diagnosis_fee=df,
        additional_visit_fee=avf,
        parts_cost=pc,
        labor_cost=lc,
        inspection_charge=ic,
        other_charges=oc,
        membership_discount=mem_disc,
        voucher_discount=voucher_disc,
    )

    QuotationVersion.objects.filter(
        booking_id=booking_row["id"],
        status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"),
    ).update(status="SUPERSEDED")

    last_ver = QuotationVersion.objects.filter(booking_id=booking_row["id"]).aggregate(m=Max("version_num"))["m"] or 0
    next_ver = int(last_ver) + 1
    q_status = "ADMIN_CORRECTION" if is_admin_correction else "PENDING_CUSTOMER"
    t = now_iso()

    qv = QuotationVersion.objects.create(
        booking_id=booking_row["id"],
        version_num=next_ver,
        previous_total=previous_total,
        visit_fee=totals["visit_fee"],
        diagnosis_fee=totals["diagnosis_fee"],
        additional_visit_fee=totals["additional_visit_fee"],
        parts_cost=totals["parts_cost"],
        labor_cost=totals["labor_cost"],
        inspection_charge=totals["inspection_charge"],
        other_charges=totals["other_charges"],
        membership_discount=totals["membership_discount"],
        voucher_discount=totals["voucher_discount"],
        new_total=totals["total"],
        reason=clean_reason,
        status=q_status,
        created_by_user_id=actor_user_id,
        created_by_role=actor_role,
        created_by_name=actor_name,
        customer_consent_accepted=1 if is_admin_correction else 0,
        created_at=t,
    )

    line_items = []
    if totals["visit_fee"] > 0:
        line_items.append({"item_type": "visit", "description": "Initial Service Visit Charge", "quantity": 1, "unit_price": totals["visit_fee"], "amount": totals["visit_fee"]})
    if totals["diagnosis_fee"] > 0:
        line_items.append({"item_type": "diagnosis", "description": "Preliminary Diagnosis / Inspection Fee", "quantity": 1, "unit_price": totals["diagnosis_fee"], "amount": totals["diagnosis_fee"]})
    if totals["additional_visit_fee"] > 0:
        line_items.append({"item_type": "transport", "description": "Additional Visit / Transport Charge", "quantity": 1, "unit_price": totals["additional_visit_fee"], "amount": totals["additional_visit_fee"]})
    if totals["inspection_charge"] > 0:
        line_items.append({"item_type": "inspection", "description": "Inspection / Diagnostic Fee", "quantity": 1, "unit_price": totals["inspection_charge"], "amount": totals["inspection_charge"]})
    if structured_items:
        line_items.extend(structured_items)
    else:
        if totals["parts_cost"] > 0:
            line_items.append({"item_type": "parts", "description": "Spare Parts & Consumables", "quantity": 1, "unit_price": totals["parts_cost"], "amount": totals["parts_cost"]})
        if totals["labor_cost"] > 0:
            line_items.append({"item_type": "labor", "description": "Mechanic Service & Labor", "quantity": 1, "unit_price": totals["labor_cost"], "amount": totals["labor_cost"]})
    if totals["other_charges"] > 0:
        line_items.append({"item_type": "other", "description": "Other Approved Charges", "quantity": 1, "unit_price": totals["other_charges"], "amount": totals["other_charges"]})
    if totals["membership_discount"] > 0:
        line_items.append({"item_type": "discount", "description": "MECH Membership Discount", "quantity": 1, "unit_price": -totals["membership_discount"], "amount": -totals["membership_discount"]})
    if totals["voucher_discount"] > 0:
        line_items.append({"item_type": "discount", "description": "Promo Voucher Discount", "quantity": 1, "unit_price": -totals["voucher_discount"], "amount": -totals["voucher_discount"]})

    QuotationItem.objects.bulk_create([
        QuotationItem(
            quotation_version_id=qv.id,
            item_type=li["item_type"],
            description=li["description"],
            quantity=int(li["quantity"]),
            unit_price=int(li["unit_price"]),
            amount=int(li["amount"]),
        )
        for li in line_items
    ])
    if is_admin_correction:
        was_waiting = booking_row["status"] == "AWAITING_CUSTOMER_APPROVAL"
        new_booking_status = "IN_PROGRESS" if was_waiting else booking_row["status"]
        new_repair_status = (
            "QUOTE_APPROVED"
            if booking_row["repair_status"] in ("QUOTE_PENDING", "SECOND_VISIT_APPROVAL_PENDING")
            else booking_row["repair_status"]
        )
        Booking.objects.filter(id=booking_row["id"]).update(
            current_quote_version=next_ver,
            diagnosis_fee=totals["diagnosis_fee"],
            additional_visit_fee=totals["additional_visit_fee"],
            parts_cost=totals["parts_cost"],
            labor_cost=totals["labor_cost"],
            inspection_charge=totals["inspection_charge"],
            other_charges=totals["other_charges"],
            membership_discount=totals["membership_discount"],
            voucher_discount=totals["voucher_discount"],
            quote_note=clean_reason,
            quote_status="APPROVED",
            repair_status=new_repair_status,
            status=new_booking_status,
            updated_at=t,
        )
        if booking_row["voucher_code"]:
            VoucherRedemption.objects.filter(booking_id=booking_row["id"]).update(
                discount_applied=totals["voucher_discount"]
            )
    else:
        new_booking_status = "AWAITING_CUSTOMER_APPROVAL"
        new_repair_status = "SECOND_VISIT_APPROVAL_PENDING" if for_second_visit else "QUOTE_PENDING"
        Booking.objects.filter(id=booking_row["id"]).update(
            current_quote_version=next_ver,
            quote_note=clean_reason,
            quote_status="PENDING_CUSTOMER",
            repair_status=new_repair_status,
            status=new_booking_status,
            updated_at=t,
        )

    orm_record_status_change(
        booking_row["id"],
        booking_row["status"],
        new_booking_status,
        actor_user_id,
        actor_role,
        actor_name,
        f"Quotation V{next_ver} (৳{totals['total']}): {clean_reason}",
    )
    orm_log_audit(
        actor_user_id,
        actor_role,
        actor_name,
        "QUOTATION_REVISED" if not is_admin_correction else "ADMIN_BILL_CORRECTION",
        "booking",
        booking_row["booking_code"],
        f"V{next_ver}: ৳{previous_total} -> ৳{totals['total']} | Reason: {clean_reason}",
    )
    return next_ver, totals, qv.id


def compute_membership_labor_discount(conn, user_id, labor_and_service_cost, fallback_discount=0):
    """Recalculate labor discount for active member when labor cost changes."""
    if not user_id:
        return max(0, int(fallback_discount or 0))
    u = conn.execute("SELECT membership_plan, membership_expires_at FROM users WHERE id = ?", (user_id,)).fetchone()
    if not u:
        return max(0, int(fallback_discount or 0))
    plan_id = u["membership_plan"] or "free"
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < dhaka_now().strftime("%Y-%m-%d"):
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
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < dhaka_now().strftime("%Y-%m-%d"):
        plan_id = "free"

    plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    plan_cfg = plans.get(plan_id, DEFAULT_MEMBERSHIP_PLANS["free"])

    month_prefix = dhaka_now().strftime("%Y-%m")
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
    today_str = dhaka_now().strftime("%Y-%m-%d")
    is_expired = bool(raw_plan != "free" and exp and exp[:10] < today_str)
    eff_plan = "free" if is_expired else raw_plan
    cfg = plans.get(eff_plan, free_cfg)

    month_prefix = dhaka_now().strftime("%Y-%m")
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


def orm_get_user_membership_summary(user_id):
    """ORM membership summary matching get_user_membership_summary payload."""
    from core.models import Booking, MembershipSubscription, User
    from core.services import orm_get_setting

    plans = orm_get_setting("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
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

    u = User.objects.filter(id=user_id).values("membership_plan", "membership_expires_at").first()
    raw_plan = (u["membership_plan"] if u else "free") or "free"
    exp = (u["membership_expires_at"] if u else "") or ""
    today_str = dhaka_now().strftime("%Y-%m-%d")
    is_expired = bool(raw_plan != "free" and exp and exp[:10] < today_str)
    eff_plan = "free" if is_expired else raw_plan
    cfg = plans.get(eff_plan, free_cfg)

    month_prefix = dhaka_now().strftime("%Y-%m")
    used_month = (
        Booking.objects.filter(
            user_id=user_id,
            membership_free_visit_used=1,
            created_at__startswith=month_prefix,
        )
        .exclude(status="CANCELLED")
        .count()
    )
    total_fv = int(cfg.get("free_visits", 0))
    rem_fv = max(0, total_fv - used_month)
    pending_sub = (
        MembershipSubscription.objects.filter(user_id=user_id, status="PENDING_VERIFICATION")
        .order_by("-id")
        .values()
        .first()
    )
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
        "pending_subscription": pending_sub,
    }


def orm_validate_voucher(code, subtotal, user_id=None, phone="", exclude_booking_id=None):
    """ORM voucher validation matching validate_voucher behavior."""
    from core.models import Voucher, VoucherRedemption

    clean_code = str(code or "").strip().upper()
    if not clean_code:
        return None, 0, "Voucher code required."
    if len(clean_code) > 32 or not clean_code.replace("-", "").replace("_", "").isalnum():
        return None, 0, "Invalid voucher code format."

    v = Voucher.objects.filter(code__iexact=clean_code, is_active=1).values().first()
    if not v:
        return None, 0, "Invalid or inactive voucher code."

    if v["expires_at"]:
        today_str = dhaka_now().strftime("%Y-%m-%d")
        if v["expires_at"][:10] < today_str:
            return None, 0, "This voucher has expired."

    if int(v["discount_value"] or 0) <= 0:
        return None, 0, "Invalid voucher discount configuration."

    if subtotal < int(v["min_bill"] or 0):
        return None, 0, f"Minimum bill of ৳{v['min_bill']} required for {v['code']}."

    base_qs = VoucherRedemption.objects.filter(voucher_id=v["id"])
    if exclude_booking_id is not None:
        base_qs = base_qs.exclude(booking_id=exclude_booking_id)

    usage_limit = int(v["usage_limit"] or 0)
    if usage_limit > 0 and base_qs.count() >= usage_limit:
        return None, 0, "This voucher has reached its total usage limit."

    per_user_limit = int(v["per_user_limit"] or 0)
    if per_user_limit > 0:
        norm = normalize_phone(phone)
        if user_id:
            if base_qs.filter(user_id=user_id).count() >= per_user_limit:
                return None, 0, f"You have already used voucher {v['code']} the maximum number of times."
        elif norm:
            if base_qs.filter(phone_norm=norm).count() >= per_user_limit:
                return None, 0, f"This phone number has already used voucher {v['code']}."

    disc = compute_voucher_discount(v, subtotal)
    return v, disc, ""


def orm_get_commission_config():
    from core.services import orm_get_setting
    cfg = orm_get_setting("commission_config", DEFAULT_COMMISSION_CONFIG)
    if not isinstance(cfg, dict):
        cfg = dict(DEFAULT_COMMISSION_CONFIG)
    try:
        rate = float(cfg.get("default_rate_pct", 0.0) or 0.0)
    except (TypeError, ValueError):
        rate = 0.0
    rate = max(0.0, min(50.0, round(rate, 2)))
    base = str(cfg.get("calculation_base") or "labor_and_parts").strip().lower()
    if base not in VALID_COMMISSION_BASES:
        base = "labor_and_parts"
    cycle = str(cfg.get("settlement_cycle") or "weekly").strip().lower()
    if cycle not in ("weekly", "biweekly", "monthly"):
        cycle = "weekly"
    return {
        "default_rate_pct": rate,
        "calculation_base": base,
        "settlement_cycle": cycle,
        "configured": bool(cfg.get("configured", False)),
    }


def orm_resolve_shop_commission_rule(shop_id=None):
    from core.models import PartnerShop
    cfg = orm_get_commission_config()
    rate = cfg["default_rate_pct"]
    base = cfg["calculation_base"]
    if shop_id:
        override = PartnerShop.objects.filter(id=shop_id).values_list("commission_rate_override", flat=True).first()
        if override is not None:
            try:
                rate = max(0.0, min(50.0, round(float(override), 2)))
            except (TypeError, ValueError):
                pass
    return rate, base


def orm_compute_booking_commission(booking_row, totals=None):
    t_map = totals if totals is not None else compute_booking_approved_totals(booking_row)
    keys = booking_row.keys() if hasattr(booking_row, "keys") else booking_row
    snap_rate = booking_row["commission_rate_snapshot"] if "commission_rate_snapshot" in keys else None
    snap_base = booking_row["commission_base_snapshot"] if "commission_base_snapshot" in keys else ""
    if snap_rate is not None and str(snap_base or "").strip() in VALID_COMMISSION_BASES:
        rate = max(0.0, min(50.0, float(snap_rate)))
        base = str(snap_base).strip()
    else:
        shop_id = booking_row["assigned_shop_id"] if "assigned_shop_id" in keys else None
        rate, base = orm_resolve_shop_commission_rule(shop_id=shop_id)
    if rate <= 0:
        return 0, rate, base
    if base == "labor_only":
        eligible = int(t_map.get("labor_cost", 0) or 0)
    elif base == "parts_only":
        eligible = int(t_map.get("parts_cost", 0) or 0)
    elif base == "labor_and_parts":
        eligible = int(t_map.get("labor_cost", 0) or 0) + int(t_map.get("parts_cost", 0) or 0)
    else:
        eligible = int(t_map.get("total", 0) or 0)
    comm_bdt = max(0, int(round(eligible * (rate / 100.0))))
    comm_bdt = min(comm_bdt, int(t_map.get("total", 0) or 0))
    return comm_bdt, rate, base


def orm_get_diagnosis_pricing(vehicle_type, service_mode, zone):
    from core.services import orm_get_all_settings
    vtype = "car" if str(vehicle_type).lower() == "car" else "bike"
    smode = str(service_mode or "home").lower()
    if smode not in ("roadside", "home", "in_workshop"):
        smode = "home"
    zn = str(zone or "bashundhara").lower()
    cfg = orm_get_all_settings({
        "diagnosis_config": DEFAULT_DIAGNOSIS_CONFIG,
        "visit_fees": DEFAULT_VISIT_FEES,
    })
    diag_cfg = cfg["diagnosis_config"]
    visit_fees_cfg = cfg["visit_fees"]
    veh_block = diag_cfg.get(vtype) or DEFAULT_DIAGNOSIS_CONFIG[vtype]
    mode_block = veh_block.get(smode) or DEFAULT_DIAGNOSIS_CONFIG[vtype][smode]
    zone_adj_map = diag_cfg.get("zone_adjustments") or DEFAULT_DIAGNOSIS_CONFIG["zone_adjustments"]
    zone_adj = max(0, int(zone_adj_map.get(zn, 0) or 0))
    raw_visit = mode_block.get("visit_fee")
    if raw_visit is None:
        raw_visit = (visit_fees_cfg.get(smode) or DEFAULT_VISIT_FEES[smode]).get(vtype, 0)
    base_visit = max(0, int(raw_visit or 0))
    visit_fee = 0 if smode == "in_workshop" else (base_visit + zone_adj if base_visit > 0 else 0)
    return {
        "visit_fee": visit_fee,
        "diagnosis_fee": max(0, int(mode_block.get("diagnosis_fee", 0) or 0)),
        "included_minutes": max(10, int(mode_block.get("included_minutes", 30) or 30)),
        "inspection_scope": str(mode_block.get("inspection_scope") or DEFAULT_DIAGNOSIS_CONFIG[vtype][smode]["inspection_scope"]),
    }


def orm_sync_voucher_used_count(voucher_id):
    from core.models import Voucher, VoucherRedemption
    if not voucher_id:
        return
    cnt = VoucherRedemption.objects.filter(voucher_id=voucher_id).count()
    Voucher.objects.filter(id=voucher_id).update(used_count=cnt)


def orm_compute_membership_labor_discount(user_id, labor_and_service_cost, fallback_discount=0):
    from core.models import User
    from core.services import orm_get_setting
    if not user_id:
        return max(0, int(fallback_discount or 0))
    u = User.objects.filter(id=user_id).values("membership_plan", "membership_expires_at").first()
    if not u:
        return max(0, int(fallback_discount or 0))
    plan_id = u["membership_plan"] or "free"
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < dhaka_now().strftime("%Y-%m-%d"):
        plan_id = "free"
    plans = orm_get_setting("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    plan_cfg = plans.get(plan_id, DEFAULT_MEMBERSHIP_PLANS["free"])
    discount_pct = int(plan_cfg.get("discount_pct", 0))
    return round(max(0, int(labor_and_service_cost or 0)) * (discount_pct / 100.0)) if discount_pct > 0 else 0


def orm_get_membership_benefits(user_id, base_visit_fee, labor_and_service_cost):
    from core.models import Booking, User
    from core.services import orm_get_setting
    if not user_id:
        return {"plan_id": "free", "visit_fee": base_visit_fee, "free_visit_used": 0, "membership_discount": 0, "warranty_days": 3}
    u = User.objects.filter(id=user_id).values("membership_plan", "membership_expires_at").first()
    if not u:
        return {"plan_id": "free", "visit_fee": base_visit_fee, "free_visit_used": 0, "membership_discount": 0, "warranty_days": 3}
    plan_id = u["membership_plan"] or "free"
    if u["membership_expires_at"] and u["membership_expires_at"][:10] < dhaka_now().strftime("%Y-%m-%d"):
        plan_id = "free"
    plans = orm_get_setting("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    plan_cfg = plans.get(plan_id, DEFAULT_MEMBERSHIP_PLANS["free"])
    month_prefix = dhaka_now().strftime("%Y-%m")
    used_visits_month = (
        Booking.objects.filter(user_id=user_id, membership_free_visit_used=1, created_at__startswith=month_prefix)
        .exclude(status="CANCELLED")
        .count()
    )
    free_visit_limit = int(plan_cfg.get("free_visits", 0))
    free_visit_used = 0
    final_visit_fee = int(base_visit_fee or 0)
    if final_visit_fee > 0 and free_visit_limit > 0 and used_visits_month < free_visit_limit:
        final_visit_fee = 0
        free_visit_used = 1
    discount_pct = int(plan_cfg.get("discount_pct", 0))
    mem_discount = round(max(0, int(labor_and_service_cost or 0)) * (discount_pct / 100.0)) if discount_pct > 0 else 0
    return {
        "plan_id": plan_id,
        "visit_fee": final_visit_fee,
        "free_visit_used": free_visit_used,
        "free_visits_remaining": max(0, free_visit_limit - used_visits_month - free_visit_used),
        "membership_discount": mem_discount,
        "warranty_days": int(plan_cfg.get("warranty_days", 3)),
    }


def orm_approve_pending_quotation(booking_row, actor_user_id, actor_name, note=""):
    from core.models import Booking, BookingStatusHistory, QuotationVersion, VoucherRedemption
    from core.services import orm_log_audit

    qv = (
        QuotationVersion.objects.filter(
            booking_id=booking_row["id"],
            status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"),
        )
        .order_by("-version_num")
        .values()
        .first()
    )
    if not qv:
        return None
    t = now_iso()
    QuotationVersion.objects.filter(id=qv["id"]).update(
        status="APPROVED",
        customer_consent_accepted=1,
        customer_action_by=actor_user_id,
        customer_action_at=t,
        customer_note=note,
    )
    if booking_row["otp_verified"] or booking_row["repair_status"] == "REPAIR_COMPLETED":
        next_repair = "REPAIR_COMPLETED"
        next_status = "COMPLETED" if booking_row["payment_status"] == "PAID" else "REPAIR_COMPLETED"
    elif booking_row["repair_status"] == "SECOND_VISIT_APPROVAL_PENDING":
        next_repair = "SECOND_VISIT_SCHEDULED"
        next_status = "IN_PROGRESS"
    else:
        next_repair = "QUOTE_APPROVED"
        next_status = "IN_PROGRESS"

    Booking.objects.filter(id=booking_row["id"]).update(
        current_quote_version=qv["version_num"],
        visit_fee=qv["visit_fee"],
        diagnosis_fee=qv["diagnosis_fee"],
        additional_visit_fee=qv["additional_visit_fee"],
        parts_cost=qv["parts_cost"],
        labor_cost=qv["labor_cost"],
        inspection_charge=qv["inspection_charge"],
        other_charges=qv["other_charges"],
        membership_discount=qv["membership_discount"],
        voucher_discount=qv["voucher_discount"],
        quote_note=qv["reason"],
        quote_status="APPROVED",
        repair_status=next_repair,
        status=next_status,
        updated_at=t,
    )
    if booking_row["voucher_code"]:
        VoucherRedemption.objects.filter(booking_id=booking_row["id"]).update(discount_applied=qv["voucher_discount"])
    BookingStatusHistory.objects.create(
        booking_id=booking_row["id"],
        from_status=booking_row["status"],
        to_status=next_status,
        changed_by_user_id=actor_user_id,
        changed_by_role="customer",
        changed_by_name=actor_name,
        note=f"Customer approved Quotation V{qv['version_num']} (৳{qv['new_total']}) {note}".strip(),
        created_at=t,
    )
    orm_log_audit(
        actor_user_id,
        "customer",
        actor_name,
        "QUOTATION_CONSENT_APPROVED",
        "booking",
        booking_row["booking_code"],
        f"Approved V{qv['version_num']} total ৳{qv['new_total']}",
    )
    return qv


def orm_create_quotation_version(
    booking_row,
    actor_user_id,
    actor_role,
    actor_name,
    parts_cost=0,
    labor_cost=0,
    inspection_charge=0,
    other_charges=0,
    reason="",
    items=None,
    part_items=None,
    labor_items=None,
    additional_visit_fee=None,
    diagnosis_fee=None,
    is_admin_correction=False,
    for_second_visit=False,
):
    from django.db.models import Max
    from core.models import Booking, BookingStatusHistory, QuotationItem, QuotationVersion, Voucher, VoucherRedemption
    from core.services import orm_log_audit, orm_record_status_change

    approved_totals = compute_booking_approved_totals(booking_row)
    previous_total = approved_totals["total"]

    visit_fee = int(booking_row["visit_fee"] or 0)
    b_diag = int(booking_row.get("diagnosis_fee") or 0)
    b_add_visit = int(booking_row.get("additional_visit_fee") or 0)

    df = b_diag if diagnosis_fee is None else parse_bdt_amount(diagnosis_fee, "Diagnosis fee", max_val=100_000)
    avf = b_add_visit if additional_visit_fee is None else parse_bdt_amount(additional_visit_fee, "Additional visit/transport fee", max_val=200_000)
    ic = parse_bdt_amount(inspection_charge, "Inspection charge", max_val=200_000)
    oc = parse_bdt_amount(other_charges, "Other charges", max_val=500_000)

    structured_items, items_parts_sum, items_labor_sum = normalize_structured_quote_items(
        part_items=part_items,
        labor_items=labor_items,
        raw_items=items,
    )
    has_part_rows = bool(isinstance(part_items, list) and len(part_items) > 0) or any(x["item_type"] == "parts" for x in structured_items)
    has_labor_rows = bool(isinstance(labor_items, list) and len(labor_items) > 0) or any(x["item_type"] == "labor" for x in structured_items)

    pc = items_parts_sum if has_part_rows else parse_bdt_amount(parts_cost, "Parts cost", max_val=5_000_000)
    lc = items_labor_sum if has_labor_rows else parse_bdt_amount(labor_cost, "Labour charge", max_val=2_000_000)

    clean_reason = str(reason or "").strip()
    if not clean_reason or len(clean_reason) < 4:
        raise ValueError("Please provide a clear explanation for this quotation (at least 4 characters).")

    mem_disc = orm_compute_membership_labor_discount(
        booking_row["user_id"],
        lc,
        fallback_discount=booking_row["membership_discount"],
    )

    voucher_disc = int(booking_row["voucher_discount"] or 0)
    if booking_row["voucher_code"]:
        v_row = Voucher.objects.filter(code__iexact=booking_row["voucher_code"]).values().first()
        if v_row:
            sub_before_v = max(0, visit_fee + df + avf + pc + lc + ic + oc - mem_disc)
            voucher_disc = compute_voucher_discount(v_row, sub_before_v)
        else:
            voucher_disc = 0

    totals = compute_totals(
        visit_fee=visit_fee,
        diagnosis_fee=df,
        additional_visit_fee=avf,
        parts_cost=pc,
        labor_cost=lc,
        inspection_charge=ic,
        other_charges=oc,
        membership_discount=mem_disc,
        voucher_discount=voucher_disc,
    )

    QuotationVersion.objects.filter(
        booking_id=booking_row["id"],
        status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"),
    ).update(status="SUPERSEDED")

    last_ver = QuotationVersion.objects.filter(booking_id=booking_row["id"]).aggregate(m=Max("version_num"))["m"] or 0
    next_ver = int(last_ver) + 1
    q_status = "ADMIN_CORRECTION" if is_admin_correction else "PENDING_CUSTOMER"
    t = now_iso()

    qv = QuotationVersion.objects.create(
        booking_id=booking_row["id"],
        version_num=next_ver,
        previous_total=previous_total,
        visit_fee=totals["visit_fee"],
        diagnosis_fee=totals["diagnosis_fee"],
        additional_visit_fee=totals["additional_visit_fee"],
        parts_cost=totals["parts_cost"],
        labor_cost=totals["labor_cost"],
        inspection_charge=totals["inspection_charge"],
        other_charges=totals["other_charges"],
        membership_discount=totals["membership_discount"],
        voucher_discount=totals["voucher_discount"],
        new_total=totals["total"],
        reason=clean_reason,
        status=q_status,
        created_by_user_id=actor_user_id,
        created_by_role=actor_role,
        created_by_name=actor_name,
        customer_consent_accepted=1 if is_admin_correction else 0,
        created_at=t,
    )

    line_items = []
    if totals["visit_fee"] > 0:
        line_items.append({"item_type": "visit", "description": "Initial Service Visit Charge", "quantity": 1, "unit_price": totals["visit_fee"], "amount": totals["visit_fee"]})
    if totals["diagnosis_fee"] > 0:
        line_items.append({"item_type": "diagnosis", "description": "Preliminary Diagnosis / Inspection Fee", "quantity": 1, "unit_price": totals["diagnosis_fee"], "amount": totals["diagnosis_fee"]})
    if totals["additional_visit_fee"] > 0:
        line_items.append({"item_type": "transport", "description": "Additional Visit / Transport Charge", "quantity": 1, "unit_price": totals["additional_visit_fee"], "amount": totals["additional_visit_fee"]})
    if totals["inspection_charge"] > 0:
        line_items.append({"item_type": "inspection", "description": "Inspection / Diagnostic Fee", "quantity": 1, "unit_price": totals["inspection_charge"], "amount": totals["inspection_charge"]})
    if structured_items:
        line_items.extend(structured_items)
    else:
        if totals["parts_cost"] > 0:
            line_items.append({"item_type": "parts", "description": "Spare Parts & Consumables", "quantity": 1, "unit_price": totals["parts_cost"], "amount": totals["parts_cost"]})
        if totals["labor_cost"] > 0:
            line_items.append({"item_type": "labor", "description": "Mechanic Service & Labor", "quantity": 1, "unit_price": totals["labor_cost"], "amount": totals["labor_cost"]})
    if totals["other_charges"] > 0:
        line_items.append({"item_type": "other", "description": "Other Approved Charges", "quantity": 1, "unit_price": totals["other_charges"], "amount": totals["other_charges"]})
    if totals["membership_discount"] > 0:
        line_items.append({"item_type": "discount", "description": "MECH Membership Discount", "quantity": 1, "unit_price": -totals["membership_discount"], "amount": -totals["membership_discount"]})
    if totals["voucher_discount"] > 0:
        line_items.append({"item_type": "discount", "description": "Promo Voucher Discount", "quantity": 1, "unit_price": -totals["voucher_discount"], "amount": -totals["voucher_discount"]})

    QuotationItem.objects.bulk_create([
        QuotationItem(
            quotation_version_id=qv.id,
            item_type=li["item_type"],
            description=li["description"],
            quantity=int(li["quantity"]),
            unit_price=int(li["unit_price"]),
            amount=int(li["amount"]),
        )
        for li in line_items
    ])
    if is_admin_correction:
        was_waiting = booking_row["status"] == "AWAITING_CUSTOMER_APPROVAL"
        new_booking_status = "IN_PROGRESS" if was_waiting else booking_row["status"]
        new_repair_status = (
            "QUOTE_APPROVED"
            if booking_row["repair_status"] in ("QUOTE_PENDING", "SECOND_VISIT_APPROVAL_PENDING")
            else booking_row["repair_status"]
        )
        Booking.objects.filter(id=booking_row["id"]).update(
            current_quote_version=next_ver,
            diagnosis_fee=totals["diagnosis_fee"],
            additional_visit_fee=totals["additional_visit_fee"],
            parts_cost=totals["parts_cost"],
            labor_cost=totals["labor_cost"],
            inspection_charge=totals["inspection_charge"],
            other_charges=totals["other_charges"],
            membership_discount=totals["membership_discount"],
            voucher_discount=totals["voucher_discount"],
            quote_note=clean_reason,
            quote_status="APPROVED",
            repair_status=new_repair_status,
            status=new_booking_status,
            updated_at=t,
        )
        if booking_row["voucher_code"]:
            VoucherRedemption.objects.filter(booking_id=booking_row["id"]).update(
                discount_applied=totals["voucher_discount"]
            )
    else:
        new_booking_status = "AWAITING_CUSTOMER_APPROVAL"
        new_repair_status = "SECOND_VISIT_APPROVAL_PENDING" if for_second_visit else "QUOTE_PENDING"
        Booking.objects.filter(id=booking_row["id"]).update(
            current_quote_version=next_ver,
            quote_note=clean_reason,
            quote_status="PENDING_CUSTOMER",
            repair_status=new_repair_status,
            status=new_booking_status,
            updated_at=t,
        )

    orm_record_status_change(
        booking_row["id"],
        booking_row["status"],
        new_booking_status,
        actor_user_id,
        actor_role,
        actor_name,
        f"Quotation V{next_ver} (৳{totals['total']}): {clean_reason}",
    )
    orm_log_audit(
        actor_user_id,
        actor_role,
        actor_name,
        "QUOTATION_REVISED" if not is_admin_correction else "ADMIN_BILL_CORRECTION",
        "booking",
        booking_row["booking_code"],
        f"V{next_ver}: ৳{previous_total} -> ৳{totals['total']} | Reason: {clean_reason}",
    )
    return next_ver, totals, qv.id


def normalize_structured_quote_items(part_items=None, labor_items=None, raw_items=None):
    """
    Validate structured part_items ([{part_name, quantity, unit_price}]) and
    labor_items ([{description, charge}]) strictly on the backend.
    Returns (validated_items_list, computed_parts_total, computed_labor_total).
    """
    validated = []
    parts_sum = 0
    labor_sum = 0

    if isinstance(part_items, list) and len(part_items) > 0:
        for idx, p in enumerate(part_items, start=1):
            if not isinstance(p, dict):
                raise ValueError(f"Part item #{idx} is invalid.")
            name = str(p.get("part_name") or p.get("description") or "").strip()
            if not name:
                raise ValueError(f"Part item #{idx} requires a part name.")
            qty = parse_positive_qty(p.get("quantity", 1), field_label=f"Quantity for '{name}'", max_qty=500)
            unit_price = parse_bdt_amount(p.get("unit_price", 0), field_label=f"Unit price for '{name}'", max_val=2_000_000, allow_zero=False)
            line_amt = qty * unit_price
            parts_sum += line_amt
            validated.append(
                {
                    "item_type": "parts",
                    "description": name[:200],
                    "quantity": qty,
                    "unit_price": unit_price,
                    "amount": line_amt,
                }
            )

    if isinstance(labor_items, list) and len(labor_items) > 0:
        for idx, l_it in enumerate(labor_items, start=1):
            if not isinstance(l_it, dict):
                raise ValueError(f"Labour item #{idx} is invalid.")
            desc = str(l_it.get("description") or "").strip()
            if not desc:
                raise ValueError(f"Labour item #{idx} requires a description.")
            charge = parse_bdt_amount(l_it.get("charge", l_it.get("amount", 0)), field_label=f"Labour charge for '{desc}'", max_val=1_000_000, allow_zero=True)
            labor_sum += charge
            validated.append(
                {
                    "item_type": "labor",
                    "description": desc[:200],
                    "quantity": 1,
                    "unit_price": charge,
                    "amount": charge,
                }
            )

    if not validated and isinstance(raw_items, list) and raw_items:
        for idx, it in enumerate(raw_items, start=1):
            if not isinstance(it, dict):
                raise ValueError(f"Line item #{idx} is invalid.")
            itype = str(it.get("item_type") or "other").strip().lower()[:30]
            desc = str(it.get("description") or "Service Item").strip()[:200]
            if not desc:
                raise ValueError(f"Line item #{idx} description is required.")
            qty = parse_positive_qty(it.get("quantity", 1), field_label=f"Quantity for '{desc}'", max_qty=500)
            if "unit_price" in it and it.get("unit_price") not in (None, ""):
                uprice = parse_bdt_amount(it.get("unit_price"), field_label=f"Unit price for '{desc}'", max_val=2_000_000)
                amt = qty * uprice
            else:
                amt = parse_bdt_amount(it.get("amount", 0), field_label=f"Amount for '{desc}'", max_val=2_000_000)
                uprice = amt // max(1, qty)
            if itype == "parts":
                parts_sum += amt
            elif itype == "labor":
                labor_sum += amt
            validated.append(
                {
                    "item_type": itype,
                    "description": desc,
                    "quantity": qty,
                    "unit_price": uprice,
                    "amount": amt,
                }
            )

    return validated, parts_sum, labor_sum


def create_quotation_version(
    conn,
    booking_row,
    actor_user_id,
    actor_role,
    actor_name,
    parts_cost=0,
    labor_cost=0,
    inspection_charge=0,
    other_charges=0,
    reason="",
    items=None,
    part_items=None,
    labor_items=None,
    additional_visit_fee=None,
    diagnosis_fee=None,
    is_admin_correction=False,
    for_second_visit=False,
):
    """
    Append an immutable quotation version + line items.
    - Workshop proposals stay in quotation_versions as PENDING_CUSTOMER without overwriting
      the customer's currently approved bill on bookings until explicit customer consent!
    - Admin audited corrections apply immediately and supersede any pending workshop quote.
    - Returns (next_ver, totals, qv_id).
    """
    approved_totals = compute_booking_approved_totals(booking_row)
    previous_total = approved_totals["total"]

    visit_fee = int(booking_row["visit_fee"] or 0)
    b_diag = int(booking_row["diagnosis_fee"] or 0) if "diagnosis_fee" in booking_row.keys() else 0
    b_add_visit = int(booking_row["additional_visit_fee"] or 0) if "additional_visit_fee" in booking_row.keys() else 0

    df = b_diag if diagnosis_fee is None else parse_bdt_amount(diagnosis_fee, "Diagnosis fee", max_val=100_000)
    avf = b_add_visit if additional_visit_fee is None else parse_bdt_amount(additional_visit_fee, "Additional visit/transport fee", max_val=200_000)
    ic = parse_bdt_amount(inspection_charge, "Inspection charge", max_val=200_000)
    oc = parse_bdt_amount(other_charges, "Other charges", max_val=500_000)

    structured_items, items_parts_sum, items_labor_sum = normalize_structured_quote_items(
        part_items=part_items,
        labor_items=labor_items,
        raw_items=items,
    )

    has_part_rows = bool(isinstance(part_items, list) and len(part_items) > 0) or any(x["item_type"] == "parts" for x in structured_items)
    has_labor_rows = bool(isinstance(labor_items, list) and len(labor_items) > 0) or any(x["item_type"] == "labor" for x in structured_items)

    pc = items_parts_sum if has_part_rows else parse_bdt_amount(parts_cost, "Parts cost", max_val=5_000_000)
    lc = items_labor_sum if has_labor_rows else parse_bdt_amount(labor_cost, "Labour charge", max_val=2_000_000)

    clean_reason = str(reason or "").strip()
    if not clean_reason or len(clean_reason) < 4:
        raise ValueError("Please provide a clear explanation for this quotation (at least 4 characters).")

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
            sub_before_v = max(0, visit_fee + df + avf + pc + lc + ic + oc - mem_disc)
            voucher_disc = compute_voucher_discount(v_row, sub_before_v)
        else:
            voucher_disc = 0

    totals = compute_totals(
        visit_fee=visit_fee,
        diagnosis_fee=df,
        additional_visit_fee=avf,
        parts_cost=pc,
        labor_cost=lc,
        inspection_charge=ic,
        other_charges=oc,
        membership_discount=mem_disc,
        voucher_discount=voucher_disc,
    )

    # Supersede any prior unapproved quote versions so only one version is pending at a time (all versions remain in history)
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
        (booking_id, version_num, previous_total, visit_fee, diagnosis_fee, additional_visit_fee,
         parts_cost, labor_cost, inspection_charge, other_charges,
         membership_discount, voucher_discount, new_total, reason, status, created_by_user_id, created_by_role,
         created_by_name, customer_consent_accepted, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            booking_row["id"],
            next_ver,
            previous_total,
            totals["visit_fee"],
            totals["diagnosis_fee"],
            totals["additional_visit_fee"],
            totals["parts_cost"],
            totals["labor_cost"],
            totals["inspection_charge"],
            totals["other_charges"],
            totals["membership_discount"],
            totals["voucher_discount"],
            totals["total"],
            clean_reason,
            q_status,
            actor_user_id,
            actor_role,
            actor_name,
            1 if is_admin_correction else 0,
            t,
        ),
    )
    qv_id = cur.lastrowid

    # Build complete transparent line items list for this version
    line_items = []
    if totals["visit_fee"] > 0:
        line_items.append({"item_type": "visit", "description": "Initial Service Visit Charge", "quantity": 1, "unit_price": totals["visit_fee"], "amount": totals["visit_fee"]})
    if totals["diagnosis_fee"] > 0:
        line_items.append({"item_type": "diagnosis", "description": "Preliminary Diagnosis / Inspection Fee", "quantity": 1, "unit_price": totals["diagnosis_fee"], "amount": totals["diagnosis_fee"]})
    if totals["additional_visit_fee"] > 0:
        line_items.append({"item_type": "transport", "description": "Additional Visit / Transport Charge", "quantity": 1, "unit_price": totals["additional_visit_fee"], "amount": totals["additional_visit_fee"]})
    if totals["inspection_charge"] > 0:
        line_items.append({"item_type": "inspection", "description": "Specialist Inspection Charge", "quantity": 1, "unit_price": totals["inspection_charge"], "amount": totals["inspection_charge"]})

    if structured_items:
        for st_it in structured_items:
            if st_it["item_type"] not in ("visit", "diagnosis", "transport", "inspection"):
                line_items.append(st_it)
    else:
        if totals["parts_cost"] > 0:
            line_items.append({"item_type": "parts", "description": "Spare Parts", "quantity": 1, "unit_price": totals["parts_cost"], "amount": totals["parts_cost"]})
        if totals["labor_cost"] > 0:
            line_items.append({"item_type": "labor", "description": "Repair Labour Charge", "quantity": 1, "unit_price": totals["labor_cost"], "amount": totals["labor_cost"]})

    if totals["other_charges"] > 0 and not any(x["item_type"] == "other" for x in structured_items):
        line_items.append({"item_type": "other", "description": "Other Authorised Charges", "quantity": 1, "unit_price": totals["other_charges"], "amount": totals["other_charges"]})

    for it in line_items:
        conn.execute(
            """
            INSERT INTO quotation_items (quotation_version_id, item_type, description, quantity, unit_price, amount)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                qv_id,
                str(it.get("item_type", "other"))[:30],
                str(it.get("description", "Item"))[:200],
                max(1, int(it.get("quantity") or 1)),
                max(0, int(it.get("unit_price") or 0)),
                max(0, int(it.get("amount") or 0)),
            ),
        )

    if is_admin_correction:
        was_waiting = booking_row["status"] == "AWAITING_CUSTOMER_APPROVAL"
        new_booking_status = "IN_PROGRESS" if was_waiting else booking_row["status"]
        new_repair_status = (
            "QUOTE_APPROVED"
            if booking_row["repair_status"] in ("QUOTE_PENDING", "SECOND_VISIT_APPROVAL_PENDING")
            else booking_row["repair_status"]
        )
        conn.execute(
            """
            UPDATE bookings
            SET current_quote_version = ?, diagnosis_fee = ?, additional_visit_fee = ?,
                parts_cost = ?, labor_cost = ?, inspection_charge = ?, other_charges = ?,
                membership_discount = ?, voucher_discount = ?, quote_note = ?,
                quote_status = 'APPROVED', repair_status = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                next_ver,
                totals["diagnosis_fee"],
                totals["additional_visit_fee"],
                totals["parts_cost"],
                totals["labor_cost"],
                totals["inspection_charge"],
                totals["other_charges"],
                totals["membership_discount"],
                totals["voucher_discount"],
                clean_reason,
                new_repair_status,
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
        new_booking_status = "AWAITING_CUSTOMER_APPROVAL"
        new_repair_status = "SECOND_VISIT_APPROVAL_PENDING" if for_second_visit else "QUOTE_PENDING"
        conn.execute(
            """
            UPDATE bookings
            SET current_quote_version = ?, quote_note = ?, quote_status = 'PENDING_CUSTOMER',
                repair_status = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (next_ver, clean_reason, new_repair_status, new_booking_status, t, booking_row["id"]),
        )

    conn.execute(
        """
        INSERT INTO booking_status_history (booking_id, from_status, to_status, changed_by_user_id, changed_by_role, changed_by_name, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            booking_row["id"],
            booking_row["status"],
            new_booking_status,
            actor_user_id,
            actor_role,
            actor_name,
            f"Quotation V{next_ver} (৳{totals['total']}): {clean_reason}",
            t,
        ),
    )

    log_audit(
        conn,
        actor_user_id,
        actor_role,
        actor_name,
        "QUOTATION_REVISED" if not is_admin_correction else "ADMIN_BILL_CORRECTION",
        "booking",
        booking_row["booking_code"],
        f"V{next_ver}: ৳{previous_total} -> ৳{totals['total']} | Reason: {clean_reason}",
    )
    return next_ver, totals, qv_id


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

    if booking_row["otp_verified"] or booking_row["repair_status"] == "REPAIR_COMPLETED":
        next_repair = "REPAIR_COMPLETED"
        next_status = "COMPLETED" if booking_row["payment_status"] == "PAID" else "REPAIR_COMPLETED"
    elif booking_row["repair_status"] == "SECOND_VISIT_APPROVAL_PENDING":
        next_repair = "SECOND_VISIT_SCHEDULED"
        next_status = "IN_PROGRESS"
    else:
        next_repair = "QUOTE_APPROVED"
        next_status = "IN_PROGRESS"

    conn.execute(
        """
        UPDATE bookings
        SET current_quote_version = ?, visit_fee = ?, diagnosis_fee = ?, additional_visit_fee = ?,
            parts_cost = ?, labor_cost = ?, inspection_charge = ?, other_charges = ?,
            membership_discount = ?, voucher_discount = ?, quote_note = ?,
            quote_status = 'APPROVED', repair_status = ?, status = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            qv["version_num"],
            qv["visit_fee"],
            qv["diagnosis_fee"],
            qv["additional_visit_fee"],
            qv["parts_cost"],
            qv["labor_cost"],
            qv["inspection_charge"],
            qv["other_charges"],
            qv["membership_discount"],
            qv["voucher_discount"],
            qv["reason"],
            next_repair,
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
            f"Customer approved Quotation V{qv['version_num']} (৳{qv['new_total']}) {note}".strip(),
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
