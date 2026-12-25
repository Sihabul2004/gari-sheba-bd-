"""Plain Django ORM Views for Public Discovery & Marketplace APIs (Group 1 of Phase 3)."""
import hashlib
import json
import time
from http import HTTPStatus

from django.db import connection, transaction
from django.db.models import Avg, Count, Q
from django.http import HttpResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.db import (
    ALL_WORKSHOP_CAPABILITIES,
    DB_ENGINE,
    DEFAULT_DIAGNOSIS_CONFIG,
    DEFAULT_MEMBERSHIP_PLANS,
    DEFAULT_VISIT_FEES,
    DIAGNOSIS_SYMPTOM_OPTIONS,
    USE_POSTGRES,
    ZONE_COORDS,
    ZONE_LABELS,
    hash_password,
    now_iso,
    validate_bd_phone,
    validate_password_policy,
)
from core.http import get_session, json_response, parse_json_object_body, rate_limit_api
from core.models import Ad, Booking, PartnerShop, ServiceCatalog, User
from core.services import (
    IS_EPHEMERAL_ENV,
    VALID_ZONES,
    _hot_cache_clear,
    _hot_cache_epoch,
    _hot_cache_get,
    _hot_cache_get_swr,
    _hot_cache_set,
    format_area_label,
    haversine_km,
    lookup_area_coords,
    normalize_area_value,
    orm_create_notification,
    orm_derive_unique_username,
    orm_get_all_settings,
    orm_get_whatsapp_business_phone,
    orm_is_phone_blocked,
    orm_log_audit,
    orm_parallel_reads,
    sanitize_shop,
    save_photo_data_url,
    validate_person_name,
)
from core.vehicle_specs import search_vehicle_specs
from marketplace.views_admin import admin_ads_create_view

TERMINAL_JOB_STATUSES = ("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED")

DISCOVER_KEYWORD_CAPABILITY_ALIASES = {
    "wiring": "battery_electrical",
    "wire": "battery_electrical",
    "electrical": "battery_electrical",
    "battery": "battery_electrical",
    "light": "battery_electrical",
    "starter": "battery_electrical",
    "ওয়্যারিং": "battery_electrical",
    "ব্যাটারি": "battery_electrical",
    "ইলেকট্রিক": "battery_electrical",
    "tire": "tire_puncture",
    "tyre": "tire_puncture",
    "puncture": "tire_puncture",
    "flat": "tire_puncture",
    "চাকা": "tire_puncture",
    "পাংচার": "tire_puncture",
    "brake": "brake_clutch",
    "clutch": "brake_clutch",
    "gear": "brake_clutch",
    "ব্রেক": "brake_clutch",
    "ক্লাচ": "brake_clutch",
    "গিয়ার": "brake_clutch",
    "ac": "ac_cooling",
    "cooling": "ac_cooling",
    "gas": "ac_cooling",
    "এসি": "ac_cooling",
    "scan": "obd_diagnostics",
    "obd": "obd_diagnostics",
    "diagnosis": "obd_diagnostics",
    "স্ক্যান": "obd_diagnostics",
    "engine": "engine_overhaul",
    "overheat": "engine_overhaul",
    "smoke": "engine_overhaul",
    "ইঞ্জিন": "engine_overhaul",
    "oil": "general_repair",
    "tune": "general_repair",
    "chain": "general_repair",
    "servicing": "general_repair",
    "অয়েল": "general_repair",
    "tow": "towing_recovery",
    "towing": "towing_recovery",
}


def _serialize_public_review(row):
    return {
        "booking_code": row["booking_code"],
        "customer_name": row["customer_name"],
        "rating_score": int(row["rating_score"]),
        "rating_comment": row["rating_comment"] or "Verified completed service.",
        "workshop_reply": row["workshop_reply"] or "",
        "workshop_replied_at": (row["workshop_replied_at"] or "")[:10],
        "issue_category": row["issue_category"] or "",
        "service_mode": row["service_mode"] or "",
        "rated_at": (row["rated_at"] or "")[:10],
    }


@require_GET
def health_view(request):
    return json_response({
        "ok": True,
        "brand": "MECH",
        "db_engine": DB_ENGINE,
        "persistent_storage": USE_POSTGRES or (not IS_EPHEMERAL_ENV),
        "portals": ["customer", "workshop", "admin"],
        "hours": "8:00 AM - 11:00 PM",
        "zones": list(ZONE_LABELS.keys()),
        "zone_labels": ZONE_LABELS,
    })


@require_GET
@rate_limit_api("api_get", 240, 60)
def vehicle_specs_view(request):
    q_spec = (request.GET.get("q") or "").strip()
    v_t = (request.GET.get("vehicle_type") or "").strip().lower()
    specs = search_vehicle_specs(q_spec, vehicle_type=v_t or None, limit=12)
    return json_response({"specs": specs})


def _build_catalog_payload():
    services = list(
        ServiceCatalog.objects.filter(is_active=1).order_by("display_order", "id").values()
    )
    cfg = orm_get_all_settings({
        "visit_fees": DEFAULT_VISIT_FEES,
        "diagnosis_config": DEFAULT_DIAGNOSIS_CONFIG,
        "membership_plans": DEFAULT_MEMBERSHIP_PLANS,
    })
    wa_phone = orm_get_whatsapp_business_phone()
    return {
        "services": services,
        "visit_fees": cfg["visit_fees"],
        "diagnosis_config": cfg["diagnosis_config"],
        "diagnosis_symptoms": DIAGNOSIS_SYMPTOM_OPTIONS,
        "zones": ZONE_LABELS,
        "workshop_capabilities": ALL_WORKSHOP_CAPABILITIES,
        "membership_plans": cfg["membership_plans"],
        "whatsapp_business_phone": wa_phone,
    }


def _get_catalog_payload():
    return _hot_cache_get_swr("catalog", _build_catalog_payload)


def _etag_json_response(request, payload, cache_key=None):
    accepts_gz = "gzip" in (request.META.get("HTTP_ACCEPT_ENCODING") or "").lower()
    suffix = "-gz" if accepts_gz else ""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    h = hashlib.md5(raw).hexdigest()[:16]
    etag = f'"{h}{suffix}"'
    inm_raw = (request.META.get("HTTP_IF_NONE_MATCH") or "").strip()
    if inm_raw:
        inm_tags = [t.strip() for t in inm_raw.split(",") if t.strip()]
        if etag in inm_tags or f"W/{etag}" in inm_tags:
            resp = HttpResponse(status=HTTPStatus.NOT_MODIFIED)
            resp["ETag"] = etag
            resp["Cache-Control"] = "public, no-cache"
            resp["Vary"] = "Accept-Encoding"
            return resp
    resp = json_response(payload)
    resp["ETag"] = etag
    resp["Cache-Control"] = "public, no-cache"
    resp["Vary"] = "Accept-Encoding"
    return resp


@require_GET
@rate_limit_api("api_get", 240, 60)
def catalog_view(request):
    return _etag_json_response(request, _get_catalog_payload(), cache_key="catalog")


def _build_workshops_discover_cache():
    disc_fetched = orm_parallel_reads({
        "shops": lambda: list(
            PartnerShop.objects.filter(is_suspended=0, commission_paused=0)
            .order_by("-is_online", "id")
            .values()
        ),
        "stats": lambda: list(
            Booking.objects.filter(assigned_shop_id__isnull=False, status="COMPLETED")
            .values("assigned_shop_id")
            .annotate(
                completed_jobs=Count("id"),
                review_count=Count("rating_score"),
                avg_rating=Avg("rating_score"),
            )
        ),
        "active": lambda: list(
            Booking.objects.filter(assigned_shop_id__isnull=False)
            .exclude(status__in=TERMINAL_JOB_STATUSES)
            .values("assigned_shop_id")
            .annotate(cnt=Count("id"))
        ),
        "reviews": lambda: list(
            Booking.objects.filter(assigned_shop_id__isnull=False, rating_score__isnull=False, is_review_public=1)
            .order_by("-id")
            .values(
                "booking_code",
                "assigned_shop_id",
                "customer_name",
                "rating_score",
                "rating_comment",
                "workshop_reply",
                "workshop_replied_at",
                "issue_category",
                "service_mode",
                "rated_at",
            )
        ),
    })
    shops = disc_fetched["shops"]
    cfg = orm_get_all_settings({
        "visit_fees": DEFAULT_VISIT_FEES,
        "diagnosis_config": DEFAULT_DIAGNOSIS_CONFIG,
    })
    visit_fees = cfg["visit_fees"]
    diag_cfg = cfg["diagnosis_config"]

    stats_map = {}
    for st in disc_fetched["stats"]:
        stats_map[st["assigned_shop_id"]] = {
            "completed_jobs": int(st["completed_jobs"] or 0),
            "review_count": int(st["review_count"] or 0),
            "avg_rating": round(float(st["avg_rating"]), 1) if st["avg_rating"] is not None else 0.0,
        }

    active_map = {ar["assigned_shop_id"]: int(ar["cnt"] or 0) for ar in disc_fetched["active"]}

    reviews_map = {}
    for rv in disc_fetched["reviews"]:
        lst = reviews_map.setdefault(rv["assigned_shop_id"], [])
        if len(lst) < 15:
            lst.append(_serialize_public_review(rv))

    items = []
    for sh in shops:
        sh_clean = sanitize_shop(sh)
        st = stats_map.get(sh["id"], {"completed_jobs": 0, "review_count": 0, "avg_rating": 0.0})
        act_cnt = active_map.get(sh["id"], 0)
        max_jobs = sh_clean["max_active_jobs"]
        custom_p = sh_clean.get("custom_pricing") or {}
        est_insp = int(
            custom_p.get("inspection_fee")
            or diag_cfg.get("bike", {}).get("in_workshop", {}).get("diagnosis_fee", 100)
        )
        est_home_visit = int((visit_fees.get("home") or {}).get("bike", 250))
        est_sos_visit = int((visit_fees.get("roadside") or {}).get("bike", 350))
        zone = sh["zone"]
        items.append({
            "id": sh["id"],
            "shop_name": sh["shop_name"],
            "owner_name": sh["owner_name"],
            "zone": zone,
            "zone_label": format_area_label(zone),
            "area_display": format_area_label(zone),
            "service_areas": sh_clean["service_areas"],
            "lat": sh["lat"],
            "lng": sh["lng"],
            "logo_path": sh_clean.get("logo_path") or "",
            "cover_path": sh_clean.get("cover_path") or "",
            "gallery": sh_clean.get("gallery") or [],
            "operating_hours": sh_clean["operating_hours"],
            "holidays": sh_clean["holidays"],
            "supports_car": bool(sh["supports_car"]),
            "supports_bike": bool(sh["supports_bike"]),
            "supports_sos": bool(sh["supports_sos"]) if sh["supports_sos"] is not None else True,
            "supports_home": bool(sh["supports_home"]) if sh["supports_home"] is not None else True,
            "supports_in_workshop": bool(sh["supports_in_workshop"]) if sh["supports_in_workshop"] is not None else True,
            "capabilities": sh_clean["capabilities"],
            "is_online": bool(sh["is_online"]),
            "is_available": bool(sh["is_available"]) and (not sh_clean["is_snoozed"]),
            "is_snoozed": sh_clean["is_snoozed"],
            "snooze_until": sh_clean["snooze_until"],
            "allow_custom_pricing": sh_clean["allow_custom_pricing"],
            "problem_prices": sh_clean["problem_prices"],
            "bkash_number": sh_clean["bkash_number"],
            "nagad_number": sh_clean["nagad_number"],
            "active_jobs_count": act_cnt,
            "max_active_jobs": max_jobs,
            "at_capacity": act_cnt >= max_jobs,
            "response_window_mins": sh_clean["response_window_mins"],
            "verification_status": sh["verification_status"] or "UNVERIFIED",
            "avg_eta_mins": int(sh["avg_eta_mins"] or 35),
            "bio": sh["bio"] or f"Independent MECH-listed workshop serving {ZONE_LABELS.get(zone, zone)} and nearby Dhaka corridors.",
            "custom_pricing": custom_p,
            "est_inspection_price": est_insp,
            "est_home_visit_fee": est_home_visit,
            "est_sos_visit_fee": est_sos_visit,
            "completed_jobs": st["completed_jobs"],
            "review_count": st["review_count"],
            "avg_rating": st["avg_rating"],
            "rating_label": f"{st['avg_rating']:.1f}" if st["review_count"] > 0 else "New workshop",
            "recent_reviews": reviews_map.get(sh["id"], []),
        })

    base_data = {
        "workshops": items,
        "zones": ZONE_LABELS,
        "capabilities": ALL_WORKSHOP_CAPABILITIES,
        "visit_fees": visit_fees,
    }
    _hot_cache_set("workshops_discover_all", base_data)
    return base_data


@require_GET
@rate_limit_api("api_get", 240, 60)
def workshops_discover_view(request):
    q_mode = (request.GET.get("service_mode") or "").strip().lower()
    q_zone = (request.GET.get("zone") or "").strip().lower()
    q_veh = (request.GET.get("vehicle") or "").strip().lower()
    q_cap = (request.GET.get("capability") or "").strip().lower()
    q_caps_raw = (request.GET.get("capabilities") or "").strip().lower()
    q_caps = [c.strip() for c in q_caps_raw.split(",") if c.strip() and c.strip() != "all"]
    if q_cap and q_cap != "all" and q_cap not in q_caps:
        q_caps.append(q_cap)
    q_avail_only = (request.GET.get("available_now") or "").strip().lower() in ("1", "true", "yes")
    q_open_only = (request.GET.get("open_only") or "").strip().lower() in ("1", "true", "yes")
    q_problem_id = (request.GET.get("problem_id") or "").strip()
    q_sort = (request.GET.get("sort") or "recommended").strip().lower()
    q_text = (request.GET.get("q") or "").strip().lower()

    q_radius_km = 0.0
    try:
        if request.GET.get("radius_km"):
            q_radius_km = max(0.0, float(request.GET["radius_km"]))
    except Exception:
        q_radius_km = 0.0

    q_lat = None
    q_lng = None
    try:
        if request.GET.get("lat") and request.GET.get("lng"):
            q_lat = float(request.GET["lat"])
            q_lng = float(request.GET["lng"])
    except Exception:
        q_lat, q_lng = None, None
    if q_lat is None and q_zone and q_zone != "all":
        coords = lookup_area_coords(q_zone)
        if coords:
            q_lat, q_lng = coords

    base_data = _hot_cache_get_swr("workshops_discover_all", _build_workshops_discover_cache)

    matched_caps = {cap_id for kw, cap_id in DISCOVER_KEYWORD_CAPABILITY_ALIASES.items() if q_text and kw in q_text}
    now_str = now_iso()

    filtered = []
    outside_radius_count = 0
    for raw_w in base_data["workshops"]:
        w_snoozed = bool(raw_w.get("snooze_until") and str(raw_w["snooze_until"]) > now_str)
        w_open_now = bool(raw_w["is_online"] and raw_w["is_available"] and not w_snoozed and not raw_w["at_capacity"])
        if q_mode == "roadside" and not raw_w["supports_sos"]:
            continue
        if q_mode == "home" and not raw_w["supports_home"]:
            continue
        if q_mode == "in_workshop" and not raw_w["supports_in_workshop"]:
            continue
        if q_zone and q_zone != "all":
            z_hay = f"{raw_w['zone']} {raw_w['zone_label']} {raw_w.get('address', '')} {' '.join(str(sa) for sa in (raw_w.get('service_areas') or []))}".lower()
            if q_zone not in z_hay:
                continue
        if q_veh == "car" and not raw_w["supports_car"]:
            continue
        if q_veh == "bike" and not raw_w["supports_bike"]:
            continue
        if (q_avail_only or q_open_only) and not w_open_now:
            continue
        if q_text:
            hay = f"{raw_w['shop_name']} {raw_w['zone_label']} {raw_w['bio']} {' '.join(raw_w['capabilities'])}".lower()
            name_or_bio_hit = q_text in hay
            cap_hit = bool(matched_caps and (matched_caps & set(raw_w["capabilities"])))
            if not name_or_bio_hit and not cap_hit:
                continue

        w = dict(raw_w)
        w["is_snoozed"] = w_snoozed
        w["is_open_now"] = w_open_now
        if q_caps:
            w_caps = set(w["capabilities"])
            matched_req = [c for c in q_caps if c in w_caps]
            missing_req = [c for c in q_caps if c not in w_caps]
            if not matched_req:
                continue
            w["match_type"] = "full" if not missing_req else "partial"
            w["missing_capabilities"] = missing_req
        else:
            w["match_type"] = "full"
            w["missing_capabilities"] = []

        if q_lat is not None and q_lng is not None and w.get("lat") is not None and w.get("lng") is not None:
            w["approx_distance_km"] = round(haversine_km(q_lat, q_lng, float(w["lat"]), float(w["lng"])), 1)
            w["distance_note"] = "Approximate straight-line distance (not driving distance)"
        else:
            w["approx_distance_km"] = None
            w["distance_note"] = ""

        if q_radius_km > 0 and w["approx_distance_km"] is not None and w["approx_distance_km"] > q_radius_km:
            outside_radius_count += 1
            continue

        eff_v = q_veh if q_veh in ("car", "bike") else "bike"
        eff_m = q_mode if q_mode in ("roadside", "home", "in_workshop") else "home"
        w["est_mode_price"] = (
            w["est_inspection_price"]
            if eff_m == "in_workshop"
            else int((base_data["visit_fees"].get(eff_m) or {}).get(eff_v, 0))
        )
        if q_problem_id and w.get("allow_custom_pricing") and isinstance(w.get("problem_prices"), dict):
            cp_val = w["problem_prices"].get(q_problem_id)
            if cp_val not in (None, ""):
                w["matched_problem_price"] = int(cp_val)
        filtered.append(w)

    if q_sort == "nearest":
        filtered.sort(key=lambda x: (x["match_type"] != "full", x["approx_distance_km"] if x["approx_distance_km"] is not None else 999.0, not x["is_online"]))
    elif q_sort == "highest_rated":
        filtered.sort(key=lambda x: (x["match_type"] != "full", x["review_count"] == 0, -x["avg_rating"], -x["review_count"]))
    elif q_sort == "most_reviewed":
        filtered.sort(key=lambda x: (x["match_type"] != "full", -x["review_count"], -x["avg_rating"]))
    elif q_sort == "lowest_price":
        filtered.sort(key=lambda x: (x["match_type"] != "full", x["est_mode_price"], -x["avg_rating"]))
    else:
        filtered.sort(key=lambda x: (
            x["match_type"] != "full",
            not (x["is_online"] and x["is_available"] and not x["at_capacity"]),
            x["verification_status"] != "VERIFIED",
            -x["avg_rating"],
            x["approx_distance_km"] if x["approx_distance_km"] is not None else 50.0,
        ))

    return json_response({
        "workshops": filtered,
        "total_count": len(filtered),
        "radius_km": q_radius_km,
        "outside_radius_count": outside_radius_count,
        "zones": base_data["zones"],
        "available_areas": sorted({w["zone_label"] for w in base_data["workshops"] if w.get("zone_label")}),
        "capabilities": base_data["capabilities"],
        "visit_fees": base_data["visit_fees"],
    })


@require_GET
@rate_limit_api("api_get", 240, 60)
def workshop_detail_view(request, shop_id):
    ws_id = int(shop_id)
    sess = get_session(request)
    is_admin_or_self = bool(
        sess and (sess["role"] == "admin" or (sess["role"] == "workshop" and sess.get("shop_id") == ws_id))
    )
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT
              ps.*,
              b.b_cnt, b.b_max_upd, b.b_max_rated, b.b_max_rep
            FROM partner_shops ps
            CROSS JOIN (
              SELECT COUNT(*) AS b_cnt, MAX(updated_at) AS b_max_upd, MAX(rated_at) AS b_max_rated, MAX(workshop_replied_at) AS b_max_rep
              FROM bookings
              WHERE assigned_shop_id = %s
            ) b
            WHERE ps.id = %s AND ps.is_suspended = 0
            """,
            [ws_id, ws_id],
        )
        row = cur.fetchone()
        if not row:
            return json_response({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
        cols = [col[0] for col in cur.description]

    row_dict = dict(zip(cols, row))
    b_cnt = row_dict.pop("b_cnt", 0)
    b_max_upd = row_dict.pop("b_max_upd", None)
    b_max_rated = row_dict.pop("b_max_rated", None)
    b_max_rep = row_dict.pop("b_max_rep", None)
    sh = row_dict

    fp_str = json.dumps([sh, b_cnt, b_max_upd, b_max_rated, b_max_rep, _hot_cache_epoch()], default=str)
    cache_key = f"ws_detail:{ws_id}:{int(is_admin_or_self)}"
    cached = _hot_cache_get(cache_key)
    if cached and cached[0] == fp_str and (time.monotonic() - cached[2]) <= 15.0:
        return json_response(cached[1])

    sh_clean = sanitize_shop(sh)
    st = Booking.objects.filter(assigned_shop_id=ws_id, status="COMPLETED").aggregate(
        completed_jobs=Count("id"),
        review_count=Count("rating_score"),
        avg_rating=Avg("rating_score"),
    )
    act_cnt = (
        Booking.objects.filter(assigned_shop_id=ws_id)
        .exclude(status__in=TERMINAL_JOB_STATUSES)
        .count()
    )
    reviews = [
        _serialize_public_review(r)
        for r in (
            Booking.objects.filter(assigned_shop_id=ws_id, rating_score__isnull=False, is_review_public=1)
            .order_by("-id")
            .values(
                "booking_code",
                "customer_name",
                "rating_score",
                "rating_comment",
                "workshop_reply",
                "workshop_replied_at",
                "issue_category",
                "service_mode",
                "rated_at",
            )[:30]
        )
    ]
    cfg = orm_get_all_settings({
        "visit_fees": DEFAULT_VISIT_FEES,
        "diagnosis_config": DEFAULT_DIAGNOSIS_CONFIG,
    })

    rev_cnt = int(st["review_count"] or 0)
    avg_r = round(float(st["avg_rating"]), 1) if st["avg_rating"] is not None else 0.0
    zone = sh["zone"]
    payload = {
        "workshop": {
            "id": sh["id"],
            "shop_name": sh["shop_name"],
            "owner_name": sh["owner_name"],
            "phone": sh["phone"] if is_admin_or_self else "Shared after booking confirmation",
            "address": sh["address"] if (is_admin_or_self or sh["supports_in_workshop"]) else ZONE_LABELS.get(zone, zone),
            "zone": zone,
            "zone_label": ZONE_LABELS.get(zone, zone),
            "service_areas": sh_clean["service_areas"],
            "lat": sh["lat"],
            "lng": sh["lng"],
            "logo_path": sh_clean.get("logo_path") or "",
            "cover_path": sh_clean.get("cover_path") or "",
            "gallery": sh_clean.get("gallery") or [],
            "bio": sh["bio"] or f"Independent MECH-listed workshop serving {ZONE_LABELS.get(zone, zone)}.",
            "operating_hours": sh_clean["operating_hours"],
            "holidays": sh_clean["holidays"],
            "supports_car": bool(sh["supports_car"]),
            "supports_bike": bool(sh["supports_bike"]),
            "supports_sos": bool(sh["supports_sos"]) if sh["supports_sos"] is not None else True,
            "supports_home": bool(sh["supports_home"]) if sh["supports_home"] is not None else True,
            "supports_in_workshop": bool(sh["supports_in_workshop"]) if sh["supports_in_workshop"] is not None else True,
            "capabilities": sh_clean["capabilities"],
            "is_online": bool(sh["is_online"]),
            "is_available": bool(sh["is_available"]),
            "active_jobs_count": act_cnt,
            "max_active_jobs": sh_clean["max_active_jobs"],
            "at_capacity": act_cnt >= sh_clean["max_active_jobs"],
            "response_window_mins": sh_clean["response_window_mins"],
            "verification_status": sh["verification_status"] or "UNVERIFIED",
            "avg_eta_mins": int(sh["avg_eta_mins"] or 35),
            "custom_pricing": sh_clean.get("custom_pricing") or {},
            "visit_fees": cfg["visit_fees"],
            "diagnosis_config": cfg["diagnosis_config"],
            "completed_jobs": int(st["completed_jobs"] or 0),
            "review_count": rev_cnt,
            "avg_rating": avg_r,
            "rating_label": f"{avg_r:.1f}" if rev_cnt > 0 else "New workshop",
            "reviews": reviews,
            "maps_url": f"https://www.openstreetmap.org/?mlat={sh['lat']}&mlon={sh['lng']}#map=15/{sh['lat']}/{sh['lng']}" if (sh["lat"] and sh["lng"]) else "",
        }
    }
    _hot_cache_set(cache_key, (fp_str, payload, time.monotonic()))
    return json_response(payload)


@require_http_methods(["GET", "POST"])
def ads_collection_view(request):
    if request.method == "POST":
        return admin_ads_create_view(request)

    rl = rate_limit_api("api_get", 240, 60)(lambda req: None)(request)
    if rl is not None:
        return rl

    sess = get_session(request)
    include_all = (request.GET.get("all") == "1") and bool(sess and sess["role"] == "admin")
    if not include_all:
        ads_payload = _hot_cache_get_swr(
            "ads_public",
            lambda: {"ads": list(Ad.objects.filter(is_active=1).order_by("id").values())},
        )
        return _etag_json_response(request, ads_payload, cache_key="ads_public")

    qs = Ad.objects.all().order_by("-id")
    return json_response({"ads": list(qs.values())})


def _build_reviews_public_payload():
    public_filter = (Q(is_review_public=1) | Q(is_review_public__isnull=True)) & Q(
        status="COMPLETED", rating_score__isnull=False
    )
    rev_fetched = orm_parallel_reads({
        "rows": lambda: list(
            Booking.objects.select_related("assigned_shop")
            .filter(public_filter)
            .order_by("-rated_at", "-id")[:30]
        ),
        "scores": lambda: list(Booking.objects.filter(public_filter).values_list("rating_score", flat=True)),
    })
    rows = rev_fetched["rows"]
    all_scores = rev_fetched["scores"]
    dist = {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0}
    total_rev = len(all_scores)
    score_sum = 0
    for sc_raw in all_scores:
        sc = max(1, min(5, int(sc_raw)))
        dist[str(sc)] += 1
        score_sum += sc
    avg_rating = round(score_sum / total_rev, 1) if total_rev > 0 else 0.0

    reviews = []
    for r in rows:
        parts = str(r.customer_name or "Customer").strip().split()
        disp_name = f"{parts[0]} {parts[1][0]}." if len(parts) > 1 else parts[0]
        reviews.append({
            "booking_code": r.booking_code,
            "customer_name": disp_name,
            "vehicle_type": r.vehicle_type,
            "vehicle_model": r.vehicle_model or "",
            "issue_category": r.issue_category,
            "service_mode": r.service_mode,
            "zone": r.zone,
            "zone_label": ZONE_LABELS.get(r.zone, r.zone),
            "shop_name": r.assigned_shop.shop_name if r.assigned_shop else "MECH Verified Workshop",
            "rating_score": int(r.rating_score),
            "rating_comment": r.rating_comment or "",
            "rated_at": (r.rated_at or r.created_at or "")[:10],
        })

    return {
        "reviews": reviews,
        "total_reviews": total_rev,
        "average_rating": avg_rating,
        "distribution": dist,
    }


def _get_reviews_public_payload():
    return _hot_cache_get_swr("reviews_public", _build_reviews_public_payload)


@require_GET
@rate_limit_api("api_get", 240, 60)
def reviews_view(request):
    return _etag_json_response(request, _get_reviews_public_payload(), cache_key="reviews_public")


def _build_home_public_bundle():
    from core.services import orm_get_google_client_id
    cat_data = _get_catalog_payload()
    ads_data = _hot_cache_get_swr(
        "ads_public",
        lambda: {"ads": list(Ad.objects.filter(is_active=1).order_by("id").values())},
    )
    rev_data = _get_reviews_public_payload()
    base_disc = _hot_cache_get_swr("workshops_discover_all", _build_workshops_discover_cache)
    return {
        "catalog": cat_data,
        "ads": ads_data.get("ads", []),
        "reviews": rev_data,
        "auth_config": {
            "google_client_id": orm_get_google_client_id(),
            "whatsapp_business_phone": cat_data.get("whatsapp_business_phone", ""),
        },
        "workshops_raw": base_disc["workshops"],
        "available_areas": sorted({w["zone_label"] for w in base_disc["workshops"] if w.get("zone_label")}),
    }


def build_home_bootstrap_dict(request):
    """Assemble full homepage bootstrap payload from SWR caches + fresh per-request me/csrf_token."""
    from marketplace.views_auth import _build_me_dict

    me_data = _build_me_dict(request)
    pub = _hot_cache_get_swr("home_public_bundle", _build_home_public_bundle)

    now_str = now_iso()
    disc_shops = []
    for raw_w in pub["workshops_raw"]:
        w_snoozed = bool(raw_w.get("snooze_until") and str(raw_w["snooze_until"]) > now_str)
        w = dict(raw_w)
        w["is_snoozed"] = w_snoozed
        w["is_open_now"] = bool(raw_w["is_online"] and raw_w["is_available"] and not w_snoozed and not raw_w["at_capacity"])
        disc_shops.append(w)

    return {
        "me": me_data,
        "catalog": pub["catalog"],
        "ads": pub["ads"],
        "reviews": pub["reviews"],
        "auth_config": pub["auth_config"],
        "discover": {
            "workshops": disc_shops,
            "available_areas": pub["available_areas"],
        },
    }


@require_GET
@rate_limit_api("api_get", 240, 60)
def home_bootstrap_view(request):
    """Single combined payload replacing 6 separate homepage API round-trips."""
    return json_response(build_home_bootstrap_dict(request))


@require_POST
@rate_limit_api("partner_apply", 5, 600)
def partners_apply_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    shop_name = str(data.get("shop_name", "")).strip()[:120]
    owner_name, on_err = validate_person_name(data.get("owner_name", ""), "Owner name")
    if on_err:
        return json_response({"error": on_err}, HTTPStatus.BAD_REQUEST)
    norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)

    zone = normalize_area_value(data.get("zone", ""))
    address = str(data.get("address", "")).strip()[:250]
    if len(shop_name) < 2 or not zone or len(address) < 4:
        return json_response(
            {"error": "Workshop name, service area, and full address are required."},
            HTTPStatus.BAD_REQUEST,
        )

    password, pw_err = validate_password_policy(data.get("password", ""), "Workshop portal password")
    if pw_err:
        return json_response({"error": pw_err}, HTTPStatus.BAD_REQUEST)

    if orm_is_phone_blocked(norm_phone):
        return json_response({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)

    license_photo_path = ""
    if data.get("license_photo_data"):
        try:
            license_photo_path = save_photo_data_url(data["license_photo_data"], "ws_lic_apply", tag="lic")
        except ValueError as exc:
            return json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    bkash_no = str(data.get("bkash_number", "")).strip()[:20]
    nagad_no = str(data.get("nagad_number", "")).strip()[:20]
    z_lat, z_lng = lookup_area_coords(zone) or (23.8191, 90.4368)
    caps = [c for c in (data.get("capabilities") or ALL_WORKSHOP_CAPABILITIES) if c in ALL_WORKSHOP_CAPABILITIES]
    if not caps:
        caps = list(ALL_WORKSHOP_CAPABILITIES)

    t = now_iso()
    with transaction.atomic():
        username = orm_derive_unique_username(shop_name)
        shop = PartnerShop.objects.create(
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
            verification_status="PENDING_REVIEW",
            bkash_number=bkash_no,
            nagad_number=nagad_no,
            payout_account=f"bKash: {bkash_no or norm_phone}",
            lat=z_lat,
            lng=z_lng,
            license_photo_path=license_photo_path,
            created_at=t,
        )
        User.objects.create(
            name=owner_name,
            phone=norm_phone,
            username=username,
            password_hash=hash_password(password),
            role="workshop",
            shop_id=shop.id,
            membership_plan="free",
            created_at=t,
        )
        orm_create_notification(
            role="admin",
            booking_code="PARTNER",
            category="partner_apply",
            title=f"New Workshop Application: {shop_name}",
            message=(
                f"{owner_name} ({norm_phone}) applied in {ZONE_LABELS.get(zone, zone)}. "
                f"Username: {username}. Review & verify in Workshops."
            ),
        )
        orm_log_audit(None, "public", owner_name, "PARTNER_APPLICATION", "partner_shop", shop.id, f"{shop_name} ({username})")
        _hot_cache_clear()

    return json_response(
        {"ok": True, "shop_id": shop.id, "username": username, "verification_status": "PENDING_REVIEW"},
        HTTPStatus.CREATED,
    )
