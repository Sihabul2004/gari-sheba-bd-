"""Plain Django ORM Views for Customer Portal, Notifications & Vouchers (Group 2 of Phase 3)."""
import json
import re
import time
from http import HTTPStatus

from django.db import transaction
from django.db.models import Q
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.billing import orm_get_user_membership_summary, orm_validate_voucher
from core.db import (
    DEFAULT_MEMBERSHIP_PLANS,
    normalize_phone,
    now_iso,
    parse_bdt_amount,
    validate_bd_phone,
)
from core.http import (
    get_session,
    json_response,
    parse_json_object_body,
    rate_limit_api,
    role_required,
)
from core.models import (
    Booking,
    MembershipSubscription,
    Notification,
    User,
    VehicleProfile,
)
from core.services import (
    VALID_VEHICLES,
    VALID_ZONES,
    _hot_cache_clear,
    normalize_area_value,
    orm_get_setting,
    orm_log_audit,
    orm_verify_and_consume_email_otp,
    sanitize_user,
    save_photo_data_url,
    validate_email_addr,
    validate_person_name,
)
from core.vehicle_specs import lookup_best_vehicle_spec


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("customer", "workshop", "admin")
def notifications_view(request):
    sess = request.mech_session
    role = sess["role"]
    if role == "workshop":
        qs = Notification.objects.filter(
            Q(shop_id=sess.get("shop_id")) | Q(user_id=sess.get("user_id"), role="workshop")
        ).order_by("-id")[:40]
    elif role == "admin":
        qs = Notification.objects.filter(role="admin").order_by("-id")[:50]
    else:
        qs = Notification.objects.filter(user_id=sess.get("user_id"), role="customer").order_by("-id")[:40]

    notifs = list(qs.values())
    unread = sum(1 for n in notifs if not n["is_read"])
    return json_response({"notifications": notifs, "unread_count": unread})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("customer", "workshop", "admin")
def notifications_read_view(request):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    nid = data.get("id")
    role = sess["role"]
    if nid not in (None, ""):
        try:
            nid_int = int(nid)
        except Exception:
            return json_response({"error": "Invalid notification id."}, HTTPStatus.BAD_REQUEST)
        if role == "workshop":
            Notification.objects.filter(
                Q(shop_id=sess.get("shop_id")) | Q(user_id=sess.get("user_id")),
                id=nid_int,
            ).update(is_read=1)
        elif role == "admin":
            Notification.objects.filter(id=nid_int, role="admin").update(is_read=1)
        else:
            Notification.objects.filter(id=nid_int, user_id=sess.get("user_id")).update(is_read=1)
    else:
        if role == "workshop":
            Notification.objects.filter(
                Q(shop_id=sess.get("shop_id")) | Q(user_id=sess.get("user_id"), role="workshop")
            ).update(is_read=1)
        elif role == "admin":
            Notification.objects.filter(role="admin").update(is_read=1)
        else:
            Notification.objects.filter(user_id=sess.get("user_id"), role="customer").update(is_read=1)
    return json_response({"ok": True})


@require_http_methods(["PATCH"])
@rate_limit_api("api_patch", 120, 60)
@role_required("customer")
def customer_profile_view(request):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    name, name_err = validate_person_name(data.get("name", ""))
    if name_err:
        return json_response({"error": name_err}, HTTPStatus.BAD_REQUEST)
    norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    email, em_err = validate_email_addr(data.get("email", ""))
    if em_err:
        return json_response({"error": em_err}, HTTPStatus.BAD_REQUEST)

    def_zone = str(data.get("default_zone", "bashundhara")).strip().lower()
    def_addr = str(data.get("default_address", "")).strip()[:250]
    def_land = str(data.get("default_landmark", "")).strip()[:150]
    saved_addrs = data.get("saved_addresses") if isinstance(data.get("saved_addresses"), list) else None

    with transaction.atomic():
        u_cur = User.objects.filter(id=sess["user_id"]).values().first()
        if not u_cur:
            return json_response({"error": "Account not found."}, HTTPStatus.NOT_FOUND)

        if email and User.objects.filter(email__iexact=email).exclude(id=sess["user_id"]).exclude(email="").exists():
            return json_response({"error": "Email is already linked to another account."}, HTTPStatus.CONFLICT)

        cur_email = (u_cur["email"] or "").strip().lower()
        email_verified_val = int(u_cur["email_verified"] or 0)
        if email != cur_email:
            if email:
                raw_em_otp = re.sub(r"\s+", "", str(data.get("otp_code") or data.get("email_otp_code") or "").strip())
                if not re.match(r"^\d{6}$", raw_em_otp):
                    return json_response(
                        {"error": "A 6-digit email verification OTP is required to change your email address."},
                        HTTPStatus.BAD_REQUEST,
                    )
                ok_otp, otp_err = orm_verify_and_consume_email_otp(email, raw_em_otp, ("email_change", "verify"))
                if not ok_otp:
                    return json_response({"error": otp_err}, HTTPStatus.BAD_REQUEST)
                email_verified_val = 1
            else:
                email_verified_val = 0

        cur_phone = normalize_phone(u_cur["phone"] or "")
        phone_verified_val = int(u_cur.get("phone_verified") or 0)
        if normalize_phone(norm_phone) != cur_phone:
            phone_verified_val = 0

        update_fields = {
            "name": name,
            "phone": norm_phone,
            "phone_verified": phone_verified_val,
            "email": email,
            "email_verified": email_verified_val,
            "default_zone": normalize_area_value(def_zone, default="bashundhara"),
            "default_address": def_addr,
            "default_landmark": def_land,
        }
        if saved_addrs is not None:
            clean_addrs = [
                {
                    "label": str(a.get("label", "Address")).strip()[:40],
                    "zone": str(a.get("zone", def_zone)).strip().lower(),
                    "address": str(a.get("address", "")).strip()[:240],
                }
                for a in saved_addrs[:6]
                if isinstance(a, dict) and str(a.get("address", "")).strip()
            ]
            update_fields["saved_addresses_json"] = json.dumps(clean_addrs)

        User.objects.filter(id=sess["user_id"]).update(**update_fields)
        _hot_cache_clear()
        u_fresh = User.objects.filter(id=sess["user_id"]).values().first()
        return json_response({"user": sanitize_user(u_fresh)})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("customer")
def customer_vehicles_view(request):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    v_type = str(data.get("vehicle_type", "")).strip().lower()
    brand_model = str(data.get("brand_model", "")).strip()[:100]
    plate = str(data.get("plate_number", "")).strip()[:40]
    year = str(data.get("year", "")).strip()[:10]
    notes = str(data.get("notes", "")).strip()[:200]
    odo = 0
    if data.get("odometer_km") not in (None, ""):
        try:
            odo = parse_bdt_amount(data.get("odometer_km"), "Odometer (km)", max_val=2_000_000)
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    if v_type not in VALID_VEHICLES or len(brand_model) < 2:
        return json_response({"error": "Valid vehicle type and brand/model are required."}, HTTPStatus.BAD_REQUEST)
    if year and not re.match(r"^(19|20)\d{2}$", year):
        return json_response({"error": "Vehicle year must be a valid 4-digit year (e.g. 2019)."}, HTTPStatus.BAD_REQUEST)

    matched_spec = lookup_best_vehicle_spec(brand_model, vehicle_type=v_type)
    fuel_type = str(data.get("fuel_type") or (matched_spec.get("fuel_type") if matched_spec else "")).strip()[:40]
    transmission = str(data.get("transmission") or (matched_spec.get("transmission") if matched_spec else "")).strip()[:40]
    engine_cc = str(data.get("engine_cc") or (matched_spec.get("engine_cc") if matched_spec else "")).strip()[:40]
    specs_obj = dict(matched_spec) if matched_spec else {}
    if isinstance(data.get("specs"), dict):
        specs_obj.update(data["specs"])

    next_oil_km = 0
    if data.get("next_oil_km") not in (None, ""):
        try:
            next_oil_km = parse_bdt_amount(data.get("next_oil_km"), "Next oil change (km)", max_val=2_000_000)
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    tax_exp = str(data.get("tax_token_expiry", "")).strip()[:20]
    fit_exp = str(data.get("fitness_expiry", "")).strip()[:20]

    photo_path = ""
    if data.get("photo_data"):
        try:
            photo_path = save_photo_data_url(data["photo_data"], f"veh_{sess['user_id']}_{int(time.time())}", tag="v")
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    vp = VehicleProfile.objects.create(
        user_id=sess["user_id"],
        vehicle_type=v_type,
        brand_model=brand_model,
        plate_number=plate,
        year=year,
        odometer_km=odo,
        notes=notes,
        photo_path=photo_path,
        fuel_type=fuel_type,
        transmission=transmission,
        engine_cc=engine_cc,
        specs_json=json.dumps(specs_obj),
        next_oil_km=next_oil_km,
        tax_token_expiry=tax_exp,
        fitness_expiry=fit_exp,
        created_at=now_iso(),
    )
    vp_dict = VehicleProfile.objects.filter(id=vp.id).values().first()
    vp_dict["specs"] = specs_obj
    return json_response({"vehicle": vp_dict}, HTTPStatus.CREATED)


@require_http_methods(["PATCH", "DELETE"])
@rate_limit_api("api_veh_detail", 120, 60)
@role_required("customer")
def customer_vehicle_detail_view(request, vehicle_id):
    sess = request.mech_session
    vid = int(vehicle_id)

    if request.method == "DELETE":
        with transaction.atomic():
            vp = VehicleProfile.objects.filter(id=vid, user_id=sess["user_id"]).first()
            if not vp:
                return json_response({"error": "Vehicle not found."}, HTTPStatus.NOT_FOUND)
            Booking.objects.filter(vehicle_profile_id=vid).update(vehicle_profile_id=None)
            vp.delete()
        return json_response({"deleted": True})

    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    vp = VehicleProfile.objects.filter(id=vid, user_id=sess["user_id"]).values().first()
    if not vp:
        return json_response({"error": "Vehicle not found."}, HTTPStatus.NOT_FOUND)

    updates = {}
    if "brand_model" in data and len(str(data["brand_model"]).strip()) >= 2:
        updates["brand_model"] = str(data["brand_model"]).strip()[:100]
    if "plate_number" in data:
        updates["plate_number"] = str(data["plate_number"] or "").strip()[:40]
    if "year" in data:
        yr = str(data["year"] or "").strip()[:10]
        if yr and not re.match(r"^(19|20)\d{2}$", yr):
            return json_response({"error": "Vehicle year must be 4 digits."}, HTTPStatus.BAD_REQUEST)
        updates["year"] = yr
    if "odometer_km" in data and data["odometer_km"] not in (None, ""):
        try:
            updates["odometer_km"] = parse_bdt_amount(data["odometer_km"], "Odometer", max_val=2_000_000)
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
    if "next_oil_km" in data and data["next_oil_km"] not in (None, ""):
        try:
            updates["next_oil_km"] = parse_bdt_amount(data["next_oil_km"], "Next oil change (km)", max_val=2_000_000)
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
    for field_name, max_len in (
        ("tax_token_expiry", 20),
        ("fitness_expiry", 20),
        ("notes", 200),
        ("fuel_type", 40),
        ("transmission", 40),
        ("engine_cc", 40),
    ):
        if field_name in data:
            updates[field_name] = str(data[field_name] or "").strip()[:max_len]

    if data.get("photo_data"):
        try:
            updates["photo_path"] = save_photo_data_url(data["photo_data"], f"veh_{sess['user_id']}_{vid}", tag="v")
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    if "brand_model" in updates:
        ms = lookup_best_vehicle_spec(updates["brand_model"], vehicle_type=vp["vehicle_type"])
        if ms:
            updates.setdefault("fuel_type", ms.get("fuel_type", ""))
            updates.setdefault("transmission", ms.get("transmission", ""))
            updates.setdefault("engine_cc", ms.get("engine_cc", ""))
            updates["specs_json"] = json.dumps(ms)

    if updates:
        VehicleProfile.objects.filter(id=vid, user_id=sess["user_id"]).update(**updates)

    v_out = VehicleProfile.objects.filter(id=vid).values().first()
    try:
        v_out["specs"] = json.loads(v_out.get("specs_json") or "{}")
    except Exception:
        v_out["specs"] = {}
    return json_response({"vehicle": v_out})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("customer")
def customer_membership_view(request):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    plan = str(data.get("plan", "")).strip().lower()
    method = str(data.get("payment_method", "bKash_Manual")).strip()
    tx_ref = str(data.get("transaction_ref", "")).strip()[:64]
    raw_sender = str(data.get("sender_phone", "")).strip()
    sender_phone = ""
    if raw_sender:
        sender_phone, sp_err = validate_bd_phone(raw_sender)
        if sp_err:
            return json_response({"error": sp_err}, HTTPStatus.BAD_REQUEST)

    plans = orm_get_setting("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    if plan not in plans:
        return json_response({"error": "Invalid membership plan."}, HTTPStatus.BAD_REQUEST)

    plan_cfg = plans[plan]
    price = int(plan_cfg.get("price", 0))

    if plan == "free" or price <= 0:
        with transaction.atomic():
            User.objects.filter(id=sess["user_id"]).update(
                membership_plan="free",
                membership_since=now_iso(),
                membership_expires_at="",
            )
            MembershipSubscription.objects.filter(user_id=sess["user_id"], status="PENDING_VERIFICATION").update(
                status="CANCELLED"
            )
            u = sanitize_user(User.objects.filter(id=sess["user_id"]).values().first())
            orm_log_audit(sess["user_id"], "customer", u["username"], "MEMBERSHIP_DOWNGRADED_FREE", "user", sess["user_id"], "Switched to Free plan")
        return json_response({
            "user": u,
            "plan": plan_cfg,
            "status": "ACTIVE",
            "membership_status": orm_get_user_membership_summary(sess["user_id"]),
        })

    if method not in ("bKash_Manual", "Nagad_Manual", "Rocket_Manual", "Cash_Next_Visit"):
        return json_response({"error": "Please select a valid payment method."}, HTTPStatus.BAD_REQUEST)
    if method != "Cash_Next_Visit" and len(tx_ref) < 4:
        return json_response(
            {"error": "Please enter your bKash/Nagad/Rocket Transaction ID for verification."},
            HTTPStatus.BAD_REQUEST,
        )

    with transaction.atomic():
        MembershipSubscription.objects.filter(user_id=sess["user_id"], status="PENDING_VERIFICATION").update(
            status="SUPERSEDED"
        )
        sub = MembershipSubscription.objects.create(
            user_id=sess["user_id"],
            plan_id=plan,
            amount=price,
            payment_method=method,
            sender_phone=sender_phone,
            transaction_ref=tx_ref or "PAY_ON_VISIT",
            status="PENDING_VERIFICATION",
            created_at=now_iso(),
        )
        u = sanitize_user(User.objects.filter(id=sess["user_id"]).values().first())
        orm_log_audit(
            sess["user_id"],
            "customer",
            u["username"],
            "MEMBERSHIP_SUBSCRIPTION_SUBMITTED",
            "membership_subscription",
            sub.id,
            f"{plan} (৳{price}) via {method} TX={tx_ref or 'PAY_ON_VISIT'}",
        )
    return json_response(
        {
            "user": u,
            "plan": plan_cfg,
            "status": "PENDING_VERIFICATION",
            "subscription_id": sub.id,
            "membership_status": orm_get_user_membership_summary(sess["user_id"]),
        },
        HTTPStatus.CREATED,
    )


@require_POST
@rate_limit_api("sensitive_post", 40, 300)
def vouchers_validate_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    code = str(data.get("code", "")).strip().upper()
    try:
        subtotal = parse_bdt_amount(data.get("subtotal", 0), "Subtotal")
    except ValueError as exc:
        return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    phone = str(data.get("phone", "")).strip()
    sess = get_session(request)
    v, disc, err = orm_validate_voucher(code, subtotal, user_id=sess["user_id"] if sess else None, phone=phone)
    if err:
        return json_response({"error": err}, HTTPStatus.BAD_REQUEST)
    return json_response({"voucher": dict(v), "discount": disc})
