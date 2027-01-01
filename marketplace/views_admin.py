"""Plain Django ORM Views for All Admin Operations Endpoints (Group 5 of Phase 3)."""
import csv
import hashlib
import io
import json
import math
import os
import random
import re
import secrets
import sys
import time
from datetime import timedelta
from http import HTTPStatus

from django.db import IntegrityError, connection, transaction
from django.db.models import Count, F, Q, Sum
from django.http import HttpResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.auth import invalidate_user_sessions
from core.billing import (
    compute_booking_approved_totals,
    orm_compute_booking_commission,
    orm_create_quotation_version,
    orm_get_commission_config,
    orm_resolve_shop_commission_rule,
)
from core.db import (
    ALL_WORKSHOP_CAPABILITIES,
    DB_ENGINE,
    DEFAULT_COMMISSION_CONFIG,
    DEFAULT_DIAGNOSIS_CONFIG,
    DEFAULT_MEMBERSHIP_PLANS,
    DEFAULT_VISIT_FEES,
    USE_POSTGRES,
    VALID_COMMISSION_BASES,
    ZONE_COORDS,
    build_backup_zip_bytes,
    dhaka_now,
    hash_password,
    now_iso,
    parse_bdt_amount,
    parse_positive_qty,
    validate_bd_phone,
)
from core.http import (
    json_response,
    parse_json_object_body,
    rate_limit_api,
    role_required,
)
from core.models import (
    Ad,
    AuditLog,
    BlockedPhone,
    Booking,
    BookingIssue,
    Complaint,
    MediaFile,
    MembershipSubscription,
    PartnerShop,
    PasswordResetCode,
    Payment,
    PlatformSetting,
    QuotationVersion,
    Refund,
    ServiceCatalog,
    User,
    Voucher,
    WarrantyClaim,
    WorkshopCommissionPayment,
    WorkshopSettlement,
)
from core.services import (
    IS_EPHEMERAL_ENV,
    VALID_MODES,
    VALID_ROLES,
    VALID_VEHICLES,
    VALID_ZONES,
    _hot_cache_clear,
    _hot_cache_epoch,
    _hot_cache_get,
    _hot_cache_set,
    _send_email_sync,
    build_whatsapp_url,
    get_email_provider_status,
    lookup_area_coords,
    normalize_area_value,
    orm_create_notification,
    orm_find_or_create_whatsapp_customer,
    orm_generate_booking_code,
    orm_get_all_settings,
    orm_get_google_client_id,
    orm_get_setting,
    orm_get_whatsapp_business_phone,
    orm_is_phone_blocked,
    orm_log_audit,
    orm_notify_payment_disbursed,
    orm_parallel_reads,
    orm_record_status_change,
    orm_serialize_booking,
    orm_serialize_bookings_batch,
    orm_set_setting,
    orm_upsert_workshop_settlement,
    sanitize_shop,
    sanitize_user,
    save_photo_data_url,
    validate_email_addr,
    validate_person_name,
)
from core.billing import orm_get_diagnosis_pricing


def _admin_settlements_list():
    return list(
        WorkshopSettlement.objects.order_by("-id").values(
            "id",
            "booking_id",
            "shop_id",
            "gross_amount",
            "platform_commission",
            "net_shop_payout",
            "status",
            "payout_reference",
            "settled_by_admin_id",
            "settled_at",
            "created_at",
            booking_code=F("booking__booking_code"),
            customer_name=F("booking__customer_name"),
            zone=F("booking__zone"),
            shop_name=F("shop__shop_name"),
            payout_account=F("shop__payout_account"),
        )
    )


def _admin_payments_list():
    return list(
        Payment.objects.order_by("-id").values(
            "id",
            "booking_id",
            "invoice_number",
            "payment_method",
            "transaction_ref",
            "amount",
            "status",
            "submitted_by_user_id",
            "verified_by_admin_id",
            "verification_note",
            "verified_at",
            "created_at",
            booking_code=F("booking__booking_code"),
            customer_name=F("booking__customer_name"),
        )
    )


def _admin_refunds_list():
    return list(
        Refund.objects.order_by("-id").values(
            "id",
            "payment_id",
            "booking_id",
            "amount",
            "reason",
            "status",
            "processed_by_admin_id",
            "processed_at",
            "created_at",
            booking_code=F("booking__booking_code"),
        )
    )


def _admin_memsubs_list():
    return list(
        MembershipSubscription.objects.order_by("-id").values(
            "id",
            "user_id",
            "plan_id",
            "amount",
            "payment_method",
            "sender_phone",
            "transaction_ref",
            "status",
            "admin_note",
            "reviewed_by_admin_id",
            "reviewed_at",
            "created_at",
            customer_name=F("user__name"),
            customer_phone=F("user__phone"),
            customer_email=F("user__email"),
            username=F("user__username"),
        )
    )


def _admin_complaints_list():
    return list(
        Complaint.objects.order_by("-id").values(
            "id",
            "booking_id",
            "user_id",
            "category",
            "description",
            "status",
            "admin_resolution",
            "resolved_by_admin_id",
            "resolved_at",
            "created_at",
            booking_code=F("booking__booking_code"),
            customer_name=F("booking__customer_name"),
            customer_phone=F("booking__customer_phone"),
        )
    )


def _admin_wclaims_list():
    return list(
        WarrantyClaim.objects.order_by("-id").values(
            "id",
            "booking_id",
            "user_id",
            "issue_description",
            "status",
            "admin_note",
            "resolved_at",
            "created_at",
            booking_code=F("booking__booking_code"),
            customer_name=F("booking__customer_name"),
            warranty_expires_at=F("booking__warranty_expires_at"),
        )
    )


def _compute_shop_ledger(shops_rows, comm_cfg, paid_by_shop, comm_paid_by_shop):
    c_rate = comm_cfg["default_rate_pct"]
    c_base = comm_cfg["calculation_base"]
    ledger = []
    for sh in shops_rows:
        sid = sh["id"]
        eff_rate = c_rate
        if sh.get("commission_rate_override") is not None:
            try:
                eff_rate = max(0.0, min(50.0, round(float(sh["commission_rate_override"]), 2)))
            except (TypeError, ValueError):
                pass
        s_paid = paid_by_shop.get(sid, [])
        gross_paid = 0
        comm_owed = 0
        for pb in s_paid:
            b_tots = compute_booking_approved_totals(pb)
            gross_paid += b_tots["total"]
            c_val = int(pb.get("platform_commission") or 0)
            if c_val <= 0 and b_tots["total"] > 0 and eff_rate > 0:
                if c_base == "labor_only":
                    elig = int(b_tots["labor_cost"] or 0)
                elif c_base == "parts_only":
                    elig = int(b_tots["parts_cost"] or 0)
                elif c_base == "labor_and_parts":
                    elig = int(b_tots["labor_cost"] or 0) + int(b_tots["parts_cost"] or 0)
                else:
                    elig = int(b_tots["total"] or 0)
                c_val = min(int(b_tots["total"] or 0), max(0, int(round(elig * (eff_rate / 100.0)))))
            comm_owed += c_val
        comm_paid = comm_paid_by_shop.get(sid, 0)
        ledger.append({
            "shop_id": sid,
            "shop_name": sh["shop_name"],
            "owner_name": sh["owner_name"],
            "phone": sh["phone"],
            "zone": sh["zone"],
            "commission_rate_pct": eff_rate,
            "commission_rate_override": sh.get("commission_rate_override"),
            "commission_base": c_base,
            "commission_paused": bool(sh.get("commission_paused")),
            "is_suspended": bool(sh.get("is_suspended")),
            "paid_jobs_count": len(s_paid),
            "gross_paid": gross_paid,
            "commission_owed": comm_owed,
            "commission_paid": comm_paid,
            "balance_due": max(0, comm_owed - comm_paid),
        })
    return ledger


@require_http_methods(["GET", "POST"])
@rate_limit_api("api_post", 120, 60, methods=["POST"])
@role_required("admin", hide_as_not_found=True)
def admin_shops_collection_view(request):
    s = request.mech_session
    if request.method == "GET":
        rows = list(PartnerShop.objects.order_by("zone", "id").values())
        return json_response({
            "shops": [sanitize_shop(r) for r in rows],
            "all_capabilities": ALL_WORKSHOP_CAPABILITIES,
        })

    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    shop_name = str(data.get("shop_name", "")).strip()[:120]
    owner_name, on_err = validate_person_name(data.get("owner_name", ""), "Owner name")
    if on_err:
        return json_response({"error": on_err}, HTTPStatus.BAD_REQUEST)
    norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    zone = str(data.get("zone", "")).strip().lower()
    address = str(data.get("address", "")).strip()[:250]
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", "")).strip()
    raw_caps = data.get("capabilities")
    caps = (
        [c for c in raw_caps if c in ALL_WORKSHOP_CAPABILITIES]
        if isinstance(raw_caps, list) and raw_caps
        else list(ALL_WORKSHOP_CAPABILITIES)
    )
    zone = normalize_area_value(data.get("zone", ""))
    if len(shop_name) < 2 or not zone or len(address) < 4:
        return json_response({"error": "Valid workshop name, operating zone, and address are required."}, HTTPStatus.BAD_REQUEST)

    z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
    lat = float(data["lat"]) if data.get("lat") not in (None, "") else z_lat
    lng = float(data["lng"]) if data.get("lng") not in (None, "") else z_lng
    if len(password) < 8 or len(password) > 128:
        return json_response({"error": "Workshop password must be between 8 and 128 characters."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        if not username:
            last_sid = PartnerShop.objects.order_by("-id").values_list("id", flat=True).first() or 0
            username = f"shop{last_sid + 1}"
        if User.objects.filter(username__iexact=username).exists():
            return json_response({"error": "Workshop login username is already taken."}, HTTPStatus.CONFLICT)
        t = now_iso()
        shop_obj = PartnerShop.objects.create(
            shop_name=shop_name,
            owner_name=owner_name,
            phone=norm_phone,
            zone=zone,
            address=address,
            supports_car=1 if data.get("supports_car", True) else 0,
            supports_bike=1 if data.get("supports_bike", True) else 0,
            supports_sos=1 if data.get("supports_sos", True) else 0,
            supports_home=1 if data.get("supports_home", True) else 0,
            supports_in_workshop=1 if data.get("supports_in_workshop", True) else 0,
            capabilities_json=json.dumps(caps),
            is_available=1,
            is_online=0,
            is_suspended=0,
            verification_status="UNVERIFIED",
            payout_account=str(data.get("payout_account", "bKash / Bank")).strip()[:80],
            lat=lat,
            lng=lng,
            username=username,
            created_at=t,
        )
        User.objects.create(
            name=owner_name,
            phone=norm_phone,
            username=username,
            password_hash=hash_password(password),
            role="workshop",
            shop_id=shop_obj.id,
            membership_plan="free",
            created_at=t,
        )
        _hot_cache_clear()
        orm_log_audit(s.get("user_id"), "admin", s["username"], "SHOP_CREATED", "partner_shop", shop_obj.id, f"{shop_name} (UNVERIFIED)")
        fresh = PartnerShop.objects.filter(id=shop_obj.id).values().first()
    return json_response({"shop": sanitize_shop(fresh)}, HTTPStatus.CREATED)


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_ads_create_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    badge = str(data.get("badge", "NOTICE")).strip()[:40] or "NOTICE"
    title = str(data.get("title", "")).strip()[:160]
    subtitle = str(data.get("subtitle", "")).strip()[:300]
    if not title or not subtitle:
        return json_response({"error": "Title and subtitle are required."}, HTTPStatus.BAD_REQUEST)
    ad = Ad.objects.create(
        badge=badge,
        title=title,
        subtitle=subtitle,
        cta_text=str(data.get("cta_text", "Book Now")).strip()[:40],
        target_filter=str(data.get("target_filter", "all"))[:30],
        bg_style=str(data.get("bg_style", "slate"))[:20],
        is_active=1,
        created_at=now_iso(),
    )
    _hot_cache_clear()
    return json_response({"ad": Ad.objects.filter(id=ad.id).values().first()}, HTTPStatus.CREATED)


@require_http_methods(["PATCH", "PUT", "DELETE"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_ad_detail_view(request, ad_id):
    if request.method == "DELETE":
        Ad.objects.filter(id=ad_id).delete()
        _hot_cache_clear()
        return json_response({"deleted": True})
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    if not Ad.objects.filter(id=ad_id).exists():
        return json_response({"error": "Ad not found."}, HTTPStatus.NOT_FOUND)
    Ad.objects.filter(id=ad_id).update(is_active=1 if data.get("is_active") else 0)
    _hot_cache_clear()
    return json_response({"ad": Ad.objects.filter(id=ad_id).values().first()})


@require_http_methods(["GET", "POST"])
@rate_limit_api("api_post", 120, 60, methods=["POST"])
@role_required("admin", hide_as_not_found=True)
def admin_catalog_view(request):
    s = request.mech_session
    if request.method == "GET":
        rows = list(ServiceCatalog.objects.order_by("display_order", "id").values())
        return json_response({
            "services": rows,
            "visit_fees": orm_get_setting("visit_fees", DEFAULT_VISIT_FEES),
            "diagnosis_config": orm_get_setting("diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG),
            "workshop_capabilities": ALL_WORKSHOP_CAPABILITIES,
        })

    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    raw_sid = str(data.get("id", "")).strip().lower()
    veh = str(data.get("vehicle", "bike")).strip().lower()
    title = str(data.get("title", "")).strip()[:120]
    title_bn = str(data.get("title_bn") or title).strip()[:150]
    desc = str(data.get("description") or title).strip()[:350]
    desc_bn = str(data.get("description_bn") or desc).strip()[:350]
    req_cap = str(data.get("required_capability", "general_repair")).strip()
    if req_cap not in ALL_WORKSHOP_CAPABILITIES:
        req_cap = "general_repair"
    if veh not in VALID_VEHICLES or len(title) < 2:
        return json_response({"error": "Valid vehicle type (car/bike) and problem title are required."}, HTTPStatus.BAD_REQUEST)
    if not raw_sid:
        raw_sid = f"{veh}-{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:24]}"
    try:
        price = parse_bdt_amount(data.get("price", 0), "Estimated price", max_val=500_000)
        w_days = parse_bdt_amount(data.get("warranty_days", 3), "Warranty days", max_val=365)
        d_ord = parse_bdt_amount(data.get("display_order", 100), "Display order", max_val=10_000)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

    img_path = ""
    if data.get("image_data"):
        try:
            img_path = save_photo_data_url(data["image_data"], f"svc_{raw_sid}", tag="cat")
        except ValueError as e:
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        existing_img = ServiceCatalog.objects.filter(id=raw_sid).values_list("image_path", flat=True).first()
        final_img = img_path or (existing_img or "")
        ServiceCatalog.objects.update_or_create(
            id=raw_sid,
            defaults={
                "vehicle": veh,
                "category_label": "Motorcycle Service" if veh == "bike" else "Car Service",
                "title": title,
                "title_bn": title_bn,
                "description": desc,
                "description_bn": desc_bn,
                "price": price,
                "featured": 1 if data.get("featured") else 0,
                "tag": str(data.get("tag", "Service"))[:30],
                "accent": "#CC5828",
                "icon": str(data.get("icon", "wrench"))[:24],
                "image_path": final_img,
                "required_capability": req_cap,
                "display_order": d_ord,
                "warranty_days": w_days,
                "photos_required": 1,
                "is_active": 1 if data.get("is_active", True) else 0,
            },
        )
        orm_log_audit(s.get("user_id"), "admin", s["username"], "CATALOG_UPSERT", "service", raw_sid, f"price=৳{price}, cap={req_cap}")
        _hot_cache_clear()
        svc = ServiceCatalog.objects.filter(id=raw_sid).values().first()
    return json_response({"service": svc})


@require_http_methods(["PATCH", "PUT", "DELETE"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_catalog_item_view(request, cid):
    s = request.mech_session
    if request.method == "DELETE":
        ServiceCatalog.objects.filter(id=cid).update(is_active=0)
        _hot_cache_clear()
        return json_response({"deleted": True})

    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    sc = ServiceCatalog.objects.filter(id=cid).values().first()
    if not sc:
        return json_response({"error": "Catalog item not found."}, HTTPStatus.NOT_FOUND)
    updates = {}
    try:
        if "price" in data:
            updates["price"] = parse_bdt_amount(data["price"], "Estimated price", max_val=500_000)
        if "warranty_days" in data:
            updates["warranty_days"] = parse_bdt_amount(data["warranty_days"], "Warranty days", max_val=365)
        if "display_order" in data:
            updates["display_order"] = parse_bdt_amount(data["display_order"], "Display order", max_val=10_000)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    if "is_active" in data:
        updates["is_active"] = 1 if data["is_active"] else 0
    if "featured" in data:
        updates["featured"] = 1 if data["featured"] else 0
    if "title" in data and str(data["title"]).strip():
        updates["title"] = str(data["title"]).strip()[:120]
    if "title_bn" in data and str(data["title_bn"]).strip():
        updates["title_bn"] = str(data["title_bn"]).strip()[:150]
    if "description" in data and str(data["description"]).strip():
        updates["description"] = str(data["description"]).strip()[:350]
    if "description_bn" in data and str(data["description_bn"]).strip():
        updates["description_bn"] = str(data["description_bn"]).strip()[:350]
    if "required_capability" in data and data["required_capability"] in ALL_WORKSHOP_CAPABILITIES:
        updates["required_capability"] = data["required_capability"]
    if data.get("image_data"):
        try:
            updates["image_path"] = save_photo_data_url(data["image_data"], f"svc_{cid}", tag="cat")
        except ValueError as e:
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    if updates:
        ServiceCatalog.objects.filter(id=cid).update(**updates)
        _hot_cache_clear()
        orm_log_audit(s.get("user_id"), "admin", s["username"], "CATALOG_ITEM_UPDATED", "service", cid, json.dumps(updates))
    return json_response({"service": ServiceCatalog.objects.filter(id=cid).values().first()})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_users_view(request):
    rows = list(User.objects.filter(role__in=("customer", "workshop", "admin")).order_by("-id").values())
    return json_response({"users": [sanitize_user(r) for r in rows]})


@require_http_methods(["GET", "POST"])
@rate_limit_api("api_post", 120, 60, methods=["POST"])
@role_required("admin", hide_as_not_found=True)
def admin_vouchers_view(request):
    s = request.mech_session
    if request.method == "GET":
        return json_response({"vouchers": list(Voucher.objects.order_by("-id").values())})

    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    code = str(data.get("code", "")).strip().upper()
    d_type = str(data.get("discount_type", "flat")).strip()
    try:
        d_val = parse_bdt_amount(data.get("discount_value", 0), "Discount value", max_val=100 if d_type == "percent" else 100_000, allow_zero=False)
        max_d = parse_bdt_amount(data.get("max_discount", 0), "Max discount", max_val=100_000)
        u_lim = parse_bdt_amount(data.get("usage_limit", 0), "Usage limit", max_val=1_000_000)
        p_lim = parse_bdt_amount(data.get("per_user_limit", 1), "Per-user limit", max_val=1000, allow_zero=False)
        min_b = parse_bdt_amount(data.get("min_bill", 0), "Minimum bill", max_val=1_000_000)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    exp = str(data.get("expires_at", "")).strip()[:20]
    desc = str(data.get("description", "")).strip()[:200]
    if not code or not re.match(r"^[A-Z0-9_-]{3,24}$", code):
        return json_response({"error": "Voucher code must be 3–24 uppercase letters/numbers."}, HTTPStatus.BAD_REQUEST)
    try:
        with transaction.atomic():
            v = Voucher.objects.create(
                code=code,
                discount_type=d_type if d_type in ("flat", "percent") else "flat",
                discount_value=d_val,
                max_discount=max_d,
                usage_limit=u_lim,
                per_user_limit=p_lim,
                used_count=0,
                min_bill=min_b,
                expires_at=exp,
                description=desc,
                is_active=1,
                created_at=now_iso(),
            )
            orm_log_audit(s.get("user_id"), "admin", s["username"], "VOUCHER_CREATED", "voucher", code, desc)
    except IntegrityError:
        return json_response({"error": "Voucher code already exists."}, HTTPStatus.CONFLICT)
    return json_response({"voucher": Voucher.objects.filter(id=v.id).values().first()}, HTTPStatus.CREATED)


@require_http_methods(["DELETE"])
@rate_limit_api("api_delete", 60, 60)
@role_required("admin", hide_as_not_found=True)
def admin_voucher_delete_view(request, voucher_id):
    Voucher.objects.filter(id=voucher_id).delete()
    _hot_cache_clear()
    return json_response({"deleted": True})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_complaints_view(request):
    return json_response({"complaints": _admin_complaints_list()})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_complaint_update_view(request, complaint_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    if not Complaint.objects.filter(id=complaint_id).exists():
        return json_response({"error": "Complaint not found."}, HTTPStatus.NOT_FOUND)
    st = str(data.get("status", "RESOLVED")).strip().upper()
    res_note = str(data.get("admin_resolution", "")).strip()[:500]
    t = now_iso()
    comp_row = Complaint.objects.filter(id=complaint_id).values("booking_id").first()
    Complaint.objects.filter(id=complaint_id).update(
        status=st,
        admin_resolution=res_note,
        resolved_by_admin_id=s.get("user_id"),
        resolved_at=t,
    )
    if comp_row:
        Booking.objects.filter(id=comp_row["booking_id"]).update(updated_at=t)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "COMPLAINT_UPDATED", "complaint", complaint_id, f"{st}: {res_note}")
    return json_response({"complaint": Complaint.objects.filter(id=complaint_id).values().first()})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_warranty_claims_view(request):
    return json_response({"claims": _admin_wclaims_list()})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_warranty_claim_update_view(request, claim_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    if not WarrantyClaim.objects.filter(id=claim_id).exists():
        return json_response({"error": "Warranty claim not found."}, HTTPStatus.NOT_FOUND)
    st = str(data.get("status", "APPROVED")).strip().upper()
    note = str(data.get("admin_note", "")).strip()[:400]
    t = now_iso()
    wc_row = WarrantyClaim.objects.filter(id=claim_id).values("booking_id").first()
    WarrantyClaim.objects.filter(id=claim_id).update(status=st, admin_note=note, resolved_at=t)
    if wc_row:
        Booking.objects.filter(id=wc_row["booking_id"]).update(updated_at=t)
    _hot_cache_clear()
    return json_response({"claim": WarrantyClaim.objects.filter(id=claim_id).values().first()})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_settlements_view(request):
    return json_response({"settlements": _admin_settlements_list()})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_settlement_update_view(request, settlement_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    new_st = str(data.get("status", "SETTLED")).strip().upper()
    pref = str(data.get("payout_reference", "")).strip()[:100]
    if new_st not in ("PENDING", "SETTLED"):
        return json_response({"error": "Settlement status must be PENDING or SETTLED."}, HTTPStatus.BAD_REQUEST)
    with transaction.atomic():
        ws = WorkshopSettlement.objects.filter(id=settlement_id).values().first()
        if not ws:
            return json_response({"error": "Settlement not found."}, HTTPStatus.NOT_FOUND)
        t = now_iso() if new_st == "SETTLED" else ""
        WorkshopSettlement.objects.filter(id=settlement_id).update(
            status=new_st,
            payout_reference=pref,
            settled_by_admin_id=s.get("user_id"),
            settled_at=t,
        )
        Booking.objects.filter(id=ws["booking_id"]).update(shop_payout_status=new_st, updated_at=now_iso())
        _hot_cache_clear()
        orm_log_audit(s.get("user_id"), "admin", s["username"], "SETTLEMENT_UPDATED", "settlement", settlement_id, f"{new_st} ref={pref}")
        fresh = WorkshopSettlement.objects.filter(id=settlement_id).values().first()
    return json_response({"settlement": fresh})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_payments_view(request):
    return json_response({
        "payments": _admin_payments_list(),
        "refunds": _admin_refunds_list(),
        "membership_subscriptions": _admin_memsubs_list(),
        "google_client_id": orm_get_google_client_id(),
        "whatsapp_business_phone": orm_get_whatsapp_business_phone(),
    })


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_payment_verify_view(request, payment_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    raw_st = str(data.get("status", "")).strip().upper()
    new_st = "PAID" if raw_st in ("PAID", "VERIFIED") else ("REJECTED" if raw_st == "REJECTED" else "")
    note = str(data.get("verification_note", "")).strip()[:250]
    if not new_st:
        return json_response({"error": "Status must be PAID (or VERIFIED) or REJECTED."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        p = Payment.objects.filter(id=payment_id).values().first()
        if not p:
            return json_response({"error": "Payment record not found."}, HTTPStatus.NOT_FOUND)
        if p["status"] == new_st:
            return json_response({"payment": p})
        b = Booking.objects.filter(id=p["booking_id"]).values().first()
        t = now_iso()
        Payment.objects.filter(id=payment_id).update(
            status=new_st,
            verified_by_admin_id=s.get("user_id"),
            verification_note=note,
            verified_at=t,
        )
        if new_st == "PAID":
            final_b_status = "CLOSED_WITHOUT_REPAIR" if b["repair_status"] == "CLOSED_WITHOUT_REPAIR" else "COMPLETED"
            Booking.objects.filter(id=b["id"]).update(payment_status="PAID", status=final_b_status, updated_at=t)
            orm_record_status_change(b["id"], b["status"], final_b_status, s.get("user_id"), "admin", s["username"], f"Payment #{payment_id} verified PAID; order closed")
            orm_upsert_workshop_settlement(b, p["amount"])
            orm_notify_payment_disbursed(b, p["amount"], p["payment_method"])
        else:
            Booking.objects.filter(id=b["id"]).update(payment_status="REJECTED", updated_at=t)
        orm_log_audit(s.get("user_id"), "admin", s["username"], f"PAYMENT_{new_st}", "payment", payment_id, note)
        _hot_cache_clear()
        fresh = Payment.objects.filter(id=payment_id).values().first()
    return json_response({"payment": fresh})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_refunds_create_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    payment_id = data.get("payment_id")
    booking_code = str(data.get("booking_code", "")).strip().upper()
    reason = str(data.get("reason", "")).strip()[:300]
    try:
        amount = parse_bdt_amount(data.get("amount", 0), "Refund amount", max_val=5_000_000, allow_zero=False)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    if not booking_code or len(reason) < 4:
        return json_response({"error": "Booking code, valid refund amount, and reason are required."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = Booking.objects.filter(booking_code__iexact=booking_code).values().first()
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        rf = Refund.objects.create(
            payment_id=payment_id,
            booking_id=b["id"],
            amount=amount,
            reason=reason,
            status="REFUND_PENDING",
            processed_by_admin_id=s.get("user_id"),
            created_at=now_iso(),
        )
        Booking.objects.filter(id=b["id"]).update(payment_status="REFUND_PENDING", status="REFUND_PENDING", updated_at=now_iso())
        orm_record_status_change(b["id"], b["status"], "REFUND_PENDING", s.get("user_id"), "admin", s["username"], f"Refund initiated: ৳{amount} ({reason})")
        _hot_cache_clear()
        fresh = Refund.objects.filter(id=rf.id).values().first()
    return json_response({"refund": fresh}, HTTPStatus.CREATED)


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_refund_update_view(request, refund_id):
    with transaction.atomic():
        rf = Refund.objects.filter(id=refund_id).values().first()
        if not rf:
            return json_response({"error": "Refund not found."}, HTTPStatus.NOT_FOUND)
        t = now_iso()
        Refund.objects.filter(id=refund_id).update(status="REFUNDED", processed_at=t)
        Booking.objects.filter(id=rf["booking_id"]).update(status="REFUNDED", payment_status="REFUNDED", updated_at=t)
        _hot_cache_clear()
        fresh = Refund.objects.filter(id=refund_id).values().first()
    return json_response({"refund": fresh})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_bootstrap_view(request):
    s = request.mech_session

    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM bookings),
              (SELECT MAX(updated_at) FROM bookings),
              (SELECT MAX(rated_at) FROM bookings),
              (SELECT COUNT(*) FROM users),
              (SELECT COUNT(*) FROM partner_shops),
              (SELECT MAX(id) FROM audit_logs),
              (SELECT COUNT(*) FROM payments),
              (SELECT COUNT(*) FROM complaints),
              (SELECT COUNT(*) FROM warranty_claims),
              (SELECT COUNT(*) FROM membership_subscriptions),
              (SELECT COUNT(*) FROM workshop_settlements),
              (SELECT COUNT(*) FROM vouchers),
              (SELECT COUNT(*) FROM ads)
            """
        )
        fp_row = cur.fetchone()
    fp_str = json.dumps([fp_row, _hot_cache_epoch()], default=str)
    accepts_gz = "gzip" in (request.META.get("HTTP_ACCEPT_ENCODING") or "").lower()
    fp_hash = hashlib.md5(fp_str.encode("utf-8")).hexdigest()[:16]
    etag = f'"{fp_hash}{"-gz" if accepts_gz else ""}"'

    inm_raw = (request.META.get("HTTP_IF_NONE_MATCH") or "").strip()
    if inm_raw:
        inm_tags = [t.strip() for t in inm_raw.split(",") if t.strip()]
        if etag in inm_tags or f"W/{etag}" in inm_tags:
            resp = HttpResponse(status=HTTPStatus.NOT_MODIFIED)
            resp["ETag"] = etag
            resp["Cache-Control"] = "private, no-cache"
            resp["Vary"] = "Accept-Encoding"
            return resp

    if "test" not in sys.argv:
        cached_boot = _hot_cache_get("admin_bootstrap_bundle")
        if cached_boot and cached_boot[0] == fp_str and (time.monotonic() - cached_boot[2]) <= 15.0:
            payload = dict(cached_boot[1])
            payload["csrf_token"] = s["csrf_token"]
            resp = json_response(payload)
            resp["ETag"] = etag
            resp["Cache-Control"] = "private, no-cache"
            resp["Vary"] = "Accept-Encoding"
            return resp

    all_cfg = orm_get_all_settings({
        "membership_plans": DEFAULT_MEMBERSHIP_PLANS,
        "visit_fees": DEFAULT_VISIT_FEES,
        "diagnosis_config": DEFAULT_DIAGNOSIS_CONFIG,
        "commission_config": DEFAULT_COMMISSION_CONFIG,
    })
    plans = all_cfg.get("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    visit_fees = all_cfg.get("visit_fees", DEFAULT_VISIT_FEES)
    diag_config = all_cfg.get("diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
    g_cid = orm_get_google_client_id()
    wa_biz = orm_get_whatsapp_business_phone()

    raw_comm = all_cfg.get("commission_config", DEFAULT_COMMISSION_CONFIG)
    if not isinstance(raw_comm, dict):
        raw_comm = dict(DEFAULT_COMMISSION_CONFIG)
    try:
        c_rate = max(0.0, min(50.0, round(float(raw_comm.get("default_rate_pct", 0.0) or 0.0), 2)))
    except (TypeError, ValueError):
        c_rate = 0.0
    c_base = str(raw_comm.get("calculation_base") or "labor_and_parts").strip().lower()
    if c_base not in VALID_COMMISSION_BASES:
        c_base = "labor_and_parts"
    c_cycle = str(raw_comm.get("settlement_cycle") or "weekly").strip().lower()
    if c_cycle not in ("weekly", "biweekly", "monthly"):
        c_cycle = "weekly"
    comm_cfg = {
        "default_rate_pct": c_rate,
        "calculation_base": c_base,
        "settlement_cycle": c_cycle,
        "configured": bool(raw_comm.get("configured", False)),
    }

    fetched = orm_parallel_reads({
        "bookings": lambda: list(Booking.objects.order_by("-id").values()),
        "shops": lambda: list(PartnerShop.objects.order_by("id").values()),
        "users": lambda: [sanitize_user(u) for u in User.objects.order_by("-id").values()],
        "services": lambda: list(ServiceCatalog.objects.order_by("display_order", "id").values()),
        "pays": _admin_payments_list,
        "refs": _admin_refunds_list,
        "mem_subs": _admin_memsubs_list,
        "settlements": _admin_settlements_list,
        "complaints": _admin_complaints_list,
        "warranty_claims": _admin_wclaims_list,
        "vouchers": lambda: list(Voucher.objects.order_by("-id").values()),
        "ads": lambda: list(Ad.objects.order_by("-id").values()),
        "audits": lambda: list(AuditLog.objects.order_by("-id")[:50].values()),
        "blocked_phones": lambda: list(BlockedPhone.objects.order_by("-created_at").values()),
        "comm_paid": lambda: {
            row["shop_id"]: int(row["total_paid"] or 0)
            for row in WorkshopCommissionPayment.objects.values("shop_id").annotate(total_paid=Sum("amount"))
        },
        "recent_comm": lambda: list(
            WorkshopCommissionPayment.objects.order_by("-id")[:40].values(
                "id", "shop_id", "amount", "payment_method", "reference", "note", "recorded_by_admin_id", "created_at",
                shop_name=F("shop__shop_name"),
            )
        ),
        "media_count": lambda: MediaFile.objects.count(),
    })

    booking_rows = fetched["bookings"]
    shops_rows = fetched["shops"]
    shops_list = [sanitize_shop(r) for r in shops_rows]
    preloaded_shops = {int(sh["id"]): sh for sh in shops_list}
    users_list = fetched["users"]
    services_list = fetched["services"]
    pays = fetched["pays"]
    refs = fetched["refs"]
    mem_subs = fetched["mem_subs"]
    settlements = fetched["settlements"]
    complaints = fetched["complaints"]
    warranty_claims = fetched["warranty_claims"]
    vouchers = fetched["vouchers"]
    ads = fetched["ads"]
    audits = fetched["audits"]
    blocked_phones = fetched["blocked_phones"]
    comm_paid_by_shop = fetched["comm_paid"]
    recent_comm_payments = fetched["recent_comm"]
    media_count = fetched["media_count"]

    bookings_list = orm_serialize_bookings_batch(
        booking_rows,
        viewer_role="admin",
        include_details="summary",
        preloaded_shops=preloaded_shops,
        preloaded_payments=pays,
        preloaded_complaints=complaints,
        preloaded_wclaims=warranty_claims,
    )

    five_mins_ago = (dhaka_now() - timedelta(minutes=5)).isoformat(timespec="seconds")
    sos_watchdog = []
    jobs_by_shop = {}
    rej_counts_by_shop = {}
    paid_by_shop = {}
    sos_bookings = 0
    home_bookings = 0
    in_workshop_bookings = 0
    whatsapp_bookings = 0
    completed_cnt = 0
    cancelled_cnt = 0
    active_open_cnt = 0
    terminal_admin = ("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED")

    for b in booking_rows:
        sm = b["service_mode"]
        st = b["status"]
        if sm == "roadside":
            sos_bookings += 1
            if (
                not b["assigned_shop_id"]
                and st in ("REQUESTED", "SEARCHING_WORKSHOP")
                and (b["created_at"] or "") < five_mins_ago
            ):
                sos_watchdog.append({
                    "booking_code": b["booking_code"],
                    "customer_name": b["customer_name"],
                    "zone": b["zone"],
                    "created_at": b["created_at"],
                    "preferred_shop_id": b["preferred_shop_id"],
                })
        elif sm == "home":
            home_bookings += 1
        elif sm == "in_workshop":
            in_workshop_bookings += 1

        if b["booking_source"] in ("WHATSAPP", "WHATSAPP_ADMIN"):
            whatsapp_bookings += 1
        if st == "COMPLETED":
            completed_cnt += 1
        elif st in ("CANCELLED", "REJECTED"):
            cancelled_cnt += 1
        if st not in terminal_admin:
            active_open_cnt += 1

        ash = b["assigned_shop_id"]
        if ash:
            jobs_by_shop.setdefault(ash, []).append(b)
            if b["payment_status"] == "PAID":
                paid_by_shop.setdefault(ash, []).append(b)
        try:
            for rsid in json.loads(b.get("rejected_shop_ids_json") or "[]"):
                rej_counts_by_shop[rsid] = rej_counts_by_shop.get(rsid, 0) + 1
        except Exception:
            pass

    workshop_scorecards = []
    for sh in shops_rows:
        sid = sh["id"]
        sh_jobs = jobs_by_shop.get(sid, [])
        sh_comp = sum(1 for b in sh_jobs if b["status"] == "COMPLETED")
        sh_ratings = [int(b["rating_score"]) for b in sh_jobs if b["rating_score"] is not None]
        workshop_scorecards.append({
            "shop_id": sid,
            "shop_name": sh["shop_name"],
            "assigned_count": len(sh_jobs),
            "completed_count": sh_comp,
            "rejected_count": rej_counts_by_shop.get(sid, 0),
            "avg_rating": round(sum(sh_ratings) / len(sh_ratings), 1) if sh_ratings else 0.0,
            "review_count": len(sh_ratings),
            "completion_rate_pct": round((sh_comp / len(sh_jobs)) * 100) if sh_jobs else 100,
        })

    ledger = _compute_shop_ledger(shops_rows, comm_cfg, paid_by_shop, comm_paid_by_shop)
    quote_spike_bookings = [
        {
            "booking_code": jb["booking_code"],
            "customer_name": jb["customer_name"],
            "approved_total": jb["approved_total"],
            "proposed_total": jb["proposed_total"],
            "assigned_shop_id": jb["assigned_shop_id"],
        }
        for jb in bookings_list
        if jb.get("quote_spike_flag")
    ]

    analytics = {
        "total_customers": sum(1 for u in users_list if u.get("role") == "customer"),
        "total_workshops": len(shops_rows),
        "verified_workshops": sum(1 for sh in shops_rows if sh["verification_status"] == "VERIFIED"),
        "pending_workshops": sum(1 for sh in shops_rows if sh["verification_status"] != "VERIFIED"),
        "total_bookings": len(booking_rows),
        "sos_bookings": sos_bookings,
        "home_bookings": home_bookings,
        "in_workshop_bookings": in_workshop_bookings,
        "whatsapp_bookings": whatsapp_bookings,
        "completed": completed_cnt,
        "cancelled": cancelled_cnt,
        "active_open": active_open_cnt,
        "open_complaints": sum(1 for c in complaints if c["status"] in ("OPEN", "INVESTIGATING")),
        "open_warranty_claims": sum(1 for w in warranty_claims if w["status"] in ("SUBMITTED", "IN_REVIEW")),
        "pending_payments": sum(1 for p in pays if p["status"] == "PAYMENT_VERIFICATION_PENDING"),
        "verified_revenue": sum(int(p["amount"] or 0) for p in pays if p["status"] == "PAID"),
        "total_commission_owed": sum(int(l["commission_owed"]) for l in ledger),
        "total_commission_paid": sum(int(l["commission_paid"]) for l in ledger),
        "pending_settlements": sum(int(st["net_shop_payout"] or 0) for st in settlements if st["status"] == "PENDING"),
        "media_files_count": media_count,
        "db_engine": DB_ENGINE,
        "ephemeral_storage": IS_EPHEMERAL_ENV and not USE_POSTGRES,
        "whatsapp_business_phone": wa_biz,
        "email_status": get_email_provider_status(),
        "commission_config": comm_cfg,
        "audit_logs": audits,
        "sos_watchdog_count": len(sos_watchdog),
        "quote_spike_count": len(quote_spike_bookings),
    }
    base_payload = {
        "membership_plans": plans,
        "commission_config": comm_cfg,
        "analytics": analytics,
        "bookings": bookings_list,
        "shops": shops_list,
        "all_capabilities": ALL_WORKSHOP_CAPABILITIES,
        "users": users_list,
        "services": services_list,
        "visit_fees": visit_fees,
        "diagnosis_config": diag_config,
        "payments": pays,
        "refunds": refs,
        "membership_subscriptions": mem_subs,
        "google_client_id": g_cid,
        "whatsapp_business_phone": wa_biz,
        "settlements": settlements,
        "commission_ledger": ledger,
        "commission_payments": recent_comm_payments,
        "complaints": complaints,
        "warranty_claims": warranty_claims,
        "vouchers": vouchers,
        "ads": ads,
        "blocked_phones": blocked_phones,
        "sos_watchdog": sos_watchdog,
        "workshop_scorecards": workshop_scorecards,
        "quote_spike_bookings": quote_spike_bookings,
    }
    if "test" not in sys.argv:
        _hot_cache_set("admin_bootstrap_bundle", (fp_str, base_payload, time.monotonic()))
    payload = dict(base_payload)
    payload["csrf_token"] = s["csrf_token"]
    resp = json_response(payload)
    resp["ETag"] = etag
    resp["Cache-Control"] = "private, no-cache"
    resp["Vary"] = "Accept-Encoding"
    return resp


@require_GET
@rate_limit_api("api_get", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_export_csv_view(request):
    exp_type = (request.GET.get("type") or "bookings").strip().lower()
    buf = io.StringIO()
    writer = csv.writer(buf)
    if exp_type == "payments":
        writer.writerow(["ID", "Booking Code", "Invoice", "Method", "Transaction Ref", "Amount (BDT)", "Status", "Created At"])
        for r in Payment.objects.order_by("-id").values(
            "id", "invoice_number", "payment_method", "transaction_ref", "amount", "status", "created_at",
            booking_code=F("booking__booking_code"),
        ):
            writer.writerow([r["id"], r["booking_code"], r["invoice_number"], r["payment_method"], r["transaction_ref"], r["amount"], r["status"], r["created_at"]])
    elif exp_type == "settlements":
        writer.writerow(["ID", "Booking Code", "Workshop", "Gross (BDT)", "Commission (BDT)", "Net Payout (BDT)", "Status", "Settled At"])
        for r in WorkshopSettlement.objects.order_by("-id").values(
            "id", "gross_amount", "platform_commission", "net_shop_payout", "status", "settled_at",
            booking_code=F("booking__booking_code"),
            shop_name=F("shop__shop_name"),
        ):
            writer.writerow([r["id"], r["booking_code"], r["shop_name"], r["gross_amount"], r["platform_commission"], r["net_shop_payout"], r["status"], r["settled_at"]])
    else:
        writer.writerow(["Booking Code", "Customer", "Phone", "Zone", "Mode", "Vehicle Type", "Model", "Issue", "Status", "Payment Status", "Approved Total (BDT)", "Created At"])
        for r in Booking.objects.order_by("-id").values():
            tots = compute_booking_approved_totals(r)
            writer.writerow([r["booking_code"], r["customer_name"], r["customer_phone"], r["zone"], r["service_mode"], r["vehicle_type"], r["vehicle_model"], r["issue_category"], r["status"], r["payment_status"], tots["total"], r["created_at"]])

    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    resp = HttpResponse(csv_bytes, status=HTTPStatus.OK, content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="mech_{exp_type}_{dhaka_now().strftime("%Y%m%d")}.csv"'
    resp["Content-Length"] = str(len(csv_bytes))
    return resp


@require_GET
@rate_limit_api("api_get", 30, 300)
@role_required("admin", hide_as_not_found=True)
def admin_export_backup_json_view(request):
    """Download a sanitized JSON snapshot of core marketplace tables (no password hashes or secrets)."""
    secret_keys = {"smtp_pass", "brevo_api_key", "email_webhook_secret", "email_webhook_url"}
    payload = {
        "exported_at": now_iso(),
        "partner_shops": list(PartnerShop.objects.order_by("id").values()),
        "bookings": [
            {k: v for k, v in b.items() if k not in ("tracking_secret", "completion_code")}
            for b in Booking.objects.order_by("-id").values()[:5000]
        ],
        "payments": list(Payment.objects.order_by("-id").values()[:5000]),
        "workshop_settlements": list(WorkshopSettlement.objects.order_by("-id").values()[:5000]),
        "service_catalog": list(ServiceCatalog.objects.order_by("id").values()),
        "system_settings": [
            r for r in PlatformSetting.objects.order_by("key").values("key", "value_json", "updated_at")
            if str(r.get("key") or "").lower() not in secret_keys
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")
    resp = HttpResponse(raw, status=HTTPStatus.OK, content_type="application/json; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="mech_backup_{dhaka_now().strftime("%Y%m%d")}.json"'
    resp["Content-Length"] = str(len(raw))
    resp["Cache-Control"] = "no-store"
    return resp


@require_http_methods(["GET", "PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60, methods=["PATCH", "PUT"])
@role_required("admin", hide_as_not_found=True)
def admin_commission_settings_view(request):
    s = request.mech_session
    if request.method == "GET":
        return json_response({"commission_config": orm_get_commission_config()})

    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    cfg = orm_get_commission_config()
    if "default_rate_pct" in data and data["default_rate_pct"] not in (None, ""):
        try:
            rate_val = float(data["default_rate_pct"])
            if math.isnan(rate_val) or math.isinf(rate_val) or rate_val < 0 or rate_val > 50:
                raise ValueError()
            cfg["default_rate_pct"] = round(rate_val, 2)
        except Exception:
            return json_response({"error": "Commission percentage must be a number between 0 and 50."}, HTTPStatus.BAD_REQUEST)
    if "calculation_base" in data:
        base_val = str(data["calculation_base"] or "").strip().lower()
        if base_val not in VALID_COMMISSION_BASES:
            return json_response(
                {"error": f"Invalid calculation_base. Choose one of: {', '.join(sorted(VALID_COMMISSION_BASES))}."},
                HTTPStatus.BAD_REQUEST,
            )
        cfg["calculation_base"] = base_val
    if "settlement_cycle" in data:
        cyc = str(data["settlement_cycle"] or "").strip().lower()
        if cyc not in ("weekly", "biweekly", "monthly"):
            return json_response({"error": "Settlement cycle must be weekly, biweekly, or monthly."}, HTTPStatus.BAD_REQUEST)
        cfg["settlement_cycle"] = cyc
    cfg["configured"] = True
    orm_set_setting("commission_config", cfg)
    orm_log_audit(s.get("user_id"), "admin", s["username"], "COMMISSION_CONFIG_UPDATED", "settings", "commission_config", json.dumps(cfg))
    return json_response({"commission_config": cfg})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_commission_ledger_view(request):
    comm_cfg = orm_get_commission_config()
    fetched = orm_parallel_reads({
        "shops": lambda: list(PartnerShop.objects.order_by("id").values()),
        "comm_paid": lambda: {
            row["shop_id"]: int(row["total_paid"] or 0)
            for row in WorkshopCommissionPayment.objects.values("shop_id").annotate(total_paid=Sum("amount"))
        },
        "paid_bookings": lambda: list(Booking.objects.filter(payment_status="PAID", assigned_shop_id__isnull=False).values()),
        "recent_payments": lambda: list(
            WorkshopCommissionPayment.objects.order_by("-id")[:40].values(
                "id", "shop_id", "amount", "payment_method", "reference", "note", "recorded_by_admin_id", "created_at",
                shop_name=F("shop__shop_name"),
            )
        ),
    })
    paid_by_shop = {}
    for pb in fetched["paid_bookings"]:
        paid_by_shop.setdefault(pb["assigned_shop_id"], []).append(pb)
    ledger = _compute_shop_ledger(fetched["shops"], comm_cfg, paid_by_shop, fetched["comm_paid"])
    return json_response({"commission_config": comm_cfg, "ledger": ledger, "commission_payments": fetched["recent_payments"]})


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def admin_analytics_view(request):
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM bookings),
              (SELECT MAX(updated_at) FROM bookings),
              (SELECT COUNT(*) FROM payments),
              (SELECT COALESCE(SUM(amount), 0) FROM payments),
              (SELECT COUNT(*) FROM partner_shops),
              (SELECT COUNT(*) FROM workshop_settlements),
              (SELECT COALESCE(SUM(net_shop_payout), 0) FROM workshop_settlements WHERE status = 'PENDING'),
              (SELECT COUNT(*) FROM complaints),
              (SELECT MAX(id) FROM audit_logs)
            """
        )
        fp_row = cur.fetchone()
    fp_str = json.dumps([fp_row, _hot_cache_epoch()], default=str)
    cached = _hot_cache_get("admin_analytics_bundle")
    if cached and cached[0] == fp_str and (time.monotonic() - cached[2]) <= 15.0:
        return json_response(cached[1])

    res = orm_parallel_reads({
        "b_agg": lambda: Booking.objects.aggregate(
            total_bookings=Count("id"),
            whatsapp_bookings=Count("id", filter=Q(booking_source__in=("WHATSAPP", "WHATSAPP_ADMIN"))),
            completed=Count("id", filter=Q(status="COMPLETED")),
            active_open=Count("id", filter=~Q(status__in=("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"))),
        ),
        "p_agg": lambda: Payment.objects.aggregate(
            pending_payments=Count("id", filter=Q(status="PAYMENT_VERIFICATION_PENDING")),
            verified_revenue=Sum("amount", filter=Q(status="PAID")),
        ),
        "open_complaints": lambda: Complaint.objects.filter(status__in=("OPEN", "INVESTIGATING")).count(),
        "pending_settlements": lambda: int(WorkshopSettlement.objects.filter(status="PENDING").aggregate(s=Sum("net_shop_payout"))["s"] or 0),
        "audits": lambda: list(AuditLog.objects.order_by("-id")[:50].values()),
    })
    b_agg = res["b_agg"]
    p_agg = res["p_agg"]
    payload = {
        "total_bookings": int(b_agg["total_bookings"] or 0),
        "whatsapp_bookings": int(b_agg["whatsapp_bookings"] or 0),
        "completed": int(b_agg["completed"] or 0),
        "active_open": int(b_agg["active_open"] or 0),
        "open_complaints": res["open_complaints"],
        "pending_payments": int(p_agg["pending_payments"] or 0),
        "verified_revenue": int(p_agg["verified_revenue"] or 0),
        "pending_settlements": res["pending_settlements"],
        "db_engine": DB_ENGINE,
        "ephemeral_storage": IS_EPHEMERAL_ENV and not USE_POSTGRES,
        "whatsapp_business_phone": orm_get_whatsapp_business_phone(),
        "audit_logs": res["audits"],
    }
    _hot_cache_set("admin_analytics_bundle", (fp_str, payload, time.monotonic()))
    return json_response(payload)


@require_GET
@rate_limit_api("api_get", 30, 60)
@role_required("admin", hide_as_not_found=True)
def admin_backup_view(request):
    zip_bytes = build_backup_zip_bytes()
    fname = f"mech_backup_{dhaka_now().strftime('%Y%m%d_%H%M%S')}.zip"
    resp = HttpResponse(zip_bytes, status=HTTPStatus.OK, content_type="application/zip")
    resp["Content-Disposition"] = f'attachment; filename="{fname}"'
    resp["Content-Length"] = str(len(zip_bytes))
    return resp


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_booking_bill_correction_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    reason = str(data.get("reason", "")).strip()
    if len(reason) < 4:
        return json_response({"error": "Audit reason is mandatory for Admin bill corrections."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = Booking.objects.filter(booking_code__iexact=norm_code).values().first()
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        try:
            orm_create_quotation_version(
                b,
                actor_user_id=s.get("user_id"),
                actor_role="admin",
                actor_name=s["username"],
                parts_cost=data.get("parts_cost", b["parts_cost"]),
                labor_cost=data.get("labor_cost", b["labor_cost"]),
                inspection_charge=data.get("inspection_charge", b["inspection_charge"]),
                other_charges=data.get("other_charges", b["other_charges"]),
                additional_visit_fee=data.get("additional_visit_fee", b["additional_visit_fee"]),
                diagnosis_fee=data.get("diagnosis_fee", b["diagnosis_fee"]),
                reason=reason,
                is_admin_correction=True,
            )
            if "platform_commission" in data and data["platform_commission"] not in (None, ""):
                comm_val = parse_bdt_amount(data["platform_commission"], "Platform commission", max_val=500_000)
                Booking.objects.filter(id=b["id"]).update(platform_commission=comm_val)
        except ValueError as e:
            transaction.set_rollback(True)
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        row = Booking.objects.filter(id=b["id"]).values().first()
    return json_response({"booking": orm_serialize_booking(row, viewer_role="admin")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_booking_reset_otp_view(request, code):
    s = request.mech_session
    norm_code = str(code).upper()
    new_otp = f"{random.randint(1000, 9999)}"
    with transaction.atomic():
        b = Booking.objects.filter(booking_code__iexact=norm_code).values("id", "repair_status").first()
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if b["repair_status"] == "REPAIR_COMPLETED":
            return json_response({"error": "Repair is already completed; cannot re-enable completion OTP."}, HTTPStatus.BAD_REQUEST)
        Booking.objects.filter(id=b["id"]).update(completion_code=new_otp, otp_attempts=0, otp_used=0, updated_at=now_iso())
        orm_log_audit(s.get("user_id"), "admin", s["username"], "OTP_RESET", "booking", norm_code, "Reset locked OTP attempts")
    return json_response({"ok": True})


@require_POST
@rate_limit_api("api_post", 60, 60)
@role_required("admin", hide_as_not_found=True)
def admin_test_email_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    to_addr, em_err = validate_email_addr(data.get("email", ""))
    if em_err or not to_addr:
        return json_response({"error": em_err or "Please enter a valid recipient email address."}, HTTPStatus.BAD_REQUEST)
    ok, info = _send_email_sync(
        to_addr,
        "MECH Email System Test — Connected!",
        "Your MECH Bangladesh zero-cost email receipt & OTP system is working properly.",
        "<div style='font-family:Arial,sans-serif;padding:20px;'><h2 style='color:#181e24;'>MECH Email Connected!</h2><p>Automated payment receipts and 6-digit Email OTPs are active.</p></div>",
    )
    if not ok:
        return json_response({"error": info}, HTTPStatus.BAD_REQUEST)
    return json_response({"ok": True, "message": f"Test email sent to {to_addr} ({info})."})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_whatsapp_booking_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    customer_name, name_err = validate_person_name(data.get("customer_name", ""), "Customer name")
    if name_err:
        return json_response({"error": name_err}, HTTPStatus.BAD_REQUEST)
    customer_phone, ph_err = validate_bd_phone(data.get("customer_phone", ""))
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    if orm_is_phone_blocked(customer_phone):
        return json_response({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)

    zone = str(data.get("zone", "bashundhara")).strip().lower()
    service_mode = str(data.get("service_mode", "home")).strip().lower()
    vehicle_type = str(data.get("vehicle_type", "car")).strip().lower()
    vehicle_model = str(data.get("vehicle_model", "")).strip()[:120]
    vehicle_plate = str(data.get("vehicle_plate", "")).strip()[:40]
    address_text = str(data.get("address_text", "")).strip()[:300]
    issue_category = str(data.get("issue_category", "")).strip()[:160] or "WhatsApp Mechanic Request"
    issue_notes = str(data.get("issue_notes", "")).strip()[:600]
    assigned_shop_id = data.get("assigned_shop_id")

    if len(address_text) < 4:
        return json_response({"error": "Please enter customer address (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
    if zone not in VALID_ZONES:
        zone = "bashundhara"
    if service_mode not in VALID_MODES:
        service_mode = "home"
    if vehicle_type not in VALID_VEHICLES:
        vehicle_type = "car"

    with transaction.atomic():
        uid = orm_find_or_create_whatsapp_customer(customer_name, customer_phone, zone=zone, address_text=address_text)
        diag_pricing = orm_get_diagnosis_pricing(vehicle_type, service_mode, zone)
        visit_fee = diag_pricing["visit_fee"]
        diagnosis_fee = diag_pricing["diagnosis_fee"]
        booking_code = orm_generate_booking_code()
        invoice_number = f"INV-{booking_code}"
        tracking_secret = secrets.token_hex(12)
        completion_code = f"{random.randint(1000, 9999)}"
        t = now_iso()
        z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
        shop_id_int = int(assigned_shop_id) if assigned_shop_id not in (None, "", 0, "0") else None
        init_status = "ACCEPTED" if shop_id_int else "SEARCHING_WORKSHOP"
        init_repair = "ACCEPTED" if shop_id_int else "NOT_STARTED"

        b_obj = Booking.objects.create(
            user_id=uid,
            service_id="",
            booking_type="diagnosis",
            booking_code=booking_code,
            tracking_secret=tracking_secret,
            completion_code=completion_code,
            otp_used=0,
            customer_name=customer_name,
            customer_phone=customer_phone,
            zone=zone,
            service_mode=service_mode,
            vehicle_type=vehicle_type,
            vehicle_model=vehicle_model,
            vehicle_plate=vehicle_plate,
            issue_category=issue_category,
            issue_notes=issue_notes,
            address_text=address_text,
            lat=z_lat,
            lng=z_lng,
            scheduled_slot="Within 45–60 Mins",
            current_quote_version=1,
            visit_fee=visit_fee,
            diagnosis_fee=diagnosis_fee,
            additional_visit_fee=0,
            service_issue_price=0,
            labor_cost=0,
            quote_note="Logged from WhatsApp chat by Admin",
            quote_status="ESTIMATE",
            repair_status=init_repair,
            bill_condition_accepted=1,
            escalated_to_shop=1 if service_mode == "in_workshop" else 0,
            payment_method="Cash",
            payment_status="PAYMENT_PENDING",
            assigned_shop_id=shop_id_int,
            accepted_at=t if shop_id_int else "",
            invoice_number=invoice_number,
            warranty_days=3,
            status=init_status,
            booking_source="WHATSAPP_ADMIN",
            whatsapp_phone=customer_phone,
            created_at=t,
            updated_at=t,
        )
        BookingIssue.objects.create(
            booking_id=b_obj.id,
            problem_id="whatsapp-admin",
            problem_name_snapshot=issue_category,
            problem_name_bn_snapshot="",
            customer_description=issue_notes,
            estimated_price_snapshot=0,
            created_at=t,
        )
        QuotationVersion.objects.create(
            booking_id=b_obj.id,
            version_num=1,
            previous_total=0,
            visit_fee=visit_fee,
            diagnosis_fee=diagnosis_fee,
            additional_visit_fee=0,
            parts_cost=0,
            labor_cost=0,
            inspection_charge=0,
            other_charges=0,
            membership_discount=0,
            voucher_discount=0,
            new_total=visit_fee + diagnosis_fee,
            reason="WhatsApp Admin Intake",
            status="ESTIMATE",
            created_by_user_id=s.get("user_id"),
            created_by_role="admin",
            created_by_name=s["username"],
            created_at=t,
        )
        orm_record_status_change(b_obj.id, "", init_status, s.get("user_id"), "admin", s["username"], "Logged from WhatsApp chat into customer account")
        orm_log_audit(s.get("user_id"), "admin", s["username"], "ADMIN_WHATSAPP_BOOKING", "booking", booking_code, f"Customer={customer_phone} LinkedUID={uid}")
        b_row = Booking.objects.filter(id=b_obj.id).values().first()

    wa_reply = (
        f"Assalamu Alaikum {customer_name}! Your MECH booking is confirmed.\n"
        f"Booking Code: {booking_code}\n"
        f"Completion OTP (share only after repair is done): {completion_code}\n"
        f"You can view your full service history anytime at MECH using your phone number {customer_phone}."
    )
    return json_response(
        {
            "booking": orm_serialize_booking(b_row, viewer_role="admin"),
            "whatsapp_reply_url": build_whatsapp_url(customer_phone, wa_reply),
        },
        HTTPStatus.CREATED,
    )


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_workshop_commission_payment_view(request, shop_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    try:
        amount = parse_bdt_amount(data.get("amount", 0), "Commission payment amount", max_val=5_000_000, allow_zero=False)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    pm = str(data.get("payment_method", "bKash")).strip()[:40] or "bKash"
    ref = str(data.get("reference", "")).strip()[:100]
    note = str(data.get("note", "")).strip()[:250]

    with transaction.atomic():
        if not PartnerShop.objects.filter(id=shop_id).exists():
            return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
        wcp = WorkshopCommissionPayment.objects.create(
            shop_id=shop_id,
            amount=amount,
            payment_method=pm,
            reference=ref,
            note=note,
            recorded_by_admin_id=s.get("user_id"),
            created_at=now_iso(),
        )
        orm_log_audit(s.get("user_id"), "admin", s["username"], "WORKSHOP_COMMISSION_PAID", "shop", shop_id, f"৳{amount} via {pm} ref={ref}")
        _hot_cache_clear()
        fresh = WorkshopCommissionPayment.objects.filter(id=wcp.id).values().first()
    return json_response({"payment": fresh}, HTTPStatus.CREATED)


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_blocked_phones_create_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_ph, ph_err = validate_bd_phone(data.get("phone", ""))
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    reason = str(data.get("reason", "Repeated no-show / prank booking")).strip()[:200]
    BlockedPhone.objects.update_or_create(
        phone=norm_ph,
        defaults={
            "reason": reason,
            "blocked_by_admin_id": s.get("user_id"),
            "created_at": now_iso(),
        },
    )
    orm_log_audit(s.get("user_id"), "admin", s["username"], "PHONE_BLOCKED", "blocked_phone", norm_ph, reason)
    return json_response({"blocked_phones": list(BlockedPhone.objects.order_by("-created_at").values())}, HTTPStatus.CREATED)


@require_http_methods(["DELETE"])
@rate_limit_api("api_delete", 60, 60)
@role_required("admin", hide_as_not_found=True)
def admin_blocked_phone_delete_view(request, phone):
    BlockedPhone.objects.filter(phone=str(phone).strip()).delete()
    _hot_cache_clear()
    return json_response({"deleted": True})


@require_POST
@rate_limit_api("api_post", 60, 60)
@role_required("admin", hide_as_not_found=True)
def admin_user_reset_code_view(request, uid):
    s = request.mech_session
    with transaction.atomic():
        u = User.objects.filter(id=uid).values("id", "phone").first()
        if not u:
            return json_response({"error": "User not found."}, HTTPStatus.NOT_FOUND)
        norm_phone, ph_err = validate_bd_phone(u["phone"])
        if ph_err:
            return json_response({"error": "This user does not have a valid Bangladesh mobile number on file."}, HTTPStatus.BAD_REQUEST)
        code_6 = f"{secrets.randbelow(900000) + 100000}"
        t = now_iso()
        exp = (dhaka_now() + timedelta(minutes=15)).isoformat(timespec="seconds")
        PasswordResetCode.objects.filter(user_id=uid, used=0).update(used=1)
        PasswordResetCode.objects.create(
            user_id=uid,
            phone=norm_phone,
            code_hash=hash_password(code_6),
            expires_at=exp,
            used=0,
            issued_by_admin_id=s.get("user_id"),
            created_at=t,
        )
        orm_log_audit(s.get("user_id"), "admin", s["username"], "PASSWORD_RESET_CODE_ISSUED", "user", uid, f"Issued 15-min reset code for {norm_phone}")

    wa_msg = (
        f"MECH Password Reset Code: {code_6}\n"
        f"Valid for 15 minutes. Open MECH Sign In -> Forgot Password, enter your phone ({norm_phone}) and this code to set a new password."
    )
    return json_response(
        {
            "user_id": uid,
            "phone": norm_phone,
            "reset_code": code_6,
            "expires_at": exp,
            "whatsapp_url": build_whatsapp_url(norm_phone, wa_msg),
        },
        HTTPStatus.CREATED,
    )


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_settings_visit_fees_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    fees = orm_get_setting("visit_fees", DEFAULT_VISIT_FEES)
    try:
        for m in VALID_MODES:
            if m in data and isinstance(data[m], dict):
                fees.setdefault(m, {})
                for v in VALID_VEHICLES:
                    if v in data[m]:
                        fees[m][v] = parse_bdt_amount(data[m][v], f"Visit fee ({m}/{v})", max_val=50_000)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    orm_set_setting("visit_fees", fees)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "VISIT_FEES_UPDATED", "settings", "visit_fees", json.dumps(fees))
    return json_response({"visit_fees": fees})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_settings_diagnosis_pricing_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    cfg = orm_get_setting("diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
    try:
        for v in VALID_VEHICLES:
            if v in data and isinstance(data[v], dict):
                cfg.setdefault(v, {})
                for m in VALID_MODES:
                    if m in data[v] and isinstance(data[v][m], dict):
                        blk = cfg[v].setdefault(m, dict(DEFAULT_DIAGNOSIS_CONFIG[v][m]))
                        src = data[v][m]
                        if "visit_fee" in src:
                            blk["visit_fee"] = 0 if m == "in_workshop" else parse_bdt_amount(src["visit_fee"], f"Visit fee ({v}/{m})", max_val=50_000)
                        if "diagnosis_fee" in src:
                            blk["diagnosis_fee"] = parse_bdt_amount(src["diagnosis_fee"], f"Diagnosis fee ({v}/{m})", max_val=50_000)
                        if "included_minutes" in src:
                            blk["included_minutes"] = parse_positive_qty(src["included_minutes"], f"Included minutes ({v}/{m})", max_qty=240)
                        if "inspection_scope" in src and str(src["inspection_scope"]).strip():
                            blk["inspection_scope"] = str(src["inspection_scope"]).strip()[:300]
        if "zone_adjustments" in data and isinstance(data["zone_adjustments"], dict):
            cfg.setdefault("zone_adjustments", {})
            for z in VALID_ZONES:
                if z in data["zone_adjustments"]:
                    cfg["zone_adjustments"][z] = parse_bdt_amount(data["zone_adjustments"][z], f"Zone adjustment ({z})", max_val=10_000)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    orm_set_setting("diagnosis_config", cfg)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "DIAGNOSIS_PRICING_UPDATED", "settings", "diagnosis_config", "Updated diagnosis fees & scopes")
    return json_response({"diagnosis_config": cfg})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_settings_membership_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    plans = orm_get_setting("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    try:
        for pid in ("free", "silver", "gold", "platinum"):
            if pid in data and isinstance(data[pid], dict):
                plans.setdefault(pid, {})
                for k in ("price", "discount_pct", "free_visits", "warranty_days"):
                    if k in data[pid]:
                        max_lim = 100 if k == "discount_pct" else 100_000
                        plans[pid][k] = parse_bdt_amount(data[pid][k], f"{pid} {k}", max_val=max_lim)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    orm_set_setting("membership_plans", plans)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "MEMBERSHIP_UPDATED", "settings", "membership_plans", json.dumps(plans))
    return json_response({"membership_plans": plans})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_settings_google_auth_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    g_cid = str(data.get("google_client_id", "")).strip()[:200]
    orm_set_setting("google_client_id", g_cid)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "GOOGLE_AUTH_UPDATED", "settings", "google_client_id", "Updated Google Client ID" if g_cid else "Cleared Google Client ID")
    return json_response({"google_client_id": g_cid})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_settings_whatsapp_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    raw_wa = str(data.get("whatsapp_business_phone", "")).strip()
    wa_phone, wa_err = validate_bd_phone(raw_wa)
    if wa_err:
        return json_response({"error": wa_err}, HTTPStatus.BAD_REQUEST)
    orm_set_setting("whatsapp_business_phone", wa_phone)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "WHATSAPP_NUMBER_UPDATED", "settings", "whatsapp_business_phone", wa_phone)
    return json_response({"whatsapp_business_phone": wa_phone})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_workshop_commission_update_view(request, shop_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    sh = PartnerShop.objects.filter(id=shop_id).values().first()
    if not sh:
        return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
    updates = {}
    if "commission_rate_override" in data:
        raw_ov = data["commission_rate_override"]
        if raw_ov in (None, ""):
            updates["commission_rate_override"] = None
        else:
            try:
                ov_val = float(raw_ov)
                if math.isnan(ov_val) or math.isinf(ov_val) or ov_val < 0 or ov_val > 50:
                    raise ValueError()
                updates["commission_rate_override"] = round(ov_val, 2)
                updates["commission_rate_pct"] = int(round(ov_val))
            except Exception:
                return json_response(
                    {"error": "Commission override must be between 0 and 50% (or empty to use platform default)."},
                    HTTPStatus.BAD_REQUEST,
                )
    elif "commission_rate_pct" in data:
        try:
            val = parse_bdt_amount(data["commission_rate_pct"], "Commission rate %", max_val=50)
            updates["commission_rate_pct"] = val
            updates["commission_rate_override"] = float(val)
        except ValueError as e:
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    if "commission_paused" in data:
        updates["commission_paused"] = 1 if data["commission_paused"] else 0
    if not updates:
        return json_response({"error": "No commission updates provided."}, HTTPStatus.BAD_REQUEST)

    PartnerShop.objects.filter(id=shop_id).update(**updates)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "WORKSHOP_COMMISSION_UPDATED", "shop", shop_id, json.dumps(updates))
    fresh = PartnerShop.objects.filter(id=shop_id).values().first()
    return json_response({"shop": sanitize_shop(fresh)})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_memsub_verify_view(request, ms_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    new_st = str(data.get("status", "")).strip().upper()
    note = str(data.get("admin_note", "")).strip()[:200]
    if new_st not in ("VERIFIED", "REJECTED"):
        return json_response({"error": "Status must be VERIFIED or REJECTED."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        ms = MembershipSubscription.objects.filter(id=ms_id).values().first()
        if not ms:
            return json_response({"error": "Subscription request not found."}, HTTPStatus.NOT_FOUND)
        t = now_iso()
        MembershipSubscription.objects.filter(id=ms_id).update(
            status=new_st,
            admin_note=note,
            reviewed_by_admin_id=s.get("user_id"),
            reviewed_at=t,
        )
        if new_st == "VERIFIED":
            exp = (dhaka_now() + timedelta(days=30)).isoformat(timespec="seconds")
            User.objects.filter(id=ms["user_id"]).update(
                membership_plan=ms["plan_id"],
                membership_since=t,
                membership_expires_at=exp,
            )
        orm_log_audit(s.get("user_id"), "admin", s["username"], f"MEMBERSHIP_SUB_{new_st}", "membership_subscription", ms_id, f"plan={ms['plan_id']} {note}".strip())
        fresh = MembershipSubscription.objects.filter(id=ms_id).values().first()
    return json_response({"subscription": fresh})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_review_moderate_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    pub = 1 if data.get("is_review_public", True) else 0
    Booking.objects.filter(booking_code__iexact=norm_code).update(is_review_public=pub)
    _hot_cache_clear()
    orm_log_audit(s.get("user_id"), "admin", s["username"], "REVIEW_VISIBILITY_CHANGED", "booking", norm_code, f"public={pub}")
    return json_response({"ok": True})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_user_role_view(request, uid):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    new_role = str(data.get("role", "")).strip().lower()
    zone = str(data.get("zone", "bashundhara")).strip().lower()
    mem_plan = str(data.get("membership_plan", "")).strip().lower()
    is_susp = data.get("is_suspended")
    if new_role and new_role not in VALID_ROLES:
        return json_response({"error": "Invalid role. Allowed roles: customer, workshop, admin."}, HTTPStatus.BAD_REQUEST)

    should_invalidate = False
    updated_user = None
    with transaction.atomic():
        u = User.objects.filter(id=uid).values().first()
        if not u:
            return json_response({"error": "User not found."}, HTTPStatus.NOT_FOUND)
        eff_role = new_role or u["role"]
        shop_id_val = u["shop_id"]
        if eff_role == "workshop" and not shop_id_val:
            eff_z = normalize_area_value(zone, default="bashundhara")
            z_lat, z_lng = lookup_area_coords(eff_z) or (23.8191, 90.4368)
            sh_obj = PartnerShop.objects.create(
                shop_name=f"{u['name']} Workshop",
                owner_name=u["name"],
                phone=u["phone"],
                zone=eff_z,
                address="Partner Location",
                supports_car=1,
                supports_bike=1,
                is_available=1,
                is_online=0,
                is_suspended=0,
                verification_status="UNVERIFIED",
                payout_account="bKash / Bank",
                lat=z_lat,
                lng=z_lng,
                created_at=now_iso(),
            )
            shop_id_val = sh_obj.id

        User.objects.filter(id=uid).update(
            role=eff_role,
            shop_id=shop_id_val,
            **({"is_suspended": 1 if is_susp else 0} if is_susp is not None else {}),
        )
        if mem_plan in ("free", "silver", "gold", "platinum") and mem_plan != (u["membership_plan"] or "free"):
            exp = (dhaka_now() + timedelta(days=30)).isoformat(timespec="seconds") if mem_plan != "free" else ""
            User.objects.filter(id=uid).update(
                membership_plan=mem_plan,
                membership_since=now_iso(),
                membership_expires_at=exp,
            )
        orm_log_audit(s.get("user_id"), "admin", s["username"], "USER_UPDATED", "user", uid, f"{u['username']} -> role={eff_role}")
        updated_user = sanitize_user(User.objects.filter(id=uid).values().first())
        should_invalidate = bool(is_susp) or (eff_role != u["role"])

    if should_invalidate:
        invalidate_user_sessions(uid)
    return json_response({"user": updated_user})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_shop_pricing_permission_view(request, shop_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    allow_cp = 1 if data.get("allow_custom_pricing") else 0
    with transaction.atomic():
        if not PartnerShop.objects.filter(id=shop_id).exists():
            return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
        PartnerShop.objects.filter(id=shop_id).update(allow_custom_pricing=allow_cp)
        _hot_cache_clear()
        orm_create_notification(
            role="workshop",
            shop_id=shop_id,
            booking_code="ADMIN",
            category="pricing",
            title="Custom Pricing Permission " + ("Granted" if allow_cp else "Revoked"),
            message=(
                "You can now set per-problem custom BDT prices in Services & Pricing."
                if allow_cp
                else "Problem pricing reverted to standard MECH catalogue pricing."
            ),
        )
        orm_log_audit(s.get("user_id"), "admin", s["username"], "SHOP_CUSTOM_PRICING_PERM", "partner_shop", shop_id, f"allow_custom_pricing={allow_cp}")
        fresh = PartnerShop.objects.filter(id=shop_id).values().first()
    return json_response({"shop": sanitize_shop(fresh)})


@require_http_methods(["PATCH", "PUT"])
@rate_limit_api("api_post", 120, 60)
@role_required("admin", hide_as_not_found=True)
def admin_shop_verify_view(request, shop_id):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    vstat = str(data.get("verification_status", "")).strip().upper()
    doc_note = str(data.get("verification_doc_note", "")).strip()[:250]
    susp = data.get("is_suspended")
    raw_caps = data.get("capabilities")

    with transaction.atomic():
        sh = PartnerShop.objects.filter(id=shop_id).values().first()
        if not sh:
            return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
        updates = {}
        if vstat in ("UNVERIFIED", "PENDING_REVIEW", "VERIFIED", "REJECTED"):
            updates["verification_status"] = vstat
            updates["verification_doc_note"] = doc_note or sh["verification_doc_note"]
        if susp is not None:
            updates["is_suspended"] = 1 if susp else 0
            if susp:
                updates["is_online"] = 0
        if isinstance(raw_caps, list):
            clean_caps = [c for c in raw_caps if c in ALL_WORKSHOP_CAPABILITIES]
            updates["capabilities_json"] = json.dumps(clean_caps)
        for bcol in ("supports_car", "supports_bike", "supports_sos", "supports_home", "supports_in_workshop"):
            if bcol in data:
                updates[bcol] = 1 if data[bcol] else 0
        if "zone" in data and normalize_area_value(data["zone"]):
            zn = normalize_area_value(data["zone"])
            z_lat, z_lng = lookup_area_coords(zn) or (23.8191, 90.4368)
            updates["zone"] = zn
            updates["lat"] = z_lat
            updates["lng"] = z_lng
        if updates:
            PartnerShop.objects.filter(id=shop_id).update(**updates)
        _hot_cache_clear()
        orm_log_audit(s.get("user_id"), "admin", s["username"], "SHOP_UPDATED", "partner_shop", shop_id, f"status={vstat or sh['verification_status']}")
        fresh = PartnerShop.objects.filter(id=shop_id).values().first()
    return json_response({"shop": sanitize_shop(fresh)})
