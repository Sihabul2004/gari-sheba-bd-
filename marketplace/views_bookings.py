"""Plain Django ORM Views for All Booking Lifecycle Endpoints (Group 3 of Phase 3)."""
import hmac
import json
import math
import random
import re
import secrets
from datetime import timedelta
from http import HTTPStatus

from django.db import transaction
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.billing import (
    compute_booking_approved_totals,
    compute_totals,
    compute_voucher_discount,
    orm_approve_pending_quotation,
    orm_get_diagnosis_pricing,
    orm_get_membership_benefits,
    orm_resolve_shop_commission_rule,
    orm_sync_voucher_used_count,
    orm_validate_voucher,
)
from core.db import (
    DEFAULT_VISIT_FEES,
    DIAGNOSIS_SYMPTOM_OPTIONS,
    ZONE_COORDS,
    ZONE_LABELS,
    dhaka_now,
    normalize_phone,
    now_iso,
    parse_bdt_amount,
    validate_bd_phone,
    validate_otp_digits,
)
from core.http import (
    check_rate_limit,
    get_session,
    json_response,
    parse_json_object_body,
    rate_limit_api,
    role_required,
)
from core.models import (
    AdditionalVisitRequest,
    Booking,
    BookingIssue,
    BookingMessage,
    Complaint,
    PartnerShop,
    Payment,
    QuotationItem,
    QuotationVersion,
    ServiceCatalog,
    User,
    VehicleHandover,
    VehicleProfile,
    Voucher,
    VoucherRedemption,
    WarrantyClaim,
    WorkPhoto,
    WorkshopSettlement,
)
from core.services import (
    VALID_BOOKING_STATUSES,
    VALID_MODES,
    VALID_REPAIR_STATUSES,
    VALID_VEHICLES,
    VALID_ZONES,
    _hot_cache_clear,
    build_whatsapp_url,
    is_shop_snoozed,
    normalize_area_value,
    orm_create_notification,
    orm_find_active_unpaid_booking,
    orm_generate_booking_code,
    orm_get_setting,
    orm_get_shop_active_jobs_count,
    orm_get_whatsapp_business_phone,
    orm_is_phone_blocked,
    orm_log_audit,
    orm_notify_payment_disbursed,
    orm_record_status_change,
    orm_serialize_booking,
    orm_serialize_bookings_batch,
    orm_shop_meets_booking_capabilities,
    orm_upsert_workshop_settlement,
    orm_verify_and_consume_email_otp,
    phone_candidates,
    reject_tampered_client_financials,
    resolve_problem_price_for_shop,
    sanitize_shop,
    save_photo_data_url,
    shop_supports_service_mode,
    validate_email_addr,
    validate_person_name,
)


def _is_owner(booking_row, sess=None, tracking_secret=""):
    role = sess["role"] if sess else "public"
    uid = sess.get("user_id") if sess else None
    if role == "workshop":
        return False
    if role == "customer" and uid and booking_row["user_id"] == uid:
        return True
    if role in ("public", "customer") and tracking_secret:
        if booking_row["tracking_secret"] and hmac.compare_digest(
            str(booking_row["tracking_secret"]), str(tracking_secret)
        ):
            return True
    return False


def _get_booking_by_code(code):
    return Booking.objects.filter(booking_code__iexact=str(code or "").strip()).values().first()


def _reload_serialized_customer(booking_id):
    row = Booking.objects.filter(id=booking_id).values().first()
    return orm_serialize_booking(
        row,
        viewer_role="customer",
        viewer_uid=row["user_id"],
        tracking_secret=row["tracking_secret"],
    )


def _close_without_repair(b, actor_uid, note, history_note):
    t = now_iso()
    QuotationVersion.objects.filter(
        booking_id=b["id"], status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED")
    ).update(status="REJECTED", customer_note=note, customer_action_at=t)

    due_visit = int(b["visit_fee"] or 0)
    due_diag = int(b["diagnosis_fee"] or 0)
    vou_disc = 0
    if b["voucher_code"]:
        v_row = Voucher.objects.filter(code__iexact=b["voucher_code"]).values().first()
        if v_row:
            vou_disc = compute_voucher_discount(v_row, due_visit + due_diag)
    closed_totals = compute_totals(
        visit_fee=due_visit, diagnosis_fee=due_diag, membership_discount=0, voucher_discount=vou_disc
    )
    pay_st = "PAID" if closed_totals["total"] == 0 else "PAYMENT_PENDING"
    Booking.objects.filter(id=b["id"]).update(
        additional_visit_fee=0,
        parts_cost=0,
        labor_cost=0,
        inspection_charge=0,
        other_charges=0,
        membership_discount=0,
        voucher_discount=closed_totals["voucher_discount"],
        quote_status="REJECTED",
        repair_status="CLOSED_WITHOUT_REPAIR",
        status="CLOSED_WITHOUT_REPAIR",
        payment_status=pay_st,
        quote_note="Closed after inspection without repair (visit & inspection fee only)",
        updated_at=t,
    )
    orm_record_status_change(
        b["id"],
        b["status"],
        "CLOSED_WITHOUT_REPAIR",
        actor_uid,
        "customer",
        b["customer_name"],
        f"{history_note} (Payable visit/diagnosis fee: ৳{closed_totals['total']})".strip(),
    )
    return closed_totals


# ── Collection: GET (Admin) + POST (Customer Create Booking) ─────────────────

@require_http_methods(["GET", "POST"])
def bookings_collection_view(request):
    if request.method == "GET":
        return _bookings_admin_list_view(request)
    return _bookings_customer_create_view(request)


@rate_limit_api("api_get", 240, 60)
@role_required("admin", hide_as_not_found=True)
def _bookings_admin_list_view(request):
    zone = (request.GET.get("zone") or "").strip().lower()
    qs = Booking.objects.filter(zone=zone) if zone in VALID_ZONES else Booking.objects.all()
    rows = list(qs.order_by("-id").values())
    return json_response({"bookings": orm_serialize_bookings_batch(rows, viewer_role="admin")})


@rate_limit_api("api_post", 120, 60)
def _bookings_customer_create_view(request):
    sess = get_session(request)
    if not sess or not sess.get("user_id"):
        return json_response(
            {"error": "Please sign in or create your customer account to confirm your booking.", "login_required": True},
            HTTPStatus.UNAUTHORIZED,
        )
    if sess["role"] != "customer":
        return json_response(
            {"error": f"Signed in as {sess['role']} ({sess['username']}). Please sign in with a Customer account to create a booking."},
            HTTPStatus.FORBIDDEN,
        )

    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    tamper_pre = reject_tampered_client_financials(data)
    if tamper_pre and "server-calculated" not in tamper_pre:
        return json_response({"error": tamper_pre}, HTTPStatus.BAD_REQUEST)

    uid = sess["user_id"]
    client_req_id = str(data.get("client_request_id", "")).strip()[:64]
    booking_type = str(data.get("booking_type", "specific_issues")).strip().lower()
    if booking_type not in ("specific_issues", "diagnosis"):
        return json_response(
            {"error": "Invalid booking_type. Choose 'specific_issues' or 'diagnosis'."}, HTTPStatus.BAD_REQUEST
        )

    zone = str(data.get("zone", "")).strip().lower()
    service_mode = str(data.get("service_mode", "")).strip().lower()
    vehicle_type = str(data.get("vehicle_type", "")).strip().lower()
    vehicle_model = str(data.get("vehicle_model", "")).strip()[:120]
    vehicle_plate = str(data.get("vehicle_plate", "")).strip()[:40]
    vehicle_profile_id = data.get("vehicle_profile_id")
    save_to_garage = bool(data.get("save_vehicle_to_garage", False))
    issue_notes = str(data.get("issue_notes", "")).strip()[:600]
    address_text = str(data.get("address_text", "")).strip()[:300]
    landmark = str(data.get("landmark", "")).strip()[:150]
    scheduled_date = str(data.get("scheduled_date", "")).strip()[:20]
    scheduled_slot = str(data.get("scheduled_slot", "")).strip()[:40]
    payment_method = str(data.get("payment_method", "bKash_Manual")).strip()
    voucher_code = str(data.get("voucher_code", "")).strip().upper()
    bill_condition_accepted = bool(data.get("bill_condition_accepted", False))
    lat, lng = data.get("lat"), data.get("lng")

    odometer_km = None
    if data.get("odometer_km") not in (None, ""):
        try:
            odometer_km = parse_bdt_amount(data.get("odometer_km"), "Odometer reading (km)", max_val=2_000_000)
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    if client_req_id:
        existing_idem = Booking.objects.filter(user_id=uid, client_request_id=client_req_id).values().first()
        if existing_idem:
            return json_response(
                {
                    "booking": orm_serialize_booking(
                        existing_idem,
                        viewer_role="customer",
                        viewer_uid=uid,
                        tracking_secret=existing_idem["tracking_secret"],
                    ),
                    "tracking_secret": existing_idem["tracking_secret"],
                    "idempotent_replay": True,
                },
                HTTPStatus.OK,
            )

    u_row = User.objects.filter(id=uid).values().first()
    raw_cname = str(data.get("customer_name") or (u_row["name"] if u_row else "")).strip()
    raw_cphone = str(data.get("customer_phone") or (u_row["phone"] if u_row else "")).strip()

    customer_name, name_err = validate_person_name(raw_cname, "Customer name")
    if name_err:
        return json_response({"error": name_err}, HTTPStatus.BAD_REQUEST)
    customer_phone, ph_err = validate_bd_phone(raw_cphone)
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    if orm_is_phone_blocked(customer_phone):
        return json_response({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)
    if len(address_text) < 4:
        return json_response(
            {"error": "Please enter a complete pickup/service address (at least 4 characters)."},
            HTTPStatus.BAD_REQUEST,
        )
    zone = normalize_area_value(data.get("zone", ""))
    if not zone or service_mode not in VALID_MODES or vehicle_type not in VALID_VEHICLES:
        return json_response(
            {"error": "Please select a valid operating area, service mode, and vehicle type."},
            HTTPStatus.BAD_REQUEST,
        )
    if not bill_condition_accepted:
        return json_response(
            {"error": "Please accept the transparent inspection & billing policy before confirming."},
            HTTPStatus.BAD_REQUEST,
        )

    parsed_lat, parsed_lng = None, None
    if lat not in (None, "") or lng not in (None, ""):
        try:
            parsed_lat = float(lat)
            parsed_lng = float(lng)
            if math.isnan(parsed_lat) or math.isnan(parsed_lng) or not (-90 <= parsed_lat <= 90) or not (-180 <= parsed_lng <= 180):
                raise ValueError()
        except Exception:
            return json_response({"error": "Invalid GPS coordinates."}, HTTPStatus.BAD_REQUEST)

    active_existing = orm_find_active_unpaid_booking(user_id=uid, phone=customer_phone)
    if active_existing:
        return json_response(
            {
                "error": f"Active booking {active_existing['booking_code']} is still open/unpaid. Please complete or cancel it before creating a new booking.",
                "active_booking_code": active_existing["booking_code"],
            },
            HTTPStatus.CONFLICT,
        )

    pref_shop_raw = data.get("preferred_shop_id")
    pref_shop_id = None
    chosen_shop = None
    if pref_shop_raw not in (None, "", 0, "0"):
        try:
            pref_shop_id = int(pref_shop_raw)
        except Exception:
            return json_response({"error": "Invalid selected workshop ID."}, HTTPStatus.BAD_REQUEST)
        chosen_shop = PartnerShop.objects.filter(id=pref_shop_id, is_suspended=0, commission_paused=0).values().first()
        if not chosen_shop:
            return json_response(
                {"error": "Selected workshop is currently unavailable. Please choose another workshop."},
                HTTPStatus.BAD_REQUEST,
            )
        if is_shop_snoozed(chosen_shop):
            return json_response(
                {"error": f"{chosen_shop['shop_name']} is temporarily busy/paused. Please pick another nearby workshop."},
                HTTPStatus.CONFLICT,
            )
        if vehicle_type == "car" and not chosen_shop["supports_car"]:
            return json_response({"error": f"{chosen_shop['shop_name']} does not service Cars."}, HTTPStatus.BAD_REQUEST)
        if vehicle_type == "bike" and not chosen_shop["supports_bike"]:
            return json_response({"error": f"{chosen_shop['shop_name']} does not service Motorcycles."}, HTTPStatus.BAD_REQUEST)
        if not shop_supports_service_mode(chosen_shop, service_mode):
            mode_lbl = {"roadside": "SOS Roadside", "home": "In-Home", "in_workshop": "In-Workshop"}.get(service_mode, service_mode)
            return json_response({"error": f"{chosen_shop['shop_name']} does not offer {mode_lbl} service."}, HTTPStatus.BAD_REQUEST)
        sh_clean = sanitize_shop(chosen_shop)
        if orm_get_shop_active_jobs_count(chosen_shop["id"]) >= sh_clean["max_active_jobs"]:
            return json_response(
                {"error": f"{chosen_shop['shop_name']} is currently at maximum active booking capacity. Please choose another workshop."},
                HTTPStatus.CONFLICT,
            )

    parts_supplied_by = "customer" if str(data.get("parts_supplied_by", "workshop")).strip().lower() == "customer" else "workshop"
    issue_snapshots = []
    reported_symptoms = []
    base_visit_fee = 0
    diagnosis_fee = 0
    initial_labor_cost = 0
    max_svc_warranty = 3
    primary_svc_id = ""
    quote_v1_reason = "Initial booking estimate"

    if booking_type == "diagnosis":
        valid_sym_ids = {s["id"] for s in DIAGNOSIS_SYMPTOM_OPTIONS}
        raw_syms = data.get("symptoms") or []
        if isinstance(raw_syms, list):
            for sym in raw_syms:
                if str(sym) in valid_sym_ids and str(sym) not in reported_symptoms:
                    reported_symptoms.append(str(sym))
        diag_pricing = orm_get_diagnosis_pricing(vehicle_type, service_mode, zone)
        base_visit_fee = diag_pricing["visit_fee"]
        diagnosis_fee = diag_pricing["diagnosis_fee"]
        final_issue_title = "Preliminary Vehicle Diagnosis & Inspection"
        quote_v1_reason = f"Preliminary inspection ({diag_pricing['included_minutes']} mins): {diag_pricing['inspection_scope']}"
        issue_snapshots.append({
            "problem_id": "preliminary-diagnosis",
            "problem_name_snapshot": final_issue_title,
            "problem_name_bn_snapshot": "প্রাথমিক গাড়ি পরীক্ষা ও রোগ নির্ণয়",
            "customer_description": issue_notes,
            "estimated_price_snapshot": diagnosis_fee,
        })
    else:
        raw_selected = data.get("selected_issues")
        if not isinstance(raw_selected, list) or len(raw_selected) == 0:
            single_sid = str(data.get("service_id", "")).strip()
            single_cat = str(data.get("issue_category", "")).strip()
            if single_sid:
                raw_selected = [{"problem_id": single_sid, "customer_description": issue_notes}]
            elif single_cat:
                raw_selected = [{"problem_id": "other", "custom_title": single_cat, "customer_description": issue_notes}]
            else:
                return json_response(
                    {"error": "Please select at least one vehicle problem, or choose 'Not sure — Diagnose my vehicle'."},
                    HTTPStatus.BAD_REQUEST,
                )

        seen_pids = set()
        for idx, sel in enumerate(raw_selected, start=1):
            if isinstance(sel, str):
                sel = {"problem_id": sel, "customer_description": ""}
            if not isinstance(sel, dict):
                return json_response({"error": f"Selected issue #{idx} is invalid."}, HTTPStatus.BAD_REQUEST)
            pid = str(sel.get("problem_id", "")).strip()
            cdesc = str(sel.get("customer_description", "")).strip()[:300]
            if not pid:
                return json_response({"error": f"Selected issue #{idx} is missing a problem ID."}, HTTPStatus.BAD_REQUEST)
            if pid == "other":
                if "other" in seen_pids:
                    continue
                seen_pids.add("other")
                custom_title = str(sel.get("custom_title") or "Other / Unlisted Vehicle Issue").strip()[:120]
                if len(cdesc) < 3 and len(issue_notes) < 3 and custom_title == "Other / Unlisted Vehicle Issue":
                    return json_response(
                        {"error": "Please describe your 'Other / Not listed' problem so the workshop can prepare."},
                        HTTPStatus.BAD_REQUEST,
                    )
                issue_snapshots.append({
                    "problem_id": "other",
                    "problem_name_snapshot": custom_title,
                    "problem_name_bn_snapshot": "অন্যান্য সমস্যা",
                    "customer_description": cdesc or issue_notes,
                    "estimated_price_snapshot": 0,
                })
            else:
                if pid in seen_pids:
                    continue
                seen_pids.add(pid)
                svc_row = ServiceCatalog.objects.filter(id=pid, vehicle=vehicle_type, is_active=1).values().first()
                if not svc_row:
                    return json_response(
                        {"error": f"Selected problem '{pid}' is not active or does not belong to {vehicle_type}."},
                        HTTPStatus.BAD_REQUEST,
                    )
                if not primary_svc_id:
                    primary_svc_id = svc_row["id"]
                p_snap = resolve_problem_price_for_shop(svc_row, chosen_shop)
                initial_labor_cost += p_snap
                max_svc_warranty = max(max_svc_warranty, int(svc_row["warranty_days"] or 3))
                issue_snapshots.append({
                    "problem_id": svc_row["id"],
                    "problem_name_snapshot": svc_row["title"],
                    "problem_name_bn_snapshot": svc_row["title_bn"],
                    "customer_description": cdesc,
                    "estimated_price_snapshot": p_snap,
                })

        if not issue_snapshots:
            return json_response({"error": "Please select at least one vehicle problem."}, HTTPStatus.BAD_REQUEST)
        visit_fees = orm_get_setting("visit_fees", DEFAULT_VISIT_FEES)
        base_visit_fee = int((visit_fees.get(service_mode) or {}).get(vehicle_type, 0))
        if len(issue_snapshots) == 1:
            final_issue_title = issue_snapshots[0]["problem_name_snapshot"]
        else:
            final_issue_title = " + ".join(x["problem_name_snapshot"] for x in issue_snapshots[:2])
            if len(issue_snapshots) > 2:
                final_issue_title += f" (+{len(issue_snapshots) - 2} more)"

    mem = orm_get_membership_benefits(uid, base_visit_fee, initial_labor_cost)
    subtotal_before_disc = mem["visit_fee"] + diagnosis_fee + initial_labor_cost
    eligible_for_voucher = max(0, subtotal_before_disc - mem["membership_discount"])

    voucher_discount = 0
    applied_voucher = ""
    v_row = None
    if voucher_code:
        v_row, voucher_discount, v_err = orm_validate_voucher(
            voucher_code, eligible_for_voucher, user_id=uid, phone=customer_phone
        )
        if v_err:
            return json_response({"error": v_err}, HTTPStatus.BAD_REQUEST)
        applied_voucher = v_row["code"]

    totals = compute_totals(
        visit_fee=mem["visit_fee"],
        diagnosis_fee=diagnosis_fee,
        additional_visit_fee=0,
        parts_cost=0,
        labor_cost=initial_labor_cost,
        inspection_charge=0,
        other_charges=0,
        membership_discount=mem["membership_discount"],
        voucher_discount=voucher_discount,
    )
    tamper_err = reject_tampered_client_financials(data, computed_total=totals["total"])
    if tamper_err:
        return json_response({"error": tamper_err}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        resolved_vp_id = None
        if vehicle_profile_id not in (None, ""):
            try:
                vp_id_int = int(vehicle_profile_id)
            except Exception:
                return json_response({"error": "Invalid saved vehicle selection."}, HTTPStatus.BAD_REQUEST)
            vp_row = VehicleProfile.objects.filter(id=vp_id_int, user_id=uid).values().first()
            if not vp_row:
                return json_response({"error": "Selected saved vehicle not found in your garage."}, HTTPStatus.BAD_REQUEST)
            if vp_row["vehicle_type"] != vehicle_type:
                return json_response(
                    {"error": "Selected garage vehicle does not match the chosen vehicle type."},
                    HTTPStatus.BAD_REQUEST,
                )
            resolved_vp_id = vp_row["id"]
            if not vehicle_model:
                vehicle_model = vp_row["brand_model"]
            if not vehicle_plate:
                vehicle_plate = vp_row["plate_number"] or ""
        elif save_to_garage and vehicle_model:
            vp_obj = VehicleProfile.objects.create(
                user_id=uid,
                vehicle_type=vehicle_type,
                brand_model=vehicle_model,
                plate_number=vehicle_plate,
                year="",
                odometer_km=odometer_km or 0,
                notes="",
                created_at=now_iso(),
            )
            resolved_vp_id = vp_obj.id

        if u_row:
            User.objects.filter(id=uid).update(
                phone=u_row["phone"] or customer_phone,
                default_zone=zone,
                default_address=u_row["default_address"] or address_text,
                default_landmark=u_row["default_landmark"] or landmark,
            )

        booking_code = orm_generate_booking_code()
        invoice_number = f"INV-{booking_code}"
        tracking_secret = secrets.token_hex(12)
        completion_code = f"{random.randint(1000, 9999)}"
        default_slot = (
            "Immediate SOS"
            if service_mode == "roadside"
            else ("Workshop Bay" if service_mode == "in_workshop" else "Within 45–60 Mins")
        )
        t = now_iso()
        resp_mins = max(3, int(chosen_shop["response_window_mins"] if (chosen_shop and chosen_shop["response_window_mins"]) else 10))
        sos_deadline = (dhaka_now() + timedelta(minutes=resp_mins)).isoformat(timespec="seconds") if service_mode == "roadside" else ""
        snap_rate, snap_base = orm_resolve_shop_commission_rule(shop_id=pref_shop_id)
        pay_receiver = str(data.get("payment_receiver", "WORKSHOP")).strip().upper()
        if pay_receiver not in ("WORKSHOP", "MECH"):
            pay_receiver = "WORKSHOP"

        photo_path = ""
        if data.get("photo_data"):
            try:
                photo_path = save_photo_data_url(data["photo_data"], booking_code, tag="cust")
            except ValueError as exc:
                return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        b_obj = Booking.objects.create(
            user_id=uid,
            vehicle_profile_id=resolved_vp_id,
            service_id=primary_svc_id,
            booking_type=booking_type,
            booking_code=booking_code,
            client_request_id=client_req_id,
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
            odometer_km=odometer_km,
            issue_category=final_issue_title,
            issue_notes=issue_notes,
            reported_symptoms_json=json.dumps(reported_symptoms),
            address_text=address_text,
            landmark=landmark,
            lat=parsed_lat,
            lng=parsed_lng,
            scheduled_date=scheduled_date,
            scheduled_slot=scheduled_slot or default_slot,
            photo_path=photo_path,
            before_photo_path=photo_path,
            parts_supplied_by=parts_supplied_by,
            current_quote_version=1,
            visit_fee=totals["visit_fee"],
            diagnosis_fee=totals["diagnosis_fee"],
            additional_visit_fee=0,
            service_issue_price=initial_labor_cost,
            labor_cost=totals["labor_cost"],
            voucher_code=applied_voucher,
            voucher_discount=totals["voucher_discount"],
            membership_discount=totals["membership_discount"],
            membership_free_visit_used=mem["free_visit_used"],
            quote_note=quote_v1_reason,
            quote_status="ESTIMATE",
            repair_status="NOT_STARTED",
            bill_condition_accepted=1,
            escalated_to_shop=1 if service_mode == "in_workshop" else 0,
            payment_method=payment_method if payment_method in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer") else "bKash_Manual",
            payment_status="PAYMENT_PENDING",
            invoice_number=invoice_number,
            warranty_days=max(mem["warranty_days"], max_svc_warranty),
            status="SEARCHING_WORKSHOP",
            preferred_shop_id=pref_shop_id,
            marketplace_disclaimer_accepted=1,
            sos_response_deadline=sos_deadline,
            commission_rate_snapshot=snap_rate,
            commission_base_snapshot=snap_base,
            payment_receiver=pay_receiver,
            created_at=t,
            updated_at=t,
        )

        if pref_shop_id:
            orm_create_notification(
                role="workshop",
                shop_id=pref_shop_id,
                booking_code=booking_code,
                category="new_request",
                title=f"New {service_mode.upper()} Booking Request {booking_code}",
                message=f"{customer_name} requested {final_issue_title} ({vehicle_type.upper()} {vehicle_model}).",
            )
        orm_create_notification(
            user_id=uid,
            role="customer",
            booking_code=booking_code,
            category="booking",
            title=f"Booking Submitted ({booking_code})",
            message=f"Request sent to {chosen_shop['shop_name'] if chosen_shop else 'nearby eligible workshops'}.",
        )
        BookingIssue.objects.bulk_create([
            BookingIssue(
                booking_id=b_obj.id,
                problem_id=snap["problem_id"],
                problem_name_snapshot=snap["problem_name_snapshot"],
                problem_name_bn_snapshot=snap["problem_name_bn_snapshot"],
                customer_description=snap["customer_description"],
                estimated_price_snapshot=snap["estimated_price_snapshot"],
                created_at=t,
            )
            for snap in issue_snapshots
        ])

        qv = QuotationVersion.objects.create(
            booking_id=b_obj.id,
            version_num=1,
            previous_total=0,
            visit_fee=totals["visit_fee"],
            diagnosis_fee=totals["diagnosis_fee"],
            additional_visit_fee=0,
            parts_cost=0,
            labor_cost=totals["labor_cost"],
            inspection_charge=0,
            other_charges=0,
            membership_discount=totals["membership_discount"],
            voucher_discount=totals["voucher_discount"],
            new_total=totals["total"],
            reason=quote_v1_reason,
            status="ESTIMATE",
            created_by_user_id=uid,
            created_by_role="customer",
            created_by_name=customer_name,
            created_at=t,
        )
        q_items = []
        if totals["visit_fee"] > 0:
            q_items.append(QuotationItem(quotation_version_id=qv.id, item_type="visit", description="Initial Service Visit Fee (Charged Once)", quantity=1, unit_price=totals["visit_fee"], amount=totals["visit_fee"]))
        if totals["diagnosis_fee"] > 0:
            q_items.append(QuotationItem(quotation_version_id=qv.id, item_type="diagnosis", description="Preliminary Vehicle Diagnosis / Inspection", quantity=1, unit_price=totals["diagnosis_fee"], amount=totals["diagnosis_fee"]))
        if booking_type == "specific_issues":
            for snap in issue_snapshots:
                q_items.append(QuotationItem(quotation_version_id=qv.id, item_type="labor", description=snap["problem_name_snapshot"], quantity=1, unit_price=snap["estimated_price_snapshot"], amount=snap["estimated_price_snapshot"]))
        if q_items:
            QuotationItem.objects.bulk_create(q_items)

        if photo_path:
            WorkPhoto.objects.create(
                booking_id=b_obj.id,
                photo_type="CUSTOMER_ISSUE",
                file_path=photo_path,
                uploaded_by_user_id=uid,
                uploaded_by_role="customer",
                caption="Customer issue photo",
                created_at=t,
            )
        if v_row:
            VoucherRedemption.objects.create(
                voucher_id=v_row["id"],
                user_id=uid,
                phone_norm=normalize_phone(customer_phone),
                booking_id=b_obj.id,
                discount_applied=totals["voucher_discount"],
                created_at=t,
            )
            orm_sync_voucher_used_count(v_row["id"])

        orm_record_status_change(
            b_obj.id,
            "REQUESTED",
            "SEARCHING_WORKSHOP",
            uid,
            "customer",
            customer_name,
            "Booking created and broadcast to capable workshops within 25 km",
        )
        _hot_cache_clear()
        serialized = _reload_serialized_customer(b_obj.id)
        return json_response({"booking": serialized, "tracking_secret": tracking_secret}, HTTPStatus.CREATED)


# ── Quick Booking / WhatsApp Intake / Claim / Track / Share ──────────────────

@require_POST
@rate_limit_api("quick_booking", 15, 300)
def bookings_quick_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    if not bool(data.get("marketplace_disclaimer_accepted")):
        return json_response(
            {"error": "Please accept the Independent Workshop Marketplace disclaimer before confirming."},
            HTTPStatus.BAD_REQUEST,
        )

    zone = str(data.get("zone", "bashundhara")).strip().lower()
    service_mode = str(data.get("service_mode", "home")).strip().lower()
    vehicle_type = str(data.get("vehicle_type", "car")).strip().lower()
    vehicle_model = str(data.get("vehicle_model", "")).strip()[:120]
    address_text = str(data.get("address_text", "")).strip()[:300]
    issue_category = str(data.get("issue_category", "")).strip()[:160] or "General Mechanical Inspection"
    issue_notes = str(data.get("issue_notes", "")).strip()[:500]
    pref_shop_raw = data.get("preferred_shop_id")
    pref_shop_id = int(pref_shop_raw) if pref_shop_raw not in (None, "", 0, "0") else None

    customer_name, name_err = validate_person_name(str(data.get("customer_name", "")).strip(), "Customer name")
    if name_err:
        return json_response({"error": name_err}, HTTPStatus.BAD_REQUEST)
    customer_phone, ph_err = validate_bd_phone(str(data.get("customer_phone", "")).strip())
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    if len(address_text) < 4:
        return json_response(
            {"error": "Please enter your service location / address (at least 4 characters)."},
            HTTPStatus.BAD_REQUEST,
        )
    zone = normalize_area_value(data.get("zone", ""), default="bashundhara")
    if service_mode not in VALID_MODES:
        service_mode = "home"
    if vehicle_type not in VALID_VEHICLES:
        vehicle_type = "car"
    if orm_is_phone_blocked(customer_phone):
        return json_response({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)

    chosen_shop = None
    if pref_shop_id is not None:
        chosen_shop = PartnerShop.objects.filter(id=pref_shop_id, is_suspended=0, commission_paused=0).values().first()
        if not chosen_shop:
            return json_response(
                {"error": "Selected workshop is currently unavailable. Please choose another workshop."},
                HTTPStatus.BAD_REQUEST,
            )
        if is_shop_snoozed(chosen_shop):
            return json_response(
                {"error": f"{chosen_shop['shop_name']} is temporarily busy/paused right now. Please choose another nearby workshop."},
                HTTPStatus.CONFLICT,
            )
        if vehicle_type == "car" and not chosen_shop["supports_car"]:
            return json_response({"error": f"{chosen_shop['shop_name']} does not service Cars."}, HTTPStatus.BAD_REQUEST)
        if vehicle_type == "bike" and not chosen_shop["supports_bike"]:
            return json_response({"error": f"{chosen_shop['shop_name']} does not service Motorcycles."}, HTTPStatus.BAD_REQUEST)
        if not shop_supports_service_mode(chosen_shop, service_mode):
            mode_lbl = {"roadside": "SOS Roadside", "home": "In-Home", "in_workshop": "In-Workshop"}.get(service_mode, service_mode)
            return json_response(
                {"error": f"{chosen_shop['shop_name']} does not offer {mode_lbl} service. Please select a supported service mode or choose another workshop."},
                HTTPStatus.BAD_REQUEST,
            )
        sh_clean = sanitize_shop(chosen_shop)
        if orm_get_shop_active_jobs_count(chosen_shop["id"]) >= sh_clean["max_active_jobs"]:
            return json_response(
                {"error": f"{chosen_shop['shop_name']} is currently at full booking capacity. Please choose another workshop."},
                HTTPStatus.CONFLICT,
            )

    sess = get_session(request)
    uid = sess["user_id"] if (sess and sess.get("role") == "customer" and sess.get("user_id")) else None

    resolved_vp_id = None
    vp_id_val = data.get("vehicle_profile_id")
    if vp_id_val not in (None, "") and uid:
        try:
            vp_row = VehicleProfile.objects.filter(id=int(vp_id_val), user_id=uid).values().first()
            if vp_row:
                resolved_vp_id = vp_row["id"]
                if not vehicle_model:
                    vehicle_model = vp_row["brand_model"]
        except Exception:
            pass

    parts_supplied_by = "customer" if str(data.get("parts_supplied_by", "workshop")).strip().lower() == "customer" else "workshop"
    raw_selected = data.get("selected_issues") if isinstance(data.get("selected_issues"), list) else []
    booking_type = (
        "diagnosis"
        if (str(data.get("booking_type", "")).lower() == "diagnosis" or "unknown" in [str(x).lower() for x in raw_selected])
        else "specific_issues"
    )
    initial_labor = 0
    issue_snaps = []
    for sel in raw_selected[:10]:
        pid = str(sel.get("problem_id") if isinstance(sel, dict) else sel).strip()
        if not pid or pid in ("unknown", "diagnosis"):
            continue
        sc = ServiceCatalog.objects.filter(id=pid, is_active=1).values().first()
        if sc:
            eff_p = resolve_problem_price_for_shop(sc, chosen_shop)
            initial_labor += eff_p
            issue_snaps.append((sc["id"], sc["title"], sc["title_bn"], eff_p))
    if issue_snaps and not data.get("issue_category"):
        issue_category = ", ".join(s_item[1] for s_item in issue_snaps[:2]) + (
            f" (+{len(issue_snaps) - 2} more)" if len(issue_snaps) > 2 else ""
        )

    visit_fees = orm_get_setting("visit_fees", DEFAULT_VISIT_FEES)
    base_visit_fee = int((visit_fees.get(service_mode) or {}).get(vehicle_type, 0))
    diag_fee = 0
    if booking_type == "diagnosis":
        dp = orm_get_diagnosis_pricing(vehicle_type, service_mode, zone)
        base_visit_fee = dp["visit_fee"]
        diag_fee = dp["diagnosis_fee"]
    mem = orm_get_membership_benefits(uid, base_visit_fee, initial_labor)
    est_total = max(0, mem["visit_fee"] + diag_fee + initial_labor - mem["membership_discount"])
    sched_date = str(data.get("scheduled_date", "")).strip()[:20]
    default_slot = "Immediate SOS" if service_mode == "roadside" else ("Workshop Bay" if service_mode == "in_workshop" else "Within 45–60 Mins")
    sched_slot = str(data.get("scheduled_slot", "")).strip()[:40] or default_slot
    resp_mins = max(3, int(chosen_shop["response_window_mins"] if chosen_shop and chosen_shop["response_window_mins"] else 10))
    sos_deadline = (dhaka_now() + timedelta(minutes=resp_mins)).isoformat(timespec="seconds") if service_mode == "roadside" else ""
    snap_rate, snap_base = orm_resolve_shop_commission_rule(shop_id=pref_shop_id)
    pay_receiver = str(data.get("payment_receiver", "WORKSHOP")).strip().upper()
    if pay_receiver not in ("WORKSHOP", "MECH"):
        pay_receiver = "WORKSHOP"
    z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
    try:
        if data.get("lat") not in (None, "") and data.get("lng") not in (None, ""):
            z_lat, z_lng = float(data["lat"]), float(data["lng"])
    except Exception:
        pass

    with transaction.atomic():
        booking_code = orm_generate_booking_code()
        invoice_number = f"INV-{booking_code}"
        tracking_secret = secrets.token_hex(12)
        completion_code = f"{random.randint(1000, 9999)}"
        t = now_iso()

        photo_path = ""
        if data.get("photo_data"):
            try:
                photo_path = save_photo_data_url(data["photo_data"], booking_code, tag="cust")
            except ValueError as exc:
                return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        shop_label = chosen_shop["shop_name"] if chosen_shop else "Open Dhaka Marketplace"
        warranty_days = max(int(mem["warranty_days"]), 3)

        b_obj = Booking.objects.create(
            user_id=uid,
            vehicle_profile_id=resolved_vp_id,
            service_id=issue_snaps[0][0] if issue_snaps else "",
            booking_type=booking_type,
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
            issue_category=issue_category,
            issue_notes=issue_notes,
            address_text=address_text,
            lat=z_lat,
            lng=z_lng,
            scheduled_date=sched_date,
            scheduled_slot=sched_slot,
            photo_path=photo_path,
            before_photo_path=photo_path,
            parts_supplied_by=parts_supplied_by,
            current_quote_version=1,
            visit_fee=mem["visit_fee"],
            diagnosis_fee=diag_fee,
            additional_visit_fee=0,
            service_issue_price=initial_labor,
            labor_cost=initial_labor,
            membership_discount=mem["membership_discount"],
            membership_free_visit_used=mem["free_visit_used"],
            quote_note=f"Direct marketplace request to {shop_label}",
            quote_status="ESTIMATE",
            repair_status="NOT_STARTED",
            bill_condition_accepted=1,
            escalated_to_shop=1 if service_mode == "in_workshop" else 0,
            payment_method="Cash",
            payment_status="PAYMENT_PENDING",
            invoice_number=invoice_number,
            warranty_days=warranty_days,
            status="SEARCHING_WORKSHOP",
            booking_source="MARKETPLACE_QUICK",
            preferred_shop_id=pref_shop_id,
            marketplace_disclaimer_accepted=1,
            sos_response_deadline=sos_deadline,
            commission_rate_snapshot=snap_rate,
            commission_base_snapshot=snap_base,
            payment_receiver=pay_receiver,
            created_at=t,
            updated_at=t,
        )
        if pref_shop_id:
            orm_create_notification(
                role="workshop",
                shop_id=pref_shop_id,
                booking_code=booking_code,
                category="new_request",
                title=f"New {service_mode.upper()} Booking {booking_code}",
                message=f"{customer_name} selected your workshop for {issue_category} ({vehicle_type.upper()}).",
            )
        if service_mode == "roadside":
            orm_create_notification(
                role="admin",
                booking_code=booking_code,
                category="sos",
                title=f"SOS Emergency Booking {booking_code}",
                message=f"{customer_name} requested urgent SOS for {vehicle_model or vehicle_type.upper()} at {shop_label}.",
            )
        if uid:
            orm_create_notification(
                user_id=uid,
                role="customer",
                booking_code=booking_code,
                category="booking",
                title=f"Booking Request Sent ({booking_code})",
                message=f"Your request was sent to {shop_label}. Awaiting workshop confirmation.",
            )
        if issue_snaps:
            BookingIssue.objects.bulk_create([
                BookingIssue(
                    booking_id=b_obj.id,
                    problem_id=sid_s,
                    problem_name_snapshot=st_s,
                    problem_name_bn_snapshot=sbn_s,
                    customer_description=issue_notes,
                    estimated_price_snapshot=sp_s,
                    created_at=t,
                )
                for sid_s, st_s, sbn_s, sp_s in issue_snaps
            ])
        else:
            BookingIssue.objects.create(
                booking_id=b_obj.id,
                problem_id="preliminary-diagnosis" if booking_type == "diagnosis" else "quick-req",
                problem_name_snapshot=issue_category,
                problem_name_bn_snapshot="",
                customer_description=issue_notes,
                estimated_price_snapshot=diag_fee,
                created_at=t,
            )
        QuotationVersion.objects.create(
            booking_id=b_obj.id,
            version_num=1,
            previous_total=0,
            visit_fee=mem["visit_fee"],
            diagnosis_fee=diag_fee,
            additional_visit_fee=0,
            parts_cost=0,
            labor_cost=initial_labor,
            inspection_charge=0,
            other_charges=0,
            membership_discount=mem["membership_discount"],
            voucher_discount=0,
            new_total=est_total,
            reason=f"Initial visit estimate ({shop_label})",
            status="ESTIMATE",
            created_by_user_id=uid,
            created_by_role="customer",
            created_by_name=customer_name,
            created_at=t,
        )
        orm_record_status_change(
            b_obj.id,
            "",
            "SEARCHING_WORKSHOP",
            uid,
            "customer",
            customer_name,
            f"Customer chose independent workshop: {shop_label} (Marketplace disclaimer accepted)",
        )
        orm_log_audit(uid, "customer", customer_name, "MARKETPLACE_QUICK_BOOKING", "booking", booking_code, f"PreferredShop={pref_shop_id} Zone={zone} Mode={service_mode}")
        _hot_cache_clear()

        wa_biz = orm_get_whatsapp_business_phone()
        wa_msg = (
            f"Assalamu Alaikum MECH! New booking confirmed.\n"
            f"Code: {booking_code}\n"
            f"Chosen Workshop: {shop_label}\n"
            f"Vehicle: {vehicle_type.upper()} {vehicle_model}\n"
            f"Area: {ZONE_LABELS.get(zone, zone)} ({service_mode})\n"
            f"Issue: {issue_category}"
        )
        return json_response(
            {
                "booking": _reload_serialized_customer(b_obj.id),
                "booking_code": booking_code,
                "completion_code": completion_code,
                "tracking_secret": tracking_secret,
                "chosen_workshop_name": shop_label,
                "whatsapp_url": build_whatsapp_url(wa_biz, wa_msg),
            },
            HTTPStatus.CREATED,
        )


@require_POST
@rate_limit_api("wa_booking", 12, 300)
def bookings_whatsapp_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    zone = str(data.get("zone", "bashundhara")).strip().lower()
    service_mode = str(data.get("service_mode", "home")).strip().lower()
    vehicle_type = str(data.get("vehicle_type", "car")).strip().lower()
    vehicle_model = str(data.get("vehicle_model", "")).strip()[:120]
    vehicle_plate = str(data.get("vehicle_plate", "")).strip()[:40]
    address_text = str(data.get("address_text", "")).strip()[:300]
    issue_category = str(data.get("issue_category", "")).strip()[:160] or "WhatsApp Mechanic Request"
    issue_notes = str(data.get("issue_notes", "")).strip()[:600]
    booking_type = str(data.get("booking_type", "diagnosis")).strip().lower()
    if booking_type not in ("specific_issues", "diagnosis"):
        booking_type = "diagnosis"

    customer_name, name_err = validate_person_name(str(data.get("customer_name", "")).strip(), "Customer name")
    if name_err:
        return json_response({"error": name_err}, HTTPStatus.BAD_REQUEST)
    customer_phone, ph_err = validate_bd_phone(str(data.get("customer_phone", "")).strip())
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    if len(address_text) < 4:
        return json_response({"error": "Please enter your location/address (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
    zone = normalize_area_value(data.get("zone", ""), default="bashundhara")
    if service_mode not in VALID_MODES:
        service_mode = "home"
    if vehicle_type not in VALID_VEHICLES:
        vehicle_type = "car"

    sess = get_session(request)
    uid = sess["user_id"] if (sess and sess.get("role") == "customer" and sess.get("user_id")) else None
    diag_pricing = orm_get_diagnosis_pricing(vehicle_type, service_mode, zone)
    visit_fee = diag_pricing["visit_fee"]
    diagnosis_fee = diag_pricing["diagnosis_fee"] if booking_type == "diagnosis" else 0
    labor_cost = 0
    default_slot = "Immediate SOS" if service_mode == "roadside" else ("Workshop Bay" if service_mode == "in_workshop" else "Within 45–60 Mins")
    z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
    est_total = visit_fee + diagnosis_fee + labor_cost

    with transaction.atomic():
        booking_code = orm_generate_booking_code()
        invoice_number = f"INV-{booking_code}"
        tracking_secret = secrets.token_hex(12)
        completion_code = f"{random.randint(1000, 9999)}"
        t = now_iso()

        b_obj = Booking.objects.create(
            user_id=uid,
            service_id="",
            booking_type=booking_type,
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
            scheduled_slot=default_slot,
            current_quote_version=1,
            visit_fee=visit_fee,
            diagnosis_fee=diagnosis_fee,
            additional_visit_fee=0,
            service_issue_price=0,
            labor_cost=labor_cost,
            quote_note="WhatsApp Booking Request — initial estimate",
            quote_status="ESTIMATE",
            repair_status="NOT_STARTED",
            bill_condition_accepted=1,
            escalated_to_shop=1 if service_mode == "in_workshop" else 0,
            payment_method="Cash",
            payment_status="PAYMENT_PENDING",
            invoice_number=invoice_number,
            warranty_days=3,
            status="SEARCHING_WORKSHOP",
            booking_source="WHATSAPP",
            whatsapp_phone=customer_phone,
            created_at=t,
            updated_at=t,
        )
        BookingIssue.objects.create(
            booking_id=b_obj.id,
            problem_id="whatsapp-req",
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
            labor_cost=labor_cost,
            inspection_charge=0,
            other_charges=0,
            membership_discount=0,
            voucher_discount=0,
            new_total=est_total,
            reason="WhatsApp Booking Estimate",
            status="ESTIMATE",
            created_by_user_id=uid,
            created_by_role="customer",
            created_by_name=customer_name,
            created_at=t,
        )
        orm_record_status_change(
            b_obj.id, "", "SEARCHING_WORKSHOP", uid, "customer", customer_name, "Booked via WhatsApp (synced to MECH database)"
        )
        orm_log_audit(uid, "customer", customer_name, "WHATSAPP_BOOKING_CREATED", "booking", booking_code, f"Zone={zone} Mode={service_mode} Vehicle={vehicle_type}")

        wa_biz = orm_get_whatsapp_business_phone()
        zone_lbl = ZONE_LABELS.get(zone, zone)
        wa_msg = (
            f"Assalamu Alaikum MECH! I just booked a mechanic on MECH.\n"
            f"Booking Code: {booking_code}\n"
            f"Name: {customer_name} ({customer_phone})\n"
            f"Vehicle: {vehicle_type.upper()} {vehicle_model} {vehicle_plate}\n"
            f"Area: {zone_lbl} ({service_mode})\n"
            f"Address: {address_text}\n"
            f"Issue: {issue_category}"
            + (f"\nNotes: {issue_notes}" if issue_notes else "")
        )
        return json_response(
            {
                "booking": _reload_serialized_customer(b_obj.id),
                "booking_code": booking_code,
                "tracking_secret": tracking_secret,
                "whatsapp_url": build_whatsapp_url(wa_biz, wa_msg),
                "whatsapp_business_phone": wa_biz,
            },
            HTTPStatus.CREATED,
        )


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("customer")
def bookings_claim_view(request):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    b_code = str(data.get("booking_code", "")).strip().upper()
    t_sec = str(data.get("tracking_secret", "")).strip()
    raw_otp = re.sub(r"\s+", "", str(data.get("otp_code", "")).strip())
    if not b_code or not t_sec or not re.match(r"^\d{6}$", raw_otp):
        return json_response(
            {"error": "booking_code, tracking_secret, and 6-digit email otp_code are required."},
            HTTPStatus.BAD_REQUEST,
        )

    rl = check_rate_limit(request, "claim_booking_acct", 10, 300, key=f"claim:{sess['user_id']}")
    if rl is not None:
        return rl

    with transaction.atomic():
        u = User.objects.filter(id=sess["user_id"]).values().first()
        claim_email, em_err = validate_email_addr(data.get("email") or (u["email"] if u else ""))
        if em_err or not claim_email:
            return json_response(
                {"error": em_err or "A verified email address is required to claim a guest booking."},
                HTTPStatus.BAD_REQUEST,
            )
        if u["email"] and u["email"].strip().lower() != claim_email:
            return json_response({"error": "Claim email must match your account email address."}, HTTPStatus.BAD_REQUEST)
        ok_otp, otp_err = orm_verify_and_consume_email_otp(claim_email, raw_otp, ("claim", "verify"))
        if not ok_otp:
            return json_response({"error": otp_err}, HTTPStatus.BAD_REQUEST)
        b = _get_booking_by_code(b_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not b["tracking_secret"] or not hmac.compare_digest(str(b["tracking_secret"]), t_sec):
            return json_response({"error": "Invalid tracking secret for this booking."}, HTTPStatus.FORBIDDEN)
        if b["user_id"] is not None and b["user_id"] != sess["user_id"]:
            return json_response({"error": "This booking is already claimed by another account."}, HTTPStatus.CONFLICT)

        Booking.objects.filter(id=b["id"]).update(user_id=sess["user_id"], updated_at=now_iso())
        if not u["email"]:
            User.objects.filter(id=sess["user_id"]).update(email=claim_email, email_verified=1)
        elif not u["email_verified"]:
            User.objects.filter(id=sess["user_id"]).update(email_verified=1)
        orm_log_audit(
            sess["user_id"],
            "customer",
            u["username"],
            "GUEST_BOOKING_CLAIMED",
            "booking",
            b_code,
            f"Claimed with tracking secret + OTP ({claim_email})",
        )
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_GET
@rate_limit_api("track", 40, 300)
def bookings_track_view(request):
    code = (request.GET.get("code") or "").strip().upper()
    phone = (request.GET.get("phone") or "").strip()
    t_sec = (request.GET.get("secret") or "").strip()
    sess = get_session(request)
    v_role = sess["role"] if sess else "public"
    v_uid = sess.get("user_id") if sess else None

    row = None
    if code:
        if not re.match(r"^[A-Z0-9\-]{4,24}$", code):
            return json_response({"error": "Invalid booking code format."}, HTTPStatus.BAD_REQUEST)
        row = _get_booking_by_code(code)
    elif phone:
        if not sess or sess["role"] not in ("customer", "admin"):
            return json_response(
                {"error": "Please track by booking code (e.g. MECH-1001), or sign in to look up by phone number."},
                HTTPStatus.UNAUTHORIZED,
            )
        norm_ph, ph_err = validate_bd_phone(phone)
        if ph_err:
            return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
        cands = phone_candidates(norm_ph)
        qs = Booking.objects.filter(customer_phone__in=cands) if cands else Booking.objects.none()
        if sess["role"] != "admin":
            qs = qs.filter(user_id=v_uid)
        row = qs.order_by("-id").values().first()
    else:
        return json_response({"error": "Booking code or valid Bangladesh phone number is required."}, HTTPStatus.BAD_REQUEST)

    if not row:
        return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
    eff_role = v_role
    if v_role == "workshop" and row["assigned_shop_id"] != sess.get("shop_id"):
        eff_role = "public"
    return json_response({
        "booking": orm_serialize_booking(row, viewer_role=eff_role, viewer_uid=v_uid, tracking_secret=t_sec)
    })


@require_GET
@rate_limit_api("api_get", 240, 60)
def bookings_share_view(request):
    code = (request.GET.get("code") or "").strip().upper()
    t_sec = (request.GET.get("secret") or "").strip()
    if not code or not t_sec:
        return json_response({"error": "Booking code and share secret are required."}, HTTPStatus.BAD_REQUEST)
    b = _get_booking_by_code(code)
    if not b or not hmac.compare_digest(str(b["tracking_secret"] or ""), t_sec):
        return json_response({"error": "Invalid share link."}, HTTPStatus.NOT_FOUND)
    sh_name = ""
    sh_zone = ZONE_LABELS.get(b["zone"], b["zone"])
    if b["assigned_shop_id"]:
        sh = PartnerShop.objects.filter(id=b["assigned_shop_id"]).values("shop_name", "zone").first()
        if sh:
            sh_name = sh["shop_name"]
            sh_zone = ZONE_LABELS.get(sh["zone"], sh["zone"])
    totals = compute_booking_approved_totals(b)
    return json_response({
        "share": {
            "booking_code": b["booking_code"],
            "service_mode": b["service_mode"],
            "vehicle_type": b["vehicle_type"],
            "vehicle_model": b["vehicle_model"] or "",
            "issue_category": b["issue_category"],
            "zone_label": ZONE_LABELS.get(b["zone"], b["zone"]),
            "status": b["status"],
            "repair_status": b["repair_status"],
            "payment_status": b["payment_status"],
            "assigned_shop_name": sh_name,
            "assigned_mechanic_name": b["assigned_mechanic_name"] or "",
            "workshop_area": sh_zone,
            "approved_total": totals["total"],
            "updated_at": b["updated_at"],
        }
    })


# ── Per-Booking Actions (/api/bookings/<code>/...) ───────────────────────────

@require_http_methods(["PATCH"])
@rate_limit_api("api_patch", 120, 60)
@role_required("admin", hide_as_not_found=True)
def booking_admin_patch_view(request, code):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    existing = _get_booking_by_code(norm_code)
    if not existing:
        return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)

    fields = {}
    if "status" in data and data["status"] in VALID_BOOKING_STATUSES:
        fields["status"] = data["status"]
    if "repair_status" in data and data["repair_status"] in VALID_REPAIR_STATUSES:
        fields["repair_status"] = data["repair_status"]
    if "assigned_shop_id" in data:
        new_shop_id = int(data["assigned_shop_id"]) if data["assigned_shop_id"] else None
        fields["assigned_shop_id"] = new_shop_id
        if new_shop_id and existing["status"] in ("REQUESTED", "SEARCHING_WORKSHOP"):
            fields.setdefault("status", "ACCEPTED")
            fields.setdefault("repair_status", "ACCEPTED")
            fields["accepted_at"] = now_iso()
    if "assigned_mechanic_name" in data:
        fields["assigned_mechanic_name"] = str(data["assigned_mechanic_name"]).strip()[:80]
    if "platform_commission" in data and data["platform_commission"] not in (None, ""):
        try:
            fields["platform_commission"] = parse_bdt_amount(
                data["platform_commission"], "Platform commission", max_val=500_000
            )
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    norm_ps = None
    if "shop_payout_status" in data and str(data["shop_payout_status"]).upper() in ("PENDING", "SETTLED"):
        norm_ps = str(data["shop_payout_status"]).upper()
        fields["shop_payout_status"] = norm_ps
    if "escalated_to_shop" in data:
        fields["escalated_to_shop"] = 1 if data["escalated_to_shop"] else 0
    if not fields:
        return json_response({"error": "No valid admin dispatch fields."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        fields["updated_at"] = now_iso()
        if norm_ps is not None:
            WorkshopSettlement.objects.filter(booking_id=existing["id"]).update(
                status=norm_ps,
                settled_by_admin_id=sess.get("user_id"),
                settled_at=now_iso() if norm_ps == "SETTLED" else "",
            )
        Booking.objects.filter(id=existing["id"]).update(**fields)
        if "status" in fields and fields["status"] != existing["status"]:
            orm_record_status_change(
                existing["id"],
                existing["status"],
                fields["status"],
                sess.get("user_id"),
                "admin",
                sess["username"],
                "Admin dispatch update",
            )
        orm_log_audit(
            sess.get("user_id"),
            "admin",
            sess["username"],
            "ADMIN_BOOKING_UPDATE",
            "booking",
            norm_code,
            json.dumps({k: v for k, v in fields.items() if k != "updated_at"}),
        )
        _hot_cache_clear()
        fresh = Booking.objects.filter(id=existing["id"]).values().first()
        return json_response({"booking": orm_serialize_booking(fresh, viewer_role="admin")})


@require_GET
@rate_limit_api("api_get", 240, 60)
def booking_invoice_view(request, code):
    norm_code = str(code or "").strip().upper()
    t_sec = (request.GET.get("secret") or "").strip()
    sess = get_session(request)
    b = _get_booking_by_code(norm_code)
    if not b:
        return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
    allowed = False
    if sess and (sess["role"] == "admin" or (sess["role"] == "workshop" and b["assigned_shop_id"] == sess.get("shop_id"))):
        allowed = True
    elif _is_owner(b, sess=sess, tracking_secret=t_sec):
        allowed = True
    if not allowed:
        return json_response({"error": "Not authorised to view this invoice."}, HTTPStatus.FORBIDDEN)
    sb = orm_serialize_booking(
        b,
        viewer_role=sess["role"] if sess else "customer",
        viewer_uid=sess.get("user_id") if sess else b["user_id"],
        tracking_secret=t_sec,
    )
    return json_response({"invoice": sb})


@require_http_methods(["GET", "POST"])
def booking_messages_view(request, code):
    norm_code = str(code or "").strip().upper()
    sess = get_session(request)

    if request.method == "GET":
        rl = rate_limit_api("api_get", 240, 60)(lambda req: None)(request)
        if rl is not None:
            return rl
        t_sec = (request.GET.get("secret") or "").strip()
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        allowed = False
        if sess and (sess["role"] == "admin" or (sess["role"] == "workshop" and b["assigned_shop_id"] == sess.get("shop_id"))):
            allowed = True
        elif _is_owner(b, sess=sess, tracking_secret=t_sec):
            allowed = True
        if not allowed:
            return json_response({"error": "Not authorised to view booking chat."}, HTTPStatus.FORBIDDEN)
        msgs = list(BookingMessage.objects.filter(booking_id=b["id"]).order_by("id").values()[:80])
        return json_response({"messages": msgs, "booking_code": norm_code})

    rl = rate_limit_api("api_post", 120, 60)(lambda req: None)(request)
    if rl is not None:
        return rl
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    msg_text = str(data.get("message", "")).strip()[:500]
    t_sec = str(data.get("tracking_secret", "")).strip()
    if len(msg_text) < 1:
        return json_response({"error": "Message cannot be empty."}, HTTPStatus.BAD_REQUEST)

    b = _get_booking_by_code(norm_code)
    if not b:
        return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
    sender_role = ""
    sender_name = b["customer_name"]
    if sess and sess["role"] == "workshop" and b["assigned_shop_id"] == sess.get("shop_id"):
        sender_role = "workshop"
        sh_name = PartnerShop.objects.filter(id=sess["shop_id"]).values_list("shop_name", flat=True).first()
        sender_name = sh_name or sess["username"]
    elif sess and sess["role"] == "admin":
        sender_role = "admin"
        sender_name = "MECH Support"
    elif _is_owner(b, sess=sess, tracking_secret=t_sec):
        sender_role = "customer"
        sender_name = b["customer_name"]
    else:
        return json_response({"error": "Not authorised to send message on this booking."}, HTTPStatus.FORBIDDEN)

    with transaction.atomic():
        m_obj = BookingMessage.objects.create(
            booking_id=b["id"],
            sender_role=sender_role,
            sender_name=sender_name,
            message=msg_text,
            created_at=now_iso(),
        )
        if sender_role == "customer" and b["assigned_shop_id"]:
            orm_create_notification(
                role="workshop", shop_id=b["assigned_shop_id"], booking_code=norm_code, category="chat",
                title=f"Message from {sender_name} ({norm_code})", message=msg_text[:140],
            )
        elif sender_role in ("workshop", "admin"):
            orm_create_notification(
                user_id=b["user_id"], role="customer", booking_code=norm_code, category="chat",
                title=f"Message from {sender_name} ({norm_code})", message=msg_text[:140],
            )
        Booking.objects.filter(id=b["id"]).update(updated_at=now_iso())
        _hot_cache_clear()
        return json_response({"message": BookingMessage.objects.filter(id=m_obj.id).values().first()}, HTTPStatus.CREATED)


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_cancel_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] == "workshop":
        return json_response(
            {"error": "Workshops cannot cancel customer bookings directly; use Decline/Release instead."},
            HTTPStatus.FORBIDDEN,
        )
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp
    norm_code = str(code or "").strip().upper()
    reason = str(data.get("reason", "Cancelled by customer")).strip()[:250]
    t_sec = str(data.get("tracking_secret", "")).strip()

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec) and (not sess or sess["role"] != "admin"):
            return json_response({"error": "Not authorised to cancel this booking."}, HTTPStatus.FORBIDDEN)
        if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] in ("REPAIR_COMPLETED", "COMPLETED"):
            return json_response({"error": "Cannot cancel after repair work has begun or finished."}, HTTPStatus.BAD_REQUEST)
        old_vids = list(VoucherRedemption.objects.filter(booking_id=b["id"]).values_list("voucher_id", flat=True))
        VoucherRedemption.objects.filter(booking_id=b["id"]).delete()
        for ov_id in old_vids:
            orm_sync_voucher_used_count(ov_id)
        Booking.objects.filter(id=b["id"]).update(status="CANCELLED", updated_at=now_iso())
        orm_record_status_change(
            b["id"], b["status"], "CANCELLED",
            sess.get("user_id") if sess else None,
            sess["role"] if sess else "customer",
            b["customer_name"],
            reason,
        )
        _hot_cache_clear()
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_decline_repair_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] in ("workshop", "admin"):
        return json_response({"error": "Only the customer can decline repair after inspection."}, HTTPStatus.FORBIDDEN)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp
    norm_code = str(code or "").strip().upper()
    note = str(data.get("note", "Customer chose not to proceed with repair after inspection")).strip()[:300]
    t_sec = str(data.get("tracking_secret", "")).strip()

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Only the booking owner can decline repair."}, HTTPStatus.FORBIDDEN)
        if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] in ("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR"):
            return json_response({"error": "Cannot close without repair at this stage."}, HTTPStatus.BAD_REQUEST)
        t = now_iso()
        AdditionalVisitRequest.objects.filter(booking_id=b["id"], status="PENDING_CUSTOMER").update(
            status="DECLINED", customer_choice="DECLINE_REPAIR", customer_note=note, responded_at=t
        )
        actor_uid = sess.get("user_id") if sess else b["user_id"]
        closed_totals = _close_without_repair(b, actor_uid, note, f"Declined repair. {note}".strip())
        orm_log_audit(actor_uid, "customer", b["customer_name"], "CLOSED_WITHOUT_REPAIR", "booking", b["booking_code"], f"Due=৳{closed_totals['total']}")
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_quote_response_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] in ("workshop", "admin"):
        return json_response(
            {"error": f"Signed in as {sess['role']} ({sess['username']}). Only the Customer can respond to quotations."},
            HTTPStatus.FORBIDDEN,
        )
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    action = str(data.get("action", "")).strip().lower()
    note = str(data.get("note", "")).strip()[:300]
    t_sec = str(data.get("tracking_secret", "")).strip()
    if action not in ("approve", "reject", "clarify"):
        return json_response({"error": "Action must be approve, reject, or clarify."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Only the customer who owns this booking can respond to quotations."}, HTTPStatus.FORBIDDEN)
        if b["quote_status"] not in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"):
            return json_response({"error": "No quotation is currently awaiting your response."}, HTTPStatus.BAD_REQUEST)

        actor_uid = sess.get("user_id") if sess else b["user_id"]
        if action == "approve":
            if not data.get("updated_consent_accepted"):
                return json_response(
                    {"error": "Please confirm your consent to the itemized billing breakdown before approving."},
                    HTTPStatus.BAD_REQUEST,
                )
            qv = orm_approve_pending_quotation(b, actor_user_id=actor_uid, actor_name=b["customer_name"], note=note)
            if not qv:
                return json_response({"error": "Pending quotation record not found."}, HTTPStatus.BAD_REQUEST)
            AdditionalVisitRequest.objects.filter(booking_id=b["id"], status="PENDING_CUSTOMER").update(
                status="APPROVED", customer_choice="APPROVE_SECOND_VISIT", customer_note=note, responded_at=now_iso()
            )
            if b["assigned_shop_id"]:
                orm_create_notification(
                    role="workshop",
                    shop_id=b["assigned_shop_id"],
                    booking_code=norm_code,
                    category="quote",
                    title=f"Quotation V{qv['version_num']} Approved ({norm_code})",
                    message=f"{b['customer_name']} approved ৳{qv['new_total']}. You may proceed with the repair.",
                )
        elif action == "clarify":
            if not note:
                return json_response({"error": "Please write your clarification question for the workshop."}, HTTPStatus.BAD_REQUEST)
            t = now_iso()
            QuotationVersion.objects.filter(
                booking_id=b["id"], status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED")
            ).update(status="CLARIFICATION_REQUESTED", customer_action_by=actor_uid, customer_action_at=t, customer_note=note)
            Booking.objects.filter(id=b["id"]).update(
                quote_status="CLARIFICATION_REQUESTED", status="AWAITING_CUSTOMER_APPROVAL", updated_at=t
            )
            orm_record_status_change(b["id"], b["status"], "AWAITING_CUSTOMER_APPROVAL", actor_uid, "customer", b["customer_name"], f"Customer requested clarification: {note}")
        else:
            t = now_iso()
            b_st = "DISPUTED" if data.get("dispute") else "IN_PROGRESS"
            QuotationVersion.objects.filter(
                booking_id=b["id"], status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED")
            ).update(status="REJECTED", customer_action_by=actor_uid, customer_action_at=t, customer_note=note)
            Booking.objects.filter(id=b["id"]).update(
                quote_status="REJECTED", repair_status="INSPECTION_IN_PROGRESS", status=b_st, updated_at=t
            )
            orm_record_status_change(b["id"], b["status"], b_st, actor_uid, "customer", b["customer_name"], f"Customer rejected proposed quotation {note}".strip())
            orm_log_audit(actor_uid, "customer", b["customer_name"], "QUOTATION_REJECTED", "booking", b["booking_code"], note or "Rejected revised quote")

        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_second_visit_response_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] in ("workshop", "admin"):
        return json_response({"error": "Only the customer can respond to a second-visit request."}, HTTPStatus.FORBIDDEN)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    choice = str(data.get("choice", "")).strip().upper()
    note = str(data.get("note", "")).strip()[:300]
    t_sec = str(data.get("tracking_secret", "")).strip()
    if choice not in ("APPROVE_SECOND_VISIT", "REQUEST_TOWING_QUOTE", "DECLINE_REPAIR"):
        return json_response(
            {"error": "Choice must be APPROVE_SECOND_VISIT, REQUEST_TOWING_QUOTE, or DECLINE_REPAIR."},
            HTTPStatus.BAD_REQUEST,
        )

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
        sv = AdditionalVisitRequest.objects.filter(booking_id=b["id"], status="PENDING_CUSTOMER").order_by("-id").values().first()
        if not sv:
            return json_response({"error": "No pending second-visit request found."}, HTTPStatus.BAD_REQUEST)

        t = now_iso()
        actor_uid = sess.get("user_id") if sess else b["user_id"]
        if choice == "APPROVE_SECOND_VISIT":
            if not data.get("updated_consent_accepted"):
                return json_response({"error": "Please accept the updated second-visit billing consent checkbox."}, HTTPStatus.BAD_REQUEST)
            AdditionalVisitRequest.objects.filter(id=sv["id"]).update(
                status="APPROVED", customer_choice=choice, customer_note=note, responded_at=t
            )
            orm_approve_pending_quotation(b, actor_user_id=actor_uid, actor_name=b["customer_name"], note=note or "Approved second visit")
        elif choice == "REQUEST_TOWING_QUOTE":
            req_msg = note or "Customer requested a workshop-transfer / towing quotation instead of on-site second visit."
            AdditionalVisitRequest.objects.filter(id=sv["id"]).update(
                status="TOWING_QUOTE_REQUESTED", customer_choice=choice, customer_note=req_msg, responded_at=t
            )
            QuotationVersion.objects.filter(
                booking_id=b["id"], status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED")
            ).update(status="CLARIFICATION_REQUESTED", customer_note=req_msg, customer_action_at=t)
            Booking.objects.filter(id=b["id"]).update(
                quote_status="CLARIFICATION_REQUESTED", status="AWAITING_CUSTOMER_APPROVAL", updated_at=t
            )
            orm_record_status_change(b["id"], b["status"], "AWAITING_CUSTOMER_APPROVAL", actor_uid, "customer", b["customer_name"], req_msg)
        else:
            AdditionalVisitRequest.objects.filter(id=sv["id"]).update(
                status="DECLINED", customer_choice="DECLINE_REPAIR", customer_note=note or "Declined second visit & repair", responded_at=t
            )
            _close_without_repair(b, actor_uid, note or "Declined second visit", "Declined second visit; closed with visit/diagnosis fee")

        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_apply_voucher_view(request, code):
    sess = get_session(request)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    v_code = str(data.get("voucher_code", "")).strip().upper()
    t_sec = str(data.get("tracking_secret", "")).strip()

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec) and (not sess or sess["role"] != "admin"):
            return json_response({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
        if b["payment_status"] in ("PAYMENT_VERIFICATION_PENDING", "PAID"):
            return json_response({"error": "Cannot apply voucher after payment has been submitted or verified."}, HTTPStatus.BAD_REQUEST)

        pq = (
            QuotationVersion.objects.filter(
                booking_id=b["id"], status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED")
            )
            .order_by("-version_num")
            .values()
            .first()
        )
        approved_sub_after_mem = max(
            0,
            int(b["visit_fee"]) + int(b["diagnosis_fee"] or 0) + int(b["additional_visit_fee"] or 0)
            + int(b["parts_cost"]) + int(b["labor_cost"]) + int(b["inspection_charge"])
            + int(b["other_charges"]) - int(b["membership_discount"] or 0),
        )
        check_sub = approved_sub_after_mem
        if pq:
            check_sub = max(
                approved_sub_after_mem,
                int(pq["visit_fee"]) + int(pq["diagnosis_fee"] or 0) + int(pq["additional_visit_fee"] or 0)
                + int(pq["parts_cost"]) + int(pq["labor_cost"]) + int(pq["inspection_charge"])
                + int(pq["other_charges"]) - int(pq["membership_discount"] or 0),
            )

        v_row, _, err = orm_validate_voucher(
            v_code, check_sub, user_id=b["user_id"], phone=b["customer_phone"], exclude_booking_id=b["id"]
        )
        if err:
            return json_response({"error": err}, HTTPStatus.BAD_REQUEST)

        approved_disc = compute_voucher_discount(v_row, approved_sub_after_mem)
        old_vids = list(VoucherRedemption.objects.filter(booking_id=b["id"]).values_list("voucher_id", flat=True))
        VoucherRedemption.objects.filter(booking_id=b["id"]).delete()
        VoucherRedemption.objects.create(
            voucher_id=v_row["id"],
            user_id=b["user_id"],
            phone_norm=normalize_phone(b["customer_phone"]),
            booking_id=b["id"],
            discount_applied=approved_disc,
            created_at=now_iso(),
        )
        for ov_id in old_vids:
            orm_sync_voucher_used_count(ov_id)
        orm_sync_voucher_used_count(v_row["id"])
        Booking.objects.filter(id=b["id"]).update(voucher_code=v_row["code"], voucher_discount=approved_disc, updated_at=now_iso())

        if pq:
            pq_sub_after_mem = max(
                0,
                int(pq["visit_fee"]) + int(pq["diagnosis_fee"] or 0) + int(pq["additional_visit_fee"] or 0)
                + int(pq["parts_cost"]) + int(pq["labor_cost"]) + int(pq["inspection_charge"])
                + int(pq["other_charges"]) - int(pq["membership_discount"] or 0),
            )
            pq_disc = compute_voucher_discount(v_row, pq_sub_after_mem)
            pq_tot = compute_totals(
                visit_fee=pq["visit_fee"],
                diagnosis_fee=pq["diagnosis_fee"],
                additional_visit_fee=pq["additional_visit_fee"],
                parts_cost=pq["parts_cost"],
                labor_cost=pq["labor_cost"],
                inspection_charge=pq["inspection_charge"],
                other_charges=pq["other_charges"],
                membership_discount=pq["membership_discount"],
                voucher_discount=pq_disc,
            )
            QuotationVersion.objects.filter(id=pq["id"]).update(
                voucher_discount=pq_tot["voucher_discount"], new_total=pq_tot["total"]
            )

        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop", "admin", "customer")
def booking_photos_view(request, code):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    photo_type = str(data.get("photo_type", "BEFORE_SERVICE")).strip().upper()
    caption = str(data.get("caption", "")).strip()[:200]
    if photo_type not in ("CUSTOMER_ISSUE", "BEFORE_SERVICE", "AFTER_SERVICE"):
        return json_response({"error": "Invalid photo type."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if sess["role"] == "workshop" and b["assigned_shop_id"] != sess["shop_id"]:
            return json_response({"error": "Booking not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
        if sess["role"] == "customer" and (photo_type != "CUSTOMER_ISSUE" or not _is_owner(b, sess=sess)):
            return json_response({"error": "Customers may only upload issue photos on their own booking."}, HTTPStatus.FORBIDDEN)

        try:
            fpath = save_photo_data_url(data.get("photo_data", ""), b["booking_code"], tag=photo_type.lower())
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        if not fpath:
            return json_response({"error": "Valid photo data is required."}, HTTPStatus.BAD_REQUEST)

        t = now_iso()
        WorkPhoto.objects.create(
            booking_id=b["id"],
            photo_type=photo_type,
            file_path=fpath,
            uploaded_by_user_id=sess.get("user_id"),
            uploaded_by_role=sess["role"],
            caption=caption,
            created_at=t,
        )
        if photo_type == "BEFORE_SERVICE":
            Booking.objects.filter(id=b["id"]).update(before_photo_path=fpath, updated_at=t)
        elif photo_type == "AFTER_SERVICE":
            Booking.objects.filter(id=b["id"]).update(after_photo_path=fpath, updated_at=t)
        elif photo_type == "CUSTOMER_ISSUE" and not b["photo_path"]:
            Booking.objects.filter(id=b["id"]).update(photo_path=fpath, updated_at=t)

        row = Booking.objects.filter(id=b["id"]).values().first()
        return json_response({
            "booking": orm_serialize_booking(row, viewer_role=sess["role"], viewer_uid=sess.get("user_id"))
        })


@require_POST
@rate_limit_api("sensitive_post", 40, 300)
@role_required("workshop", "admin")
def booking_submit_completion_view(request, code):
    sess = request.mech_session
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    entered_otp = validate_otp_digits(data.get("otp", ""))
    completion_notes = str(data.get("completion_notes", "")).strip()[:500]
    if not entered_otp:
        return json_response({"error": "Please enter a valid 4-digit numeric OTP."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if sess["role"] == "workshop" and b["assigned_shop_id"] != sess["shop_id"]:
            return json_response({"error": "Not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
        if b["otp_used"] or b["otp_verified"] or b["repair_status"] == "REPAIR_COMPLETED":
            return json_response({"error": "Repair completion OTP has already been verified and invalidated for this booking."}, HTTPStatus.BAD_REQUEST)
        if b["quote_status"] in ("PENDING_CUSTOMER", "REJECTED", "CLARIFICATION_REQUESTED") or b["repair_status"] == "SECOND_VISIT_APPROVAL_PENDING":
            return json_response({"error": "Cannot complete repair while an unapproved quotation or second-visit awaits customer approval."}, HTTPStatus.BAD_REQUEST)
        if b["otp_attempts"] >= 5 and sess["role"] != "admin":
            return json_response({"error": "OTP locked after 5 wrong attempts. Contact MECH Admin to issue a fresh OTP."}, HTTPStatus.TOO_MANY_REQUESTS)

        after_path = b["after_photo_path"]
        if data.get("after_photo_data"):
            try:
                after_path = save_photo_data_url(data["after_photo_data"], b["booking_code"], tag="after_service")
            except ValueError as exc:
                return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            WorkPhoto.objects.create(
                booking_id=b["id"],
                photo_type="AFTER_SERVICE",
                file_path=after_path,
                uploaded_by_user_id=sess.get("user_id"),
                uploaded_by_role=sess["role"],
                caption="After-service photo",
                created_at=now_iso(),
            )
            Booking.objects.filter(id=b["id"]).update(after_photo_path=after_path)

        if not after_path:
            return json_response({"error": "An After-Service photo is mandatory before verifying completion OTP."}, HTTPStatus.BAD_REQUEST)
        if not completion_notes and not b["completion_notes"]:
            return json_response({"error": "Please enter repair completion notes summarising the work completed."}, HTTPStatus.BAD_REQUEST)

        if not b["completion_code"] or not hmac.compare_digest(entered_otp, str(b["completion_code"])):
            new_att = int(b["otp_attempts"]) + 1
            Booking.objects.filter(id=b["id"]).update(otp_attempts=new_att, updated_at=now_iso())
            return json_response({"error": f"Invalid 4-digit OTP ({max(0, 5 - new_att)} attempts remaining)."}, HTTPStatus.BAD_REQUEST)

        t = now_iso()
        w_days = int(b["warranty_days"] or 3)
        w_exp = (dhaka_now() + timedelta(days=w_days)).strftime("%Y-%m-%d")
        w_terms = f"{w_days}-day MECH Workmanship Warranty on approved repair items; excludes physical damage or unrelated wear."
        final_notes = completion_notes or b["completion_notes"]
        next_overall = "COMPLETED" if b["payment_status"] == "PAID" else "REPAIR_COMPLETED"
        next_pay = "PAID" if b["payment_status"] == "PAID" else "PAYMENT_PENDING"

        Booking.objects.filter(id=b["id"]).update(
            otp_verified=1,
            otp_used=1,
            completion_code="",
            completion_notes=final_notes,
            completed_repair_at=t,
            repair_status="REPAIR_COMPLETED",
            status=next_overall,
            payment_status=next_pay,
            warranty_expires_at=w_exp,
            warranty_terms=w_terms,
            updated_at=t,
        )
        orm_record_status_change(
            b["id"], b["status"], next_overall, sess.get("user_id"), sess["role"], sess["username"],
            f"Repair completed & OTP verified. Notes: {final_notes}",
        )
        orm_log_audit(sess.get("user_id"), sess["role"], sess["username"], "REPAIR_COMPLETED_OTP_VERIFIED", "booking", b["booking_code"], final_notes)
        row = Booking.objects.filter(id=b["id"]).values().first()
        return json_response({
            "booking": orm_serialize_booking(row, viewer_role=sess["role"], viewer_uid=sess.get("user_id"))
        })


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_switch_workshop_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] == "workshop":
        return json_response({"error": "Only the customer can select a replacement workshop."}, HTTPStatus.FORBIDDEN)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    t_sec = str(data.get("tracking_secret", "")).strip()
    try:
        new_shop_id = int(data.get("shop_id") or 0)
    except Exception:
        return json_response({"error": "Valid workshop shop_id is required."}, HTTPStatus.BAD_REQUEST)
    if new_shop_id <= 0:
        return json_response({"error": "Please select an eligible workshop."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Not authorised to modify this booking."}, HTTPStatus.FORBIDDEN)
        if b["assigned_shop_id"] is not None and b["status"] not in ("REJECTED", "SEARCHING_WORKSHOP", "APPOINTMENT_PROPOSED"):
            return json_response({"error": "Workshop has already accepted this job. Cancel first if you wish to change workshops."}, HTTPStatus.BAD_REQUEST)
        shop = PartnerShop.objects.filter(id=new_shop_id, is_suspended=0, commission_paused=0).values().first()
        if not shop:
            return json_response({"error": "Selected workshop is currently unavailable."}, HTTPStatus.BAD_REQUEST)
        ok_cap, cap_err = orm_shop_meets_booking_capabilities(shop, b)
        if not ok_cap:
            return json_response({"error": cap_err}, HTTPStatus.BAD_REQUEST)
        sh_clean = sanitize_shop(shop)
        if orm_get_shop_active_jobs_count(shop["id"]) >= sh_clean["max_active_jobs"]:
            return json_response({"error": f"{shop['shop_name']} is currently at full booking capacity."}, HTTPStatus.CONFLICT)

        t = now_iso()
        sos_deadline = (
            (dhaka_now() + timedelta(minutes=sh_clean["response_window_mins"])).isoformat(timespec="seconds")
            if b["service_mode"] == "roadside"
            else ""
        )
        snap_rate, snap_base = orm_resolve_shop_commission_rule(shop_id=new_shop_id)
        Booking.objects.filter(id=b["id"]).update(
            preferred_shop_id=new_shop_id,
            assigned_shop_id=None,
            status="SEARCHING_WORKSHOP",
            rejection_reason="",
            appointment_status="",
            sos_response_deadline=sos_deadline,
            commission_rate_snapshot=snap_rate,
            commission_base_snapshot=snap_base,
            updated_at=t,
        )
        actor_uid = sess.get("user_id") if sess else b["user_id"]
        orm_record_status_change(b["id"], b["status"], "SEARCHING_WORKSHOP", actor_uid, "customer", b["customer_name"], f"Customer selected replacement workshop: {shop['shop_name']}")
        orm_create_notification(
            role="workshop", shop_id=new_shop_id, booking_code=norm_code, category="new_request",
            title=f"New {b['service_mode'].upper()} Request {norm_code}",
            message=f"{b['customer_name']} selected your workshop for {b['issue_category']}.",
        )
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_respond_appointment_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] == "workshop":
        return json_response({"error": "Workshops cannot approve their own appointment proposals."}, HTTPStatus.FORBIDDEN)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    decision = str(data.get("decision", "")).strip().lower()
    t_sec = str(data.get("tracking_secret", "")).strip()
    if decision not in ("accept", "decline"):
        return json_response({"error": "Decision must be 'accept' or 'decline'."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
        if b["status"] != "APPOINTMENT_PROPOSED" and b["appointment_status"] != "PROPOSED":
            return json_response({"error": "No pending appointment proposal found for this booking."}, HTTPStatus.BAD_REQUEST)

        t = now_iso()
        prev_shop_id = b["assigned_shop_id"]
        actor_uid = sess.get("user_id") if sess else b["user_id"]
        if decision == "accept":
            new_date = b["proposed_date"] or b["scheduled_date"]
            new_slot = b["proposed_slot"] or b["scheduled_slot"]
            Booking.objects.filter(id=b["id"]).update(
                scheduled_date=new_date,
                scheduled_slot=new_slot,
                appointment_status="CONFIRMED",
                status="ACCEPTED",
                repair_status="ACCEPTED",
                accepted_at=t,
                updated_at=t,
            )
            orm_record_status_change(b["id"], b["status"], "ACCEPTED", actor_uid, "customer", b["customer_name"], f"Customer accepted proposed appointment: {new_date} {new_slot}".strip())
            if prev_shop_id:
                orm_create_notification(
                    role="workshop", shop_id=prev_shop_id, booking_code=norm_code, category="appointment",
                    title=f"Appointment Confirmed ({norm_code})",
                    message=f"{b['customer_name']} accepted your proposed slot ({new_date} {new_slot}).",
                )
        else:
            Booking.objects.filter(id=b["id"]).update(
                assigned_shop_id=None,
                preferred_shop_id=None,
                appointment_status="DECLINED",
                status="SEARCHING_WORKSHOP",
                repair_status="NOT_STARTED",
                updated_at=t,
            )
            orm_record_status_change(b["id"], b["status"], "SEARCHING_WORKSHOP", actor_uid, "customer", b["customer_name"], "Customer declined proposed appointment time; ready to select another workshop")
            if prev_shop_id:
                orm_create_notification(
                    role="workshop", shop_id=prev_shop_id, booking_code=norm_code, category="appointment",
                    title=f"Proposed Slot Declined ({norm_code})",
                    message=f"{b['customer_name']} declined the proposed time for {norm_code}.",
                )
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_ack_handover_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] == "workshop":
        return json_response({"error": "Only the customer can acknowledge vehicle handover."}, HTTPStatus.FORBIDDEN)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    t_sec = str(data.get("tracking_secret", "")).strip()
    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
        ho = VehicleHandover.objects.filter(booking_id=b["id"]).values().first()
        if not ho:
            return json_response({"error": "No vehicle handover record has been submitted by the workshop yet."}, HTTPStatus.BAD_REQUEST)
        td_auth = 1 if data.get("test_drive_authorized", ho["test_drive_authorized"]) else 0
        t = now_iso()
        VehicleHandover.objects.filter(id=ho["id"]).update(
            customer_acknowledged=1, customer_acknowledged_at=t, test_drive_authorized=td_auth, updated_at=t
        )
        orm_log_audit(sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], "VEHICLE_HANDOVER_ACKNOWLEDGED", "booking", norm_code, f"test_drive_authorized={td_auth}")
        if b["assigned_shop_id"]:
            orm_create_notification(
                role="workshop", shop_id=b["assigned_shop_id"], booking_code=norm_code, category="handover",
                title=f"Vehicle Handover Acknowledged ({norm_code})",
                message=f"{b['customer_name']} acknowledged intake condition (Test drive: {'Authorised' if td_auth else 'Not authorised'}).",
            )
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_submit_payment_view(request, code):
    sess = get_session(request)
    if sess and sess["role"] == "workshop":
        return json_response(
            {"error": "Switch to Customer account to submit customer payment, or use 'Record Cash Received' in Workshop portal."},
            HTTPStatus.FORBIDDEN,
        )
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    norm_code = str(code or "").strip().upper()
    method = str(data.get("payment_method", "Cash")).strip()
    tx_ref = str(data.get("transaction_ref", "")).strip()[:64]
    t_sec = str(data.get("tracking_secret", "")).strip()
    if method not in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer"):
        return json_response(
            {"error": "Invalid payment method. Choose Cash, bKash_Manual, Nagad_Manual, or Bank_Transfer."},
            HTTPStatus.BAD_REQUEST,
        )
    if method != "Cash" and len(tx_ref) < 4:
        return json_response(
            {"error": "Please enter your bKash/Nagad/Bank Transaction Reference (at least 4 characters)."},
            HTTPStatus.BAD_REQUEST,
        )

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
        if b["payment_status"] == "PAID":
            return json_response({"error": "This booking is already marked PAID."}, HTTPStatus.BAD_REQUEST)
        if b["repair_status"] not in ("REPAIR_COMPLETED", "CLOSED_WITHOUT_REPAIR"):
            return json_response(
                {"error": "Workshop must verify your 4-digit completion OTP after finishing repair before final payment."},
                HTTPStatus.BAD_REQUEST,
            )

        totals = compute_booking_approved_totals(b)
        t = now_iso()
        actor_uid = sess.get("user_id") if sess else b["user_id"]
        if method == "Cash" and b["workshop_cash_received"]:
            final_st = "CLOSED_WITHOUT_REPAIR" if b["repair_status"] == "CLOSED_WITHOUT_REPAIR" else "COMPLETED"
            updated = Booking.objects.filter(id=b["id"]).exclude(payment_status="PAID").update(
                payment_method="Cash", payment_status="PAID", status=final_st, updated_at=t
            )
            if updated != 1:
                return json_response({"error": "This booking is already marked PAID."}, HTTPStatus.BAD_REQUEST)
            existing_cash_p = Payment.objects.filter(
                booking_id=b["id"], status="PAYMENT_VERIFICATION_PENDING"
            ).order_by("-id").values("id").first()
            if existing_cash_p:
                Payment.objects.filter(id=existing_cash_p["id"]).update(
                    status="PAID", verification_note="Confirmed by both Workshop & Customer (Cash)", verified_at=t
                )
            else:
                Payment.objects.create(
                    booking_id=b["id"],
                    invoice_number=b["invoice_number"] or f"INV-{b['booking_code']}",
                    payment_method="Cash",
                    transaction_ref="CASH_CONFIRMED_BOTH",
                    amount=totals["total"],
                    status="PAID",
                    submitted_by_user_id=actor_uid,
                    verification_note="Confirmed by Workshop & Customer",
                    verified_at=t,
                    created_at=t,
                )
            orm_upsert_workshop_settlement(b, totals["total"])
            orm_notify_payment_disbursed(b, totals["total"], "Cash")
            orm_record_status_change(b["id"], b["status"], final_st, actor_uid, "customer", b["customer_name"], f"Cash payment ৳{totals['total']} confirmed by both parties")
        else:
            if b["payment_status"] == "PAYMENT_VERIFICATION_PENDING":
                return json_response({"error": "Payment is already awaiting verification."}, HTTPStatus.BAD_REQUEST)
            updated = Booking.objects.filter(id=b["id"], payment_status="PAYMENT_PENDING").update(
                payment_method=method, payment_status="PAYMENT_VERIFICATION_PENDING", updated_at=t
            )
            if updated != 1:
                return json_response({"error": "Payment is already submitted or settled."}, HTTPStatus.BAD_REQUEST)
            Payment.objects.create(
                booking_id=b["id"],
                invoice_number=b["invoice_number"] or f"INV-{b['booking_code']}",
                payment_method=method,
                transaction_ref=tx_ref or "CASH_AT_WORKSHOP",
                amount=totals["total"],
                status="PAYMENT_VERIFICATION_PENDING",
                submitted_by_user_id=actor_uid,
                created_at=t,
            )
            orm_record_status_change(b["id"], b["status"], b["status"], actor_uid, "customer", b["customer_name"], f"Payment submitted via {method} (৳{totals['total']})")

        _hot_cache_clear()
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_rate_view(request, code):
    sess = get_session(request)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp
    norm_code = str(code or "").strip().upper()
    try:
        score = int(data.get("rating") or 0)
    except Exception:
        score = 0
    comment = str(data.get("comment", "")).strip()[:500]
    t_sec = str(data.get("tracking_secret", "")).strip()
    if score < 1 or score > 5:
        return json_response({"error": "Rating must be between 1 and 5 stars."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Only the customer can rate this service."}, HTTPStatus.FORBIDDEN)
        if b["status"] != "COMPLETED":
            return json_response({"error": "Ratings can only be submitted after booking is COMPLETED."}, HTTPStatus.BAD_REQUEST)
        if b["rating_score"] is not None:
            return json_response({"error": "A verified review has already been submitted for this booking."}, HTTPStatus.BAD_REQUEST)
        Booking.objects.filter(id=b["id"]).update(rating_score=score, rating_comment=comment, rated_at=now_iso())
        if b["assigned_shop_id"]:
            orm_create_notification(
                role="workshop", shop_id=b["assigned_shop_id"], booking_code=norm_code, category="review",
                title=f"New {score}-Star Customer Review ({norm_code})",
                message=comment or f"{b['customer_name']} rated your service {score}/5.",
            )
        _hot_cache_clear()
        return json_response({"booking": _reload_serialized_customer(b["id"])})


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_complaints_view(request, code):
    sess = get_session(request)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp
    norm_code = str(code or "").strip().upper()
    cat = str(data.get("category", "BILLING_DISPUTE")).strip().upper()[:50]
    desc = str(data.get("description", "")).strip()[:600]
    t_sec = str(data.get("tracking_secret", "")).strip()
    if len(desc) < 4:
        return json_response({"error": "Please describe your complaint (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
        actor_uid = sess.get("user_id") if sess else b["user_id"]
        t = now_iso()
        Complaint.objects.create(
            booking_id=b["id"], user_id=actor_uid, category=cat, description=desc, status="OPEN", created_at=t
        )
        if cat == "BILLING_DISPUTE" and b["status"] not in ("COMPLETED", "CLOSED_WITHOUT_REPAIR"):
            Booking.objects.filter(id=b["id"]).update(status="DISPUTED", updated_at=t)
            orm_record_status_change(b["id"], b["status"], "DISPUTED", actor_uid, "customer", b["customer_name"], f"Dispute opened: {desc}")
        else:
            Booking.objects.filter(id=b["id"]).update(updated_at=t)
        orm_create_notification(role="admin", booking_code=norm_code, category="complaint", title=f"Customer Complaint ({norm_code}): {cat}", message=desc[:200])
        if b["assigned_shop_id"]:
            orm_create_notification(role="workshop", shop_id=b["assigned_shop_id"], booking_code=norm_code, category="complaint", title=f"Complaint Filed ({norm_code})", message=f"{cat}: {desc[:180]}")
        return json_response({"booking": _reload_serialized_customer(b["id"])}, HTTPStatus.CREATED)


@require_POST
@rate_limit_api("api_post", 120, 60)
def booking_warranty_claim_view(request, code):
    sess = get_session(request)
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp
    norm_code = str(code or "").strip().upper()
    desc = str(data.get("issue_description", "")).strip()[:600]
    t_sec = str(data.get("tracking_secret", "")).strip()
    if len(desc) < 4:
        return json_response({"error": "Describe the recurring issue for warranty review."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b or b["status"] != "COMPLETED":
            return json_response({"error": "Warranty claims apply only to completed bookings."}, HTTPStatus.BAD_REQUEST)
        if not _is_owner(b, sess=sess, tracking_secret=t_sec):
            return json_response({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
        actor_uid = sess.get("user_id") if sess else b["user_id"]
        t = now_iso()
        WarrantyClaim.objects.create(
            booking_id=b["id"], user_id=actor_uid, issue_description=desc, status="SUBMITTED", created_at=t
        )
        Booking.objects.filter(id=b["id"]).update(updated_at=t)
        orm_create_notification(role="admin", booking_code=norm_code, category="warranty", title=f"Warranty Claim Submitted ({norm_code})", message=desc[:200])
        if b["assigned_shop_id"]:
            orm_create_notification(role="workshop", shop_id=b["assigned_shop_id"], booking_code=norm_code, category="warranty", title=f"Warranty Claim ({norm_code})", message=desc[:180])
        return json_response({"booking": _reload_serialized_customer(b["id"])}, HTTPStatus.CREATED)
