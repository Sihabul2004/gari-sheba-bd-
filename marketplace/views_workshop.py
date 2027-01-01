"""Plain Django ORM Views for All Workshop Portal Endpoints (Group 4 of Phase 3)."""
import hashlib
import hmac
import json
import time
from datetime import timedelta
from http import HTTPStatus

from django.db import connection, transaction
from django.db.models import Count, F, Max, Q, Sum
from django.http import HttpResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.auth import invalidate_user_sessions
from core.billing import (
    compute_booking_approved_totals,
    orm_create_quotation_version,
    orm_get_commission_config,
    orm_resolve_shop_commission_rule,
)
from core.db import (
    ALL_WORKSHOP_CAPABILITIES,
    ZONE_COORDS,
    dhaka_now,
    hash_password,
    now_iso,
    parse_bdt_amount,
    parse_positive_qty,
    validate_otp_digits,
    validate_password_policy,
    verify_password,
)
from core.http import (
    json_response,
    parse_json_object_body,
    rate_limit_api,
    role_required,
)
from core.models import (
    AdditionalVisitRequest,
    Booking,
    BookingIssue,
    Complaint,
    DiagnosisReport,
    Notification,
    PartnerShop,
    Payment,
    QuotationVersion,
    User,
    VehicleHandover,
    WarrantyClaim,
    WorkPhoto,
    WorkshopCommissionPayment,
    WorkshopSettlement,
)
from core.services import (
    TERMINAL_STATUSES,
    VALID_DIAGNOSIS_OUTCOMES,
    VALID_SECOND_VISIT_REASONS,
    VALID_ZONES,
    WORKSHOP_FAULT_PARTIES,
    _hot_cache_clear,
    _hot_cache_epoch,
    _hot_cache_get,
    _hot_cache_set,
    is_shop_snoozed,
    normalize_area_value,
    haversine_km,
    orm_compute_workshop_score,
    orm_create_notification,
    orm_get_catalog_capabilities_map,
    orm_get_shop_active_jobs_count,
    orm_log_audit,
    orm_notify_payment_disbursed,
    orm_parallel_reads,
    orm_record_status_change,
    orm_send_payment_receipt_email,
    orm_serialize_booking,
    orm_serialize_bookings_batch,
    orm_shop_meets_booking_capabilities,
    orm_upsert_workshop_settlement,
    reject_tampered_client_financials,
    sanitize_shop,
    save_photo_data_url,
)


def _get_booking_by_code(code):
    return Booking.objects.filter(booking_code__iexact=str(code or "").strip()).values().first()


def _require_assigned_booking(code, shop_id):
    b = _get_booking_by_code(code)
    if not b or b["assigned_shop_id"] != shop_id:
        return None, json_response({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
    return b, None


def workshop_technicians_disabled_view(request):
    return json_response(
        {"error": "Separate technician accounts/portals are disabled. Workshops manage repairs directly."},
        HTTPStatus.NOT_FOUND,
    )


@require_GET
@rate_limit_api("api_get", 240, 60)
@role_required("workshop")
def workshop_requests_view(request):
    sess = request.mech_session
    shop_id = sess["shop_id"]

    shop = PartnerShop.objects.filter(id=shop_id).values().first()
    if not shop:
        return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)

    uid_param = sess.get("user_id")
    uid_val = int(uid_param) if uid_param is not None else -1
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT
              b.cnt, b.max_id, b.max_upd, b.max_rated, b.max_rep,
              n.max_nid, n.unread_cnt,
              c.c_cnt, c.c_max,
              w.w_cnt, w.w_max,
              ws.ws_cnt, ws.ws_max,
              wc.wc_cnt, wc.wc_max
            FROM
              (SELECT COUNT(*) AS cnt, MAX(id) AS max_id, MAX(updated_at) AS max_upd, MAX(rated_at) AS max_rated, MAX(workshop_replied_at) AS max_rep
               FROM bookings
               WHERE assigned_shop_id = %s OR (assigned_shop_id IS NULL AND status IN ('REQUESTED', 'SEARCHING_WORKSHOP'))) b,
              (SELECT MAX(id) AS max_nid, COALESCE(SUM(CASE WHEN is_read = 0 THEN 1 ELSE 0 END), 0) AS unread_cnt
               FROM notifications
               WHERE shop_id = %s OR (user_id = %s AND role = 'workshop')) n,
              (SELECT COUNT(*) AS c_cnt, MAX(id) AS c_max FROM complaints) c,
              (SELECT COUNT(*) AS w_cnt, MAX(id) AS w_max FROM warranty_claims) w,
              (SELECT COUNT(*) AS ws_cnt, MAX(id) AS ws_max FROM workshop_settlements WHERE shop_id = %s) ws,
              (SELECT COUNT(*) AS wc_cnt, MAX(id) AS wc_max FROM workshop_commission_payments WHERE shop_id = %s) wc
            """,
            [shop_id, shop_id, uid_val, shop_id, shop_id],
        )
        fp_row = cur.fetchone()

    fp_parts = (
        shop.get("is_online"),
        shop.get("is_available"),
        shop.get("is_suspended"),
        shop.get("commission_paused"),
        shop.get("snooze_until"),
        is_shop_snoozed(shop),
        shop.get("max_active_jobs"),
        shop.get("allow_custom_pricing"),
        shop.get("shop_name"),
        shop.get("owner_name"),
        shop.get("phone"),
        shop.get("zone"),
        shop.get("address"),
        shop.get("bio"),
        shop.get("operating_hours"),
        shop.get("capabilities_json"),
        shop.get("custom_pricing_json"),
        shop.get("commission_rate_override"),
        shop.get("verification_status"),
        shop.get("avg_eta_mins"),
        shop.get("response_window_mins"),
        shop.get("logo_path"),
        shop.get("cover_path"),
        shop.get("gallery_json"),
        shop.get("service_areas_json"),
        shop.get("holidays_json"),
        shop.get("bkash_number"),
        shop.get("nagad_number"),
        shop.get("lat"),
        shop.get("lng"),
        uid_val,
        fp_row,
        _hot_cache_epoch(),
    )
    fp_str = json.dumps(fp_parts, default=str)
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

    cached = _hot_cache_get(f"ws_req:{shop_id}")
    if cached and cached[0] == fp_str and (time.monotonic() - cached[2]) <= 15.0:
        payload = dict(cached[1])
        payload["csrf_token"] = sess["csrf_token"]
        resp = json_response(payload)
        resp["ETag"] = etag
        resp["Cache-Control"] = "private, no-cache"
        resp["Vary"] = "Accept-Encoding"
        return resp

    ws_data = orm_parallel_reads({
        "assigned": lambda: list(Booking.objects.filter(assigned_shop_id=shop_id).order_by("-id").values()),
        "open_bookings": lambda: list(
            Booking.objects.filter(
                assigned_shop_id__isnull=True,
                status__in=("REQUESTED", "SEARCHING_WORKSHOP"),
            )
            .order_by("-id")
            .values()
        ),
        "settlements": lambda: list(
            WorkshopSettlement.objects.filter(shop_id=shop_id)
            .order_by("-id")
            .values(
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
            )
        ),
        "comm_paid": lambda: int(
            WorkshopCommissionPayment.objects.filter(shop_id=shop_id).aggregate(total=Sum("amount"))["total"] or 0
        ),
        "notifs": lambda: list(
            Notification.objects.filter(Q(shop_id=shop_id) | Q(user_id=sess.get("user_id"), role="workshop"))
            .order_by("-id")[:25]
            .values()
        ),
    })

    shop_clean = sanitize_shop(shop)
    preloaded_shops = {int(shop["id"]): shop_clean}
    default_lat, default_lng = ZONE_COORDS.get(shop["zone"], (23.8191, 90.4368))
    s_lat = float(shop["lat"] if shop["lat"] is not None else default_lat)
    s_lng = float(shop["lng"] if shop["lng"] is not None else default_lng)

    assigned_rows = ws_data["assigned"]
    terminal_set = ("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED")
    active_cnt = sum(1 for r in assigned_rows if r["status"] not in terminal_set)

    nearby_candidates = []
    if shop["is_online"] and not shop["is_suspended"] and not shop["commission_paused"]:
        open_rows = ws_data["open_bookings"]
        cat_caps_map = orm_get_catalog_capabilities_map() if open_rows else {}
        open_issues_by_b = {}
        if open_rows:
            open_ids = [int(r["id"]) for r in open_rows]
            for ir in BookingIssue.objects.filter(booking_id__in=open_ids).values("booking_id", "problem_id"):
                open_issues_by_b.setdefault(int(ir["booking_id"]), []).append(ir["problem_id"])

        for r in open_rows:
            try:
                if int(shop_id) in json.loads(r.get("rejected_shop_ids_json") or "[]"):
                    continue
            except Exception:
                pass
            pref_id = r.get("preferred_shop_id")
            if pref_id is not None and int(pref_id) != int(shop_id):
                continue
            is_direct = pref_id is not None and int(pref_id) == int(shop_id)
            if not is_direct:
                ok_cap, _ = orm_shop_meets_booking_capabilities(
                    shop,
                    r,
                    catalog_caps_map=cat_caps_map,
                    issue_pids=open_issues_by_b.get(int(r["id"]), []),
                )
                if not ok_cap:
                    continue
            bz_lat, bz_lng = ZONE_COORDS.get(r["zone"], (23.8191, 90.4368))
            b_lat = float(r["lat"] if r["lat"] is not None else bz_lat)
            b_lng = float(r["lng"] if r["lng"] is not None else bz_lng)
            dist = haversine_km(s_lat, s_lng, b_lat, b_lng)
            if is_direct or dist <= 25.0:
                priority = (0 if is_direct else 1, orm_compute_workshop_score(shop, dist, active_cnt=active_cnt))
                nearby_candidates.append((priority, is_direct, dist, r))
        nearby_candidates.sort(key=lambda x: x[0])

    dist_map = {}
    for _, _, dist, r in nearby_candidates:
        dist_map[int(r["id"])] = dist
    for r in assigned_rows:
        bz_lat, bz_lng = ZONE_COORDS.get(r["zone"], (23.8191, 90.4368))
        b_lat = float(r["lat"] if r["lat"] is not None else bz_lat)
        b_lng = float(r["lng"] if r["lng"] is not None else bz_lng)
        dist_map[int(r["id"])] = haversine_km(s_lat, s_lng, b_lat, b_lng)

    nearby_rows = [item[3] for item in nearby_candidates]
    all_rows = nearby_rows + assigned_rows
    all_ids = [int(r["id"]) for r in all_rows]
    # Keep full details on open/nearby + active jobs, summary on terminal historical jobs;
    # preload complaints & warranty claims so open_complaints / open_warranty counts remain exact.
    full_detail_ids = {int(r["id"]) for r in nearby_rows} | {
        int(r["id"])
        for r in assigned_rows
        if r["status"] not in terminal_set
        or (r["status"] == "CLOSED_WITHOUT_REPAIR" and r["payment_status"] == "PAYMENT_VERIFICATION_PENDING")
    }
    extra_meta = orm_parallel_reads({
        "comps": lambda: list(Complaint.objects.filter(booking_id__in=all_ids).order_by("-id").values()) if all_ids else [],
        "wclaims": lambda: list(WarrantyClaim.objects.filter(booking_id__in=all_ids).order_by("-id").values()) if all_ids else [],
    })
    combined_serialized = orm_serialize_bookings_batch(
        all_rows,
        viewer_role="workshop",
        distance_map=dist_map,
        include_details=True,
        preloaded_shops=preloaded_shops,
        preloaded_complaints=extra_meta["comps"],
        preloaded_wclaims=extra_meta["wclaims"],
        full_detail_ids=full_detail_ids,
    )
    n_cnt = len(nearby_rows)
    nearby = []
    for idx, sb in enumerate(combined_serialized[:n_cnt]):
        sb["direct_request"] = nearby_candidates[idx][1]
        nearby.append(sb)
    assigned_all = combined_serialized[n_cnt:]

    settlements = ws_data["settlements"]
    ws_reviews = [
        {
            "booking_code": rv["booking_code"],
            "customer_name": rv["customer_name"],
            "rating_score": int(rv["rating_score"]),
            "rating_comment": rv["rating_comment"] or "",
            "workshop_reply": rv["workshop_reply"] or "",
            "workshop_replied_at": (rv["workshop_replied_at"] or "")[:10],
            "issue_category": rv["issue_category"] or "",
            "service_mode": rv["service_mode"] or "",
            "rated_at": (rv["rated_at"] or "")[:10],
        }
        for rv in assigned_rows
        if rv["rating_score"] is not None
    ][:30]
    comm_paid = ws_data["comm_paid"]
    gross_completed = sum(int(j.get("approved_total") or 0) for j in assigned_all if j["payment_status"] == "PAID")
    comm_owed = sum(int(j.get("platform_commission") or 0) for j in assigned_all if j["payment_status"] == "PAID")
    ws_notifs = ws_data["notifs"]
    counts = {
        "new_requests": len(nearby),
        "pending_appointments": sum(1 for j in assigned_all if j["status"] == "APPOINTMENT_PROPOSED"),
        "accepted_jobs": sum(1 for j in assigned_all if j["status"] == "ACCEPTED"),
        "active_repairs": active_cnt,
        "pending_quotations": sum(1 for j in assigned_all if j["quote_status"] in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED")),
        "waiting_for_parts": sum(1 for j in assigned_all if j["repair_status"] == "WAITING_FOR_PARTS"),
        "awaiting_completion": sum(1 for j in assigned_all if j["repair_status"] == "REPAIR_IN_PROGRESS"),
        "payment_issues": sum(1 for j in assigned_all if j["payment_status"] in ("PAYMENT_VERIFICATION_PENDING", "REJECTED")),
        "open_complaints": sum(len([c for c in (j.get("complaints") or []) if c.get("status") in ("OPEN", "INVESTIGATING")]) for j in assigned_all),
        "open_warranty": sum(len([w for w in (j.get("warranty_claims") or []) if w.get("status") in ("SUBMITTED", "IN_REVIEW")]) for j in assigned_all),
        "completed_jobs": sum(1 for j in assigned_all if j["status"] == "COMPLETED"),
        "cancelled_jobs": sum(1 for j in assigned_all if j["status"] in ("CANCELLED", "REJECTED")),
        "max_active_jobs": shop_clean["max_active_jobs"],
        "at_capacity": active_cnt >= shop_clean["max_active_jobs"],
        "unread_notifications": sum(1 for n in ws_notifs if not n["is_read"]),
    }
    base_payload = {
        "shop": shop_clean,
        "radius_km": 25,
        "counts": counts,
        "nearby_requests": nearby,
        "active_jobs": assigned_all,
        "settlements": settlements,
        "reviews": ws_reviews,
        "notifications": ws_notifs,
        "financial_summary": {
            "gross_completed": gross_completed,
            "commission_owed": comm_owed,
            "workshop_net": max(0, gross_completed - comm_owed),
            "commission_paid": comm_paid,
            "commission_outstanding": max(0, comm_owed - comm_paid),
            "commission_config": orm_get_commission_config(),
        },
    }
    _hot_cache_set(f"ws_req:{shop_id}", (fp_str, base_payload, time.monotonic()))
    payload = dict(base_payload)
    payload["csrf_token"] = sess["csrf_token"]
    resp = json_response(payload)
    resp["ETag"] = etag
    resp["Cache-Control"] = "private, no-cache"
    resp["Vary"] = "Accept-Encoding"
    return resp


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_accept_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    mech_name = str(data.get("assigned_mechanic_name", "")).strip()[:80]

    with transaction.atomic():
        shop = PartnerShop.objects.filter(id=s["shop_id"]).values().first()
        if not shop or shop["is_suspended"]:
            return json_response({"error": "Workshop is suspended or unavailable."}, HTTPStatus.FORBIDDEN)
        if shop["commission_paused"]:
            return json_response(
                {"error": "New job assignments are paused for your workshop due to pending MECH commission settlement. Please contact Admin."},
                HTTPStatus.FORBIDDEN,
            )
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if b["assigned_shop_id"] == s["shop_id"]:
            return json_response({"booking": orm_serialize_booking(b, viewer_role="workshop")})

        ok_cap, cap_err = orm_shop_meets_booking_capabilities(shop, b)
        if not ok_cap:
            return json_response({"error": cap_err}, HTTPStatus.FORBIDDEN)

        sh_clean = sanitize_shop(shop)
        if orm_get_shop_active_jobs_count(shop["id"]) >= sh_clean["max_active_jobs"]:
            return json_response(
                {
                    "error": (
                        f"Workshop has reached its maximum active jobs limit ({sh_clean['max_active_jobs']}). "
                        "Complete an active job or increase capacity in Workshop Profile."
                    )
                },
                HTTPStatus.CONFLICT,
            )

        t = now_iso()
        snap_rate, snap_base = orm_resolve_shop_commission_rule(shop_id=s["shop_id"])
        appt_st = "CONFIRMED" if b["service_mode"] in ("home", "in_workshop") else ""
        updated = Booking.objects.filter(
            id=b["id"],
            assigned_shop_id__isnull=True,
            status__in=("REQUESTED", "SEARCHING_WORKSHOP"),
        ).update(
            assigned_shop_id=s["shop_id"],
            assigned_mechanic_name=mech_name or shop["owner_name"],
            accepted_at=t,
            appointment_status=appt_st,
            commission_rate_snapshot=snap_rate,
            commission_base_snapshot=snap_base,
            repair_status="ACCEPTED",
            status="ACCEPTED",
            updated_at=t,
        )
        if updated != 1:
            return json_response(
                {"error": "Another workshop has already accepted this booking, or it is no longer open."},
                HTTPStatus.CONFLICT,
            )

        orm_record_status_change(
            b["id"], b["status"], "ACCEPTED", s["user_id"], "workshop", shop["shop_name"],
            f"Accepted by {shop['shop_name']}",
        )
        orm_log_audit(s["user_id"], "workshop", shop["shop_name"], "BOOKING_ACCEPTED", "booking", norm_code, f"shop_id={s['shop_id']}")
        orm_create_notification(
            user_id=b["user_id"],
            role="customer",
            booking_code=norm_code,
            category="accepted",
            title=f"Mechanic Coming — Accepted by {shop['shop_name']} ({norm_code})",
            message=f"{shop['shop_name']} accepted your {b['service_mode'].replace('_', ' ')} request. Your mechanic ({mech_name or shop['owner_name']}) is assigned and on the way!",
        )
        _hot_cache_clear()
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_reject_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    reason = str(data.get("reason", "Workshop unavailable")).strip()[:200] or "Workshop unavailable"

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        shop = PartnerShop.objects.filter(id=s["shop_id"]).values("shop_name").first()
        sh_name = shop["shop_name"] if shop else s["username"]
        try:
            rej_ids = json.loads(b.get("rejected_shop_ids_json") or "[]")
        except Exception:
            rej_ids = []
        if s["shop_id"] not in rej_ids:
            rej_ids.append(s["shop_id"])
        t = now_iso()
        if b["assigned_shop_id"] == s["shop_id"]:
            if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] == "COMPLETED":
                return json_response(
                    {"error": "Cannot release a booking after repair has started or completed."},
                    HTTPStatus.BAD_REQUEST,
                )
            Booking.objects.filter(id=b["id"]).update(
                assigned_shop_id=None,
                preferred_shop_id=None,
                assigned_mechanic_name="",
                rejected_shop_ids_json=json.dumps(rej_ids),
                rejection_reason=reason,
                repair_status="NOT_STARTED",
                status="REJECTED",
                updated_at=t,
            )
            orm_record_status_change(b["id"], b["status"], "REJECTED", s["user_id"], "workshop", sh_name, f"Workshop rejected/released job: {reason}")
            orm_create_notification(
                user_id=b["user_id"],
                role="customer",
                booking_code=norm_code,
                category="rejected",
                title=f"Workshop Unavailable ({norm_code})",
                message=f"{sh_name} could not take your request ({reason}). Please choose another eligible workshop.",
            )
        elif b["preferred_shop_id"] == s["shop_id"] and b["assigned_shop_id"] is None:
            Booking.objects.filter(id=b["id"]).update(
                preferred_shop_id=None,
                rejected_shop_ids_json=json.dumps(rej_ids),
                rejection_reason=reason,
                status="REJECTED",
                updated_at=t,
            )
            orm_record_status_change(b["id"], b["status"], "REJECTED", s["user_id"], "workshop", sh_name, f"Selected workshop rejected request: {reason}")
            orm_create_notification(
                user_id=b["user_id"],
                role="customer",
                booking_code=norm_code,
                category="rejected",
                title=f"{sh_name} Declined Request ({norm_code})",
                message=f"Reason: {reason}. You can select another available workshop right away.",
            )
        else:
            orm_log_audit(s["user_id"], "workshop", sh_name, "WORKSHOP_DECLINED_NEARBY", "booking", norm_code, reason)
        _hot_cache_clear()
    return json_response({"ok": True, "booking_code": norm_code, "reason": reason})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_propose_time_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    p_date = str(data.get("proposed_date", "")).strip()[:20]
    p_slot = str(data.get("proposed_slot", "")).strip()[:60]
    p_note = str(data.get("proposal_note", "")).strip()[:240]
    if not p_slot and not p_date:
        return json_response({"error": "Please specify a proposed appointment date or time slot."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        shop = PartnerShop.objects.filter(id=s["shop_id"]).values().first()
        if not shop or shop["is_suspended"]:
            return json_response({"error": "Workshop is suspended or unavailable."}, HTTPStatus.FORBIDDEN)
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if b["service_mode"] == "roadside":
            return json_response(
                {"error": "SOS emergency requests require immediate acceptance or rejection, not rescheduling."},
                HTTPStatus.BAD_REQUEST,
            )
        if b["assigned_shop_id"] is not None and b["assigned_shop_id"] != s["shop_id"]:
            return json_response({"error": "Booking is assigned to another workshop."}, HTTPStatus.FORBIDDEN)
        if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] in TERMINAL_STATUSES:
            return json_response(
                {"error": "Cannot reschedule a booking that is already in repair or closed."},
                HTTPStatus.BAD_REQUEST,
            )
        ok_cap, cap_err = orm_shop_meets_booking_capabilities(shop, b)
        if not ok_cap:
            return json_response({"error": cap_err}, HTTPStatus.FORBIDDEN)
        t = now_iso()
        Booking.objects.filter(id=b["id"]).update(
            assigned_shop_id=s["shop_id"],
            proposed_date=p_date,
            proposed_slot=p_slot,
            proposal_note=p_note,
            appointment_status="PROPOSED",
            status="APPOINTMENT_PROPOSED",
            updated_at=t,
        )
        orm_record_status_change(
            b["id"], b["status"], "APPOINTMENT_PROPOSED", s["user_id"], "workshop", shop["shop_name"],
            f"Proposed appointment: {p_date} {p_slot}. {p_note}".strip(),
        )
        orm_create_notification(
            user_id=b["user_id"],
            role="customer",
            booking_code=norm_code,
            category="appointment",
            title=f"Alternative Time Proposed ({norm_code})",
            message=f"{shop['shop_name']} proposed {p_date} {p_slot}. {p_note}".strip(),
        )
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_handover_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        existing_ho = VehicleHandover.objects.filter(booking_id=b["id"]).values().first()
        t = now_iso()
        odo = existing_ho["odometer_km"] if existing_ho else b["odometer_km"]
        if data.get("odometer_km") not in (None, ""):
            try:
                odo = parse_bdt_amount(data.get("odometer_km"), "Odometer (km)", max_val=2_000_000)
            except ValueError as e:
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        ret_odo = existing_ho["return_odometer_km"] if existing_ho else None
        if data.get("return_odometer_km") not in (None, ""):
            try:
                ret_odo = parse_bdt_amount(data.get("return_odometer_km"), "Return odometer (km)", max_val=2_000_000)
            except ValueError as e:
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

        fuel = str(data.get("fuel_level", existing_ho["fuel_level"] if existing_ho else "")).strip()[:40]
        dmg = str(data.get("existing_damage", existing_ho["existing_damage"] if existing_ho else "")).strip()[:400]
        vis = str(data.get("visible_condition", existing_ho["visible_condition"] if existing_ho else "")).strip()[:400]
        acc = str(data.get("accessories_keys", existing_ho["accessories_keys"] if existing_ho else "")).strip()[:240]
        td_auth = 1 if data.get("test_drive_authorized", existing_ho["test_drive_authorized"] if existing_ho else 0) else 0
        ret_cond = str(data.get("return_condition", existing_ho["return_condition"] if existing_ho else "")).strip()[:400]
        returned_at = t if (data.get("mark_returned") or ret_cond) else (existing_ho["returned_at"] if existing_ho else "")
        try:
            ho_photos = json.loads(existing_ho["handover_photo_paths_json"] or "[]") if existing_ho else []
        except Exception:
            ho_photos = []
        if data.get("handover_photo_data"):
            try:
                hp = save_photo_data_url(data["handover_photo_data"], b["booking_code"], tag="handover")
                ho_photos.append(hp)
            except ValueError as e:
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

        if existing_ho:
            VehicleHandover.objects.filter(id=existing_ho["id"]).update(
                odometer_km=odo,
                fuel_level=fuel,
                existing_damage=dmg,
                visible_condition=vis,
                accessories_keys=acc,
                test_drive_authorized=td_auth,
                handover_photo_paths_json=json.dumps(ho_photos),
                return_odometer_km=ret_odo,
                return_condition=ret_cond,
                returned_at=returned_at,
                updated_at=t,
            )
        else:
            VehicleHandover.objects.create(
                booking_id=b["id"],
                shop_id=s["shop_id"],
                odometer_km=odo,
                fuel_level=fuel,
                existing_damage=dmg,
                visible_condition=vis,
                accessories_keys=acc,
                test_drive_authorized=td_auth,
                handover_photo_paths_json=json.dumps(ho_photos),
                return_odometer_km=ret_odo,
                return_condition=ret_cond,
                returned_at=returned_at,
                created_at=t,
                updated_at=t,
            )
        Booking.objects.filter(id=b["id"]).update(updated_at=t)
        orm_log_audit(s["user_id"], "workshop", s["username"], "VEHICLE_HANDOVER_RECORDED", "booking", norm_code, f"odo={odo} fuel={fuel} returned={bool(returned_at)}")
        orm_create_notification(
            user_id=b["user_id"],
            role="customer",
            booking_code=norm_code,
            category="handover",
            title=f"Vehicle Handover Recorded ({norm_code})",
            message="Workshop recorded your vehicle handover & condition details. Please review and acknowledge in Active Bookings.",
        )
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_review_reply_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    reply_txt = str(data.get("reply", "")).strip()[:500]
    if len(reply_txt) < 2:
        return json_response({"error": "Please enter a reply message (at least 2 characters)."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        if b["rating_score"] is None:
            return json_response({"error": "Customer has not submitted a review for this booking yet."}, HTTPStatus.BAD_REQUEST)
        Booking.objects.filter(id=b["id"]).update(workshop_reply=reply_txt, workshop_replied_at=now_iso())
        _hot_cache_clear()
        orm_create_notification(
            user_id=b["user_id"],
            role="customer",
            booking_code=norm_code,
            category="review",
            title=f"Workshop Replied to Your Review ({norm_code})",
            message=reply_txt[:200],
        )
    return json_response({"ok": True, "booking_code": norm_code, "workshop_reply": reply_txt})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_confirm_estimate_view(request, code):
    s = request.mech_session
    norm_code = str(code).upper()
    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        if b["status"] in TERMINAL_STATUSES or b["payment_status"] == "PAID":
            return json_response({"error": "Booking is already closed or paid."}, HTTPStatus.BAD_REQUEST)
        if b["quote_status"] == "PENDING_CUSTOMER":
            return json_response({"error": "A revised quotation is currently awaiting customer consent."}, HTTPStatus.BAD_REQUEST)
        t = now_iso()
        QuotationVersion.objects.filter(booking_id=b["id"], version_num=1, status="ESTIMATE").update(
            status="APPROVED", customer_consent_accepted=1
        )
        Booking.objects.filter(id=b["id"]).update(
            quote_status="APPROVED",
            repair_status="QUOTE_APPROVED",
            status="IN_PROGRESS",
            updated_at=t,
        )
        orm_record_status_change(
            b["id"], b["status"], "IN_PROGRESS", s["user_id"], "workshop", s["username"],
            "Workshop confirmed initial estimate with no extra charges",
        )
        orm_create_notification(
            user_id=b["user_id"],
            role="customer",
            booking_code=norm_code,
            category="quote",
            title=f"Bill Confirmed & Repair Starting ({norm_code})",
            message="Workshop inspected your vehicle and confirmed the upfront estimate is accurate. Work is starting now.",
        )
        orm_log_audit(s["user_id"], "workshop", s["username"], "ESTIMATE_CONFIRMED", "booking", norm_code, "Confirmed initial estimate")
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_diagnosis_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    outcome = str(data.get("outcome_type", "")).strip().upper()
    findings = str(data.get("findings", "")).strip()[:800]
    checks = str(data.get("checks_performed", "")).strip()[:800]
    rec_work = str(data.get("recommended_work", "")).strip()[:600]
    req_parts = str(data.get("required_parts", "")).strip()[:400]
    req_equip = str(data.get("required_equipment", "")).strip()[:300]
    next_step = str(data.get("next_diagnostic_step", "")).strip()[:500]

    if outcome not in VALID_DIAGNOSIS_OUTCOMES:
        return json_response(
            {"error": f"Invalid diagnosis outcome. Must be one of: {', '.join(sorted(VALID_DIAGNOSIS_OUTCOMES))}."},
            HTTPStatus.BAD_REQUEST,
        )
    if len(findings) < 5 or len(checks) < 5:
        return json_response(
            {"error": "Inspection findings and checks performed are required (at least 5 characters each)."},
            HTTPStatus.BAD_REQUEST,
        )
    if outcome == "ROOT_CAUSE_NOT_IDENTIFIED":
        if len(next_step) < 5:
            return json_response(
                {"error": "When root cause is not identified, you must document the next recommended diagnostic step — never claim diagnosis is complete."},
                HTTPStatus.BAD_REQUEST,
            )
        if not rec_work:
            rec_work = f"Root cause not yet confirmed; next step: {next_step}"
    elif len(rec_work) < 3:
        return json_response({"error": "Recommended work is required."}, HTTPStatus.BAD_REQUEST)

    try:
        est_cost = parse_bdt_amount(data.get("estimated_repair_cost", 0), "Estimated repair cost", max_val=5_000_000)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        if b["status"] in TERMINAL_STATUSES:
            return json_response({"error": "Booking is already closed."}, HTTPStatus.BAD_REQUEST)

        saved_diag_photos = []
        raw_photos = data.get("photo_data_list") or []
        if data.get("photo_data"):
            raw_photos = [data["photo_data"]] + (raw_photos if isinstance(raw_photos, list) else [])
        first_before = b["before_photo_path"] or ""
        if isinstance(raw_photos, list):
            for p_url in raw_photos[:4]:
                if p_url:
                    try:
                        fp = save_photo_data_url(p_url, b["booking_code"], tag="diag")
                    except ValueError as e:
                        transaction.set_rollback(True)
                        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    if fp:
                        saved_diag_photos.append(fp)
                        WorkPhoto.objects.create(
                            booking_id=b["id"],
                            photo_type="BEFORE_SERVICE",
                            file_path=fp,
                            uploaded_by_user_id=s["user_id"],
                            uploaded_by_role="workshop",
                            caption="Diagnosis inspection photo",
                            created_at=now_iso(),
                        )
                        if not first_before:
                            first_before = fp
                            Booking.objects.filter(id=b["id"]).update(before_photo_path=fp)

        t = now_iso()
        DiagnosisReport.objects.create(
            booking_id=b["id"],
            shop_id=s["shop_id"],
            outcome_type=outcome,
            findings=findings,
            checks_performed=checks,
            recommended_work=rec_work,
            required_parts=req_parts,
            estimated_repair_cost=est_cost,
            required_equipment=req_equip,
            next_diagnostic_step=next_step,
            photo_paths_json=json.dumps(saved_diag_photos),
            created_at=t,
        )
        Booking.objects.filter(id=b["id"]).update(
            inspection_findings=findings,
            additional_problems=rec_work,
            repair_status="INSPECTION_IN_PROGRESS",
            status="IN_PROGRESS",
            updated_at=t,
        )
        orm_record_status_change(
            b["id"], b["status"], "IN_PROGRESS", s["user_id"], "workshop", s["username"],
            f"Diagnosis report ({outcome}): {findings[:120]}",
        )
        orm_log_audit(s["user_id"], "workshop", s["username"], "DIAGNOSIS_SUBMITTED", "booking", norm_code, outcome)

        if data.get("create_quotation") and outcome != "ROOT_CAUSE_NOT_IDENTIFIED":
            b_fresh = _get_booking_by_code(norm_code)
            try:
                orm_create_quotation_version(
                    b_fresh,
                    actor_user_id=s["user_id"],
                    actor_role="workshop",
                    actor_name=s["username"],
                    parts_cost=data.get("parts_cost", 0),
                    labor_cost=data.get("labor_cost", est_cost),
                    inspection_charge=data.get("inspection_charge", 0),
                    other_charges=data.get("other_charges", 0),
                    reason=str(data.get("quote_reason") or f"Diagnosis quotation ({outcome}): {rec_work}"),
                    part_items=data.get("part_items"),
                    labor_items=data.get("labor_items"),
                    additional_visit_fee=data.get("additional_visit_fee"),
                    is_admin_correction=False,
                )
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")}, HTTPStatus.CREATED)


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_quotations_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    tamper_pre = reject_tampered_client_financials(data)
    if tamper_pre and "server-calculated" not in tamper_pre:
        return json_response({"error": tamper_pre}, HTTPStatus.BAD_REQUEST)

    reason = str(data.get("reason", "")).strip()
    if len(reason) < 4:
        return json_response(
            {"error": "A clear explanation/reason for the quotation is mandatory (at least 4 characters)."},
            HTTPStatus.BAD_REQUEST,
        )

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        if (
            b["status"] in TERMINAL_STATUSES
            or b["repair_status"] == "REPAIR_COMPLETED"
            or b["payment_status"] in ("PAYMENT_VERIFICATION_PENDING", "PAID")
        ):
            return json_response(
                {"error": "Cannot revise billing after repair is completed or payment is submitted."},
                HTTPStatus.BAD_REQUEST,
            )

        try:
            _, q_totals, _ = orm_create_quotation_version(
                b,
                actor_user_id=s["user_id"],
                actor_role="workshop",
                actor_name=s["username"],
                parts_cost=data.get("parts_cost", 0),
                labor_cost=data.get("labor_cost", b["labor_cost"]),
                inspection_charge=data.get("inspection_charge", b["inspection_charge"]),
                other_charges=data.get("other_charges", b["other_charges"]),
                reason=reason,
                items=data.get("items"),
                part_items=data.get("part_items"),
                labor_items=data.get("labor_items"),
                additional_visit_fee=data.get("additional_visit_fee"),
                is_admin_correction=False,
            )
        except ValueError as e:
            transaction.set_rollback(True)
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

        tamper_post = reject_tampered_client_financials(data, computed_total=q_totals["total"])
        if tamper_post:
            transaction.set_rollback(True)
            return json_response({"error": tamper_post}, HTTPStatus.BAD_REQUEST)

        orm_create_notification(
            user_id=b["user_id"],
            role="customer",
            booking_code=norm_code,
            category="quote",
            title=f"Revised Quotation Awaiting Approval ({norm_code})",
            message=f"Updated total: ৳{q_totals['total']}. Reason: {reason[:160]}",
        )
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_second_visit_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    reason_cat = str(data.get("reason_category", "UNAVAILABLE_PARTS")).strip().upper()
    fault_party = str(data.get("fault_party", "GENUINE_PARTS_OR_EQUIPMENT")).strip().upper()
    return_slot = str(data.get("expected_return_slot", "")).strip()[:80]
    explanation = str(data.get("explanation", "")).strip()[:600]

    if reason_cat not in VALID_SECOND_VISIT_REASONS:
        return json_response({"error": "Invalid second-visit reason category."}, HTTPStatus.BAD_REQUEST)
    if not return_slot or len(explanation) < 5:
        return json_response(
            {"error": "Expected return time/ETA and clear explanation are mandatory."},
            HTTPStatus.BAD_REQUEST,
        )

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        if b["status"] in TERMINAL_STATUSES or b["repair_status"] == "REPAIR_COMPLETED":
            return json_response({"error": "Booking is already completed or closed."}, HTTPStatus.BAD_REQUEST)

        if "diagnosis_fee" in data and data.get("diagnosis_fee") not in (None, ""):
            try:
                sent_df = parse_bdt_amount(data.get("diagnosis_fee"), "Diagnosis fee")
            except ValueError as e:
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            if sent_df > int(b["diagnosis_fee"] or 0):
                return json_response(
                    {"error": "Duplicate or increased diagnosis fee is prohibited on a second visit for the same booking."},
                    HTTPStatus.BAD_REQUEST,
                )

        try:
            req_transport = parse_bdt_amount(data.get("additional_transport_fee", 0), "Additional transport fee", max_val=100_000)
            towing_fee = parse_bdt_amount(data.get("towing_transfer_fee", 0), "Towing/transfer fee", max_val=200_000)
            add_labor = parse_bdt_amount(data.get("additional_labor", b["labor_cost"]), "Repair labour charge", max_val=2_000_000)
        except ValueError as e:
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

        is_workshop_fault = (
            fault_party in WORKSHOP_FAULT_PARTIES
            or reason_cat in ("WORKSHOP_FORGOT_STANDARD_TOOLS", "OUTSIDE_DECLARED_CAPABILITY")
        )
        effective_transport = 0 if is_workshop_fault else (req_transport + towing_fee)
        raw_parts = data.get("part_items") or data.get("required_parts") or []
        part_items_list = raw_parts if isinstance(raw_parts, list) else []

        try:
            _, q_totals, qv_id = orm_create_quotation_version(
                b,
                actor_user_id=s["user_id"],
                actor_role="workshop",
                actor_name=s["username"],
                parts_cost=data.get("parts_cost", b["parts_cost"]),
                labor_cost=add_labor,
                inspection_charge=b["inspection_charge"],
                other_charges=0,
                reason=f"Second-Visit Request ({reason_cat}, Return: {return_slot}): {explanation}",
                part_items=part_items_list if part_items_list else None,
                labor_items=data.get("labor_items"),
                additional_visit_fee=effective_transport,
                diagnosis_fee=b["diagnosis_fee"],
                is_admin_correction=False,
                for_second_visit=True,
            )
        except ValueError as e:
            transaction.set_rollback(True)
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

        AdditionalVisitRequest.objects.filter(booking_id=b["id"], status="PENDING_CUSTOMER").update(status="SUPERSEDED")
        AdditionalVisitRequest.objects.create(
            booking_id=b["id"],
            shop_id=s["shop_id"],
            quotation_version_id=qv_id,
            reason_category=reason_cat,
            fault_party=fault_party,
            required_parts_json=json.dumps(part_items_list, ensure_ascii=False),
            parts_total=q_totals["parts_cost"],
            additional_labor=q_totals["labor_cost"],
            additional_transport_fee=0 if is_workshop_fault else req_transport,
            towing_transfer_fee=0 if is_workshop_fault else towing_fee,
            expected_return_slot=return_slot,
            explanation=explanation,
            status="PENDING_CUSTOMER",
            created_at=now_iso(),
        )
        orm_log_audit(
            s["user_id"], "workshop", s["username"], "SECOND_VISIT_REQUESTED", "booking", norm_code,
            f"reason={reason_cat}, fault={fault_party}, transport=৳{effective_transport}",
        )
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")}, HTTPStatus.CREATED)


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_confirm_payment_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()

    paid_now = False
    eff_method = "Cash"
    totals_total = 0
    row = None

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        if b["repair_status"] not in ("REPAIR_COMPLETED", "CLOSED_WITHOUT_REPAIR"):
            return json_response(
                {"error": "Repair completion OTP must be verified before confirming payment."},
                HTTPStatus.BAD_REQUEST,
            )
        if b["payment_status"] == "PAID":
            return json_response({"booking": orm_serialize_booking(b, viewer_role="workshop")})

        totals = compute_booking_approved_totals(b)
        totals_total = totals["total"]
        t = now_iso()
        pending_p = (
            Payment.objects.filter(booking_id=b["id"], status="PAYMENT_VERIFICATION_PENDING")
            .order_by("-id")
            .values()
            .first()
        )
        if pending_p:
            eff_method = pending_p["payment_method"] or b["payment_method"] or "Cash"
            Payment.objects.filter(id=pending_p["id"]).update(
                status="PAID",
                verification_note="Payment confirmed directly by Workshop",
                verified_at=t,
            )
        else:
            req_method = str(data.get("payment_method", "")).strip()
            eff_method = (
                req_method
                if req_method in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer")
                else (b["payment_method"] or "Cash")
            )
            Payment.objects.create(
                booking_id=b["id"],
                invoice_number=b["invoice_number"] or f"INV-{b['booking_code']}",
                payment_method=eff_method,
                transaction_ref="WORKSHOP_CONFIRMED",
                amount=totals_total,
                status="PAID",
                submitted_by_user_id=s["user_id"],
                verification_note="Payment confirmed directly by Workshop",
                verified_at=t,
                created_at=t,
            )

        final_st = "CLOSED_WITHOUT_REPAIR" if b["repair_status"] == "CLOSED_WITHOUT_REPAIR" else "COMPLETED"
        updated = (
            Booking.objects.filter(id=b["id"])
            .exclude(payment_status="PAID")
            .update(
                workshop_cash_received=1,
                payment_method=eff_method,
                payment_status="PAID",
                status=final_st,
                updated_at=t,
                **(
                    {"old_parts_returned": 1 if data["old_parts_returned"] else 0}
                    if "old_parts_returned" in data
                    else {}
                ),
            )
        )
        if updated != 1:
            row = _get_booking_by_code(norm_code)
            return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})

        orm_upsert_workshop_settlement(b, totals_total)
        orm_notify_payment_disbursed(b, totals_total, eff_method)
        orm_record_status_change(
            b["id"], b["status"], final_st, s["user_id"], "workshop", s["username"],
            f"Workshop confirmed ৳{totals_total} ({eff_method}) payment received; order completed immediately",
        )
        orm_log_audit(s["user_id"], "workshop", s["username"], "WORKSHOP_PAYMENT_CONFIRMED", "booking", norm_code, f"৳{totals_total} via {eff_method}")
        _hot_cache_clear()
        row = _get_booking_by_code(norm_code)
        paid_now = True

    if paid_now and row:
        orm_send_payment_receipt_email(row, totals_total, eff_method)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_decline_view(request, code):
    s = request.mech_session
    norm_code = str(code).upper()
    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b or b["assigned_shop_id"] is not None:
            return json_response({"error": "Booking is no longer open to decline."}, HTTPStatus.BAD_REQUEST)
        try:
            rej_ids = json.loads(b.get("rejected_shop_ids_json") or "[]")
        except Exception:
            rej_ids = []
        if int(s["shop_id"]) not in rej_ids:
            rej_ids.append(int(s["shop_id"]))
        pref_next = None if b["preferred_shop_id"] == s["shop_id"] else b["preferred_shop_id"]
        Booking.objects.filter(id=b["id"]).update(
            preferred_shop_id=pref_next,
            rejected_shop_ids_json=json.dumps(rej_ids),
            updated_at=now_iso(),
        )
        orm_record_status_change(
            b["id"], b["status"], b["status"], s["user_id"], "workshop", s["username"],
            "Chosen workshop was busy and released request to marketplace",
        )
    return json_response({"ok": True, "booking_code": norm_code})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_quick_bill_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    try:
        total_amt = parse_bdt_amount(data.get("total_amount", 0), "Total bill amount", max_val=2_000_000, allow_zero=False)
    except ValueError as e:
        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
    note = str(data.get("note", "")).strip()[:240] or "Workshop final repair & parts quote"

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        if b["status"] in TERMINAL_STATUSES:
            return json_response({"error": "Cannot send bill for a closed booking."}, HTTPStatus.BAD_REQUEST)
        v_fee = int(b["visit_fee"] or 0)
        d_fee = int(b["diagnosis_fee"] or 0)
        labor_part = max(0, total_amt - v_fee - d_fee)
        items = [{"item_type": "labor", "description": note, "quantity": 1, "unit_price": labor_part, "amount": labor_part}]
        try:
            next_ver, q_totals, _ = orm_create_quotation_version(
                b,
                s["user_id"],
                "workshop",
                s["username"],
                parts_cost=0,
                labor_cost=labor_part,
                inspection_charge=0,
                other_charges=0,
                additional_visit_fee=int(b["additional_visit_fee"] or 0),
                reason=note,
                items=items,
            )
        except ValueError as e:
            transaction.set_rollback(True)
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        orm_record_status_change(
            b["id"], b["status"], "AWAITING_CUSTOMER_APPROVAL", s["user_id"], "workshop", s["username"],
            f"Quick bill V{next_ver} sent: ৳{q_totals['total']} ({note})",
        )
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_quick_finish_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    otp_digits = validate_otp_digits(data.get("otp_code", ""))
    if not otp_digits:
        return json_response({"error": "Please enter the customer's 4-digit completion OTP."}, HTTPStatus.BAD_REQUEST)
    pm = str(data.get("payment_method", "Cash")).strip()
    if pm not in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer"):
        pm = "Cash"
    notes = str(data.get("completion_notes", "")).strip()[:300] or "Repair completed and payment confirmed via Workshop Quick Mode."

    b_pre, b_err = _require_assigned_booking(norm_code, s["shop_id"])
    if b_err is not None:
        return b_err
    if b_pre["status"] in TERMINAL_STATUSES and b_pre["payment_status"] == "PAID":
        return json_response({"booking": orm_serialize_booking(b_pre, viewer_role="workshop")})
    if int(b_pre["otp_attempts"] or 0) >= 8:
        return json_response({"error": "Too many wrong OTP attempts. Please contact MECH Admin."}, HTTPStatus.TOO_MANY_REQUESTS)
    if not hmac.compare_digest(otp_digits, str(b_pre["completion_code"] or "")):
        Booking.objects.filter(id=b_pre["id"]).update(otp_attempts=F("otp_attempts") + 1)
        return json_response({"error": "Incorrect 4-digit OTP. Ask the customer for their exact 4-digit MECH OTP."}, HTTPStatus.BAD_REQUEST)

    after_path = b_pre["after_photo_path"] or ""
    if data.get("after_photo_data"):
        try:
            after_path = save_photo_data_url(data["after_photo_data"], b_pre["booking_code"], tag="after")
        except ValueError as e:
            return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)

    finished_now = False
    totals_total = 0
    row = None
    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        totals = compute_booking_approved_totals(b)
        totals_total = totals["total"]
        t = now_iso()
        w_days = int(b["warranty_days"] or 3)
        w_exp = (dhaka_now() + timedelta(days=w_days)).strftime("%Y-%m-%d")
        upd = (
            Booking.objects.filter(id=b["id"])
            .exclude(status="COMPLETED", payment_status="PAID")
            .update(
                otp_verified=1,
                otp_used=1,
                completion_code="",
                after_photo_path=after_path,
                completion_notes=notes,
                completed_repair_at=t,
                repair_status="REPAIR_COMPLETED",
                workshop_cash_received=1,
                payment_method=pm,
                payment_status="PAID",
                status="COMPLETED",
                warranty_expires_at=w_exp,
                updated_at=t,
                **(
                    {"old_parts_returned": 1 if data["old_parts_returned"] else 0}
                    if "old_parts_returned" in data
                    else {}
                ),
            )
        )
        if upd != 1:
            row = _get_booking_by_code(norm_code)
            return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})

        pending_p = (
            Payment.objects.filter(booking_id=b["id"], status="PAYMENT_VERIFICATION_PENDING")
            .order_by("-id")
            .values("id")
            .first()
        )
        if pending_p:
            Payment.objects.filter(id=pending_p["id"]).update(
                payment_method=pm,
                amount=totals_total,
                status="PAID",
                verification_note="OTP verified & payment confirmed in 1 step",
                verified_at=t,
            )
        else:
            Payment.objects.create(
                booking_id=b["id"],
                invoice_number=b["invoice_number"] or f"INV-{b['booking_code']}",
                payment_method=pm,
                transaction_ref="WORKSHOP_QUICK_FINISH",
                amount=totals_total,
                status="PAID",
                submitted_by_user_id=s["user_id"],
                verification_note="OTP verified & payment confirmed in 1 step",
                verified_at=t,
                created_at=t,
            )
        orm_upsert_workshop_settlement(b, totals_total)
        orm_notify_payment_disbursed(b, totals_total, pm)
        orm_record_status_change(
            b["id"], b["status"], "COMPLETED", s["user_id"], "workshop", s["username"],
            f"OTP verified & ৳{totals_total} ({pm}) confirmed in Quick Mode",
        )
        orm_log_audit(s["user_id"], "workshop", s["username"], "WORKSHOP_QUICK_FINISH", "booking", norm_code, f"OTP OK + ৳{totals_total} ({pm})")
        _hot_cache_clear()
        row = _get_booking_by_code(norm_code)
        finished_now = True

    if finished_now and row:
        orm_send_payment_receipt_email(row, totals_total, pm)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_snooze_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    mins = int(data.get("minutes") or 0)
    if mins <= 0:
        PartnerShop.objects.filter(id=s["shop_id"]).update(snooze_until="", is_available=1)
    else:
        mins = min(480, mins)
        su = (dhaka_now() + timedelta(minutes=mins)).isoformat(timespec="seconds")
        PartnerShop.objects.filter(id=s["shop_id"]).update(snooze_until=su)
    _hot_cache_clear()
    shop = PartnerShop.objects.filter(id=s["shop_id"]).values().first()
    return json_response({"shop": sanitize_shop(shop)})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_password_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    cur_pw = str(data.get("current_password", "")).strip()
    new_pw, pw_err = validate_password_policy(data.get("new_password"), "New password")
    if pw_err:
        return json_response({"error": pw_err}, HTTPStatus.BAD_REQUEST)

    ws_uid = None
    with transaction.atomic():
        u = User.objects.filter(id=s["user_id"]).values().first()
        if not u or not verify_password(cur_pw, u["password_hash"]):
            return json_response({"error": "Current password is incorrect."}, HTTPStatus.BAD_REQUEST)
        ws_uid = u["id"]
        User.objects.filter(id=ws_uid).update(password_hash=hash_password(new_pw))
        orm_log_audit(ws_uid, "workshop", u["username"], "WORKSHOP_PASSWORD_CHANGED", "user", ws_uid, "Self-service password update")

    invalidate_user_sessions(ws_uid, except_session_key=s.get("token", ""))
    return json_response({"ok": True})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_problem_prices_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    raw_prices = data.get("problem_prices")
    if not isinstance(raw_prices, dict):
        return json_response({"error": "problem_prices object is required."}, HTTPStatus.BAD_REQUEST)

    with transaction.atomic():
        sh = PartnerShop.objects.filter(id=s["shop_id"]).values().first()
        if not sh or not sh["allow_custom_pricing"]:
            return json_response(
                {"error": "Admin has not granted Custom Problem Pricing permission to your workshop yet."},
                HTTPStatus.FORBIDDEN,
            )
        clean_pp = {}
        for pid, val in list(raw_prices.items())[:100]:
            if val not in (None, ""):
                try:
                    clean_pp[str(pid)[:60]] = parse_bdt_amount(val, f"Price ({pid})", max_val=500_000)
                except ValueError as e:
                    return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        try:
            cp = json.loads(sh["custom_pricing_json"] or "{}")
            if not isinstance(cp, dict):
                cp = {}
        except Exception:
            cp = {}
        cp["problem_prices"] = clean_pp
        PartnerShop.objects.filter(id=sh["id"]).update(custom_pricing_json=json.dumps(cp))
        _hot_cache_clear()
        orm_log_audit(s["user_id"], "workshop", s["username"], "WORKSHOP_CUSTOM_PROBLEM_PRICES", "shop", sh["id"], f"count={len(clean_pp)}")
        fresh = PartnerShop.objects.filter(id=sh["id"]).values().first()
    return json_response({"shop": sanitize_shop(fresh)})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_transfer_to_bay_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    note = str(data.get("reason", "")).strip()[:250] or "Requires heavy garage bay / hydraulic lift"

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        Booking.objects.filter(id=b["id"]).update(
            transferred_to_workshop=1,
            service_mode="in_workshop",
            repair_status="VEHICLE_AT_WORKSHOP",
            updated_at=now_iso(),
        )
        orm_record_status_change(b["id"], b["status"], b["status"], s["user_id"], "workshop", s["username"], f"Transferred to Workshop Bay: {note}")
        orm_create_notification(
            user_id=b["user_id"],
            role="customer",
            booking_code=norm_code,
            category="booking",
            title=f"Transferred to Workshop Bay ({norm_code})",
            message=note,
        )
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_POST
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_report_customer_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    flag = str(data.get("issue_type", "NO_SHOW")).strip().upper()[:40]
    note = str(data.get("note", "")).strip()[:300]

    with transaction.atomic():
        b, b_err = _require_assigned_booking(norm_code, s["shop_id"])
        if b_err is not None:
            return b_err
        Booking.objects.filter(id=b["id"]).update(customer_issue_flag=flag, updated_at=now_iso())
        orm_create_notification(
            role="admin",
            booking_code=norm_code,
            category="alert",
            title=f"Workshop Flagged Customer ({flag} · {norm_code})",
            message=f"{b['customer_name']} ({b['customer_phone']}): {note or flag}",
        )
        orm_log_audit(s["user_id"], "workshop", s["username"], "CUSTOMER_FLAGGED", "booking", norm_code, f"{flag}: {note}")
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})


@require_http_methods(["PATCH"])
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_status_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    shop = PartnerShop.objects.filter(id=s["shop_id"]).values().first()
    if not shop:
        return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
    if shop["is_suspended"]:
        return json_response({"error": "Workshop is suspended by Admin."}, HTTPStatus.FORBIDDEN)

    is_online = 1 if data.get("is_online") else 0
    is_avail = 1 if data.get("is_available", is_online) else 0
    lat = float(data["lat"]) if data.get("lat") not in (None, "") else shop["lat"]
    lng = float(data["lng"]) if data.get("lng") not in (None, "") else shop["lng"]
    PartnerShop.objects.filter(id=s["shop_id"]).update(is_online=is_online, is_available=is_avail, lat=lat, lng=lng)
    _hot_cache_clear()
    fresh = PartnerShop.objects.filter(id=s["shop_id"]).values().first()
    return json_response({"shop": sanitize_shop(fresh)})


@require_http_methods(["PATCH"])
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_profile_view(request):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session

    with transaction.atomic():
        shop = PartnerShop.objects.filter(id=s["shop_id"]).values().first()
        if not shop:
            return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
        if shop["is_suspended"]:
            return json_response({"error": "Suspended workshop cannot edit profile."}, HTTPStatus.FORBIDDEN)
        sh_clean = sanitize_shop(shop)
        updates = {}
        if "shop_name" in data and str(data["shop_name"]).strip():
            updates["shop_name"] = str(data["shop_name"]).strip()[:120]
        if "bio" in data:
            updates["bio"] = str(data["bio"] or "").strip()[:600]
        if "address" in data and str(data["address"]).strip():
            updates["address"] = str(data["address"]).strip()[:240]
        if "operating_hours" in data and str(data["operating_hours"]).strip():
            updates["operating_hours"] = str(data["operating_hours"]).strip()[:120]
        if "payout_account" in data:
            updates["payout_account"] = str(data["payout_account"] or "").strip()[:140]
        if "bkash_number" in data:
            updates["bkash_number"] = str(data["bkash_number"] or "").strip()[:20]
        if "nagad_number" in data:
            updates["nagad_number"] = str(data["nagad_number"] or "").strip()[:20]
        if data.get("license_photo_data"):
            try:
                updates["license_photo_path"] = save_photo_data_url(data["license_photo_data"], f"ws_lic_{shop['id']}", tag="lic")
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if "max_active_jobs" in data and data["max_active_jobs"] not in (None, ""):
            try:
                updates["max_active_jobs"] = parse_positive_qty(data["max_active_jobs"], "Max active jobs", max_qty=50)
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if "response_window_mins" in data and data["response_window_mins"] not in (None, ""):
            try:
                rw = parse_positive_qty(data["response_window_mins"], "SOS response window (mins)", max_qty=60)
                updates["response_window_mins"] = max(3, rw)
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if "avg_eta_mins" in data and data["avg_eta_mins"] not in (None, ""):
            try:
                updates["avg_eta_mins"] = parse_positive_qty(data["avg_eta_mins"], "Average ETA (mins)", max_qty=180)
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        for bcol in ("supports_car", "supports_bike", "supports_sos", "supports_home", "supports_in_workshop", "is_available"):
            if bcol in data:
                updates[bcol] = 1 if data[bcol] else 0
        if "capabilities" in data and isinstance(data["capabilities"], list):
            valid_caps = [str(c) for c in data["capabilities"] if c in ALL_WORKSHOP_CAPABILITIES]
            updates["capabilities_json"] = json.dumps(valid_caps or ["general_repair"])
        if "service_areas" in data and isinstance(data["service_areas"], list):
            valid_areas = [normalize_area_value(z) for z in data["service_areas"] if normalize_area_value(z)]
            updates["service_areas_json"] = json.dumps(valid_areas or [shop["zone"]])
        if "holidays" in data and isinstance(data["holidays"], list):
            clean_hols = [str(h).strip()[:40] for h in data["holidays"] if str(h).strip()][:30]
            updates["holidays_json"] = json.dumps(clean_hols)
        if "mechanics" in data and isinstance(data["mechanics"], list):
            clean_mechs = []
            for m in data["mechanics"][:30]:
                if isinstance(m, dict) and str(m.get("name", "")).strip():
                    clean_mechs.append({
                        "name": str(m.get("name", "")).strip()[:80],
                        "specialty": str(m.get("specialty", "General Mechanic")).strip()[:80],
                        "phone": str(m.get("phone", "")).strip()[:20],
                        "active": bool(m.get("active", True)),
                    })
            updates["mechanics_json"] = json.dumps(clean_mechs)
        if "custom_pricing" in data and isinstance(data["custom_pricing"], dict):
            clean_cp = {}
            for k, v in list(data["custom_pricing"].items())[:25]:
                if v not in (None, ""):
                    try:
                        clean_cp[str(k)[:50]] = parse_bdt_amount(v, f"Price ({k})", max_val=500_000)
                    except ValueError as e:
                        transaction.set_rollback(True)
                        return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            updates["custom_pricing_json"] = json.dumps(clean_cp)
        if data.get("logo_data"):
            try:
                updates["logo_path"] = save_photo_data_url(data["logo_data"], f"ws_logo_{shop['id']}", tag="logo")
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if data.get("cover_data"):
            try:
                updates["cover_path"] = save_photo_data_url(data["cover_data"], f"ws_cover_{shop['id']}", tag="cover")
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        gallery = list(sh_clean.get("gallery") or [])
        if data.get("add_gallery_data"):
            if len(gallery) >= 8:
                transaction.set_rollback(True)
                return json_response({"error": "Maximum 8 gallery photos allowed per workshop."}, HTTPStatus.BAD_REQUEST)
            try:
                gp = save_photo_data_url(data["add_gallery_data"], f"ws_gal_{shop['id']}", tag="gal")
                gallery.append(gp)
                updates["gallery_json"] = json.dumps(gallery)
            except ValueError as e:
                transaction.set_rollback(True)
                return json_response({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if data.get("remove_gallery_path"):
            rem = str(data["remove_gallery_path"]).strip()
            gallery = [g for g in gallery if g != rem]
            updates["gallery_json"] = json.dumps(gallery)

        if not updates:
            return json_response({"error": "No valid workshop profile fields provided."}, HTTPStatus.BAD_REQUEST)

        PartnerShop.objects.filter(id=shop["id"]).update(**updates)
        orm_log_audit(s["user_id"], "workshop", s["username"], "WORKSHOP_PROFILE_UPDATED", "shop", shop["id"], ",".join(sorted(updates.keys())))
        _hot_cache_clear()
        fresh = PartnerShop.objects.filter(id=shop["id"]).values().first()
    return json_response({"shop": sanitize_shop(fresh)})


@require_http_methods(["PATCH"])
@rate_limit_api("api_post", 120, 60)
@role_required("workshop")
def workshop_booking_status_view(request, code):
    data, err = parse_json_object_body(request)
    if err is not None:
        return err
    s = request.mech_session
    norm_code = str(code).upper()
    next_repair = str(data.get("repair_status") or data.get("status") or "").strip().upper()
    note = str(data.get("note", "")).strip()[:250]
    mech_name = str(data.get("assigned_mechanic_name", "")).strip()[:80]
    allowed_ws_repair = {"ARRIVED", "INSPECTION_IN_PROGRESS", "WAITING_FOR_PARTS", "REPAIR_IN_PROGRESS"}
    if next_repair not in allowed_ws_repair:
        return json_response(
            {"error": f"Allowed workshop progress transitions: {', '.join(sorted(allowed_ws_repair))}."},
            HTTPStatus.BAD_REQUEST,
        )

    with transaction.atomic():
        b = _get_booking_by_code(norm_code)
        if not b:
            return json_response({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
        if b["assigned_shop_id"] != s.get("shop_id"):
            return json_response({"error": "Job not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
        if b["repair_status"] in ("REPAIR_COMPLETED", "CLOSED_WITHOUT_REPAIR") or b["status"] in TERMINAL_STATUSES:
            return json_response({"error": "Cannot revert progress after repair completion or closure."}, HTTPStatus.BAD_REQUEST)
        if b["repair_status"] == "SECOND_VISIT_APPROVAL_PENDING":
            return json_response(
                {"error": "Second-visit request is awaiting customer approval. Cannot re-dispatch or resume repair until customer responds."},
                HTTPStatus.BAD_REQUEST,
            )
        if next_repair in ("WAITING_FOR_PARTS", "REPAIR_IN_PROGRESS") and b["quote_status"] in ("PENDING_CUSTOMER", "REJECTED", "CLARIFICATION_REQUESTED"):
            return json_response(
                {"error": "Customer must approve the quotation before starting parts procurement or repair work."},
                HTTPStatus.BAD_REQUEST,
            )
        if next_repair == "REPAIR_IN_PROGRESS" and b["booking_type"] == "diagnosis" and b["quote_status"] != "APPROVED":
            return json_response(
                {"error": "For diagnosis bookings, submit diagnosis and get customer approval on the repair quotation before starting repair."},
                HTTPStatus.BAD_REQUEST,
            )

        t = now_iso()
        final_mech = mech_name or b["assigned_mechanic_name"]
        Booking.objects.filter(id=b["id"]).update(
            repair_status=next_repair,
            status="IN_PROGRESS",
            assigned_mechanic_name=final_mech,
            updated_at=t,
        )
        orm_record_status_change(b["id"], b["status"], "IN_PROGRESS", s.get("user_id"), "workshop", s["username"], f"Progress -> {next_repair}. {note}".strip())
        row = _get_booking_by_code(norm_code)
    return json_response({"booking": orm_serialize_booking(row, viewer_role="workshop")})
