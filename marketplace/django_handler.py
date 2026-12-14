"""Django HttpRequest/HttpResponse Handler for MECH Marketplace API Endpoints."""
import base64
import csv
import hashlib
import hmac
import io
import json
import math
import os
import random
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from http import HTTPStatus
from django.http import HttpResponse, JsonResponse

from core.billing import (
    approve_pending_quotation,
    compute_booking_approved_totals,
    compute_booking_commission,
    compute_totals,
    compute_voucher_discount,
    create_quotation_version,
    get_commission_config,
    get_diagnosis_pricing,
    get_membership_benefits,
    get_user_membership_summary,
    resolve_shop_commission_rule,
    sync_voucher_used_count,
    validate_voucher,
)
from core.db import (
    ALL_WORKSHOP_CAPABILITIES,
    DATA_DIR,
    DB_ENGINE,
    DBIntegrityError,
    DEFAULT_COMMISSION_CONFIG,
    DEFAULT_DIAGNOSIS_CONFIG,
    DEFAULT_MEMBERSHIP_PLANS,
    DEFAULT_VISIT_FEES,
    DEFAULT_WHATSAPP_PHONE,
    DIAGNOSIS_SYMPTOM_OPTIONS,
    UPLOADS_DIR,
    USE_POSTGRES,
    VALID_COMMISSION_BASES,
    ZONE_COORDS,
    ZONE_LABELS,
    build_backup_zip_bytes,
    create_notification,
    dhaka_now,
    get_all_settings,
    get_conn,
    get_setting,
    hash_password,
    load_media_file,
    log_audit,
    normalize_phone,
    now_iso,
    parse_bdt_amount,
    parse_positive_qty,
    set_setting,
    validate_bd_phone,
    validate_otp_digits,
    validate_password_policy,
    verify_password,
)
from core.http import client_ip as trusted_client_ip
from core.middleware import is_https_request, is_origin_allowed
from core.services import (
    ADMIN_PATH,
    ADMIN_PASS,
    ADMIN_USER,
    IS_EPHEMERAL_ENV,
    RATE_LIMITER,
    TERMINAL_STATUSES,
    VALID_BOOKING_STATUSES,
    VALID_DIAGNOSIS_OUTCOMES,
    VALID_MODES,
    VALID_ROLES,
    VALID_SECOND_VISIT_REASONS,
    VALID_VEHICLES,
    VALID_ZONES,
    WORKSHOP_FAULT_PARTIES,
    _cache_session_del,
    _cache_session_get,
    _cache_session_set,
    _hot_cache_clear,
    _hot_cache_get,
    _hot_cache_set,
    booking_required_capabilities,
    build_whatsapp_url,
    compute_workshop_score,
    DEFAULT_GOOGLE_CLIENT_ID,
    derive_unique_username,
    find_active_unpaid_booking,
    find_or_create_whatsapp_customer,
    generate_booking_code,
    get_catalog_capabilities_map,
    get_email_provider_status,
    get_google_client_id,
    get_shop_active_jobs_count,
    get_whatsapp_business_phone,
    haversine_km,
    is_booking_customer_owner,
    is_booking_fully_settled,
    is_phone_blocked,
    is_shop_snoozed,
    link_customer_bookings_by_phone,
    notify_payment_disbursed,
    record_status_change,
    reject_tampered_client_financials,
    resolve_problem_price_for_shop,
    sanitize_shop,
    sanitize_user,
    save_photo_data_url,
    send_mech_email_async,
    send_payment_receipt_email,
    serialize_booking,
    serialize_bookings_batch,
    shop_meets_booking_capabilities,
    shop_supports_service_mode,
    upsert_workshop_settlement,
    validate_email_addr,
    validate_person_name,
    verify_and_consume_email_otp,
)
from core.vehicle_specs import lookup_best_vehicle_spec, search_vehicle_specs


class _HeadersProxy:
    """Case-insensitive mapping backed by Django request.headers / META."""

    def __init__(self, request):
        self._req = request

    def get(self, key, default=""):
        val = self._req.headers.get(key)
        return val if val is not None else default


class DjangoMechHandler:
    """Adapts Django HttpRequest to MECH endpoint logic and builds a native Django HttpResponse."""

    def __init__(self, request):
        self.request = request
        self.path = request.get_full_path()
        self.command = request.method
        self.headers = _HeadersProxy(request)
        self.client_address = (request.META.get("REMOTE_ADDR") or "local", 0)
        self._req_t0 = getattr(request, "_mech_t0", time.perf_counter())
        self._status = int(HTTPStatus.OK)
        self._headers = []
        self._cookies_raw = []
        self.wfile = io.BytesIO()
        self._django_response = None

    def dispatch(self):
        m = self.request.method.upper()
        if m == "GET":
            self.do_GET()
        elif m == "POST":
            self.do_POST()
        elif m == "PUT":
            self.do_PUT()
        elif m == "PATCH":
            self.do_PATCH()
        elif m == "DELETE":
            self.do_DELETE()
        else:
            self.send_json({"error": "Method not allowed."}, HTTPStatus.METHOD_NOT_ALLOWED)
        return self._build_django_response()

    def _build_django_response(self):
        if self._django_response is not None:
            return self._django_response
        raw_body = self.wfile.getvalue()
        ctype = "application/octet-stream"
        extra = {}
        for k, v in self._headers:
            kl = k.lower()
            if kl == "content-type":
                ctype = v
            elif kl in ("content-length", "set-cookie"):
                continue
            else:
                extra[k] = v
        resp = HttpResponse(raw_body, status=self._status, content_type=ctype)
        for k, v in extra.items():
            resp[k] = v
        for raw_sc in self._cookies_raw:
            self._apply_raw_set_cookie(resp, raw_sc)
        return resp

    @staticmethod
    def _apply_raw_set_cookie(resp, raw_sc):
        parts = [p.strip() for p in raw_sc.split(";") if p.strip()]
        if not parts or "=" not in parts[0]:
            return
        name, val = parts[0].split("=", 1)
        kwargs = {"path": "/"}
        for attr in parts[1:]:
            low = attr.lower()
            if low == "httponly":
                kwargs["httponly"] = True
            elif low == "secure":
                kwargs["secure"] = True
            elif low.startswith("path="):
                kwargs["path"] = attr.split("=", 1)[1]
            elif low.startswith("samesite="):
                kwargs["samesite"] = attr.split("=", 1)[1]
            elif low.startswith("max-age="):
                try:
                    kwargs["max_age"] = int(attr.split("=", 1)[1])
                except ValueError:
                    pass
        resp.set_cookie(name, val, **kwargs)

    def _client_ip(self):
        return trusted_client_ip(self.request)

    def _is_https(self):
        return is_https_request(self.request)

    def _is_origin_allowed(self, origin):
        return is_origin_allowed(self.request, origin)

    def _check_origin(self):
        origin = self.headers.get("Origin", "").strip()
        if origin and not self._is_origin_allowed(origin):
            self.send_json({"error": "Cross-origin request blocked by CORS policy."}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def _check_rate_limit(self, bucket, max_requests, window_seconds, key=None):
        rl_key = str(key or "").strip().lower() or self._client_ip()
        allowed, retry_after = RATE_LIMITER.allow(bucket, rl_key, max_requests, window_seconds)
        if not allowed:
            resp = JsonResponse({"error": "Too many requests. Please slow down and try again shortly."}, status=int(HTTPStatus.TOO_MANY_REQUESTS))
            resp["Retry-After"] = str(retry_after)
            resp["Cache-Control"] = "no-store"
            self._django_response = resp
            return False
        return True

    def _get_session(self):
        from core.http import get_session
        return get_session(self.request)

    def _create_session(self, role, user_id=None, shop_id=None, username="", conn=None):
        from core.http import create_session
        return create_session(role, user_id=user_id, shop_id=shop_id, username=username, conn=conn)

    def _clear_session(self):
        from core.http import clear_session
        clear_session(self.request)

    def _check_csrf_if_authenticated(self, sess):
        if not sess:
            return True
        sent = self.headers.get("X-CSRF-Token", "").strip()
        if not sent or not hmac.compare_digest(sent, sess["csrf_token"]):
            self.send_json({"error": "Invalid or missing CSRF token. Refresh the page and retry."}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def _require_role(self, allowed_roles, hide_as_not_found=False):
        sess = self._get_session()
        if sess and sess["role"] in allowed_roles:
            return sess
        if hide_as_not_found:
            self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)
            return None
        accept = self.headers.get("Accept", "")
        if "text/html" in accept and self.command == "GET":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login")
            self.end_headers()
        else:
            self.send_json({"error": "Authorisation required."}, HTTPStatus.UNAUTHORIZED if not sess else HTTPStatus.FORBIDDEN)
        return None

    def send_response(self, code, message=None):
        self._status = int(code)

    def send_header(self, keyword, value):
        if keyword.lower() == "set-cookie":
            self._cookies_raw.append(value)
        else:
            self._headers.append((keyword, value))

    def end_headers(self):
        pass

    def _accepts_gzip(self):
        return False  # Handled cleanly by Django GZipMiddleware

    def send_json(self, payload, status=HTTPStatus.OK):
        resp = JsonResponse(payload, status=int(status), json_dumps_params={"ensure_ascii": False})
        resp["Cache-Control"] = "no-store"
        self._django_response = resp

    def send_json_with_cookie(self, payload, token, csrf_token, status=HTTPStatus.OK):
        sec = self._is_https()
        resp = JsonResponse(payload, status=int(status), json_dumps_params={"ensure_ascii": False})
        resp["Cache-Control"] = "no-store"
        resp.set_cookie("gc_session", token, httponly=True, path="/", samesite="Strict", secure=sec)
        resp.set_cookie("gc_csrf", csrf_token, httponly=False, path="/", samesite="Strict", secure=sec)
        self._django_response = resp

    def read_json_body(self):
        raw = self.request.body
        if not raw or len(raw) > 10 * 1024 * 1024:
            return None
        return json.loads(raw.decode("utf-8"))

    def _serve_allowlisted_static(self, clean_path, sess):
        from marketplace.views_pages import serve_public_asset
        self._django_response = serve_public_asset(self.request)
        return self._django_response

    def _can_view_upload(self, filename, sess, tracking_secret):
        from marketplace.views_pages import _can_view_upload
        return _can_view_upload(filename, sess, tracking_secret)

    def do_GET(self):
        self._req_t0 = time.perf_counter()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path.startswith("/api/"):
            if not self._check_rate_limit("api_get", 240, 60):
                return
        if path == "/api/bookings/track":
            if not self._check_rate_limit("track", 40, 300):
                return

        sess = self._get_session()

        # Block any separate technician portal or API strictly (3 portals only)
        if path in ("/technician", "/technician.html", "/technician.js") or path.startswith("/api/technician"):
            return self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)

        if path.startswith("/uploads/"):
            fname = os.path.basename(path[len("/uploads/"):])
            t_sec = qs.get("secret", [""])[0]
            if not self._can_view_upload(fname, sess, t_sec):
                return self.send_json({"error": "Not authorised to view this file."}, HTTPStatus.FORBIDDEN)
            full_file = os.path.realpath(os.path.join(UPLOADS_DIR, fname))
            raw = None
            ctype = None
            if full_file.startswith(os.path.realpath(UPLOADS_DIR) + os.sep) and os.path.isfile(full_file):
                ext = os.path.splitext(fname)[1].lower()
                ctype = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
                with open(full_file, "rb") as f:
                    raw = f.read()
            else:
                db_ctype, db_raw = load_media_file(fname)
                if db_raw is not None:
                    ctype, raw = db_ctype, db_raw
            if raw is None:
                return self.send_json({"error": "File not found."}, HTTPStatus.NOT_FOUND)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, max-age=300")
            self.end_headers()
            self.wfile.write(raw)
            return

        # Hide admin API routes with 404 for unauthenticated/non-admin callers
        if path.startswith("/api/admin/") or path in ("/api/bookings", "/api/shops"):
            if not self._require_role({"admin"}, hide_as_not_found=True):
                return
        if path.startswith("/api/workshop/"):
            if not self._require_role({"workshop"}):
                return

        if path == "/robots.txt":
            body = b"User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /admin\nDisallow: /workshop\n"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/health":
            return self.send_json({
                "ok": True,
                "brand": "MECH",
                "db_engine": DB_ENGINE,
                "persistent_storage": USE_POSTGRES or (not IS_EPHEMERAL_ENV),
                "portals": ["customer", "workshop", "admin"],
                "hours": "8:00 AM - 11:00 PM",
                "zones": list(ZONE_LABELS.keys()),
                "zone_labels": ZONE_LABELS,
            })

        if path == "/api/vehicles/specs":
            q_spec = (qs.get("q", [""])[0]).strip()
            v_t = (qs.get("vehicle_type", [""])[0]).strip().lower()
            specs = search_vehicle_specs(q_spec, vehicle_type=v_t or None, limit=12)
            return self.send_json({"specs": specs})

        if path == "/api/catalog":
            cached = _hot_cache_get("catalog")
            if cached is not None:
                return self.send_json(cached)
            with get_conn() as conn:
                services = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM service_catalog WHERE is_active = 1 ORDER BY display_order ASC, id ASC"
                    ).fetchall()
                ]
                visit_fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                diag_config = get_setting(conn, "diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
                plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                wa_phone = get_whatsapp_business_phone(conn)
                payload = {
                    "services": services,
                    "visit_fees": visit_fees,
                    "diagnosis_config": diag_config,
                    "diagnosis_symptoms": DIAGNOSIS_SYMPTOM_OPTIONS,
                    "zones": ZONE_LABELS,
                    "workshop_capabilities": ALL_WORKSHOP_CAPABILITIES,
                    "membership_plans": plans,
                    "whatsapp_business_phone": wa_phone,
                }
                _hot_cache_set("catalog", payload)
                return self.send_json(payload)

        if path == "/api/workshops/discover":
            q_mode = (qs.get("service_mode", [""])[0]).strip().lower()
            q_zone = (qs.get("zone", [""])[0]).strip().lower()
            q_veh = (qs.get("vehicle", [""])[0]).strip().lower()
            q_cap = (qs.get("capability", [""])[0]).strip().lower()
            q_caps_raw = (qs.get("capabilities", [""])[0]).strip().lower()
            q_caps = [c.strip() for c in q_caps_raw.split(",") if c.strip() and c.strip() != "all"]
            if q_cap and q_cap != "all" and q_cap not in q_caps:
                q_caps.append(q_cap)
            q_avail_only = (qs.get("available_now", [""])[0]).strip().lower() in ("1", "true", "yes")
            q_open_only = (qs.get("open_only", [""])[0]).strip().lower() in ("1", "true", "yes")
            q_problem_id = (qs.get("problem_id", [""])[0]).strip()
            q_sort = (qs.get("sort", ["recommended"])[0]).strip().lower()
            q_text = (qs.get("q", [""])[0]).strip().lower()
            q_radius_km = 0.0
            try:
                if qs.get("radius_km", [""])[0]:
                    q_radius_km = max(0.0, float(qs["radius_km"][0]))
            except Exception:
                q_radius_km = 0.0
            q_lat = None
            q_lng = None
            try:
                if qs.get("lat", [""])[0] and qs.get("lng", [""])[0]:
                    q_lat = float(qs["lat"][0])
                    q_lng = float(qs["lng"][0])
            except Exception:
                q_lat, q_lng = None, None
            if q_lat is None and q_zone in ZONE_COORDS:
                q_lat, q_lng = ZONE_COORDS[q_zone]

            base_data = _hot_cache_get("workshops_discover_all")
            if base_data is None:
                with get_conn() as conn:
                    shops = conn.execute(
                        "SELECT * FROM partner_shops WHERE is_suspended = 0 AND commission_paused = 0 ORDER BY is_online DESC, id ASC"
                    ).fetchall()
                    visit_fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                    diag_cfg = get_setting(conn, "diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
                    stats_map = {}
                    for r in conn.execute(
                        """
                        SELECT assigned_shop_id,
                               COUNT(*) AS completed_jobs,
                               COUNT(rating_score) AS review_count,
                               AVG(rating_score) AS avg_rating
                        FROM bookings
                        WHERE assigned_shop_id IS NOT NULL AND status = 'COMPLETED'
                        GROUP BY assigned_shop_id
                        """
                    ).fetchall():
                        stats_map[r["assigned_shop_id"]] = {
                            "completed_jobs": int(r["completed_jobs"] or 0),
                            "review_count": int(r["review_count"] or 0),
                            "avg_rating": round(float(r["avg_rating"]), 1) if r["avg_rating"] is not None else 0.0,
                        }
                    active_map = {}
                    for ar in conn.execute(
                        """
                        SELECT assigned_shop_id, COUNT(*) AS cnt
                        FROM bookings
                        WHERE assigned_shop_id IS NOT NULL
                          AND status NOT IN ('COMPLETED', 'CANCELLED', 'CLOSED_WITHOUT_REPAIR', 'REFUNDED', 'REJECTED')
                        GROUP BY assigned_shop_id
                        """
                    ).fetchall():
                        active_map[ar["assigned_shop_id"]] = int(ar["cnt"] or 0)
                    reviews_map = {}
                    for rv in conn.execute(
                        """
                        SELECT booking_code, assigned_shop_id, customer_name, rating_score, rating_comment,
                               workshop_reply, workshop_replied_at, issue_category, service_mode, rated_at
                        FROM bookings
                        WHERE assigned_shop_id IS NOT NULL AND rating_score IS NOT NULL AND is_review_public = 1
                        ORDER BY id DESC
                        """
                    ).fetchall():
                        lst = reviews_map.setdefault(rv["assigned_shop_id"], [])
                        if len(lst) < 15:
                            lst.append({
                                "booking_code": rv["booking_code"],
                                "customer_name": rv["customer_name"],
                                "rating_score": int(rv["rating_score"]),
                                "rating_comment": rv["rating_comment"] or "Verified completed service.",
                                "workshop_reply": rv["workshop_reply"] or "",
                                "workshop_replied_at": (rv["workshop_replied_at"] or "")[:10],
                                "issue_category": rv["issue_category"] or "",
                                "service_mode": rv["service_mode"] or "",
                                "rated_at": (rv["rated_at"] or "")[:10],
                            })

                    items = []
                    for sh in shops:
                        sh_clean = sanitize_shop(sh)
                        st = stats_map.get(sh["id"], {"completed_jobs": 0, "review_count": 0, "avg_rating": 0.0})
                        act_cnt = active_map.get(sh["id"], 0)
                        max_jobs = sh_clean["max_active_jobs"]
                        custom_p = sh_clean.get("custom_pricing") or {}
                        est_insp = int(custom_p.get("inspection_fee") or (diag_cfg.get("bike", {}).get("in_workshop", {}).get("diagnosis_fee", 100)))
                        est_home_visit = int((visit_fees.get("home") or {}).get("bike", 250))
                        est_sos_visit = int((visit_fees.get("roadside") or {}).get("bike", 350))
                        items.append({
                            "id": sh["id"],
                            "shop_name": sh["shop_name"],
                            "owner_name": sh["owner_name"],
                            "zone": sh["zone"],
                            "zone_label": ZONE_LABELS.get(sh["zone"], sh["zone"]),
                            "area_display": ZONE_LABELS.get(sh["zone"], sh["zone"]),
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
                            "bio": sh["bio"] or f"Independent MECH-listed workshop serving {ZONE_LABELS.get(sh['zone'], sh['zone'])} and nearby Dhaka corridors.",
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

            alias_map = {
                "wiring": "battery_electrical", "wire": "battery_electrical", "electrical": "battery_electrical",
                "battery": "battery_electrical", "light": "battery_electrical", "starter": "battery_electrical",
                "ওয়্যারিং": "battery_electrical", "ব্যাটারি": "battery_electrical", "ইলেকট্রিক": "battery_electrical",
                "tire": "tire_puncture", "tyre": "tire_puncture", "puncture": "tire_puncture", "flat": "tire_puncture",
                "চাকা": "tire_puncture", "পাংচার": "tire_puncture",
                "brake": "brake_clutch", "clutch": "brake_clutch", "gear": "brake_clutch",
                "ব্রেক": "brake_clutch", "ক্লাচ": "brake_clutch", "গিয়ার": "brake_clutch",
                "ac": "ac_cooling", "cooling": "ac_cooling", "gas": "ac_cooling", "এসি": "ac_cooling",
                "scan": "obd_diagnostics", "obd": "obd_diagnostics", "diagnosis": "obd_diagnostics", "স্ক্যান": "obd_diagnostics",
                "engine": "engine_overhaul", "overheat": "engine_overhaul", "smoke": "engine_overhaul", "ইঞ্জিন": "engine_overhaul",
                "oil": "general_repair", "tune": "general_repair", "chain": "general_repair", "servicing": "general_repair", "অয়েল": "general_repair",
                "tow": "towing_recovery", "towing": "towing_recovery",
            }
            matched_caps = {cap_id for kw, cap_id in alias_map.items() if q_text and kw in q_text}

            filtered = []
            outside_radius_count = 0
            for raw_w in base_data["workshops"]:
                w_snoozed = bool(raw_w.get("snooze_until") and str(raw_w["snooze_until"]) > now_iso())
                w_open_now = bool(raw_w["is_online"] and raw_w["is_available"] and not w_snoozed and not raw_w["at_capacity"])
                if q_mode == "roadside" and not raw_w["supports_sos"]:
                    continue
                if q_mode == "home" and not raw_w["supports_home"]:
                    continue
                if q_mode == "in_workshop" and not raw_w["supports_in_workshop"]:
                    continue
                if q_zone and q_zone != "all" and raw_w["zone"] != q_zone and q_zone not in (raw_w.get("service_areas") or []):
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
                # Multi-problem matching: show full matches first, clearly disclose partial limitations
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

                # Effective display estimate based on requested mode, vehicle & custom problem price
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

            # Sorting
            if q_sort == "nearest":
                filtered.sort(key=lambda x: (x["match_type"] != "full", x["approx_distance_km"] if x["approx_distance_km"] is not None else 999.0, not x["is_online"]))
            elif q_sort == "highest_rated":
                filtered.sort(key=lambda x: (x["match_type"] != "full", x["review_count"] == 0, -x["avg_rating"], -x["review_count"]))
            elif q_sort == "most_reviewed":
                filtered.sort(key=lambda x: (x["match_type"] != "full", -x["review_count"], -x["avg_rating"]))
            elif q_sort == "lowest_price":
                filtered.sort(key=lambda x: (x["match_type"] != "full", x["est_mode_price"], -x["avg_rating"]))
            else:
                # Recommended: full match -> online & available & not at capacity -> verified -> rating -> nearest
                filtered.sort(key=lambda x: (
                    x["match_type"] != "full",
                    not (x["is_online"] and x["is_available"] and not x["at_capacity"]),
                    x["verification_status"] != "VERIFIED",
                    -x["avg_rating"],
                    x["approx_distance_km"] if x["approx_distance_km"] is not None else 50.0,
                ))

            return self.send_json({
                "workshops": filtered,
                "total_count": len(filtered),
                "radius_km": q_radius_km,
                "outside_radius_count": outside_radius_count,
                "zones": base_data["zones"],
                "capabilities": base_data["capabilities"],
                "visit_fees": base_data["visit_fees"],
            })

        match_ws_detail = re.match(r"^/api/workshops/(\d+)$", path)
        if match_ws_detail:
            ws_id = int(match_ws_detail.group(1))
            with get_conn() as conn:
                sh = conn.execute("SELECT * FROM partner_shops WHERE id = ? AND is_suspended = 0", (ws_id,)).fetchone()
                if not sh:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                sh_clean = sanitize_shop(sh)
                st = conn.execute(
                    """
                    SELECT COUNT(*) AS completed_jobs, COUNT(rating_score) AS review_count, AVG(rating_score) AS avg_rating
                    FROM bookings WHERE assigned_shop_id = ? AND status = 'COMPLETED'
                    """,
                    (ws_id,),
                ).fetchone()
                act_cnt = get_shop_active_jobs_count(conn, ws_id)
                reviews = [
                    {
                        "booking_code": r["booking_code"],
                        "customer_name": r["customer_name"],
                        "rating_score": int(r["rating_score"]),
                        "rating_comment": r["rating_comment"] or "Verified completed service.",
                        "workshop_reply": r["workshop_reply"] or "",
                        "workshop_replied_at": (r["workshop_replied_at"] or "")[:10],
                        "issue_category": r["issue_category"] or "",
                        "service_mode": r["service_mode"] or "",
                        "rated_at": (r["rated_at"] or "")[:10],
                    }
                    for r in conn.execute(
                        """
                        SELECT booking_code, customer_name, rating_score, rating_comment,
                               workshop_reply, workshop_replied_at, issue_category, service_mode, rated_at
                        FROM bookings
                        WHERE assigned_shop_id = ? AND rating_score IS NOT NULL AND is_review_public = 1
                        ORDER BY id DESC LIMIT 30
                        """,
                        (ws_id,),
                    ).fetchall()
                ]
                visit_fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                diag_cfg = get_setting(conn, "diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
                # Mask direct workshop phone publicly to prevent off-platform bypass; revealed once booking is accepted
                is_admin_or_self = bool(sess and (sess["role"] == "admin" or (sess["role"] == "workshop" and sess.get("shop_id") == ws_id)))
                rev_cnt = int(st["review_count"] or 0)
                avg_r = round(float(st["avg_rating"]), 1) if st["avg_rating"] is not None else 0.0
                return self.send_json({
                    "workshop": {
                        "id": sh["id"],
                        "shop_name": sh["shop_name"],
                        "owner_name": sh["owner_name"],
                        "phone": sh["phone"] if is_admin_or_self else "Shared after booking confirmation",
                        "address": sh["address"] if (is_admin_or_self or sh["supports_in_workshop"]) else ZONE_LABELS.get(sh["zone"], sh["zone"]),
                        "zone": sh["zone"],
                        "zone_label": ZONE_LABELS.get(sh["zone"], sh["zone"]),
                        "service_areas": sh_clean["service_areas"],
                        "lat": sh["lat"],
                        "lng": sh["lng"],
                        "logo_path": sh_clean.get("logo_path") or "",
                        "cover_path": sh_clean.get("cover_path") or "",
                        "gallery": sh_clean.get("gallery") or [],
                        "bio": sh["bio"] or f"Independent MECH-listed workshop serving {ZONE_LABELS.get(sh['zone'], sh['zone'])}.",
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
                        "visit_fees": visit_fees,
                        "diagnosis_config": diag_cfg,
                        "completed_jobs": int(st["completed_jobs"] or 0),
                        "review_count": rev_cnt,
                        "avg_rating": avg_r,
                        "rating_label": f"{avg_r:.1f}" if rev_cnt > 0 else "New workshop",
                        "reviews": reviews,
                        "maps_url": f"https://www.openstreetmap.org/?mlat={sh['lat']}&mlon={sh['lng']}#map=15/{sh['lat']}/{sh['lng']}" if (sh["lat"] and sh["lng"]) else "",
                    }
                })

        if path == "/api/notifications":
            if not sess:
                return self.send_json({"error": "Authentication required."}, HTTPStatus.UNAUTHORIZED)
            with get_conn() as conn:
                if sess["role"] == "workshop":
                    rows = conn.execute(
                        "SELECT * FROM notifications WHERE shop_id = ? OR (user_id = ? AND role = 'workshop') ORDER BY id DESC LIMIT 40",
                        (sess.get("shop_id"), sess.get("user_id")),
                    ).fetchall()
                elif sess["role"] == "admin":
                    rows = conn.execute(
                        "SELECT * FROM notifications WHERE role = 'admin' ORDER BY id DESC LIMIT 50"
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM notifications WHERE user_id = ? AND role = 'customer' ORDER BY id DESC LIMIT 40",
                        (sess.get("user_id"),),
                    ).fetchall()
                notifs = [dict(r) for r in rows]
                unread = sum(1 for n in notifs if not n["is_read"])
                return self.send_json({"notifications": notifs, "unread_count": unread})

        if path == "/api/ads":
            include_all = qs.get("all", [""])[0] == "1" and sess and sess["role"] == "admin"
            if not include_all:
                cached = _hot_cache_get("ads_public")
                if cached is not None:
                    return self.send_json(cached)
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT * FROM ads ORDER BY id DESC" if include_all else "SELECT * FROM ads WHERE is_active = 1 ORDER BY id ASC"
                ).fetchall()
                payload = {"ads": [dict(r) for r in rows]}
                if not include_all:
                    _hot_cache_set("ads_public", payload)
                return self.send_json(payload)

        if path == "/api/auth/config":
            with get_conn() as conn:
                return self.send_json({
                    "google_client_id": get_google_client_id(conn),
                    "whatsapp_business_phone": get_whatsapp_business_phone(conn),
                })

        if path == "/api/reviews":
            with get_conn() as conn:
                rows = conn.execute(
                    """
                    SELECT b.id, b.booking_code, b.customer_name, b.vehicle_type, b.vehicle_model,
                           b.issue_category, b.service_mode, b.zone, b.rating_score, b.rating_comment,
                           b.rated_at, b.created_at, ps.shop_name
                    FROM bookings b
                    LEFT JOIN partner_shops ps ON ps.id = b.assigned_shop_id
                    WHERE b.status = 'COMPLETED' AND b.rating_score IS NOT NULL AND COALESCE(b.is_review_public, 1) = 1
                    ORDER BY b.rated_at DESC, b.id DESC
                    LIMIT 30
                    """
                ).fetchall()
                all_scores = conn.execute(
                    "SELECT rating_score FROM bookings WHERE status = 'COMPLETED' AND rating_score IS NOT NULL AND COALESCE(is_review_public, 1) = 1"
                ).fetchall()
                dist = {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0}
                total_rev = len(all_scores)
                score_sum = 0
                for sr in all_scores:
                    sc = max(1, min(5, int(sr["rating_score"])))
                    dist[str(sc)] += 1
                    score_sum += sc
                avg_rating = round(score_sum / total_rev, 1) if total_rev > 0 else 0.0

                reviews = []
                for r in rows:
                    parts = str(r["customer_name"] or "Customer").strip().split()
                    disp_name = f"{parts[0]} {parts[1][0]}." if len(parts) > 1 else parts[0]
                    reviews.append({
                        "booking_code": r["booking_code"],
                        "customer_name": disp_name,
                        "vehicle_type": r["vehicle_type"],
                        "vehicle_model": r["vehicle_model"] or "",
                        "issue_category": r["issue_category"],
                        "service_mode": r["service_mode"],
                        "zone": r["zone"],
                        "zone_label": ZONE_LABELS.get(r["zone"], r["zone"]),
                        "shop_name": r["shop_name"] or "MECH Verified Workshop",
                        "rating_score": int(r["rating_score"]),
                        "rating_comment": r["rating_comment"] or "",
                        "rated_at": (r["rated_at"] or r["created_at"] or "")[:10],
                    })
                return self.send_json({
                    "reviews": reviews,
                    "total_reviews": total_rev,
                    "average_rating": avg_rating,
                    "distribution": dist,
                })

        if path == "/api/me":
            with get_conn(readonly=(not sess or sess.get("role") != "customer")) as conn:
                all_cfg = get_all_settings(conn)
                plans = all_cfg.get("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                g_cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip() or str(all_cfg.get("google_client_id", "") or "").strip() or DEFAULT_GOOGLE_CLIENT_ID
                if not sess:
                    return self.send_json({
                        "authenticated": False,
                        "role": None,
                        "membership_plans": plans,
                        "membership_status": get_user_membership_summary(conn, None),
                        "google_client_id": g_cid,
                    })

                user_data = None
                vehicles = []
                history = []
                active_booking = None
                mem_status = get_user_membership_summary(conn, None)
                if sess.get("user_id"):
                    u = conn.execute("SELECT * FROM users WHERE id = ?", (sess["user_id"],)).fetchone()
                    if u:
                        user_data = sanitize_user(u)
                        if sess["role"] == "customer":
                            link_customer_bookings_by_phone(conn, u["id"], u["phone"])
                            mem_status = get_user_membership_summary(conn, u["id"])
                            for v_row in conn.execute("SELECT * FROM vehicle_profiles WHERE user_id = ? ORDER BY id DESC", (u["id"],)).fetchall():
                                vd = dict(v_row)
                                try:
                                    vd["specs"] = json.loads(vd.get("specs_json") or "{}")
                                except Exception:
                                    vd["specs"] = {}
                                vehicles.append(vd)
                            rows = conn.execute("SELECT * FROM bookings WHERE user_id = ? ORDER BY id DESC LIMIT 120", (u["id"],)).fetchall()
                            history = serialize_bookings_batch(conn, rows, viewer_role=sess["role"], viewer_uid=u["id"])
                            for r, sb in zip(rows, history):
                                if not active_booking and not is_booking_fully_settled(r):
                                    active_booking = sb

                return self.send_json({
                    "authenticated": True,
                    "role": sess["role"],
                    "username": sess["username"],
                    "shop_id": sess.get("shop_id"),
                    "csrf_token": sess["csrf_token"],
                    "user": user_data,
                    "vehicles": vehicles,
                    "services_taken": len(history),
                    "completed_count": sum(1 for h in history if h["status"] == "COMPLETED"),
                    "unrated_completed": [
                        {
                            "booking_code": h["booking_code"],
                            "issue_category": h["issue_category"],
                            "vehicle_type": h["vehicle_type"],
                            "vehicle_model": h.get("vehicle_model") or "",
                            "shop_name": h.get("assigned_shop", {}).get("shop_name") if h.get("assigned_shop") else "",
                        }
                        for h in history
                        if h["status"] == "COMPLETED" and not h.get("rating_score")
                    ],
                    "active_booking": active_booking,
                    "history": history,
                    "membership_plans": plans,
                    "membership_status": mem_status,
                    "google_client_id": g_cid,
                })

        if path == "/api/bookings/share":
            code = (qs.get("code", [""])[0]).strip().upper()
            t_sec = (qs.get("secret", [""])[0]).strip()
            if not code or not t_sec:
                return self.send_json({"error": "Booking code and share secret are required."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or not hmac.compare_digest(str(b["tracking_secret"] or ""), t_sec):
                    return self.send_json({"error": "Invalid share link."}, HTTPStatus.NOT_FOUND)
                sh_name = ""
                sh_zone = ZONE_LABELS.get(b["zone"], b["zone"])
                if b["assigned_shop_id"]:
                    sh = conn.execute("SELECT shop_name, zone FROM partner_shops WHERE id = ?", (b["assigned_shop_id"],)).fetchone()
                    if sh:
                        sh_name = sh["shop_name"]
                        sh_zone = ZONE_LABELS.get(sh["zone"], sh["zone"])
                totals = compute_booking_approved_totals(b)
                return self.send_json({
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

        match_msg_get = re.match(r"^/api/bookings/([^/]+)/messages$", path)
        if match_msg_get:
            code = urllib.parse.unquote(match_msg_get.group(1)).upper()
            t_sec = (qs.get("secret", [""])[0]).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                allowed = False
                if sess and (sess["role"] == "admin" or (sess["role"] == "workshop" and b["assigned_shop_id"] == sess.get("shop_id"))):
                    allowed = True
                elif is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    allowed = True
                if not allowed:
                    return self.send_json({"error": "Not authorised to view booking chat."}, HTTPStatus.FORBIDDEN)
                msgs = [
                    dict(m)
                    for m in conn.execute("SELECT * FROM booking_messages WHERE booking_id = ? ORDER BY id ASC LIMIT 80", (b["id"],)).fetchall()
                ]
                return self.send_json({"messages": msgs, "booking_code": code})

        if path == "/api/bookings/track":
            code = (qs.get("code", [""])[0]).strip().upper()
            phone = (qs.get("phone", [""])[0]).strip()
            t_sec = (qs.get("secret", [""])[0]).strip()
            v_role = sess["role"] if sess else "public"
            v_uid = sess.get("user_id") if sess else None
            with get_conn() as conn:
                row = None
                if code:
                    if not re.match(r"^[A-Z0-9\-]{4,24}$", code):
                        return self.send_json({"error": "Invalid booking code format."}, HTTPStatus.BAD_REQUEST)
                    row = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                elif phone:
                    # Block unauthenticated phone-number enumeration
                    if not sess or sess["role"] not in ("customer", "admin"):
                        return self.send_json({"error": "Please track by booking code (e.g. MECH-1001), or sign in to look up by phone number."}, HTTPStatus.UNAUTHORIZED)
                    norm_ph, ph_err = validate_bd_phone(phone)
                    if ph_err:
                        return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
                    for r in conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall():
                        if normalize_phone(r["customer_phone"]) == norm_ph:
                            if sess["role"] == "admin" or r["user_id"] == v_uid:
                                row = r
                                break
                else:
                    return self.send_json({"error": "Booking code or valid Bangladesh phone number is required."}, HTTPStatus.BAD_REQUEST)

                if not row:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                eff_role = v_role
                if v_role == "workshop" and row["assigned_shop_id"] != sess.get("shop_id"):
                    eff_role = "public"
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role=eff_role, viewer_uid=v_uid, tracking_secret=t_sec)})

        match_inv = re.match(r"^/api/bookings/([^/]+)/invoice$", path)
        if match_inv:
            code = urllib.parse.unquote(match_inv.group(1)).upper()
            t_sec = (qs.get("secret", [""])[0]).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                allowed = False
                if sess and (sess["role"] == "admin" or (sess["role"] == "workshop" and b["assigned_shop_id"] == sess.get("shop_id"))):
                    allowed = True
                elif is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    allowed = True
                if not allowed:
                    return self.send_json({"error": "Not authorised to view this invoice."}, HTTPStatus.FORBIDDEN)
                sb = serialize_booking(conn, b, viewer_role=sess["role"] if sess else "customer", viewer_uid=sess.get("user_id") if sess else b["user_id"], tracking_secret=t_sec)
                return self.send_json({"invoice": sb})

        # ── Workshop GET endpoints ───────────────────────────────────────────
        if path == "/api/workshop/requests":
            shop_id = sess["shop_id"]
            with get_conn(readonly=True) as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                if not shop:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                shop_clean = sanitize_shop(shop)
                preloaded_shops = {int(shop["id"]): shop_clean}
                s_lat = float(shop["lat"] if shop["lat"] is not None else ZONE_COORDS.get(shop["zone"], (23.8191, 90.4368))[0])
                s_lng = float(shop["lng"] if shop["lng"] is not None else ZONE_COORDS.get(shop["zone"], (23.8191, 90.4368))[1])

                assigned_rows = conn.execute("SELECT * FROM bookings WHERE assigned_shop_id = ? ORDER BY id DESC", (shop_id,)).fetchall()
                active_cnt = sum(
                    1 for r in assigned_rows
                    if r["status"] not in ("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED")
                )

                nearby_candidates = []
                if shop["is_online"] and not shop["is_suspended"] and not shop["commission_paused"]:
                    open_rows = conn.execute(
                        "SELECT * FROM bookings WHERE assigned_shop_id IS NULL AND status IN ('REQUESTED', 'SEARCHING_WORKSHOP') ORDER BY id DESC"
                    ).fetchall()
                    cat_caps_map = get_catalog_capabilities_map(conn) if open_rows else {}
                    open_issues_by_b = {}
                    if open_rows:
                        open_ids = tuple(int(r["id"]) for r in open_rows)
                        ph_o = ",".join("?" for _ in open_ids)
                        for ir in conn.execute(f"SELECT booking_id, problem_id FROM booking_issues WHERE booking_id IN ({ph_o})", open_ids).fetchall():
                            open_issues_by_b.setdefault(int(ir["booking_id"]), []).append(ir["problem_id"])

                    for r in open_rows:
                        try:
                            if int(shop_id) in json.loads(r["rejected_shop_ids_json"] or "[]"):
                                continue
                        except Exception:
                            pass
                        pref_id = r["preferred_shop_id"]
                        if pref_id is not None and int(pref_id) != int(shop_id):
                            continue
                        is_direct = pref_id is not None and int(pref_id) == int(shop_id)
                        if not is_direct:
                            ok_cap, _ = shop_meets_booking_capabilities(
                                conn, shop, r, catalog_caps_map=cat_caps_map, issue_pids=open_issues_by_b.get(int(r["id"]), []),
                            )
                            if not ok_cap:
                                continue
                        b_lat = float(r["lat"] if r["lat"] is not None else ZONE_COORDS.get(r["zone"], (23.8191, 90.4368))[0])
                        b_lng = float(r["lng"] if r["lng"] is not None else ZONE_COORDS.get(r["zone"], (23.8191, 90.4368))[1])
                        dist = haversine_km(s_lat, s_lng, b_lat, b_lng)
                        if is_direct or dist <= 25.0:
                            priority = (0 if is_direct else 1, compute_workshop_score(conn, shop, dist, active_cnt=active_cnt))
                            nearby_candidates.append((priority, is_direct, dist, r))
                    nearby_candidates.sort(key=lambda x: x[0])

                dist_map = {}
                for _, _, dist, r in nearby_candidates:
                    dist_map[int(r["id"])] = dist
                for r in assigned_rows:
                    b_lat = float(r["lat"] if r["lat"] is not None else ZONE_COORDS.get(r["zone"], (23.8191, 90.4368))[0])
                    b_lng = float(r["lng"] if r["lng"] is not None else ZONE_COORDS.get(r["zone"], (23.8191, 90.4368))[1])
                    dist_map[int(r["id"])] = haversine_km(s_lat, s_lng, b_lat, b_lng)

                nearby_rows = [item[3] for item in nearby_candidates]
                combined_serialized = serialize_bookings_batch(
                    conn,
                    nearby_rows + assigned_rows,
                    viewer_role="workshop",
                    distance_map=dist_map,
                    include_details=True,
                    preloaded_shops=preloaded_shops,
                )
                n_cnt = len(nearby_rows)
                nearby = []
                for idx, sb in enumerate(combined_serialized[:n_cnt]):
                    sb["direct_request"] = nearby_candidates[idx][1]
                    nearby.append(sb)
                assigned_all = combined_serialized[n_cnt:]

                settlements = [
                    dict(st)
                    for st in conn.execute(
                        "SELECT ws.*, b.booking_code, b.customer_name FROM workshop_settlements ws JOIN bookings b ON b.id = ws.booking_id WHERE ws.shop_id = ? ORDER BY ws.id DESC",
                        (shop_id,),
                    ).fetchall()
                ]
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
                comm_paid = int(
                    conn.execute(
                        "SELECT COALESCE(SUM(amount), 0) FROM workshop_commission_payments WHERE shop_id = ?",
                        (shop_id,),
                    ).fetchone()[0]
                )
                gross_completed = sum(int(j.get("approved_total") or 0) for j in assigned_all if j["payment_status"] == "PAID")
                comm_owed = sum(int(j.get("platform_commission") or 0) for j in assigned_all if j["payment_status"] == "PAID")
                ws_notifs = [
                    dict(n)
                    for n in conn.execute(
                        "SELECT * FROM notifications WHERE shop_id = ? OR (user_id = ? AND role = 'workshop') ORDER BY id DESC LIMIT 25",
                        (shop_id, sess.get("user_id")),
                    ).fetchall()
                ]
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
                return self.send_json({
                    "csrf_token": sess["csrf_token"],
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
                        "commission_config": get_commission_config(conn),
                    },
                })

        # ── Admin GET endpoints ──────────────────────────────────────────────
        if path == "/api/bookings":
            zone = (qs.get("zone", [""])[0]).strip().lower()
            with get_conn(readonly=True) as conn:
                rows = conn.execute(
                    "SELECT * FROM bookings WHERE zone = ? ORDER BY id DESC" if zone in VALID_ZONES else "SELECT * FROM bookings ORDER BY id DESC",
                    ((zone,) if zone in VALID_ZONES else ()),
                ).fetchall()
                return self.send_json({"bookings": serialize_bookings_batch(conn, rows, viewer_role="admin")})

        if path == "/api/shops":
            with get_conn() as conn:
                rows = conn.execute("SELECT * FROM partner_shops ORDER BY zone ASC, id ASC").fetchall()
                return self.send_json({"shops": [sanitize_shop(r) for r in rows], "all_capabilities": ALL_WORKSHOP_CAPABILITIES})

        if path == "/api/admin/catalog":
            with get_conn() as conn:
                rows = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM service_catalog ORDER BY display_order ASC, id ASC").fetchall()
                ]
                return self.send_json({
                    "services": rows,
                    "visit_fees": get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES),
                    "diagnosis_config": get_setting(conn, "diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG),
                    "workshop_capabilities": ALL_WORKSHOP_CAPABILITIES,
                })

        if path == "/api/admin/users":
            with get_conn() as conn:
                rows = conn.execute("SELECT * FROM users WHERE role IN ('customer', 'workshop', 'admin') ORDER BY id DESC").fetchall()
                return self.send_json({"users": [sanitize_user(r) for r in rows]})

        if path == "/api/admin/vouchers":
            with get_conn() as conn:
                return self.send_json({"vouchers": [dict(r) for r in conn.execute("SELECT * FROM vouchers ORDER BY id DESC").fetchall()]})

        if path == "/api/admin/complaints":
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT c.*, b.booking_code, b.customer_name, b.customer_phone FROM complaints c JOIN bookings b ON b.id = c.booking_id ORDER BY c.id DESC"
                ).fetchall()
                return self.send_json({"complaints": [dict(r) for r in rows]})

        if path == "/api/admin/warranty-claims":
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT w.*, b.booking_code, b.customer_name, b.warranty_expires_at FROM warranty_claims w JOIN bookings b ON b.id = w.booking_id ORDER BY w.id DESC"
                ).fetchall()
                return self.send_json({"claims": [dict(r) for r in rows]})

        if path == "/api/admin/settlements":
            with get_conn() as conn:
                rows = conn.execute(
                    """
                    SELECT ws.*, b.booking_code, b.customer_name, b.zone, ps.shop_name, ps.payout_account
                    FROM workshop_settlements ws
                    JOIN bookings b ON b.id = ws.booking_id
                    JOIN partner_shops ps ON ps.id = ws.shop_id
                    ORDER BY ws.id DESC
                    """
                ).fetchall()
                return self.send_json({"settlements": [dict(r) for r in rows]})

        if path == "/api/admin/payments":
            with get_conn() as conn:
                pays = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT p.*, b.booking_code, b.customer_name FROM payments p JOIN bookings b ON b.id = p.booking_id ORDER BY p.id DESC"
                    ).fetchall()
                ]
                refs = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT rf.*, b.booking_code FROM refunds rf JOIN bookings b ON b.id = rf.booking_id ORDER BY rf.id DESC"
                    ).fetchall()
                ]
                mem_subs = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT ms.*, u.name AS customer_name, u.phone AS customer_phone, u.email AS customer_email, u.username
                        FROM membership_subscriptions ms
                        JOIN users u ON u.id = ms.user_id
                        ORDER BY ms.id DESC
                        """
                    ).fetchall()
                ]
                return self.send_json({
                    "payments": pays,
                    "refunds": refs,
                    "membership_subscriptions": mem_subs,
                    "google_client_id": get_google_client_id(conn),
                    "whatsapp_business_phone": get_whatsapp_business_phone(conn),
                })

        if path == "/api/admin/bootstrap":
            with get_conn(readonly=True) as conn:
                all_cfg = get_all_settings(conn, {
                    "membership_plans": DEFAULT_MEMBERSHIP_PLANS,
                    "visit_fees": DEFAULT_VISIT_FEES,
                    "diagnosis_config": DEFAULT_DIAGNOSIS_CONFIG,
                    "commission_config": DEFAULT_COMMISSION_CONFIG,
                })
                plans = all_cfg.get("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                visit_fees = all_cfg.get("visit_fees", DEFAULT_VISIT_FEES)
                diag_config = all_cfg.get("diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
                g_cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip() or str(all_cfg.get("google_client_id", "") or "").strip() or DEFAULT_GOOGLE_CLIENT_ID
                wa_biz = os.environ.get("WHATSAPP_BUSINESS_PHONE", "").strip() or str(all_cfg.get("whatsapp_business_phone", "") or "").strip() or DEFAULT_WHATSAPP_PHONE

                raw_cc = all_cfg.get("commission_config")
                if not isinstance(raw_cc, dict):
                    raw_cc = dict(DEFAULT_COMMISSION_CONFIG)
                try:
                    c_rate = max(0.0, min(50.0, round(float(raw_cc.get("default_rate_pct", 0.0) or 0.0), 2)))
                except (TypeError, ValueError):
                    c_rate = 0.0
                c_base = str(raw_cc.get("calculation_base") or "labor_and_parts").strip().lower()
                if c_base not in VALID_COMMISSION_BASES:
                    c_base = "labor_and_parts"
                c_cycle = str(raw_cc.get("settlement_cycle") or "weekly").strip().lower()
                if c_cycle not in ("weekly", "biweekly", "monthly"):
                    c_cycle = "weekly"
                comm_cfg = {
                    "default_rate_pct": c_rate,
                    "calculation_base": c_base,
                    "settlement_cycle": c_cycle,
                    "configured": bool(raw_cc.get("configured", False)),
                }

                booking_rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
                shops_rows = conn.execute("SELECT * FROM partner_shops ORDER BY id ASC").fetchall()
                shops_list = [sanitize_shop(r) for r in shops_rows]
                preloaded_shops = {int(s["id"]): s for s in shops_list}
                users_list = [sanitize_user(u) for u in conn.execute("SELECT * FROM users ORDER BY id DESC").fetchall()]
                services_list = [dict(r) for r in conn.execute("SELECT * FROM service_catalog ORDER BY display_order ASC, id ASC").fetchall()]
                pays = [dict(r) for r in conn.execute("SELECT p.*, b.booking_code, b.customer_name FROM payments p JOIN bookings b ON b.id = p.booking_id ORDER BY p.id DESC").fetchall()]
                refs = [dict(r) for r in conn.execute("SELECT rf.*, b.booking_code FROM refunds rf JOIN bookings b ON b.id = rf.booking_id ORDER BY rf.id DESC").fetchall()]
                mem_subs = [dict(r) for r in conn.execute("SELECT ms.*, u.name AS customer_name, u.phone AS customer_phone, u.email AS customer_email, u.username FROM membership_subscriptions ms JOIN users u ON u.id = ms.user_id ORDER BY ms.id DESC").fetchall()]
                settlements = [dict(r) for r in conn.execute("SELECT ws.*, b.booking_code, b.customer_name, b.zone, ps.shop_name, ps.payout_account FROM workshop_settlements ws JOIN bookings b ON b.id = ws.booking_id JOIN partner_shops ps ON ps.id = ws.shop_id ORDER BY ws.id DESC").fetchall()]
                complaints = [dict(r) for r in conn.execute("SELECT c.*, b.booking_code, b.customer_name, b.customer_phone FROM complaints c JOIN bookings b ON b.id = c.booking_id ORDER BY c.id DESC").fetchall()]
                warranty_claims = [dict(r) for r in conn.execute("SELECT w.*, b.booking_code, b.customer_name, b.warranty_expires_at FROM warranty_claims w JOIN bookings b ON b.id = w.booking_id ORDER BY w.id DESC").fetchall()]
                vouchers = [dict(r) for r in conn.execute("SELECT * FROM vouchers ORDER BY id DESC").fetchall()]
                ads = [dict(r) for r in conn.execute("SELECT * FROM ads ORDER BY id DESC").fetchall()]
                audits = [dict(a) for a in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 50").fetchall()]
                blocked_phones = [dict(bp) for bp in conn.execute("SELECT * FROM blocked_phones ORDER BY created_at DESC").fetchall()]
                comm_paid_by_shop = {
                    row["shop_id"]: int(row["total_paid"] or 0)
                    for row in conn.execute("SELECT shop_id, COALESCE(SUM(amount), 0) AS total_paid FROM workshop_commission_payments GROUP BY shop_id").fetchall()
                }
                recent_comm_payments = [dict(r) for r in conn.execute("SELECT wcp.*, ps.shop_name FROM workshop_commission_payments wcp JOIN partner_shops ps ON ps.id = wcp.shop_id ORDER BY wcp.id DESC LIMIT 40").fetchall()]
                media_count = int(conn.execute("SELECT COUNT(*) FROM media_files").fetchone()[0])

                bookings_list = serialize_bookings_batch(
                    conn,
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
                for b in booking_rows:
                    if b["service_mode"] == "roadside" and not b["assigned_shop_id"] and b["status"] in ("REQUESTED", "SEARCHING_WORKSHOP") and (b["created_at"] or "") < five_mins_ago:
                        sos_watchdog.append({
                            "booking_code": b["booking_code"],
                            "customer_name": b["customer_name"],
                            "zone": b["zone"],
                            "created_at": b["created_at"],
                            "preferred_shop_id": b["preferred_shop_id"],
                        })
                    ash = b["assigned_shop_id"]
                    if ash:
                        jobs_by_shop.setdefault(ash, []).append(b)
                        if b["payment_status"] == "PAID":
                            paid_by_shop.setdefault(ash, []).append(b)
                    try:
                        for rsid in json.loads(b["rejected_shop_ids_json"] or "[]"):
                            rej_counts_by_shop[rsid] = rej_counts_by_shop.get(rsid, 0) + 1
                    except Exception:
                        pass

                workshop_scorecards = []
                ledger = []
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

                    eff_rate = c_rate
                    if sh["commission_rate_override"] is not None:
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
                        c_val = int(pb["platform_commission"] or 0)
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
                        "commission_rate_override": sh["commission_rate_override"],
                        "commission_base": c_base,
                        "commission_paused": bool(sh["commission_paused"]),
                        "is_suspended": bool(sh["is_suspended"]),
                        "paid_jobs_count": len(s_paid),
                        "gross_paid": gross_paid,
                        "commission_owed": comm_owed,
                        "commission_paid": comm_paid,
                        "balance_due": max(0, comm_owed - comm_paid),
                    })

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
                    "sos_bookings": sum(1 for b in booking_rows if b["service_mode"] == "roadside"),
                    "home_bookings": sum(1 for b in booking_rows if b["service_mode"] == "home"),
                    "in_workshop_bookings": sum(1 for b in booking_rows if b["service_mode"] == "in_workshop"),
                    "whatsapp_bookings": sum(1 for b in booking_rows if b["booking_source"] in ("WHATSAPP", "WHATSAPP_ADMIN")),
                    "completed": sum(1 for b in booking_rows if b["status"] == "COMPLETED"),
                    "cancelled": sum(1 for b in booking_rows if b["status"] in ("CANCELLED", "REJECTED")),
                    "active_open": sum(1 for b in booking_rows if b["status"] not in ("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED")),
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
                return self.send_json({
                    "csrf_token": sess["csrf_token"],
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
                })

        if path == "/api/admin/export/csv":
            exp_type = (qs.get("type", ["bookings"])[0]).strip().lower()
            buf = io.StringIO()
            writer = csv.writer(buf)
            with get_conn() as conn:
                if exp_type == "payments":
                    writer.writerow(["ID", "Booking Code", "Invoice", "Method", "Transaction Ref", "Amount (BDT)", "Status", "Created At"])
                    for r in conn.execute("SELECT p.*, b.booking_code FROM payments p JOIN bookings b ON b.id = p.booking_id ORDER BY p.id DESC").fetchall():
                        writer.writerow([r["id"], r["booking_code"], r["invoice_number"], r["payment_method"], r["transaction_ref"], r["amount"], r["status"], r["created_at"]])
                elif exp_type == "settlements":
                    writer.writerow(["ID", "Booking Code", "Workshop", "Gross (BDT)", "Commission (BDT)", "Net Payout (BDT)", "Status", "Settled At"])
                    for r in conn.execute("SELECT ws.*, b.booking_code, ps.shop_name FROM workshop_settlements ws JOIN bookings b ON b.id = ws.booking_id JOIN partner_shops ps ON ps.id = ws.shop_id ORDER BY ws.id DESC").fetchall():
                        writer.writerow([r["id"], r["booking_code"], r["shop_name"], r["gross_amount"], r["commission_amount"], r["net_shop_payout"], r["status"], r["settled_at"]])
                else:
                    writer.writerow(["Booking Code", "Customer", "Phone", "Zone", "Mode", "Vehicle Type", "Model", "Issue", "Status", "Payment Status", "Approved Total (BDT)", "Created At"])
                    for r in conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall():
                        tots = compute_booking_approved_totals(r)
                        writer.writerow([r["booking_code"], r["customer_name"], r["customer_phone"], r["zone"], r["service_mode"], r["vehicle_type"], r["vehicle_model"], r["issue_category"], r["status"], r["payment_status"], tots["total"], r["created_at"]])
            csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="mech_{exp_type}_{dhaka_now().strftime("%Y%m%d")}.csv"')
            self.send_header("Content-Length", str(len(csv_bytes)))
            self.end_headers()
            self.wfile.write(csv_bytes)
            return

        if path == "/api/admin/settings/commission":
            with get_conn() as conn:
                return self.send_json({"commission_config": get_commission_config(conn)})

        if path == "/api/admin/commission-ledger":
            with get_conn() as conn:
                comm_cfg = get_commission_config(conn)
                shops = conn.execute("SELECT * FROM partner_shops ORDER BY id ASC").fetchall()
                ledger = []
                for sh in shops:
                    eff_rate, eff_base = resolve_shop_commission_rule(conn, shop_id=sh["id"])
                    paid_bookings = conn.execute(
                        "SELECT * FROM bookings WHERE assigned_shop_id = ? AND payment_status = 'PAID'",
                        (sh["id"],),
                    ).fetchall()
                    gross_paid = 0
                    comm_owed = 0
                    for pb in paid_bookings:
                        b_tots = compute_booking_approved_totals(pb)
                        gross_paid += b_tots["total"]
                        c_val = int(pb["platform_commission"] or 0)
                        if c_val <= 0 and b_tots["total"] > 0:
                            c_val, _, _ = compute_booking_commission(conn, pb, totals=b_tots)
                        comm_owed += c_val
                    comm_paid = int(
                        conn.execute(
                            "SELECT COALESCE(SUM(amount), 0) FROM workshop_commission_payments WHERE shop_id = ?",
                            (sh["id"],),
                        ).fetchone()[0]
                    )
                    ledger.append({
                        "shop_id": sh["id"],
                        "shop_name": sh["shop_name"],
                        "owner_name": sh["owner_name"],
                        "phone": sh["phone"],
                        "zone": sh["zone"],
                        "commission_rate_pct": eff_rate,
                        "commission_rate_override": sh["commission_rate_override"],
                        "commission_base": eff_base,
                        "commission_paused": bool(sh["commission_paused"]),
                        "is_suspended": bool(sh["is_suspended"]),
                        "paid_jobs_count": len(paid_bookings),
                        "gross_paid": gross_paid,
                        "commission_owed": comm_owed,
                        "commission_paid": comm_paid,
                        "balance_due": max(0, comm_owed - comm_paid),
                    })
                recent_payments = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT wcp.*, ps.shop_name
                        FROM workshop_commission_payments wcp
                        JOIN partner_shops ps ON ps.id = wcp.shop_id
                        ORDER BY wcp.id DESC LIMIT 40
                        """
                    ).fetchall()
                ]
                return self.send_json({"commission_config": comm_cfg, "ledger": ledger, "commission_payments": recent_payments})

        if path == "/api/admin/analytics":
            with get_conn() as conn:
                total_bookings = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
                whatsapp_bookings = conn.execute("SELECT COUNT(*) FROM bookings WHERE booking_source IN ('WHATSAPP', 'WHATSAPP_ADMIN')").fetchone()[0]
                completed = conn.execute("SELECT COUNT(*) FROM bookings WHERE status = 'COMPLETED'").fetchone()[0]
                active_open = conn.execute("SELECT COUNT(*) FROM bookings WHERE status NOT IN ('COMPLETED', 'CANCELLED', 'CLOSED_WITHOUT_REPAIR', 'REFUNDED')").fetchone()[0]
                open_complaints = conn.execute("SELECT COUNT(*) FROM complaints WHERE status IN ('OPEN', 'INVESTIGATING')").fetchone()[0]
                pending_payments = conn.execute("SELECT COUNT(*) FROM payments WHERE status = 'PAYMENT_VERIFICATION_PENDING'").fetchone()[0]
                verified_rev = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE status = 'PAID'").fetchone()[0]
                pending_settlements = conn.execute("SELECT COALESCE(SUM(net_shop_payout), 0) FROM workshop_settlements WHERE status = 'PENDING'").fetchone()[0]
                audits = [dict(a) for a in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 50").fetchall()]
                return self.send_json({
                    "total_bookings": total_bookings,
                    "whatsapp_bookings": whatsapp_bookings,
                    "completed": completed,
                    "active_open": active_open,
                    "open_complaints": open_complaints,
                    "pending_payments": pending_payments,
                    "verified_revenue": verified_rev,
                    "pending_settlements": pending_settlements,
                    "db_engine": DB_ENGINE,
                    "ephemeral_storage": IS_EPHEMERAL_ENV and not USE_POSTGRES,
                    "whatsapp_business_phone": get_whatsapp_business_phone(conn),
                    "audit_logs": audits,
                })

        if path == "/api/admin/backup":
            zip_bytes = build_backup_zip_bytes()
            fname = f"mech_backup_{dhaka_now().strftime('%Y%m%d_%H%M%S')}.zip"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(zip_bytes)))
            self.end_headers()
            self.wfile.write(zip_bytes)
            return

        return self._serve_allowlisted_static(path, sess)

    # ── POST ─────────────────────────────────────────────────────────────────

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if not self._check_origin():
            return
        if path in ("/api/login", "/api/register", "/api/auth/google"):
            if not self._check_rate_limit("auth", 25, 300):
                return
        elif path in ("/api/vouchers/validate",) or path.endswith("/submit-completion"):
            if not self._check_rate_limit("sensitive_post", 40, 300):
                return
        else:
            if not self._check_rate_limit("api_post", 120, 60):
                return

        sess = self._get_session()

        if path.startswith("/api/technician") or path == "/api/workshop/technicians":
            return self.send_json({"error": "Separate technician accounts/portals are disabled. Workshops manage repairs directly."}, HTTPStatus.NOT_FOUND)

        if path == "/api/logout":
            self._clear_session()
            sec = "; Secure" if self._is_https() else ""
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", f"gc_session=; HttpOnly; Path=/; SameSite=Strict; Max-Age=0{sec}")
            self.send_header("Set-Cookie", f"gc_csrf=; Path=/; SameSite=Strict; Max-Age=0{sec}")
            body = json.dumps({"redirect": "/login"}).encode("utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path not in ("/api/login", "/api/register", "/api/auth/google") and sess:
            if not self._check_csrf_if_authenticated(sess):
                return

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
        if data is None or not isinstance(data, dict):
            return self.send_json({"error": "JSON object body required."}, HTTPStatus.BAD_REQUEST)

        # ── Registration (Strictly role = 'customer' + BD Phone Validation) ──
        if path == "/api/register":
            name, name_err = validate_person_name(data.get("name", ""))
            if name_err:
                return self.send_json({"error": name_err}, HTTPStatus.BAD_REQUEST)
            norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
            if ph_err:
                return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
            email, em_err = validate_email_addr(data.get("email", ""))
            if em_err:
                return self.send_json({"error": em_err}, HTTPStatus.BAD_REQUEST)

            raw_username = str(data.get("username", "")).strip().lower()
            password, pw_err = validate_password_policy(data.get("password", ""), "Password")
            if pw_err:
                return self.send_json({"error": pw_err}, HTTPStatus.BAD_REQUEST)
            def_zone = str(data.get("default_zone", "bashundhara")).strip().lower()
            def_addr = str(data.get("default_address", "")).strip()[:250]

            with get_conn() as conn:
                if is_phone_blocked(conn, norm_phone):
                    return self.send_json({"error": "This mobile number has been restricted from MECH registration."}, HTTPStatus.FORBIDDEN)
                if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ? AND email != ''", (email,)).fetchone():
                    return self.send_json({"error": "An account with this email / Gmail already exists. Please sign in."}, HTTPStatus.CONFLICT)

                for ex_u in conn.execute("SELECT id, phone, username, email FROM users WHERE phone != '' AND role = 'customer'").fetchall():
                    is_legacy_wa_guest = str(ex_u["username"] or "").startswith("wa_") and not (ex_u["email"] or "").strip()
                    if not is_legacy_wa_guest and normalize_phone(ex_u["phone"]) == norm_phone:
                        return self.send_json({"error": "An account with this mobile number already exists. Please sign in."}, HTTPStatus.CONFLICT)

                raw_otp = re.sub(r"\s+", "", str(data.get("otp_code", "")).strip())
                require_otp = bool(data.get("require_otp")) or bool(raw_otp) or (IS_EPHEMERAL_ENV and get_email_provider_status()["configured"])
                otp_verified = 0
                if require_otp:
                    if not email:
                        return self.send_json({"error": "A valid email address is required to verify your registration OTP."}, HTTPStatus.BAD_REQUEST)
                    if not self._check_rate_limit("otp_verify_acct", 10, 300, key=f"reg:{email}"):
                        return
                    if not re.match(r"^\d{6}$", raw_otp):
                        return self.send_json({"error": "Please enter the 6-digit registration OTP sent to your email."}, HTTPStatus.BAD_REQUEST)
                    ok_otp, otp_err = verify_and_consume_email_otp(conn, email, raw_otp, ("register", "verify"))
                    if not ok_otp:
                        return self.send_json({"error": otp_err or "Invalid or expired 6-digit registration OTP. Please click Send OTP again."}, HTTPStatus.BAD_REQUEST)
                    otp_verified = 1

                if raw_username:
                    if not re.match(r"^[a-z0-9_.-]{3,32}$", raw_username):
                        return self.send_json({"error": "Username must be 3-32 letters, numbers, dots, or underscores."}, HTTPStatus.BAD_REQUEST)
                    if raw_username == ADMIN_USER.lower() or conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (raw_username,)).fetchone():
                        return self.send_json({"error": "Username is already taken."}, HTTPStatus.CONFLICT)
                    username = raw_username
                else:
                    username = derive_unique_username(conn, email or name)

                t = now_iso()
                cur = conn.execute(
                    """
                    INSERT INTO users (name, phone, email, email_verified, phone_verified, default_zone, default_address, username, password_hash, role, shop_id, membership_plan, membership_since, created_at)
                    VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, 'customer', NULL, 'free', ?, ?)
                    """,
                    (
                        name,
                        norm_phone,
                        email,
                        otp_verified,
                        def_zone if def_zone in VALID_ZONES else "bashundhara",
                        def_addr,
                        username,
                        hash_password(password),
                        t,
                        t,
                    ),
                )
                uid = cur.lastrowid
                user = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
                token, csrf = self._create_session("customer", user_id=uid, username=username, conn=conn)
            return self.send_json_with_cookie({"user": user, "role": "customer", "csrf_token": csrf, "redirect": "/"}, token, csrf, HTTPStatus.CREATED)

        # ── Unified Login (Customer / Workshop / Admin only) ─────────────────
        if path == "/api/login":
            identifier = str(data.get("username", "")).strip()
            ident_low = identifier.lower()
            password, pw_err = validate_password_policy(data.get("password", ""), "Password")
            if pw_err:
                return self.send_json({"error": pw_err}, HTTPStatus.BAD_REQUEST)
            if ident_low and not self._check_rate_limit("login_acct", 12, 300, key=f"acct:{ident_low}"):
                return
            ip_key = f"{self._client_ip()}:{ident_low}"
            acct_key = f"acct:{ident_low}"

            with get_conn() as conn:
                att_ip = conn.execute("SELECT * FROM login_attempts WHERE ip_key = ?", (ip_key,)).fetchone()
                att_acct = conn.execute("SELECT * FROM login_attempts WHERE ip_key = ?", (acct_key,)).fetchone() if ident_low else None
                cur_now = now_iso()
                if (att_ip and att_ip["locked_until"] and att_ip["locked_until"] > cur_now) or (att_acct and att_acct["locked_until"] and att_acct["locked_until"] > cur_now):
                    return self.send_json({"error": "Too many failed login attempts. Try again in 5 minutes."}, HTTPStatus.TOO_MANY_REQUESTS)

                if ADMIN_PASS and identifier == ADMIN_USER and hmac.compare_digest(password, ADMIN_PASS):
                    conn.execute("DELETE FROM login_attempts WHERE ip_key IN (?, ?)", (ip_key, acct_key))
                    token, csrf = self._create_session("admin", username=identifier, conn=conn)
                    return self.send_json_with_cookie({"role": "admin", "csrf_token": csrf, "redirect": ADMIN_PATH}, token, csrf)

                if identifier and password:
                    norm_ph, ph_err = validate_bd_phone(identifier)
                    u = conn.execute(
                        "SELECT * FROM users WHERE LOWER(username) = ? OR (email != '' AND LOWER(email) = ?) LIMIT 1",
                        (ident_low, ident_low),
                    ).fetchone()
                    if not u and not ph_err and norm_ph:
                        u = conn.execute(
                            "SELECT * FROM users WHERE phone IN (?, ?, ?) LIMIT 1",
                            (norm_ph, f"+88{norm_ph}", f"88{norm_ph}"),
                        ).fetchone()
                        if not u:
                            for cand_u in conn.execute("SELECT * FROM users WHERE phone != '' ORDER BY id ASC").fetchall():
                                if normalize_phone(cand_u["phone"]) == norm_ph:
                                    u = cand_u
                                    break

                    if u and not u["is_suspended"] and u["role"] in VALID_ROLES and verify_password(password, u["password_hash"]):
                        conn.execute("DELETE FROM login_attempts WHERE ip_key IN (?, ?)", (ip_key, acct_key))
                        redirect = {"admin": ADMIN_PATH, "workshop": "/workshop"}.get(u["role"], "/")
                        token, csrf = self._create_session(u["role"], user_id=u["id"], shop_id=u["shop_id"], username=u["username"], conn=conn)
                        return self.send_json_with_cookie(
                            {"role": u["role"], "user": sanitize_user(u), "csrf_token": csrf, "redirect": redirect},
                            token,
                            csrf,
                        )

                for l_key, att_row, max_fail in ((ip_key, att_ip, 5), (acct_key, att_acct, 10)):
                    if not l_key or l_key == "acct:":
                        continue
                    prev_cnt = att_row["attempts"] if att_row else 0
                    new_cnt = prev_cnt + 1
                    locked = (dhaka_now() + timedelta(minutes=5)).isoformat(timespec="seconds") if new_cnt >= max_fail else ""
                    conn.execute(
                        "INSERT INTO login_attempts (ip_key, attempts, locked_until, updated_at) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(ip_key) DO UPDATE SET attempts = ?, locked_until = ?, updated_at = ?",
                        (l_key, new_cnt, locked, cur_now, new_cnt, locked, cur_now),
                    )

            return self.send_json({"error": "Invalid email, mobile number, username, or password."}, HTTPStatus.UNAUTHORIZED)

        # ── Official Google Sign-In ──────────────────────────────────────────
        if path == "/api/auth/google":
            cred = str(data.get("credential", "")).strip()
            if not cred:
                return self.send_json({"error": "Google credential token required."}, HTTPStatus.BAD_REQUEST)
            with get_conn(readonly=True) as conn:
                g_cid = get_google_client_id(conn)
                if not g_cid:
                    return self.send_json(
                        {"error": "Google OAuth Client ID is not configured yet. Sign in with your email & password, or set GOOGLE_CLIENT_ID in Admin Settings."},
                        HTTPStatus.BAD_REQUEST,
                    )
            try:
                verify_url = "https://oauth2.googleapis.com/tokeninfo?id_token=" + urllib.parse.quote(cred)
                with urllib.request.urlopen(verify_url, timeout=8) as g_resp:
                    g_info = json.loads(g_resp.read().decode("utf-8"))
            except Exception:
                return self.send_json({"error": "Invalid or expired Google credential."}, HTTPStatus.UNAUTHORIZED)

            if (
                g_info.get("aud") != g_cid
                or g_info.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
                or str(g_info.get("email_verified", "")).lower() != "true"
                or int(g_info.get("exp") or 0) < int(time.time())
            ):
                return self.send_json({"error": "Google credential verification failed."}, HTTPStatus.UNAUTHORIZED)

            g_sub = str(g_info.get("sub", "")).strip()
            g_email = str(g_info.get("email", "")).strip().lower()
            g_name = str(g_info.get("name") or g_email.split("@")[0] or "Customer").strip()
            g_pic = str(g_info.get("picture", "")).strip()

            with get_conn() as conn:
                u = conn.execute(
                    "SELECT * FROM users WHERE (google_sub != '' AND google_sub = ?) LIMIT 1",
                    (g_sub,),
                ).fetchone()
                if not u and g_email:
                    u_by_email = conn.execute(
                        "SELECT * FROM users WHERE (email != '' AND LOWER(email) = ?) LIMIT 1",
                        (g_email,),
                    ).fetchone()
                    if u_by_email:
                        if not u_by_email["email_verified"]:
                            return self.send_json(
                                {"error": "An unverified account exists with this email. Verify your email via OTP before linking Google Sign-In."},
                                HTTPStatus.CONFLICT,
                            )
                        u = u_by_email
                if u:
                    if u["is_suspended"] or u["role"] not in VALID_ROLES:
                        return self.send_json({"error": "Account is suspended."}, HTTPStatus.FORBIDDEN)
                    conn.execute(
                        "UPDATE users SET google_sub = ?, email = ?, email_verified = 1, avatar_url = COALESCE(NULLIF(?, ''), avatar_url) WHERE id = ?",
                        (g_sub, g_email, g_pic, u["id"]),
                    )
                    u = conn.execute("SELECT * FROM users WHERE id = ?", (u["id"],)).fetchone()
                else:
                    uname = derive_unique_username(conn, g_email)
                    t = now_iso()
                    cur = conn.execute(
                        """
                        INSERT INTO users (name, phone, email, email_verified, google_sub, avatar_url, default_zone, username, password_hash, role, membership_plan, membership_since, created_at)
                        VALUES (?, '', ?, 1, ?, ?, 'bashundhara', ?, ?, 'customer', 'free', ?, ?)
                        """,
                        (g_name, g_email, g_sub, g_pic, uname, hash_password(secrets.token_hex(16)), t, t),
                    )
                    u = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()

                redirect = {"admin": ADMIN_PATH, "workshop": "/workshop"}.get(u["role"], "/")
                token, csrf = self._create_session(u["role"], user_id=u["id"], shop_id=u["shop_id"], username=u["username"], conn=conn)
                return self.send_json_with_cookie(
                    {"role": u["role"], "user": sanitize_user(u), "csrf_token": csrf, "redirect": redirect},
                    token,
                    csrf,
                )

        # ── Zero-Cost 6-Digit Email OTP (Registration, Verify Email, Email Change, Claim, OR Password Reset) ──
        if path == "/api/auth/email-otp/send":
            if not self._check_rate_limit("email_otp_send", 8, 300):
                return
            email_addr, em_err = validate_email_addr(data.get("email", ""))
            if em_err or not email_addr:
                return self.send_json({"error": em_err or "Please enter a valid email address."}, HTTPStatus.BAD_REQUEST)
            if not self._check_rate_limit("email_otp_send_acct", 5, 300, key=f"otp_send:{email_addr}"):
                return
            purpose = str(data.get("purpose", "verify")).strip().lower()
            if purpose not in ("verify", "reset", "register", "email_change", "claim"):
                purpose = "verify"
            email_cfg = get_email_provider_status()["configured"]
            if not email_cfg and IS_EPHEMERAL_ENV:
                return self.send_json({"error": "Email OTP service is not configured on this server yet (set BREVO_API_KEY + BREVO_SENDER_EMAIL, or EMAIL_WEBHOOK_URL, or RESEND_API_KEY). Use Continue with Gmail for 1-tap sign-up."}, HTTPStatus.SERVICE_UNAVAILABLE)

            with get_conn() as conn:
                u = conn.execute("SELECT id, name, email FROM users WHERE LOWER(email) = ?", (email_addr,)).fetchone()
                if purpose == "register" and u:
                    return self.send_json({"error": "An account with this email already exists. Please sign in instead."}, HTTPStatus.CONFLICT)
                if purpose == "email_change" and u and (not sess or u["id"] != sess.get("user_id")):
                    return self.send_json({"error": "Email is already linked to another account."}, HTTPStatus.CONFLICT)
                if purpose == "reset" and not u:
                    return self.send_json({"ok": True, "message": "If an account exists for this email, a 6-digit code has been sent."})
                code_6 = f"{secrets.randbelow(900000) + 100000}"
                t = now_iso()
                exp = (dhaka_now() + timedelta(minutes=10)).isoformat(timespec="seconds")
                conn.execute("UPDATE email_otp_codes SET used = 1 WHERE LOWER(email) = ? AND purpose = ? AND used = 0", (email_addr, purpose))
                conn.execute(
                    "INSERT INTO email_otp_codes (email, purpose, code_hash, expires_at, used, attempts, created_at) VALUES (?, ?, ?, ?, 0, 0, ?)",
                    (email_addr, purpose, hash_password(code_6), exp, t),
                )
                subj = (
                    "MECH Registration OTP" if purpose == "register"
                    else ("MECH Password Reset Code" if purpose == "reset"
                          else ("MECH Booking Claim Code" if purpose == "claim" else "MECH Email Verification Code"))
                )
                txt = f"Your MECH 6-digit code is: {code_6}\nValid for 10 minutes. Do not share this code with anyone."
                html = f"<div style='font-family:Arial,sans-serif;padding:20px;'><h2 style='color:#181e24;margin:0 0 8px;'>{subj}</h2><p>Use this 6-digit code within 10 minutes:</p><div style='font-size:28px;font-weight:700;letter-spacing:6px;color:#b84a1e;padding:12px 16px;background:#fdf3ee;border-radius:8px;display:inline-block;'>{code_6}</div><p style='color:#64748b;font-size:12px;margin-top:14px;'>If you did not request this, you can safely ignore this email.</p></div>"
                if email_cfg:
                    send_mech_email_async(email_addr, subj, txt, html)
                    return self.send_json({"ok": True, "message": "A 6-digit code has been sent to your email (valid for 10 minutes)."})
                return self.send_json({
                    "ok": True,
                    "message": f"Local preview mode (no SMTP configured): your 6-digit OTP is {code_6}.",
                    "dev_otp": code_6,
                    "delivery": "local_preview",
                })

        if path == "/api/auth/email-otp/verify":
            if not self._check_rate_limit("email_otp_verify", 10, 300):
                return
            email_addr, em_err = validate_email_addr(data.get("email", ""))
            otp_code = re.sub(r"\s+", "", str(data.get("otp_code", "")).strip())
            if em_err or not email_addr or not re.match(r"^\d{6}$", otp_code):
                return self.send_json({"error": "Valid email and 6-digit OTP code are required."}, HTTPStatus.BAD_REQUEST)
            if not self._check_rate_limit("email_otp_verify_acct", 10, 300, key=f"otp_ver:{email_addr}"):
                return
            with get_conn() as conn:
                ok_otp, otp_err = verify_and_consume_email_otp(conn, email_addr, otp_code, ("verify",))
                if not ok_otp:
                    return self.send_json({"error": otp_err}, HTTPStatus.BAD_REQUEST)
                conn.execute("UPDATE users SET email_verified = 1 WHERE LOWER(email) = ?", (email_addr,))
                return self.send_json({"ok": True, "email_verified": True})

        # ── Zero-Cost Password Reset (Admin 6-Digit Phone Code OR Self-Service 6-Digit Email OTP) ──
        if path == "/api/auth/reset-password":
            if not self._check_rate_limit("auth_reset", 10, 300):
                return
            phone_raw = str(data.get("phone", "")).strip()
            email_raw = str(data.get("email", "")).strip()
            reset_code = re.sub(r"\s+", "", str(data.get("reset_code", "")).strip())
            new_password, pw_err = validate_password_policy(data.get("new_password", ""), "Password")
            if not re.match(r"^\d{6}$", reset_code):
                return self.send_json({"error": "Enter the valid 6-digit reset code."}, HTTPStatus.BAD_REQUEST)
            if pw_err:
                return self.send_json({"error": pw_err}, HTTPStatus.BAD_REQUEST)

            acct_rl_id = email_raw.lower() if (email_raw and "@" in email_raw) else normalize_phone(phone_raw)
            if acct_rl_id and not self._check_rate_limit("auth_reset_acct", 8, 300, key=f"rst:{acct_rl_id}"):
                return

            with get_conn() as conn:
                t = now_iso()
                if email_raw and "@" in email_raw:
                    email_addr, em_err = validate_email_addr(email_raw)
                    if em_err or not email_addr:
                        return self.send_json({"error": em_err or "Invalid email address."}, HTTPStatus.BAD_REQUEST)
                    ok_otp, otp_err = verify_and_consume_email_otp(conn, email_addr, reset_code, ("reset",))
                    if not ok_otp:
                        return self.send_json({"error": otp_err}, HTTPStatus.BAD_REQUEST)
                    u = conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email_addr,)).fetchone()
                    if not u:
                        return self.send_json({"error": "Account not found."}, HTTPStatus.NOT_FOUND)
                    conn.execute("UPDATE users SET password_hash = ?, email_verified = 1 WHERE id = ?", (hash_password(new_password), u["id"]))
                    conn.execute("DELETE FROM sessions WHERE user_id = ?", (u["id"],))
                    _cache_session_del(user_id=u["id"])
                    log_audit(conn, u["id"], "customer", email_addr, "PASSWORD_RESET_VIA_EMAIL_OTP", "user", u["id"], "Self-service email OTP password reset")
                    return self.send_json({"ok": True, "message": "Password updated successfully! You can now sign in with your new password."})

                norm_phone, ph_err = validate_bd_phone(phone_raw)
                if ph_err:
                    return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
                codes = conn.execute(
                    "SELECT * FROM password_reset_codes WHERE phone = ? AND used = 0 ORDER BY id DESC LIMIT 5",
                    (norm_phone,),
                ).fetchall()
                matched = None
                for row in codes:
                    att = int(row["attempts"] or 0) if "attempts" in row.keys() else 0
                    if att >= 5:
                        conn.execute("UPDATE password_reset_codes SET used = 1 WHERE id = ?", (row["id"],))
                        continue
                    if row["expires_at"] >= t and verify_password(reset_code, row["code_hash"]):
                        matched = row
                        break
                if not matched:
                    if codes:
                        latest_r = codes[0]
                        n_att = (int(latest_r["attempts"] or 0) if "attempts" in latest_r.keys() else 0) + 1
                        burn_r = 1 if n_att >= 5 else 0
                        conn.execute("UPDATE password_reset_codes SET attempts = ?, used = ? WHERE id = ?", (n_att, burn_r, latest_r["id"]))
                        if burn_r:
                            return self.send_json({"error": "Too many wrong reset attempts. Request a fresh code from MECH support."}, HTTPStatus.TOO_MANY_REQUESTS)
                    return self.send_json({"error": "Invalid or expired reset code. Request a fresh code from MECH support."}, HTTPStatus.BAD_REQUEST)
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_password), matched["user_id"]))
                conn.execute("UPDATE password_reset_codes SET used = 1 WHERE id = ?", (matched["id"],))
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (matched["user_id"],))
                _cache_session_del(user_id=matched["user_id"])
                log_audit(conn, matched["user_id"], "customer", norm_phone, "PASSWORD_RESET_COMPLETED", "user", matched["user_id"], "Password reset via one-time code")
                return self.send_json({"ok": True, "message": "Password updated successfully. You can now sign in with your new password."})

        # ── Claim Guest Booking (Tracking Secret + 6-Digit Email OTP Required) ──
        if path == "/api/bookings/claim":
            s = self._require_role({"customer"})
            if not s:
                return
            b_code = str(data.get("booking_code", "")).strip().upper()
            t_sec = str(data.get("tracking_secret", "")).strip()
            raw_otp = re.sub(r"\s+", "", str(data.get("otp_code", "")).strip())
            if not b_code or not t_sec or not re.match(r"^\d{6}$", raw_otp):
                return self.send_json({"error": "booking_code, tracking_secret, and 6-digit email otp_code are required."}, HTTPStatus.BAD_REQUEST)
            if not self._check_rate_limit("claim_booking_acct", 10, 300, key=f"claim:{s['user_id']}"):
                return
            with get_conn() as conn:
                u = conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone()
                claim_email, em_err = validate_email_addr(data.get("email") or (u["email"] if u else ""))
                if em_err or not claim_email:
                    return self.send_json({"error": em_err or "A verified email address is required to claim a guest booking."}, HTTPStatus.BAD_REQUEST)
                if u["email"] and u["email"].strip().lower() != claim_email:
                    return self.send_json({"error": "Claim email must match your account email address."}, HTTPStatus.BAD_REQUEST)
                ok_otp, otp_err = verify_and_consume_email_otp(conn, claim_email, raw_otp, ("claim", "verify"))
                if not ok_otp:
                    return self.send_json({"error": otp_err}, HTTPStatus.BAD_REQUEST)
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (b_code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not b["tracking_secret"] or not hmac.compare_digest(str(b["tracking_secret"]), t_sec):
                    return self.send_json({"error": "Invalid tracking secret for this booking."}, HTTPStatus.FORBIDDEN)
                if b["user_id"] is not None and b["user_id"] != s["user_id"]:
                    return self.send_json({"error": "This booking is already claimed by another account."}, HTTPStatus.CONFLICT)
                conn.execute("UPDATE bookings SET user_id = ?, updated_at = ? WHERE id = ?", (s["user_id"], now_iso(), b["id"]))
                if not u["email"]:
                    conn.execute("UPDATE users SET email = ?, email_verified = 1 WHERE id = ?", (claim_email, s["user_id"]))
                elif not u["email_verified"]:
                    conn.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (s["user_id"],))
                log_audit(conn, s["user_id"], "customer", u["username"], "GUEST_BOOKING_CLAIMED", "booking", b_code, f"Claimed with tracking secret + OTP ({claim_email})")
                b_fresh = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, b_fresh, viewer_role="customer", viewer_uid=s["user_id"], tracking_secret=t_sec)})

        # ── 3-Tap Marketplace Quick Booking (Direct to Customer-Chosen Independent Workshop) ──
        if path == "/api/bookings/quick":
            if not self._check_rate_limit("quick_booking", 15, 300):
                return
            if not bool(data.get("marketplace_disclaimer_accepted")):
                return self.send_json(
                    {"error": "Please accept the Independent Workshop Marketplace disclaimer before confirming."},
                    HTTPStatus.BAD_REQUEST,
                )
            raw_cname = str(data.get("customer_name", "")).strip()
            raw_cphone = str(data.get("customer_phone", "")).strip()
            zone = str(data.get("zone", "bashundhara")).strip().lower()
            service_mode = str(data.get("service_mode", "home")).strip().lower()
            vehicle_type = str(data.get("vehicle_type", "car")).strip().lower()
            vehicle_model = str(data.get("vehicle_model", "")).strip()[:120]
            address_text = str(data.get("address_text", "")).strip()[:300]
            issue_category = str(data.get("issue_category", "")).strip()[:160] or "General Mechanical Inspection"
            issue_notes = str(data.get("issue_notes", "")).strip()[:500]
            pref_shop_raw = data.get("preferred_shop_id")
            pref_shop_id = int(pref_shop_raw) if pref_shop_raw not in (None, "", 0, "0") else None

            customer_name, name_err = validate_person_name(raw_cname, "Customer name")
            if name_err:
                return self.send_json({"error": name_err}, HTTPStatus.BAD_REQUEST)
            customer_phone, ph_err = validate_bd_phone(raw_cphone)
            if ph_err:
                return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
            if len(address_text) < 4:
                return self.send_json({"error": "Please enter your service location / address (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
            if zone not in VALID_ZONES:
                zone = "bashundhara"
            if service_mode not in VALID_MODES:
                service_mode = "home"
            if vehicle_type not in VALID_VEHICLES:
                vehicle_type = "car"

            with get_conn() as conn:
                if is_phone_blocked(conn, customer_phone):
                    return self.send_json({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)
                chosen_shop = None
                if pref_shop_id is not None:
                    chosen_shop = conn.execute(
                        "SELECT * FROM partner_shops WHERE id = ? AND is_suspended = 0 AND commission_paused = 0",
                        (pref_shop_id,),
                    ).fetchone()
                    if not chosen_shop:
                        return self.send_json({"error": "Selected workshop is currently unavailable. Please choose another workshop."}, HTTPStatus.BAD_REQUEST)
                    if is_shop_snoozed(chosen_shop):
                        return self.send_json({"error": f"{chosen_shop['shop_name']} is temporarily busy/paused right now. Please choose another nearby workshop."}, HTTPStatus.CONFLICT)
                    if vehicle_type == "car" and not chosen_shop["supports_car"]:
                        return self.send_json({"error": f"{chosen_shop['shop_name']} does not service Cars."}, HTTPStatus.BAD_REQUEST)
                    if vehicle_type == "bike" and not chosen_shop["supports_bike"]:
                        return self.send_json({"error": f"{chosen_shop['shop_name']} does not service Motorcycles."}, HTTPStatus.BAD_REQUEST)
                    if not shop_supports_service_mode(chosen_shop, service_mode):
                        mode_lbl = {"roadside": "SOS Roadside", "home": "In-Home", "in_workshop": "In-Workshop"}.get(service_mode, service_mode)
                        return self.send_json({"error": f"{chosen_shop['shop_name']} does not offer {mode_lbl} service. Please select a supported service mode or choose another workshop."}, HTTPStatus.BAD_REQUEST)

                if sess and sess.get("role") == "customer" and sess.get("user_id"):
                    uid = sess["user_id"]
                else:
                    uid = None

                if chosen_shop:
                    sh_clean = sanitize_shop(chosen_shop)
                    if get_shop_active_jobs_count(conn, chosen_shop["id"]) >= sh_clean["max_active_jobs"]:
                        return self.send_json({"error": f"{chosen_shop['shop_name']} is currently at full booking capacity. Please choose another workshop."}, HTTPStatus.CONFLICT)

                vp_id_val = data.get("vehicle_profile_id")
                resolved_vp_id = None
                if vp_id_val not in (None, "") and sess and sess.get("role") == "customer":
                    try:
                        vp_row = conn.execute("SELECT * FROM vehicle_profiles WHERE id = ? AND user_id = ?", (int(vp_id_val), uid)).fetchone()
                        if vp_row:
                            resolved_vp_id = vp_row["id"]
                            if not vehicle_model:
                                vehicle_model = vp_row["brand_model"]
                    except Exception:
                        pass

                parts_supplied_by = "customer" if str(data.get("parts_supplied_by", "workshop")).strip().lower() == "customer" else "workshop"
                booking_code = generate_booking_code(conn)
                invoice_number = f"INV-{booking_code}"
                tracking_secret = secrets.token_hex(12)
                completion_code = f"{random.randint(1000, 9999)}"
                raw_selected = data.get("selected_issues") if isinstance(data.get("selected_issues"), list) else []
                booking_type = "diagnosis" if (str(data.get("booking_type", "")).lower() == "diagnosis" or "unknown" in [str(x).lower() for x in raw_selected]) else "specific_issues"
                initial_labor = 0
                issue_snaps = []
                for sel in raw_selected[:10]:
                    pid = str(sel.get("problem_id") if isinstance(sel, dict) else sel).strip()
                    if not pid or pid in ("unknown", "diagnosis"):
                        continue
                    sc = conn.execute("SELECT * FROM service_catalog WHERE id = ? AND is_active = 1", (pid,)).fetchone()
                    if sc:
                        eff_p = resolve_problem_price_for_shop(sc, chosen_shop)
                        initial_labor += eff_p
                        issue_snaps.append((sc["id"], sc["title"], sc["title_bn"], eff_p))
                if issue_snaps and not data.get("issue_category"):
                    issue_category = ", ".join(s_item[1] for s_item in issue_snaps[:2]) + (f" (+{len(issue_snaps) - 2} more)" if len(issue_snaps) > 2 else "")

                visit_fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                base_visit_fee = int((visit_fees.get(service_mode) or {}).get(vehicle_type, 0))
                diag_fee = 0
                if booking_type == "diagnosis":
                    dp = get_diagnosis_pricing(conn, vehicle_type, service_mode, zone)
                    base_visit_fee = dp["visit_fee"]
                    diag_fee = dp["diagnosis_fee"]
                mem = get_membership_benefits(conn, uid, base_visit_fee, initial_labor)
                est_total = max(0, mem["visit_fee"] + diag_fee + initial_labor - mem["membership_discount"])
                sched_date = str(data.get("scheduled_date", "")).strip()[:20]
                default_slot = "Immediate SOS" if service_mode == "roadside" else ("Workshop Bay" if service_mode == "in_workshop" else "Within 45–60 Mins")
                sched_slot = str(data.get("scheduled_slot", "")).strip()[:40] or default_slot
                t = now_iso()
                resp_mins = max(3, int((chosen_shop["response_window_mins"] if chosen_shop and chosen_shop["response_window_mins"] else 10)))
                sos_deadline = (dhaka_now() + timedelta(minutes=resp_mins)).isoformat(timespec="seconds") if service_mode == "roadside" else ""
                snap_rate, snap_base = resolve_shop_commission_rule(conn, shop_id=pref_shop_id)
                pay_receiver = str(data.get("payment_receiver", "WORKSHOP")).strip().upper()
                if pay_receiver not in ("WORKSHOP", "MECH"):
                    pay_receiver = "WORKSHOP"
                z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
                try:
                    if data.get("lat") not in (None, "") and data.get("lng") not in (None, ""):
                        z_lat, z_lng = float(data["lat"]), float(data["lng"])
                except Exception:
                    pass
                photo_path = ""
                if data.get("photo_data"):
                    try:
                        photo_path = save_photo_data_url(data["photo_data"], booking_code, tag="cust")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                shop_label = chosen_shop["shop_name"] if chosen_shop else "Open Dhaka Marketplace"
                warranty_days = max(int(mem["warranty_days"]), 3)

                cur = conn.execute(
                    """
                    INSERT INTO bookings (
                        user_id, vehicle_profile_id, service_id, booking_type, booking_code, tracking_secret, completion_code, otp_used,
                        customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model,
                        issue_category, issue_notes, address_text, lat, lng, scheduled_date, scheduled_slot,
                        photo_path, before_photo_path, parts_supplied_by,
                        current_quote_version, visit_fee, diagnosis_fee, additional_visit_fee,
                        service_issue_price, labor_cost, membership_discount, membership_free_visit_used,
                        quote_note, quote_status, repair_status,
                        bill_condition_accepted, escalated_to_shop, payment_method, payment_status,
                        invoice_number, warranty_days, status, booking_source, preferred_shop_id,
                        marketplace_disclaimer_accepted, sos_response_deadline,
                        commission_rate_snapshot, commission_base_snapshot, payment_receiver,
                        created_at, updated_at
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, 0,
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?,
                        1, ?, ?, 0,
                        ?, ?, ?, ?,
                        ?, 'ESTIMATE', 'NOT_STARTED',
                        1, ?, 'Cash', 'PAYMENT_PENDING',
                        ?, ?, 'SEARCHING_WORKSHOP', 'MARKETPLACE_QUICK', ?,
                        1, ?,
                        ?, ?, ?,
                        ?, ?
                    )
                    """,
                    (
                        uid, resolved_vp_id, issue_snaps[0][0] if issue_snaps else "", booking_type, booking_code, tracking_secret, completion_code,
                        customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model,
                        issue_category, issue_notes, address_text, z_lat, z_lng, sched_date, sched_slot,
                        photo_path, photo_path, parts_supplied_by,
                        mem["visit_fee"], diag_fee,
                        initial_labor, initial_labor, mem["membership_discount"], mem["free_visit_used"],
                        f"Direct marketplace request to {shop_label}",
                        1 if service_mode == "in_workshop" else 0,
                        invoice_number, warranty_days, pref_shop_id, sos_deadline,
                        snap_rate, snap_base, pay_receiver,
                        t, t,
                    ),
                )
                b_id = cur.lastrowid
                if pref_shop_id:
                    create_notification(
                        conn, role="workshop", shop_id=pref_shop_id, booking_code=booking_code, category="new_request",
                        title=f"New {service_mode.upper()} Booking {booking_code}",
                        message=f"{customer_name} selected your workshop for {issue_category} ({vehicle_type.upper()}).",
                    )
                if service_mode == "roadside":
                    create_notification(
                        conn, role="admin", booking_code=booking_code, category="sos",
                        title=f"SOS Emergency Booking {booking_code}",
                        message=f"{customer_name} requested urgent SOS for {vehicle_model or vehicle_type.upper()} at {shop_label}.",
                    )
                if uid:
                    create_notification(
                        conn, user_id=uid, role="customer", booking_code=booking_code, category="booking",
                        title=f"Booking Request Sent ({booking_code})",
                        message=f"Your request was sent to {shop_label}. Awaiting workshop confirmation.",
                    )
                if issue_snaps:
                    for sid_s, st_s, sbn_s, sp_s in issue_snaps:
                        conn.execute(
                            "INSERT INTO booking_issues (booking_id, problem_id, problem_name_snapshot, problem_name_bn_snapshot, customer_description, estimated_price_snapshot, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (b_id, sid_s, st_s, sbn_s, issue_notes, sp_s, t),
                        )
                else:
                    conn.execute(
                        "INSERT INTO booking_issues (booking_id, problem_id, problem_name_snapshot, problem_name_bn_snapshot, customer_description, estimated_price_snapshot, created_at) VALUES (?, ?, ?, '', ?, ?, ?)",
                        (b_id, "preliminary-diagnosis" if booking_type == "diagnosis" else "quick-req", issue_category, issue_notes, diag_fee, t),
                    )
                conn.execute(
                    """
                    INSERT INTO quotation_versions
                    (booking_id, version_num, previous_total, visit_fee, diagnosis_fee, additional_visit_fee,
                     parts_cost, labor_cost, inspection_charge, other_charges, membership_discount, voucher_discount,
                     new_total, reason, status, created_by_user_id, created_by_role, created_by_name, created_at)
                    VALUES (?, 1, 0, ?, ?, 0, 0, ?, 0, 0, ?, 0, ?, ?, 'ESTIMATE', ?, 'customer', ?, ?)
                    """,
                    (b_id, mem["visit_fee"], diag_fee, initial_labor, mem["membership_discount"], est_total, f"Initial visit estimate ({shop_label})", uid, customer_name, t),
                )
                record_status_change(conn, b_id, "", "SEARCHING_WORKSHOP", uid, "customer", customer_name, f"Customer chose independent workshop: {shop_label} (Marketplace disclaimer accepted)")
                log_audit(conn, uid, "customer", customer_name, "MARKETPLACE_QUICK_BOOKING", "booking", booking_code, f"PreferredShop={pref_shop_id} Zone={zone} Mode={service_mode}")

                wa_biz = get_whatsapp_business_phone(conn)
                wa_msg = (
                    f"Assalamu Alaikum MECH! New booking confirmed.\n"
                    f"Code: {booking_code}\n"
                    f"Chosen Workshop: {shop_label}\n"
                    f"Vehicle: {vehicle_type.upper()} {vehicle_model}\n"
                    f"Area: {ZONE_LABELS.get(zone, zone)} ({service_mode})\n"
                    f"Issue: {issue_category}"
                )
                b_row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b_id,)).fetchone()
                return self.send_json(
                    {
                        "booking": serialize_booking(conn, b_row, viewer_role="customer", viewer_uid=uid, tracking_secret=tracking_secret),
                        "booking_code": booking_code,
                        "completion_code": completion_code,
                        "tracking_secret": tracking_secret,
                        "chosen_workshop_name": shop_label,
                        "whatsapp_url": build_whatsapp_url(wa_biz, wa_msg),
                    },
                    HTTPStatus.CREATED,
                )

        # ── Public WhatsApp Booking Intake (Saves to DB + Opens Pre-Filled WhatsApp) ──
        if path == "/api/bookings/whatsapp":
            if not self._check_rate_limit("wa_booking", 12, 300):
                return
            raw_cname = str(data.get("customer_name", "")).strip()
            raw_cphone = str(data.get("customer_phone", "")).strip()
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

            customer_name, name_err = validate_person_name(raw_cname, "Customer name")
            if name_err:
                return self.send_json({"error": name_err}, HTTPStatus.BAD_REQUEST)
            customer_phone, ph_err = validate_bd_phone(raw_cphone)
            if ph_err:
                return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
            if len(address_text) < 4:
                return self.send_json({"error": "Please enter your location/address (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
            if zone not in VALID_ZONES:
                zone = "bashundhara"
            if service_mode not in VALID_MODES:
                service_mode = "home"
            if vehicle_type not in VALID_VEHICLES:
                vehicle_type = "car"

            with get_conn() as conn:
                if sess and sess.get("role") == "customer" and sess.get("user_id"):
                    uid = sess["user_id"]
                else:
                    uid = None

                diag_pricing = get_diagnosis_pricing(conn, vehicle_type, service_mode, zone)
                visit_fee = diag_pricing["visit_fee"]
                diagnosis_fee = diag_pricing["diagnosis_fee"] if booking_type == "diagnosis" else 0
                labor_cost = 0
                booking_code = generate_booking_code(conn)
                invoice_number = f"INV-{booking_code}"
                tracking_secret = secrets.token_hex(12)
                completion_code = f"{random.randint(1000, 9999)}"
                default_slot = "Immediate SOS" if service_mode == "roadside" else ("Workshop Bay" if service_mode == "in_workshop" else "Within 45–60 Mins")
                t = now_iso()
                z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
                est_total = visit_fee + diagnosis_fee + labor_cost

                cur = conn.execute(
                    """
                    INSERT INTO bookings (
                        user_id, service_id, booking_type, booking_code, tracking_secret, completion_code, otp_used,
                        customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model, vehicle_plate,
                        issue_category, issue_notes, address_text, lat, lng, scheduled_slot,
                        current_quote_version, visit_fee, diagnosis_fee, additional_visit_fee,
                        service_issue_price, labor_cost, quote_note, quote_status, repair_status,
                        bill_condition_accepted, escalated_to_shop, payment_method, payment_status,
                        invoice_number, warranty_days, status, booking_source, whatsapp_phone, created_at, updated_at
                    ) VALUES (
                        ?, '', ?, ?, ?, ?, 0,
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?,
                        1, ?, ?, 0,
                        0, ?, 'WhatsApp Booking Request — initial estimate', 'ESTIMATE', 'NOT_STARTED',
                        1, ?, 'Cash', 'PAYMENT_PENDING',
                        ?, 3, 'SEARCHING_WORKSHOP', 'WHATSAPP', ?, ?, ?
                    )
                    """,
                    (
                        uid, booking_type, booking_code, tracking_secret, completion_code,
                        customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model, vehicle_plate,
                        issue_category, issue_notes, address_text, z_lat, z_lng, default_slot,
                        visit_fee, diagnosis_fee, labor_cost,
                        1 if service_mode == "in_workshop" else 0,
                        invoice_number, customer_phone, t, t,
                    ),
                )
                b_id = cur.lastrowid
                conn.execute(
                    "INSERT INTO booking_issues (booking_id, problem_id, problem_name_snapshot, problem_name_bn_snapshot, customer_description, estimated_price_snapshot, created_at) VALUES (?, 'whatsapp-req', ?, '', ?, 0, ?)",
                    (b_id, issue_category, issue_notes, t),
                )
                conn.execute(
                    """
                    INSERT INTO quotation_versions
                    (booking_id, version_num, previous_total, visit_fee, diagnosis_fee, additional_visit_fee,
                     parts_cost, labor_cost, inspection_charge, other_charges, membership_discount, voucher_discount,
                     new_total, reason, status, created_by_user_id, created_by_role, created_by_name, created_at)
                    VALUES (?, 1, 0, ?, ?, 0, 0, ?, 0, 0, 0, 0, ?, 'WhatsApp Booking Estimate', 'ESTIMATE', ?, 'customer', ?, ?)
                    """,
                    (b_id, visit_fee, diagnosis_fee, labor_cost, est_total, uid, customer_name, t),
                )
                record_status_change(conn, b_id, "", "SEARCHING_WORKSHOP", uid, "customer", customer_name, "Booked via WhatsApp (synced to MECH database)")
                log_audit(conn, uid, "customer", customer_name, "WHATSAPP_BOOKING_CREATED", "booking", booking_code, f"Zone={zone} Mode={service_mode} Vehicle={vehicle_type}")

                wa_biz = get_whatsapp_business_phone(conn)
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
                wa_url = build_whatsapp_url(wa_biz, wa_msg)
                b_row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b_id,)).fetchone()
                return self.send_json(
                    {
                        "booking": serialize_booking(conn, b_row, viewer_role="customer", viewer_uid=uid, tracking_secret=tracking_secret),
                        "booking_code": booking_code,
                        "tracking_secret": tracking_secret,
                        "whatsapp_url": wa_url,
                        "whatsapp_business_phone": wa_biz,
                    },
                    HTTPStatus.CREATED,
                )

        # ── Public Workshop Partner Application ─────────────────────────────
        if path == "/api/partners/apply":
            if not self._check_rate_limit("partner_apply", 5, 600):
                return
            shop_name = str(data.get("shop_name", "")).strip()[:120]
            owner_name, on_err = validate_person_name(data.get("owner_name", ""), "Owner name")
            if on_err:
                return self.send_json({"error": on_err}, HTTPStatus.BAD_REQUEST)
            norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
            if ph_err:
                return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
            zone = str(data.get("zone", "")).strip().lower()
            address = str(data.get("address", "")).strip()[:250]
            password = str(data.get("password", "")).strip()
            if len(shop_name) < 2 or zone not in VALID_ZONES or len(address) < 4:
                return self.send_json({"error": "Workshop name, valid Dhaka area, and full address are required."}, HTTPStatus.BAD_REQUEST)
            if len(password) < 8 or len(password) > 128:
                return self.send_json({"error": "Workshop portal password must be between 8 and 128 characters."}, HTTPStatus.BAD_REQUEST)
            bkash_no = str(data.get("bkash_number", "")).strip()[:20]
            nagad_no = str(data.get("nagad_number", "")).strip()[:20]
            z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
            with get_conn() as conn:
                if is_phone_blocked(conn, norm_phone):
                    return self.send_json({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)
                username = derive_unique_username(conn, shop_name)
                t = now_iso()
                caps = [c for c in (data.get("capabilities") or ALL_WORKSHOP_CAPABILITIES) if c in ALL_WORKSHOP_CAPABILITIES] or list(ALL_WORKSHOP_CAPABILITIES)
                cur = conn.execute(
                    """
                    INSERT INTO partner_shops
                    (shop_name, owner_name, phone, zone, address, supports_car, supports_bike,
                     supports_sos, supports_home, supports_in_workshop, capabilities_json,
                     is_available, is_online, is_suspended, verification_status,
                     bkash_number, nagad_number, payout_account, lat, lng, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 'PENDING_REVIEW', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        shop_name, owner_name, norm_phone, zone, address,
                        1 if data.get("supports_car", True) else 0,
                        1 if data.get("supports_bike", True) else 0,
                        1 if data.get("supports_sos", True) else 0,
                        1 if data.get("supports_home", True) else 0,
                        1 if data.get("supports_in_workshop", True) else 0,
                        json.dumps(caps), bkash_no, nagad_no, f"bKash: {bkash_no or norm_phone}", z_lat, z_lng, t,
                    ),
                )
                sid = cur.lastrowid
                if data.get("license_photo_data"):
                    try:
                        lp = save_photo_data_url(data["license_photo_data"], f"ws_lic_{sid}", tag="lic")
                        conn.execute("UPDATE partner_shops SET license_photo_path = ? WHERE id = ?", (lp, sid))
                    except ValueError as e:
                        conn.rollback()
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                conn.execute(
                    "INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at) VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)",
                    (owner_name, norm_phone, username, hash_password(password), sid, t),
                )
                create_notification(
                    conn, role="admin", booking_code="PARTNER", category="partner_apply",
                    title=f"New Workshop Application: {shop_name}",
                    message=f"{owner_name} ({norm_phone}) applied in {ZONE_LABELS.get(zone, zone)}. Username: {username}. Review & verify in Workshops.",
                )
                log_audit(conn, None, "public", owner_name, "PARTNER_APPLICATION", "partner_shop", sid, f"{shop_name} ({username})")
                return self.send_json({"ok": True, "shop_id": sid, "username": username, "verification_status": "PENDING_REVIEW"}, HTTPStatus.CREATED)

        # ── Customer Vehicles ────────────────────────────────────────────────
        if path == "/api/customer/vehicles":
            s = self._require_role({"customer"})
            if not s:
                return
            v_type = str(data.get("vehicle_type", "")).strip().lower()
            brand_model = str(data.get("brand_model", "")).strip()[:100]
            plate = str(data.get("plate_number", "")).strip()[:40]
            year = str(data.get("year", "")).strip()[:10]
            notes = str(data.get("notes", "")).strip()[:200]
            odo = 0
            if data.get("odometer_km") not in (None, ""):
                try:
                    odo = parse_bdt_amount(data.get("odometer_km"), "Odometer (km)", max_val=2_000_000)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            if v_type not in VALID_VEHICLES or len(brand_model) < 2:
                return self.send_json({"error": "Valid vehicle type and brand/model are required."}, HTTPStatus.BAD_REQUEST)
            if year and not re.match(r"^(19|20)\d{2}$", year):
                return self.send_json({"error": "Vehicle year must be a valid 4-digit year (e.g. 2019)."}, HTTPStatus.BAD_REQUEST)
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
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            tax_exp = str(data.get("tax_token_expiry", "")).strip()[:20]
            fit_exp = str(data.get("fitness_expiry", "")).strip()[:20]
            photo_path = ""
            if data.get("photo_data"):
                try:
                    photo_path = save_photo_data_url(data["photo_data"], f"veh_{s['user_id']}_{int(time.time())}", tag="v")
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO vehicle_profiles
                    (user_id, vehicle_type, brand_model, plate_number, year, odometer_km, notes,
                     photo_path, fuel_type, transmission, engine_cc, specs_json,
                     next_oil_km, tax_token_expiry, fitness_expiry, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        s["user_id"], v_type, brand_model, plate, year, odo, notes,
                        photo_path, fuel_type, transmission, engine_cc, json.dumps(specs_obj),
                        next_oil_km, tax_exp, fit_exp, now_iso(),
                    ),
                )
                vp = dict(conn.execute("SELECT * FROM vehicle_profiles WHERE id = ?", (cur.lastrowid,)).fetchone())
                vp["specs"] = specs_obj
                return self.send_json({"vehicle": vp}, HTTPStatus.CREATED)

        # ── Customer Membership Subscription ─────────────────────────────────
        if path == "/api/customer/membership":
            s = self._require_role({"customer"})
            if not s:
                return
            plan = str(data.get("plan", "")).strip().lower()
            method = str(data.get("payment_method", "bKash_Manual")).strip()
            tx_ref = str(data.get("transaction_ref", "")).strip()[:64]
            raw_sender = str(data.get("sender_phone", "")).strip()
            sender_phone = ""
            if raw_sender:
                sender_phone, sp_err = validate_bd_phone(raw_sender)
                if sp_err:
                    return self.send_json({"error": sp_err}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                if plan not in plans:
                    return self.send_json({"error": "Invalid membership plan."}, HTTPStatus.BAD_REQUEST)

                plan_cfg = plans[plan]
                price = int(plan_cfg.get("price", 0))

                if plan == "free" or price <= 0:
                    conn.execute(
                        "UPDATE users SET membership_plan = 'free', membership_since = ?, membership_expires_at = '' WHERE id = ?",
                        (now_iso(), s["user_id"]),
                    )
                    conn.execute(
                        "UPDATE membership_subscriptions SET status = 'CANCELLED' WHERE user_id = ? AND status = 'PENDING_VERIFICATION'",
                        (s["user_id"],),
                    )
                    u = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone())
                    log_audit(conn, s["user_id"], "customer", u["username"], "MEMBERSHIP_DOWNGRADED_FREE", "user", s["user_id"], "Switched to Free plan")
                    return self.send_json({
                        "user": u,
                        "plan": plan_cfg,
                        "status": "ACTIVE",
                        "membership_status": get_user_membership_summary(conn, s["user_id"]),
                    })

                if method not in ("bKash_Manual", "Nagad_Manual", "Rocket_Manual", "Cash_Next_Visit"):
                    return self.send_json({"error": "Please select a valid payment method."}, HTTPStatus.BAD_REQUEST)
                if method != "Cash_Next_Visit" and len(tx_ref) < 4:
                    return self.send_json({"error": "Please enter your bKash/Nagad/Rocket Transaction ID for verification."}, HTTPStatus.BAD_REQUEST)

                conn.execute(
                    "UPDATE membership_subscriptions SET status = 'SUPERSEDED' WHERE user_id = ? AND status = 'PENDING_VERIFICATION'",
                    (s["user_id"],),
                )
                cur = conn.execute(
                    """
                    INSERT INTO membership_subscriptions
                    (user_id, plan_id, amount, payment_method, sender_phone, transaction_ref, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'PENDING_VERIFICATION', ?)
                    """,
                    (s["user_id"], plan, price, method, sender_phone, tx_ref or "PAY_ON_VISIT", now_iso()),
                )
                u = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone())
                log_audit(
                    conn,
                    s["user_id"],
                    "customer",
                    u["username"],
                    "MEMBERSHIP_SUBSCRIPTION_SUBMITTED",
                    "membership_subscription",
                    cur.lastrowid,
                    f"{plan} (৳{price}) via {method} TX={tx_ref or 'PAY_ON_VISIT'}",
                )
                return self.send_json(
                    {
                        "user": u,
                        "plan": plan_cfg,
                        "status": "PENDING_VERIFICATION",
                        "subscription_id": cur.lastrowid,
                        "membership_status": get_user_membership_summary(conn, s["user_id"]),
                    },
                    HTTPStatus.CREATED,
                )

        # ── Voucher Validate ─────────────────────────────────────────────────
        if path == "/api/vouchers/validate":
            code = str(data.get("code", "")).strip().upper()
            try:
                subtotal = parse_bdt_amount(data.get("subtotal", 0), "Subtotal")
            except ValueError as e:
                return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            phone = str(data.get("phone", "")).strip()
            with get_conn() as conn:
                v, disc, err = validate_voucher(conn, code, subtotal, user_id=sess["user_id"] if sess else None, phone=phone)
                if err:
                    return self.send_json({"error": err}, HTTPStatus.BAD_REQUEST)
                return self.send_json({"voucher": dict(v), "discount": disc})

        # ── Create Booking (Multi-Problem OR Diagnosis-First + Strict Validation) ──
        if path == "/api/bookings":
            if not sess or not sess.get("user_id"):
                return self.send_json(
                    {"error": "Please sign in or create your customer account to confirm your booking.", "login_required": True},
                    HTTPStatus.UNAUTHORIZED,
                )
            if sess["role"] != "customer":
                return self.send_json(
                    {"error": f"Signed in as {sess['role']} ({sess['username']}). Please sign in with a Customer account to create a booking."},
                    HTTPStatus.FORBIDDEN,
                )

            tamper_pre = reject_tampered_client_financials(data)
            if tamper_pre and "server-calculated" not in tamper_pre:
                return self.send_json({"error": tamper_pre}, HTTPStatus.BAD_REQUEST)

            uid = sess["user_id"]
            client_req_id = str(data.get("client_request_id", "")).strip()[:64]
            booking_type = str(data.get("booking_type", "specific_issues")).strip().lower()
            if booking_type not in ("specific_issues", "diagnosis"):
                return self.send_json({"error": "Invalid booking_type. Choose 'specific_issues' or 'diagnosis'."}, HTTPStatus.BAD_REQUEST)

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
            lat = data.get("lat")
            lng = data.get("lng")

            odometer_km = None
            if data.get("odometer_km") not in (None, ""):
                try:
                    odometer_km = parse_bdt_amount(data.get("odometer_km"), "Odometer reading (km)", max_val=2_000_000)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                # Idempotent replay protection for double-clicked booking submissions
                if client_req_id:
                    existing_idem = conn.execute(
                        "SELECT * FROM bookings WHERE user_id = ? AND client_request_id = ? LIMIT 1",
                        (uid, client_req_id),
                    ).fetchone()
                    if existing_idem:
                        return self.send_json(
                            {
                                "booking": serialize_booking(conn, existing_idem, viewer_role="customer", viewer_uid=uid, tracking_secret=existing_idem["tracking_secret"]),
                                "tracking_secret": existing_idem["tracking_secret"],
                                "idempotent_replay": True,
                            },
                            HTTPStatus.OK,
                        )

                u_row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                raw_cname = str(data.get("customer_name") or (u_row["name"] if u_row else "")).strip()
                raw_cphone = str(data.get("customer_phone") or (u_row["phone"] if u_row else "")).strip()

                customer_name, name_err = validate_person_name(raw_cname, "Customer name")
                if name_err:
                    return self.send_json({"error": name_err}, HTTPStatus.BAD_REQUEST)
                customer_phone, ph_err = validate_bd_phone(raw_cphone)
                if ph_err:
                    return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
                if is_phone_blocked(conn, customer_phone):
                    return self.send_json({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)
                if len(address_text) < 4:
                    return self.send_json({"error": "Please enter a complete pickup/service address (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
                if zone not in VALID_ZONES or service_mode not in VALID_MODES or vehicle_type not in VALID_VEHICLES:
                    return self.send_json({"error": "Please select a valid operating area, service mode, and vehicle type."}, HTTPStatus.BAD_REQUEST)
                if not bill_condition_accepted:
                    return self.send_json({"error": "Please accept the transparent inspection & billing policy before confirming."}, HTTPStatus.BAD_REQUEST)

                parsed_lat, parsed_lng = None, None
                if lat not in (None, "") or lng not in (None, ""):
                    try:
                        parsed_lat = float(lat)
                        parsed_lng = float(lng)
                        if math.isnan(parsed_lat) or math.isnan(parsed_lng) or not (-90 <= parsed_lat <= 90) or not (-180 <= parsed_lng <= 180):
                            raise ValueError()
                    except Exception:
                        return self.send_json({"error": "Invalid GPS coordinates."}, HTTPStatus.BAD_REQUEST)

                # Resolve saved garage vehicle or save new vehicle
                resolved_vp_id = None
                if vehicle_profile_id not in (None, ""):
                    try:
                        vp_id_int = int(vehicle_profile_id)
                    except Exception:
                        return self.send_json({"error": "Invalid saved vehicle selection."}, HTTPStatus.BAD_REQUEST)
                    vp_row = conn.execute("SELECT * FROM vehicle_profiles WHERE id = ? AND user_id = ?", (vp_id_int, uid)).fetchone()
                    if not vp_row:
                        return self.send_json({"error": "Selected saved vehicle not found in your garage."}, HTTPStatus.BAD_REQUEST)
                    if vp_row["vehicle_type"] != vehicle_type:
                        return self.send_json({"error": "Selected garage vehicle does not match the chosen vehicle type."}, HTTPStatus.BAD_REQUEST)
                    resolved_vp_id = vp_row["id"]
                    if not vehicle_model:
                        vehicle_model = vp_row["brand_model"]
                    if not vehicle_plate:
                        vehicle_plate = vp_row["plate_number"] or ""
                elif save_to_garage and vehicle_model:
                    vp_cur = conn.execute(
                        "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, plate_number, year, odometer_km, notes, created_at) VALUES (?, ?, ?, ?, '', ?, '', ?)",
                        (uid, vehicle_type, vehicle_model, vehicle_plate, odometer_km or 0, now_iso()),
                    )
                    resolved_vp_id = vp_cur.lastrowid

                # Single active booking lock
                active_existing = find_active_unpaid_booking(conn, user_id=uid, phone=customer_phone)
                if active_existing:
                    return self.send_json(
                        {
                            "error": f"Active booking {active_existing['booking_code']} is still open/unpaid. Please complete or cancel it before creating a new booking.",
                            "active_booking_code": active_existing["booking_code"],
                        },
                        HTTPStatus.CONFLICT,
                    )

                # Update user default profile fields if empty
                if u_row:
                    conn.execute(
                        "UPDATE users SET phone = ?, default_zone = ?, default_address = ?, default_landmark = ? WHERE id = ?",
                        (
                            u_row["phone"] or customer_phone,
                            zone,
                            u_row["default_address"] or address_text,
                            u_row["default_landmark"] or landmark,
                            uid,
                        ),
                    )

                pref_shop_raw = data.get("preferred_shop_id")
                pref_shop_id = None
                chosen_shop = None
                if pref_shop_raw not in (None, "", 0, "0"):
                    try:
                        pref_shop_id = int(pref_shop_raw)
                    except Exception:
                        return self.send_json({"error": "Invalid selected workshop ID."}, HTTPStatus.BAD_REQUEST)
                    chosen_shop = conn.execute(
                        "SELECT * FROM partner_shops WHERE id = ? AND is_suspended = 0 AND commission_paused = 0",
                        (pref_shop_id,),
                    ).fetchone()
                    if not chosen_shop:
                        return self.send_json({"error": "Selected workshop is currently unavailable. Please choose another workshop."}, HTTPStatus.BAD_REQUEST)
                    if is_shop_snoozed(chosen_shop):
                        return self.send_json({"error": f"{chosen_shop['shop_name']} is temporarily busy/paused. Please pick another nearby workshop."}, HTTPStatus.CONFLICT)
                    if vehicle_type == "car" and not chosen_shop["supports_car"]:
                        return self.send_json({"error": f"{chosen_shop['shop_name']} does not service Cars."}, HTTPStatus.BAD_REQUEST)
                    if vehicle_type == "bike" and not chosen_shop["supports_bike"]:
                        return self.send_json({"error": f"{chosen_shop['shop_name']} does not service Motorcycles."}, HTTPStatus.BAD_REQUEST)
                    if not shop_supports_service_mode(chosen_shop, service_mode):
                        mode_lbl = {"roadside": "SOS Roadside", "home": "In-Home", "in_workshop": "In-Workshop"}.get(service_mode, service_mode)
                        return self.send_json({"error": f"{chosen_shop['shop_name']} does not offer {mode_lbl} service."}, HTTPStatus.BAD_REQUEST)
                    sh_clean = sanitize_shop(chosen_shop)
                    if get_shop_active_jobs_count(conn, chosen_shop["id"]) >= sh_clean["max_active_jobs"]:
                        return self.send_json({"error": f"{chosen_shop['shop_name']} is currently at maximum active booking capacity. Please choose another workshop."}, HTTPStatus.CONFLICT)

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
                    diag_pricing = get_diagnosis_pricing(conn, vehicle_type, service_mode, zone)
                    base_visit_fee = diag_pricing["visit_fee"]
                    diagnosis_fee = diag_pricing["diagnosis_fee"]
                    initial_labor_cost = 0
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
                        # Backward-compatible fallback if single service_id / issue_category provided
                        single_sid = str(data.get("service_id", "")).strip()
                        single_cat = str(data.get("issue_category", "")).strip()
                        if single_sid:
                            raw_selected = [{"problem_id": single_sid, "customer_description": issue_notes}]
                        elif single_cat:
                            raw_selected = [{"problem_id": "other", "custom_title": single_cat, "customer_description": issue_notes}]
                        else:
                            return self.send_json(
                                {"error": "Please select at least one vehicle problem, or choose 'Not sure — Diagnose my vehicle'."},
                                HTTPStatus.BAD_REQUEST,
                            )

                    seen_pids = set()
                    for idx, sel in enumerate(raw_selected, start=1):
                        if isinstance(sel, str):
                            sel = {"problem_id": sel, "customer_description": ""}
                        if not isinstance(sel, dict):
                            return self.send_json({"error": f"Selected issue #{idx} is invalid."}, HTTPStatus.BAD_REQUEST)
                        pid = str(sel.get("problem_id", "")).strip()
                        cdesc = str(sel.get("customer_description", "")).strip()[:300]
                        if not pid:
                            return self.send_json({"error": f"Selected issue #{idx} is missing a problem ID."}, HTTPStatus.BAD_REQUEST)

                        if pid == "other":
                            if "other" in seen_pids:
                                continue
                            seen_pids.add("other")
                            custom_title = str(sel.get("custom_title") or "Other / Unlisted Vehicle Issue").strip()[:120]
                            if len(cdesc) < 3 and len(issue_notes) < 3 and custom_title == "Other / Unlisted Vehicle Issue":
                                return self.send_json(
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
                            svc_row = conn.execute(
                                "SELECT * FROM service_catalog WHERE id = ? AND vehicle = ? AND is_active = 1",
                                (pid, vehicle_type),
                            ).fetchone()
                            if not svc_row:
                                return self.send_json(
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
                        return self.send_json({"error": "Please select at least one vehicle problem."}, HTTPStatus.BAD_REQUEST)

                    # Visit fee is charged STRICTLY ONCE per booking regardless of number of selected issues!
                    visit_fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                    base_visit_fee = int((visit_fees.get(service_mode) or {}).get(vehicle_type, 0))
                    if len(issue_snapshots) == 1:
                        final_issue_title = issue_snapshots[0]["problem_name_snapshot"]
                    else:
                        final_issue_title = " + ".join(x["problem_name_snapshot"] for x in issue_snapshots[:2])
                        if len(issue_snapshots) > 2:
                            final_issue_title += f" (+{len(issue_snapshots) - 2} more)"

                mem = get_membership_benefits(conn, uid, base_visit_fee, initial_labor_cost)
                subtotal_before_disc = mem["visit_fee"] + diagnosis_fee + initial_labor_cost
                eligible_for_voucher = max(0, subtotal_before_disc - mem["membership_discount"])

                voucher_discount = 0
                applied_voucher = ""
                v_row = None
                if voucher_code:
                    v_row, voucher_discount, v_err = validate_voucher(conn, voucher_code, eligible_for_voucher, user_id=uid, phone=customer_phone)
                    if v_err:
                        return self.send_json({"error": v_err}, HTTPStatus.BAD_REQUEST)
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
                    return self.send_json({"error": tamper_err}, HTTPStatus.BAD_REQUEST)

                booking_code = generate_booking_code(conn)
                invoice_number = f"INV-{booking_code}"
                tracking_secret = secrets.token_hex(12)
                completion_code = f"{random.randint(1000, 9999)}"
                default_slot = "Immediate SOS" if service_mode == "roadside" else ("Workshop Bay" if service_mode == "in_workshop" else "Within 45–60 Mins")
                t = now_iso()

                resp_mins = max(3, int(chosen_shop["response_window_mins"] if (chosen_shop and chosen_shop["response_window_mins"]) else 10))
                sos_deadline = (dhaka_now() + timedelta(minutes=resp_mins)).isoformat(timespec="seconds") if service_mode == "roadside" else ""
                snap_rate, snap_base = resolve_shop_commission_rule(conn, shop_id=pref_shop_id)
                pay_receiver = str(data.get("payment_receiver", "WORKSHOP")).strip().upper()
                if pay_receiver not in ("WORKSHOP", "MECH"):
                    pay_receiver = "WORKSHOP"

                photo_path = ""
                if data.get("photo_data"):
                    try:
                        photo_path = save_photo_data_url(data["photo_data"], booking_code, tag="cust")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                cur = conn.execute(
                    """
                    INSERT INTO bookings (
                        user_id, vehicle_profile_id, service_id, booking_type, booking_code, client_request_id,
                        tracking_secret, completion_code, otp_used,
                        customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model, vehicle_plate, odometer_km,
                        issue_category, issue_notes, reported_symptoms_json, address_text, landmark, lat, lng,
                        scheduled_date, scheduled_slot, photo_path, before_photo_path, parts_supplied_by,
                        current_quote_version, visit_fee, diagnosis_fee, additional_visit_fee,
                        service_issue_price, labor_cost, voucher_code, voucher_discount,
                        membership_discount, membership_free_visit_used,
                        quote_note, quote_status, repair_status, bill_condition_accepted, escalated_to_shop,
                        payment_method, payment_status, invoice_number, warranty_days, status,
                        preferred_shop_id, marketplace_disclaimer_accepted, sos_response_deadline,
                        commission_rate_snapshot, commission_base_snapshot, payment_receiver,
                        created_at, updated_at
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, 0,
                        ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        1, ?, ?, 0,
                        ?, ?, ?, ?,
                        ?, ?,
                        ?, 'ESTIMATE', 'NOT_STARTED', 1, ?,
                        ?, 'PAYMENT_PENDING', ?, ?, 'SEARCHING_WORKSHOP',
                        ?, 1, ?,
                        ?, ?, ?,
                        ?, ?
                    )
                    """,
                    (
                        uid,
                        resolved_vp_id,
                        primary_svc_id,
                        booking_type,
                        booking_code,
                        client_req_id,
                        tracking_secret,
                        completion_code,
                        customer_name,
                        customer_phone,
                        zone,
                        service_mode,
                        vehicle_type,
                        vehicle_model,
                        vehicle_plate,
                        odometer_km,
                        final_issue_title,
                        issue_notes,
                        json.dumps(reported_symptoms),
                        address_text,
                        landmark,
                        parsed_lat,
                        parsed_lng,
                        scheduled_date,
                        scheduled_slot or default_slot,
                        photo_path,
                        photo_path,
                        parts_supplied_by,
                        totals["visit_fee"],
                        totals["diagnosis_fee"],
                        initial_labor_cost,
                        totals["labor_cost"],
                        applied_voucher,
                        totals["voucher_discount"],
                        totals["membership_discount"],
                        mem["free_visit_used"],
                        quote_v1_reason,
                        1 if service_mode == "in_workshop" else 0,
                        payment_method if payment_method in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer") else "bKash_Manual",
                        invoice_number,
                        max(mem["warranty_days"], max_svc_warranty),
                        pref_shop_id,
                        sos_deadline,
                        snap_rate,
                        snap_base,
                        pay_receiver,
                        t,
                        t,
                    ),
                )
                b_id = cur.lastrowid
                if pref_shop_id:
                    create_notification(
                        conn, role="workshop", shop_id=pref_shop_id, booking_code=booking_code, category="new_request",
                        title=f"New {service_mode.upper()} Booking Request {booking_code}",
                        message=f"{customer_name} requested {final_issue_title} ({vehicle_type.upper()} {vehicle_model}).",
                    )
                create_notification(
                    conn, user_id=uid, role="customer", booking_code=booking_code, category="booking",
                    title=f"Booking Submitted ({booking_code})",
                    message=f"Request sent to {chosen_shop['shop_name'] if chosen_shop else 'nearby eligible workshops'}.",
                )

                for snap in issue_snapshots:
                    conn.execute(
                        """
                        INSERT INTO booking_issues
                        (booking_id, problem_id, problem_name_snapshot, problem_name_bn_snapshot, customer_description, estimated_price_snapshot, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            b_id,
                            snap["problem_id"],
                            snap["problem_name_snapshot"],
                            snap["problem_name_bn_snapshot"],
                            snap["customer_description"],
                            snap["estimated_price_snapshot"],
                            t,
                        ),
                    )

                qv_cur = conn.execute(
                    """
                    INSERT INTO quotation_versions
                    (booking_id, version_num, previous_total, visit_fee, diagnosis_fee, additional_visit_fee,
                     parts_cost, labor_cost, inspection_charge, other_charges,
                     membership_discount, voucher_discount, new_total, reason, status, created_by_user_id, created_by_role, created_by_name, created_at)
                    VALUES (?, 1, 0, ?, ?, 0, 0, ?, 0, 0, ?, ?, ?, ?, 'ESTIMATE', ?, 'customer', ?, ?)
                    """,
                    (
                        b_id,
                        totals["visit_fee"],
                        totals["diagnosis_fee"],
                        totals["labor_cost"],
                        totals["membership_discount"],
                        totals["voucher_discount"],
                        totals["total"],
                        quote_v1_reason,
                        uid,
                        customer_name,
                        t,
                    ),
                )
                qv_id = qv_cur.lastrowid
                if totals["visit_fee"] > 0:
                    conn.execute(
                        "INSERT INTO quotation_items (quotation_version_id, item_type, description, quantity, unit_price, amount) VALUES (?, 'visit', 'Initial Service Visit Fee (Charged Once)', 1, ?, ?)",
                        (qv_id, totals["visit_fee"], totals["visit_fee"]),
                    )
                if totals["diagnosis_fee"] > 0:
                    conn.execute(
                        "INSERT INTO quotation_items (quotation_version_id, item_type, description, quantity, unit_price, amount) VALUES (?, 'diagnosis', 'Preliminary Vehicle Diagnosis / Inspection', 1, ?, ?)",
                        (qv_id, totals["diagnosis_fee"], totals["diagnosis_fee"]),
                    )
                if booking_type == "specific_issues":
                    for snap in issue_snapshots:
                        conn.execute(
                            "INSERT INTO quotation_items (quotation_version_id, item_type, description, quantity, unit_price, amount) VALUES (?, 'labor', ?, 1, ?, ?)",
                            (qv_id, snap["problem_name_snapshot"], snap["estimated_price_snapshot"], snap["estimated_price_snapshot"]),
                        )

                if photo_path:
                    conn.execute(
                        "INSERT INTO work_photos (booking_id, photo_type, file_path, uploaded_by_user_id, uploaded_by_role, caption, created_at) VALUES (?, 'CUSTOMER_ISSUE', ?, ?, 'customer', 'Customer issue photo', ?)",
                        (b_id, photo_path, uid, t),
                    )

                if v_row:
                    conn.execute(
                        "INSERT INTO voucher_redemptions (voucher_id, user_id, phone_norm, booking_id, discount_applied, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (v_row["id"], uid, normalize_phone(customer_phone), b_id, totals["voucher_discount"], t),
                    )
                    sync_voucher_used_count(conn, v_row["id"])

                record_status_change(conn, b_id, "REQUESTED", "SEARCHING_WORKSHOP", uid, "customer", customer_name, "Booking created and broadcast to capable workshops within 25 km")

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b_id,)).fetchone()
                serialized = serialize_booking(conn, row, viewer_role="customer", viewer_uid=uid, tracking_secret=tracking_secret)
                return self.send_json({"booking": serialized, "tracking_secret": tracking_secret}, HTTPStatus.CREATED)

        if path == "/api/notifications/read":
            if not sess:
                return self.send_json({"error": "Authentication required."}, HTTPStatus.UNAUTHORIZED)
            nid = data.get("id")
            with get_conn() as conn:
                if nid not in (None, ""):
                    try:
                        nid_int = int(nid)
                    except Exception:
                        return self.send_json({"error": "Invalid notification id."}, HTTPStatus.BAD_REQUEST)
                    if sess["role"] == "workshop":
                        conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND (shop_id = ? OR user_id = ?)", (nid_int, sess.get("shop_id"), sess.get("user_id")))
                    elif sess["role"] == "admin":
                        conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND role = 'admin'", (nid_int,))
                    else:
                        conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (nid_int, sess.get("user_id")))
                else:
                    if sess["role"] == "workshop":
                        conn.execute("UPDATE notifications SET is_read = 1 WHERE shop_id = ? OR (user_id = ? AND role = 'workshop')", (sess.get("shop_id"), sess.get("user_id")))
                    elif sess["role"] == "admin":
                        conn.execute("UPDATE notifications SET is_read = 1 WHERE role = 'admin'")
                    else:
                        conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND role = 'customer'", (sess.get("user_id"),))
                return self.send_json({"ok": True})

        # ── Customer Cancel Booking ──────────────────────────────────────────
        match_cancel = re.match(r"^/api/bookings/([^/]+)/cancel$", path)
        if match_cancel:
            code = urllib.parse.unquote(match_cancel.group(1)).upper()
            reason = str(data.get("reason", "Cancelled by customer")).strip()[:250]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if sess and sess["role"] == "workshop":
                return self.send_json({"error": "Workshops cannot cancel customer bookings directly; use Decline/Release instead."}, HTTPStatus.FORBIDDEN)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                is_owner = is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec)
                if not is_owner and (not sess or sess["role"] != "admin"):
                    return self.send_json({"error": "Not authorised to cancel this booking."}, HTTPStatus.FORBIDDEN)
                if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] in ("REPAIR_COMPLETED", "COMPLETED"):
                    return self.send_json({"error": "Cannot cancel after repair work has begun or finished."}, HTTPStatus.BAD_REQUEST)
                old_v = conn.execute("SELECT voucher_id FROM voucher_redemptions WHERE booking_id = ?", (b["id"],)).fetchall()
                conn.execute("DELETE FROM voucher_redemptions WHERE booking_id = ?", (b["id"],))
                for ov in old_v:
                    sync_voucher_used_count(conn, ov["voucher_id"])
                conn.execute("UPDATE bookings SET status = 'CANCELLED', updated_at = ? WHERE id = ?", (now_iso(), b["id"]))
                record_status_change(conn, b["id"], b["status"], "CANCELLED", sess.get("user_id") if sess else None, sess["role"] if sess else "customer", b["customer_name"], reason)
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Decline Repair After Inspection (CLOSED_WITHOUT_REPAIR) ─
        match_decline_rep = re.match(r"^/api/bookings/([^/]+)/decline-repair$", path)
        if match_decline_rep:
            code = urllib.parse.unquote(match_decline_rep.group(1)).upper()
            note = str(data.get("note", "Customer chose not to proceed with repair after inspection")).strip()[:300]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if sess and sess["role"] in ("workshop", "admin"):
                return self.send_json({"error": "Only the customer can decline repair after inspection."}, HTTPStatus.FORBIDDEN)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Only the booking owner can decline repair."}, HTTPStatus.FORBIDDEN)
                if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] in ("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR"):
                    return self.send_json({"error": "Cannot close without repair at this stage."}, HTTPStatus.BAD_REQUEST)

                t = now_iso()
                conn.execute(
                    "UPDATE quotation_versions SET status = 'REJECTED', customer_note = ?, customer_action_at = ? WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')",
                    (note, t, b["id"]),
                )
                conn.execute(
                    "UPDATE additional_visit_requests SET status = 'DECLINED', customer_choice = 'DECLINE_REPAIR', customer_note = ?, responded_at = ? WHERE booking_id = ? AND status = 'PENDING_CUSTOMER'",
                    (note, t, b["id"]),
                )

                # Charge ONLY initial disclosed visit_fee + diagnosis_fee (zero unperformed parts/repair labour/second-visit)
                due_visit = int(b["visit_fee"] or 0)
                due_diag = int(b["diagnosis_fee"] or 0)
                vou_disc = 0
                if b["voucher_code"]:
                    v_row = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ?", (b["voucher_code"].upper(),)).fetchone()
                    if v_row:
                        vou_disc = compute_voucher_discount(v_row, due_visit + due_diag)
                closed_totals = compute_totals(visit_fee=due_visit, diagnosis_fee=due_diag, membership_discount=0, voucher_discount=vou_disc)
                pay_st = "PAID" if closed_totals["total"] == 0 else "PAYMENT_PENDING"

                conn.execute(
                    """
                    UPDATE bookings
                    SET additional_visit_fee = 0, parts_cost = 0, labor_cost = 0, inspection_charge = 0, other_charges = 0,
                        membership_discount = 0, voucher_discount = ?, quote_status = 'REJECTED',
                        repair_status = 'CLOSED_WITHOUT_REPAIR', status = 'CLOSED_WITHOUT_REPAIR',
                        payment_status = ?, quote_note = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (closed_totals["voucher_discount"], pay_st, "Closed after inspection without repair (visit & inspection fee only)", t, b["id"]),
                )
                record_status_change(
                    conn,
                    b["id"],
                    b["status"],
                    "CLOSED_WITHOUT_REPAIR",
                    sess.get("user_id") if sess else b["user_id"],
                    "customer",
                    b["customer_name"],
                    f"Declined repair; payable visit/diagnosis fee: ৳{closed_totals['total']}. {note}",
                )
                log_audit(conn, sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], "CLOSED_WITHOUT_REPAIR", "booking", b["booking_code"], f"Due=৳{closed_totals['total']}")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Quotation Response (Approve / Reject / Clarify) ─────────
        match_qresp = re.match(r"^/api/bookings/([^/]+)/quote-response$", path)
        if match_qresp:
            code = urllib.parse.unquote(match_qresp.group(1)).upper()
            action = str(data.get("action", "")).strip().lower()
            note = str(data.get("note", "")).strip()[:300]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if action not in ("approve", "reject", "clarify"):
                return self.send_json({"error": "Action must be approve, reject, or clarify."}, HTTPStatus.BAD_REQUEST)
            if sess and sess["role"] in ("workshop", "admin"):
                return self.send_json(
                    {"error": f"Signed in as {sess['role']} ({sess['username']}). Only the Customer can respond to quotations."},
                    HTTPStatus.FORBIDDEN,
                )
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Only the customer who owns this booking can respond to quotations."}, HTTPStatus.FORBIDDEN)
                if b["quote_status"] not in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"):
                    return self.send_json({"error": "No quotation is currently awaiting your response."}, HTTPStatus.BAD_REQUEST)

                if action == "approve":
                    if not data.get("updated_consent_accepted"):
                        return self.send_json(
                            {"error": "Please confirm your consent to the itemized billing breakdown before approving."},
                            HTTPStatus.BAD_REQUEST,
                        )
                    qv = approve_pending_quotation(
                        conn,
                        b,
                        actor_user_id=sess.get("user_id") if sess else b["user_id"],
                        actor_name=b["customer_name"],
                        note=note,
                    )
                    if not qv:
                        return self.send_json({"error": "Pending quotation record not found."}, HTTPStatus.BAD_REQUEST)
                    conn.execute(
                        "UPDATE additional_visit_requests SET status = 'APPROVED', customer_choice = 'APPROVE_SECOND_VISIT', customer_note = ?, responded_at = ? WHERE booking_id = ? AND status = 'PENDING_CUSTOMER'",
                        (note, now_iso(), b["id"]),
                    )
                    if b["assigned_shop_id"]:
                        create_notification(
                            conn, role="workshop", shop_id=b["assigned_shop_id"], booking_code=code, category="quote",
                            title=f"Quotation V{qv['version_num']} Approved ({code})",
                            message=f"{b['customer_name']} approved ৳{qv['new_total']}. You may proceed with the repair.",
                        )
                elif action == "clarify":
                    if not note:
                        return self.send_json({"error": "Please write your clarification question for the workshop."}, HTTPStatus.BAD_REQUEST)
                    t = now_iso()
                    conn.execute(
                        """
                        UPDATE quotation_versions
                        SET status = 'CLARIFICATION_REQUESTED', customer_action_by = ?, customer_action_at = ?, customer_note = ?
                        WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')
                        """,
                        (sess.get("user_id") if sess else b["user_id"], t, note, b["id"]),
                    )
                    conn.execute("UPDATE bookings SET quote_status = 'CLARIFICATION_REQUESTED', status = 'AWAITING_CUSTOMER_APPROVAL', updated_at = ? WHERE id = ?", (t, b["id"]))
                    record_status_change(conn, b["id"], b["status"], "AWAITING_CUSTOMER_APPROVAL", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Customer requested clarification: {note}")
                else:
                    t = now_iso()
                    b_st = "DISPUTED" if data.get("dispute") else "IN_PROGRESS"
                    conn.execute(
                        """
                        UPDATE quotation_versions
                        SET status = 'REJECTED', customer_action_by = ?, customer_action_at = ?, customer_note = ?
                        WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')
                        """,
                        (sess.get("user_id") if sess else b["user_id"], t, note, b["id"]),
                    )
                    conn.execute(
                        "UPDATE bookings SET quote_status = 'REJECTED', repair_status = 'INSPECTION_IN_PROGRESS', status = ?, updated_at = ? WHERE id = ?",
                        (b_st, t, b["id"]),
                    )
                    record_status_change(conn, b["id"], b["status"], b_st, sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Customer rejected proposed quotation {note}".strip())
                    log_audit(conn, sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], "QUOTATION_REJECTED", "booking", b["booking_code"], note or "Rejected revised quote")

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Second-Visit Response ───────────────────────────────────
        match_sv_resp = re.match(r"^/api/bookings/([^/]+)/second-visit-response$", path)
        if match_sv_resp:
            code = urllib.parse.unquote(match_sv_resp.group(1)).upper()
            choice = str(data.get("choice", "")).strip().upper()
            note = str(data.get("note", "")).strip()[:300]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if choice not in ("APPROVE_SECOND_VISIT", "REQUEST_TOWING_QUOTE", "DECLINE_REPAIR"):
                return self.send_json({"error": "Choice must be APPROVE_SECOND_VISIT, REQUEST_TOWING_QUOTE, or DECLINE_REPAIR."}, HTTPStatus.BAD_REQUEST)
            if sess and sess["role"] in ("workshop", "admin"):
                return self.send_json({"error": "Only the customer can respond to a second-visit request."}, HTTPStatus.FORBIDDEN)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                sv = conn.execute(
                    "SELECT * FROM additional_visit_requests WHERE booking_id = ? AND status = 'PENDING_CUSTOMER' ORDER BY id DESC LIMIT 1",
                    (b["id"],),
                ).fetchone()
                if not sv:
                    return self.send_json({"error": "No pending second-visit request found."}, HTTPStatus.BAD_REQUEST)

                t = now_iso()
                if choice == "APPROVE_SECOND_VISIT":
                    if not data.get("updated_consent_accepted"):
                        return self.send_json({"error": "Please accept the updated second-visit billing consent checkbox."}, HTTPStatus.BAD_REQUEST)
                    conn.execute(
                        "UPDATE additional_visit_requests SET status = 'APPROVED', customer_choice = ?, customer_note = ?, responded_at = ? WHERE id = ?",
                        (choice, note, t, sv["id"]),
                    )
                    approve_pending_quotation(conn, b, actor_user_id=sess.get("user_id") if sess else b["user_id"], actor_name=b["customer_name"], note=note or "Approved second visit")
                elif choice == "REQUEST_TOWING_QUOTE":
                    req_msg = note or "Customer requested a workshop-transfer / towing quotation instead of on-site second visit."
                    conn.execute(
                        "UPDATE additional_visit_requests SET status = 'TOWING_QUOTE_REQUESTED', customer_choice = ?, customer_note = ?, responded_at = ? WHERE id = ?",
                        (choice, req_msg, t, sv["id"]),
                    )
                    conn.execute(
                        "UPDATE quotation_versions SET status = 'CLARIFICATION_REQUESTED', customer_note = ?, customer_action_at = ? WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')",
                        (req_msg, t, b["id"]),
                    )
                    conn.execute("UPDATE bookings SET quote_status = 'CLARIFICATION_REQUESTED', status = 'AWAITING_CUSTOMER_APPROVAL', updated_at = ? WHERE id = ?", (t, b["id"]))
                    record_status_change(conn, b["id"], b["status"], "AWAITING_CUSTOMER_APPROVAL", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], req_msg)
                else:
                    # DECLINE_REPAIR -> close without repair, charging only initial visit + diagnosis fee
                    conn.execute(
                        "UPDATE additional_visit_requests SET status = 'DECLINED', customer_choice = 'DECLINE_REPAIR', customer_note = ?, responded_at = ? WHERE id = ?",
                        (note or "Declined second visit & repair", t, sv["id"]),
                    )
                    conn.execute(
                        "UPDATE quotation_versions SET status = 'REJECTED', customer_note = ?, customer_action_at = ? WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')",
                        (note or "Declined second visit", t, b["id"]),
                    )
                    due_visit = int(b["visit_fee"] or 0)
                    due_diag = int(b["diagnosis_fee"] or 0)
                    vou_disc = 0
                    if b["voucher_code"]:
                        v_row = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ?", (b["voucher_code"].upper(),)).fetchone()
                        if v_row:
                            vou_disc = compute_voucher_discount(v_row, due_visit + due_diag)
                    closed_totals = compute_totals(visit_fee=due_visit, diagnosis_fee=due_diag, membership_discount=0, voucher_discount=vou_disc)
                    pay_st = "PAID" if closed_totals["total"] == 0 else "PAYMENT_PENDING"
                    conn.execute(
                        """
                        UPDATE bookings
                        SET additional_visit_fee = 0, parts_cost = 0, labor_cost = 0, inspection_charge = 0, other_charges = 0,
                            membership_discount = 0, voucher_discount = ?, quote_status = 'REJECTED',
                            repair_status = 'CLOSED_WITHOUT_REPAIR', status = 'CLOSED_WITHOUT_REPAIR',
                            payment_status = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (closed_totals["voucher_discount"], pay_st, t, b["id"]),
                    )
                    record_status_change(conn, b["id"], b["status"], "CLOSED_WITHOUT_REPAIR", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Declined second visit; closed with visit/diagnosis fee ৳{closed_totals['total']}")

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Apply Voucher to Unpaid Booking ──────────────────────────────────
        match_voucher = re.match(r"^/api/bookings/([^/]+)/apply-voucher$", path)
        if match_voucher:
            code = urllib.parse.unquote(match_voucher.group(1)).upper()
            v_code = str(data.get("voucher_code", "")).strip().upper()
            t_sec = str(data.get("tracking_secret", "")).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                is_owner = is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec)
                if not is_owner and (not sess or sess["role"] != "admin"):
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                if b["payment_status"] in ("PAYMENT_VERIFICATION_PENDING", "PAID"):
                    return self.send_json({"error": "Cannot apply voucher after payment has been submitted or verified."}, HTTPStatus.BAD_REQUEST)

                pq = conn.execute(
                    "SELECT * FROM quotation_versions WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED') ORDER BY version_num DESC LIMIT 1",
                    (b["id"],),
                ).fetchone()
                approved_sub_after_mem = max(
                    0,
                    int(b["visit_fee"]) + int(b["diagnosis_fee"] or 0) + int(b["additional_visit_fee"] or 0) + int(b["parts_cost"]) + int(b["labor_cost"]) + int(b["inspection_charge"]) + int(b["other_charges"]) - int(b["membership_discount"] or 0),
                )
                check_sub = approved_sub_after_mem
                if pq:
                    check_sub = max(
                        approved_sub_after_mem,
                        int(pq["visit_fee"]) + int(pq["diagnosis_fee"] or 0) + int(pq["additional_visit_fee"] or 0) + int(pq["parts_cost"]) + int(pq["labor_cost"]) + int(pq["inspection_charge"]) + int(pq["other_charges"]) - int(pq["membership_discount"] or 0),
                    )

                v_row, _, err = validate_voucher(conn, v_code, check_sub, user_id=b["user_id"], phone=b["customer_phone"], exclude_booking_id=b["id"])
                if err:
                    return self.send_json({"error": err}, HTTPStatus.BAD_REQUEST)

                approved_disc = compute_voucher_discount(v_row, approved_sub_after_mem)
                old_reds = conn.execute("SELECT voucher_id FROM voucher_redemptions WHERE booking_id = ?", (b["id"],)).fetchall()
                conn.execute("DELETE FROM voucher_redemptions WHERE booking_id = ?", (b["id"],))
                conn.execute(
                    "INSERT INTO voucher_redemptions (voucher_id, user_id, phone_norm, booking_id, discount_applied, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (v_row["id"], b["user_id"], normalize_phone(b["customer_phone"]), b["id"], approved_disc, now_iso()),
                )
                for r_old in old_reds:
                    sync_voucher_used_count(conn, r_old["voucher_id"])
                sync_voucher_used_count(conn, v_row["id"])

                conn.execute("UPDATE bookings SET voucher_code = ?, voucher_discount = ?, updated_at = ? WHERE id = ?", (v_row["code"], approved_disc, now_iso(), b["id"]))

                if pq:
                    pq_sub_after_mem = max(
                        0,
                        int(pq["visit_fee"]) + int(pq["diagnosis_fee"] or 0) + int(pq["additional_visit_fee"] or 0) + int(pq["parts_cost"]) + int(pq["labor_cost"]) + int(pq["inspection_charge"]) + int(pq["other_charges"]) - int(pq["membership_discount"] or 0),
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
                    conn.execute(
                        "UPDATE quotation_versions SET voucher_discount = ?, new_total = ? WHERE id = ?",
                        (pq_tot["voucher_discount"], pq_tot["total"], pq["id"]),
                    )

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Upload Work Photos (Workshop / Admin / Customer) ─────────────────
        match_photos = re.match(r"^/api/bookings/([^/]+)/photos$", path)
        if match_photos:
            code = urllib.parse.unquote(match_photos.group(1)).upper()
            photo_type = str(data.get("photo_type", "BEFORE_SERVICE")).strip().upper()
            caption = str(data.get("caption", "")).strip()[:200]
            if photo_type not in ("CUSTOMER_ISSUE", "BEFORE_SERVICE", "AFTER_SERVICE"):
                return self.send_json({"error": "Invalid photo type."}, HTTPStatus.BAD_REQUEST)
            if not sess or sess["role"] not in ("workshop", "admin", "customer"):
                return self.send_json({"error": "Authentication required to upload photos."}, HTTPStatus.FORBIDDEN)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if sess["role"] == "workshop" and b["assigned_shop_id"] != sess["shop_id"]:
                    return self.send_json({"error": "Booking not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
                if sess["role"] == "customer":
                    if photo_type != "CUSTOMER_ISSUE" or not is_booking_customer_owner(conn, b, sess=sess):
                        return self.send_json({"error": "Customers may only upload issue photos on their own booking."}, HTTPStatus.FORBIDDEN)

                try:
                    fpath = save_photo_data_url(data.get("photo_data", ""), b["booking_code"], tag=photo_type.lower())
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if not fpath:
                    return self.send_json({"error": "Valid photo data is required."}, HTTPStatus.BAD_REQUEST)

                t = now_iso()
                conn.execute(
                    "INSERT INTO work_photos (booking_id, photo_type, file_path, uploaded_by_user_id, uploaded_by_role, caption, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (b["id"], photo_type, fpath, sess.get("user_id"), sess["role"], caption, t),
                )
                if photo_type == "BEFORE_SERVICE":
                    conn.execute("UPDATE bookings SET before_photo_path = ?, updated_at = ? WHERE id = ?", (fpath, t, b["id"]))
                elif photo_type == "AFTER_SERVICE":
                    conn.execute("UPDATE bookings SET after_photo_path = ?, updated_at = ? WHERE id = ?", (fpath, t, b["id"]))
                elif photo_type == "CUSTOMER_ISSUE" and not b["photo_path"]:
                    conn.execute("UPDATE bookings SET photo_path = ?, updated_at = ? WHERE id = ?", (fpath, t, b["id"]))
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role=sess["role"], viewer_uid=sess.get("user_id"))})

        # ── Submit Repair Completion with OTP (Fixes Stuck WORKING Bug!) ─────
        match_comp = re.match(r"^/api/bookings/([^/]+)/submit-completion$", path)
        if match_comp:
            if not sess or sess["role"] not in ("workshop", "admin"):
                return self.send_json({"error": "Workshop or Admin authorisation required."}, HTTPStatus.FORBIDDEN)
            code = urllib.parse.unquote(match_comp.group(1)).upper()
            raw_otp = data.get("otp", "")
            entered_otp = validate_otp_digits(raw_otp)
            completion_notes = str(data.get("completion_notes", "")).strip()[:500]
            if not entered_otp:
                return self.send_json({"error": "Please enter a valid 4-digit numeric OTP."}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if sess["role"] == "workshop" and b["assigned_shop_id"] != sess["shop_id"]:
                    return self.send_json({"error": "Not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
                if b["otp_used"] or b["otp_verified"] or b["repair_status"] == "REPAIR_COMPLETED":
                    return self.send_json({"error": "Repair completion OTP has already been verified and invalidated for this booking."}, HTTPStatus.BAD_REQUEST)
                if b["quote_status"] in ("PENDING_CUSTOMER", "REJECTED", "CLARIFICATION_REQUESTED") or b["repair_status"] == "SECOND_VISIT_APPROVAL_PENDING":
                    return self.send_json({"error": "Cannot complete repair while an unapproved quotation or second-visit awaits customer approval."}, HTTPStatus.BAD_REQUEST)
                if b["otp_attempts"] >= 5 and sess["role"] != "admin":
                    return self.send_json({"error": "OTP locked after 5 wrong attempts. Contact MECH Admin to issue a fresh OTP."}, HTTPStatus.TOO_MANY_REQUESTS)

                # Optional inline after-photo upload during completion submission
                after_path = b["after_photo_path"]
                if data.get("after_photo_data"):
                    try:
                        after_path = save_photo_data_url(data["after_photo_data"], b["booking_code"], tag="after_service")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    conn.execute(
                        "INSERT INTO work_photos (booking_id, photo_type, file_path, uploaded_by_user_id, uploaded_by_role, caption, created_at) VALUES (?, 'AFTER_SERVICE', ?, ?, ?, 'After-service photo', ?)",
                        (b["id"], after_path, sess.get("user_id"), sess["role"], now_iso()),
                    )
                    conn.execute("UPDATE bookings SET after_photo_path = ? WHERE id = ?", (after_path, b["id"]))

                if not after_path:
                    return self.send_json({"error": "An After-Service photo is mandatory before verifying completion OTP."}, HTTPStatus.BAD_REQUEST)
                if not completion_notes and not b["completion_notes"]:
                    return self.send_json({"error": "Please enter repair completion notes summarising the work completed."}, HTTPStatus.BAD_REQUEST)

                if not b["completion_code"] or not hmac.compare_digest(entered_otp, str(b["completion_code"])):
                    new_att = int(b["otp_attempts"]) + 1
                    conn.execute("UPDATE bookings SET otp_attempts = ?, updated_at = ? WHERE id = ?", (new_att, now_iso(), b["id"]))
                    return self.send_json({"error": f"Invalid 4-digit OTP ({max(0, 5 - new_att)} attempts remaining)."}, HTTPStatus.BAD_REQUEST)

                t = now_iso()
                w_days = int(b["warranty_days"] or 3)
                w_exp = (dhaka_now() + timedelta(days=w_days)).strftime("%Y-%m-%d")
                w_terms = f"{w_days}-day MECH Workmanship Warranty on approved repair items; excludes physical damage or unrelated wear."
                final_notes = completion_notes or b["completion_notes"]
                next_overall = "COMPLETED" if b["payment_status"] == "PAID" else "REPAIR_COMPLETED"
                next_pay = "PAID" if b["payment_status"] == "PAID" else "PAYMENT_PENDING"

                # Invalidate OTP (otp_used = 1, completion_code = '') & transition out of IN_PROGRESS immediately!
                conn.execute(
                    """
                    UPDATE bookings
                    SET otp_verified = 1, otp_used = 1, completion_code = '',
                        completion_notes = ?, completed_repair_at = ?,
                        repair_status = 'REPAIR_COMPLETED', status = ?, payment_status = ?,
                        warranty_expires_at = ?, warranty_terms = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (final_notes, t, next_overall, next_pay, w_exp, w_terms, t, b["id"]),
                )
                record_status_change(
                    conn,
                    b["id"],
                    b["status"],
                    next_overall,
                    sess.get("user_id"),
                    sess["role"],
                    sess["username"],
                    f"Repair completed & OTP verified. Notes: {final_notes}",
                )
                log_audit(conn, sess.get("user_id"), sess["role"], sess["username"], "REPAIR_COMPLETED_OTP_VERIFIED", "booking", b["booking_code"], final_notes)
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role=sess["role"], viewer_uid=sess.get("user_id"))})

        # ── Customer Switch Workshop (SOS Rejection / Timeout / Re-select) ───
        match_switch_ws = re.match(r"^/api/bookings/([^/]+)/switch-workshop$", path)
        if match_switch_ws:
            if sess and sess["role"] == "workshop":
                return self.send_json({"error": "Only the customer can select a replacement workshop."}, HTTPStatus.FORBIDDEN)
            code = urllib.parse.unquote(match_switch_ws.group(1)).upper()
            t_sec = str(data.get("tracking_secret", "")).strip()
            try:
                new_shop_id = int(data.get("shop_id") or 0)
            except Exception:
                return self.send_json({"error": "Valid workshop shop_id is required."}, HTTPStatus.BAD_REQUEST)
            if new_shop_id <= 0:
                return self.send_json({"error": "Please select an eligible workshop."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Not authorised to modify this booking."}, HTTPStatus.FORBIDDEN)
                if b["assigned_shop_id"] is not None and b["status"] not in ("REJECTED", "SEARCHING_WORKSHOP", "APPOINTMENT_PROPOSED"):
                    return self.send_json({"error": "Workshop has already accepted this job. Cancel first if you wish to change workshops."}, HTTPStatus.BAD_REQUEST)
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ? AND is_suspended = 0 AND commission_paused = 0", (new_shop_id,)).fetchone()
                if not shop:
                    return self.send_json({"error": "Selected workshop is currently unavailable."}, HTTPStatus.BAD_REQUEST)
                ok_cap, cap_err = shop_meets_booking_capabilities(conn, shop, b)
                if not ok_cap:
                    return self.send_json({"error": cap_err}, HTTPStatus.BAD_REQUEST)
                sh_clean = sanitize_shop(shop)
                if get_shop_active_jobs_count(conn, shop["id"]) >= sh_clean["max_active_jobs"]:
                    return self.send_json({"error": f"{shop['shop_name']} is currently at full booking capacity."}, HTTPStatus.CONFLICT)
                t = now_iso()
                resp_mins = sh_clean["response_window_mins"]
                sos_deadline = (dhaka_now() + timedelta(minutes=resp_mins)).isoformat(timespec="seconds") if b["service_mode"] == "roadside" else ""
                snap_rate, snap_base = resolve_shop_commission_rule(conn, shop_id=new_shop_id)
                conn.execute(
                    """
                    UPDATE bookings
                    SET preferred_shop_id = ?, assigned_shop_id = NULL, status = 'SEARCHING_WORKSHOP',
                        rejection_reason = '', appointment_status = '', sos_response_deadline = ?,
                        commission_rate_snapshot = ?, commission_base_snapshot = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_shop_id, sos_deadline, snap_rate, snap_base, t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "SEARCHING_WORKSHOP", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Customer selected replacement workshop: {shop['shop_name']}")
                create_notification(
                    conn, role="workshop", shop_id=new_shop_id, booking_code=code, category="new_request",
                    title=f"New {b['service_mode'].upper()} Request {code}",
                    message=f"{b['customer_name']} selected your workshop for {b['issue_category']}.",
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Respond to Proposed Appointment (In-Home / In-Workshop) ─
        match_resp_appt = re.match(r"^/api/bookings/([^/]+)/respond-appointment$", path)
        if match_resp_appt:
            if sess and sess["role"] == "workshop":
                return self.send_json({"error": "Workshops cannot approve their own appointment proposals."}, HTTPStatus.FORBIDDEN)
            code = urllib.parse.unquote(match_resp_appt.group(1)).upper()
            decision = str(data.get("decision", "")).strip().lower()
            t_sec = str(data.get("tracking_secret", "")).strip()
            if decision not in ("accept", "decline"):
                return self.send_json({"error": "Decision must be 'accept' or 'decline'."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                if b["status"] != "APPOINTMENT_PROPOSED" and b["appointment_status"] != "PROPOSED":
                    return self.send_json({"error": "No pending appointment proposal found for this booking."}, HTTPStatus.BAD_REQUEST)
                t = now_iso()
                prev_shop_id = b["assigned_shop_id"]
                if decision == "accept":
                    new_date = b["proposed_date"] or b["scheduled_date"]
                    new_slot = b["proposed_slot"] or b["scheduled_slot"]
                    conn.execute(
                        """
                        UPDATE bookings
                        SET scheduled_date = ?, scheduled_slot = ?, appointment_status = 'CONFIRMED',
                            status = 'ACCEPTED', repair_status = 'ACCEPTED', accepted_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (new_date, new_slot, t, t, b["id"]),
                    )
                    record_status_change(conn, b["id"], b["status"], "ACCEPTED", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Customer accepted proposed appointment: {new_date} {new_slot}".strip())
                    if prev_shop_id:
                        create_notification(
                            conn, role="workshop", shop_id=prev_shop_id, booking_code=code, category="appointment",
                            title=f"Appointment Confirmed ({code})",
                            message=f"{b['customer_name']} accepted your proposed slot ({new_date} {new_slot}).",
                        )
                else:
                    conn.execute(
                        """
                        UPDATE bookings
                        SET assigned_shop_id = NULL, preferred_shop_id = NULL, appointment_status = 'DECLINED',
                            status = 'SEARCHING_WORKSHOP', repair_status = 'NOT_STARTED', updated_at = ?
                        WHERE id = ?
                        """,
                        (t, b["id"]),
                    )
                    record_status_change(conn, b["id"], b["status"], "SEARCHING_WORKSHOP", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], "Customer declined proposed appointment time; ready to select another workshop")
                    if prev_shop_id:
                        create_notification(
                            conn, role="workshop", shop_id=prev_shop_id, booking_code=code, category="appointment",
                            title=f"Proposed Slot Declined ({code})",
                            message=f"{b['customer_name']} declined the proposed time for {code}.",
                        )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Acknowledge In-Workshop Vehicle Handover ────────────────
        match_ack_ho = re.match(r"^/api/bookings/([^/]+)/ack-handover$", path)
        if match_ack_ho:
            if sess and sess["role"] == "workshop":
                return self.send_json({"error": "Only the customer can acknowledge vehicle handover."}, HTTPStatus.FORBIDDEN)
            code = urllib.parse.unquote(match_ack_ho.group(1)).upper()
            t_sec = str(data.get("tracking_secret", "")).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                ho = conn.execute("SELECT * FROM vehicle_handovers WHERE booking_id = ?", (b["id"],)).fetchone()
                if not ho:
                    return self.send_json({"error": "No vehicle handover record has been submitted by the workshop yet."}, HTTPStatus.BAD_REQUEST)
                td_auth = 1 if data.get("test_drive_authorized", ho["test_drive_authorized"]) else 0
                t = now_iso()
                conn.execute(
                    "UPDATE vehicle_handovers SET customer_acknowledged = 1, customer_acknowledged_at = ?, test_drive_authorized = ?, updated_at = ? WHERE id = ?",
                    (t, td_auth, t, ho["id"]),
                )
                log_audit(conn, sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], "VEHICLE_HANDOVER_ACKNOWLEDGED", "booking", code, f"test_drive_authorized={td_auth}")
                if b["assigned_shop_id"]:
                    create_notification(
                        conn, role="workshop", shop_id=b["assigned_shop_id"], booking_code=code, category="handover",
                        title=f"Vehicle Handover Acknowledged ({code})",
                        message=f"{b['customer_name']} acknowledged intake condition (Test drive: {'Authorised' if td_auth else 'Not authorised'}).",
                    )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Submit Payment (Cash or Manual Digital TX ID) ───────────
        match_pay = re.match(r"^/api/bookings/([^/]+)/submit-payment$", path)
        if match_pay:
            code = urllib.parse.unquote(match_pay.group(1)).upper()
            method = str(data.get("payment_method", "Cash")).strip()
            tx_ref = str(data.get("transaction_ref", "")).strip()[:64]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if method not in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer"):
                return self.send_json({"error": "Invalid payment method. Choose Cash, bKash_Manual, Nagad_Manual, or Bank_Transfer."}, HTTPStatus.BAD_REQUEST)
            if method != "Cash" and len(tx_ref) < 4:
                return self.send_json({"error": "Please enter your bKash/Nagad/Bank Transaction Reference (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
            if sess and sess["role"] == "workshop":
                return self.send_json({"error": "Switch to Customer account to submit customer payment, or use 'Record Cash Received' in Workshop portal."}, HTTPStatus.FORBIDDEN)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                if b["payment_status"] == "PAID":
                    return self.send_json({"error": "This booking is already marked PAID."}, HTTPStatus.BAD_REQUEST)
                if b["repair_status"] not in ("REPAIR_COMPLETED", "CLOSED_WITHOUT_REPAIR"):
                    return self.send_json({"error": "Workshop must verify your 4-digit completion OTP after finishing repair before final payment."}, HTTPStatus.BAD_REQUEST)

                totals = compute_booking_approved_totals(b)
                t = now_iso()

                # If Cash and Workshop ALREADY recorded cash received -> immediately mark PAID + COMPLETED!
                if method == "Cash" and b["workshop_cash_received"]:
                    final_st = "CLOSED_WITHOUT_REPAIR" if b["repair_status"] == "CLOSED_WITHOUT_REPAIR" else "COMPLETED"
                    pay_cur = conn.execute(
                        "UPDATE bookings SET payment_method = 'Cash', payment_status = 'PAID', status = ?, updated_at = ? WHERE id = ? AND payment_status != 'PAID'",
                        (final_st, t, b["id"]),
                    )
                    if pay_cur.rowcount != 1:
                        return self.send_json({"error": "This booking is already marked PAID."}, HTTPStatus.BAD_REQUEST)
                    existing_cash_p = conn.execute(
                        "SELECT * FROM payments WHERE booking_id = ? AND status = 'PAYMENT_VERIFICATION_PENDING' ORDER BY id DESC LIMIT 1",
                        (b["id"],),
                    ).fetchone()
                    if existing_cash_p:
                        conn.execute(
                            "UPDATE payments SET status = 'PAID', verification_note = 'Confirmed by both Workshop & Customer (Cash)', verified_at = ? WHERE id = ?",
                            (t, existing_cash_p["id"]),
                        )
                    else:
                        conn.execute(
                            """
                            INSERT INTO payments (booking_id, invoice_number, payment_method, transaction_ref, amount, status, submitted_by_user_id, verification_note, verified_at, created_at)
                            VALUES (?, ?, 'Cash', 'CASH_CONFIRMED_BOTH', ?, 'PAID', ?, 'Confirmed by Workshop & Customer', ?, ?)
                            """,
                            (b["id"], b["invoice_number"] or f"INV-{b['booking_code']}", totals["total"], sess.get("user_id") if sess else b["user_id"], t, t),
                        )
                    upsert_workshop_settlement(conn, b, totals["total"])
                    notify_payment_disbursed(conn, b, totals["total"], "Cash")
                    record_status_change(conn, b["id"], b["status"], final_st, sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Cash payment ৳{totals['total']} confirmed by both parties")
                else:
                    if b["payment_status"] == "PAYMENT_VERIFICATION_PENDING":
                        return self.send_json({"error": "Payment is already awaiting verification."}, HTTPStatus.BAD_REQUEST)
                    pay_cur = conn.execute(
                        "UPDATE bookings SET payment_method = ?, payment_status = 'PAYMENT_VERIFICATION_PENDING', updated_at = ? WHERE id = ? AND payment_status = 'PAYMENT_PENDING'",
                        (method, t, b["id"]),
                    )
                    if pay_cur.rowcount != 1:
                        return self.send_json({"error": "Payment is already submitted or settled."}, HTTPStatus.BAD_REQUEST)
                    conn.execute(
                        """
                        INSERT INTO payments (booking_id, invoice_number, payment_method, transaction_ref, amount, status, submitted_by_user_id, created_at)
                        VALUES (?, ?, ?, ?, ?, 'PAYMENT_VERIFICATION_PENDING', ?, ?)
                        """,
                        (b["id"], b["invoice_number"] or f"INV-{b['booking_code']}", method, tx_ref or "CASH_AT_WORKSHOP", totals["total"], sess.get("user_id") if sess else b["user_id"], t),
                    )
                    record_status_change(conn, b["id"], b["status"], b["status"], sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Payment submitted via {method} (৳{totals['total']})")

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Post-Completion Rating ──────────────────────────────────
        match_rate = re.match(r"^/api/bookings/([^/]+)/rate$", path)
        if match_rate:
            code = urllib.parse.unquote(match_rate.group(1)).upper()
            try:
                score = int(data.get("rating") or 0)
            except Exception:
                score = 0
            comment = str(data.get("comment", "")).strip()[:500]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if score < 1 or score > 5:
                return self.send_json({"error": "Rating must be between 1 and 5 stars."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Only the customer can rate this service."}, HTTPStatus.FORBIDDEN)
                if b["status"] != "COMPLETED":
                    return self.send_json({"error": "Ratings can only be submitted after booking is COMPLETED."}, HTTPStatus.BAD_REQUEST)
                if b["rating_score"] is not None:
                    return self.send_json({"error": "A verified review has already been submitted for this booking."}, HTTPStatus.BAD_REQUEST)
                conn.execute("UPDATE bookings SET rating_score = ?, rating_comment = ?, rated_at = ? WHERE id = ?", (score, comment, now_iso(), b["id"]))
                if b["assigned_shop_id"]:
                    create_notification(
                        conn, role="workshop", shop_id=b["assigned_shop_id"], booking_code=code, category="review",
                        title=f"New {score}-Star Customer Review ({code})",
                        message=comment or f"{b['customer_name']} rated your service {score}/5.",
                    )
                _hot_cache_clear()
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Complaint & Warranty Claim ──────────────────────────────
        match_comp_sub = re.match(r"^/api/bookings/([^/]+)/complaints$", path)
        if match_comp_sub:
            code = urllib.parse.unquote(match_comp_sub.group(1)).upper()
            cat = str(data.get("category", "BILLING_DISPUTE")).strip().upper()[:50]
            desc = str(data.get("description", "")).strip()[:600]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if len(desc) < 4:
                return self.send_json({"error": "Please describe your complaint (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                conn.execute(
                    "INSERT INTO complaints (booking_id, user_id, category, description, status, created_at) VALUES (?, ?, ?, ?, 'OPEN', ?)",
                    (b["id"], sess.get("user_id") if sess else b["user_id"], cat, desc, now_iso()),
                )
                if cat == "BILLING_DISPUTE" and b["status"] not in ("COMPLETED", "CLOSED_WITHOUT_REPAIR"):
                    conn.execute("UPDATE bookings SET status = 'DISPUTED', updated_at = ? WHERE id = ?", (now_iso(), b["id"]))
                    record_status_change(conn, b["id"], b["status"], "DISPUTED", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Dispute opened: {desc}")
                create_notification(
                    conn, role="admin", booking_code=code, category="complaint",
                    title=f"Customer Complaint ({code}): {cat}",
                    message=desc[:200],
                )
                if b["assigned_shop_id"]:
                    create_notification(
                        conn, role="workshop", shop_id=b["assigned_shop_id"], booking_code=code, category="complaint",
                        title=f"Complaint Filed ({code})",
                        message=f"{cat}: {desc[:180]}",
                    )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])}, HTTPStatus.CREATED)

        match_wc_sub = re.match(r"^/api/bookings/([^/]+)/warranty-claim$", path)
        if match_wc_sub:
            code = urllib.parse.unquote(match_wc_sub.group(1)).upper()
            desc = str(data.get("issue_description", "")).strip()[:600]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if len(desc) < 4:
                return self.send_json({"error": "Describe the recurring issue for warranty review."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["status"] != "COMPLETED":
                    return self.send_json({"error": "Warranty claims apply only to completed bookings."}, HTTPStatus.BAD_REQUEST)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                conn.execute(
                    "INSERT INTO warranty_claims (booking_id, user_id, issue_description, status, created_at) VALUES (?, ?, ?, 'SUBMITTED', ?)",
                    (b["id"], sess.get("user_id") if sess else b["user_id"], desc, now_iso()),
                )
                create_notification(
                    conn, role="admin", booking_code=code, category="warranty",
                    title=f"Warranty Claim Submitted ({code})",
                    message=desc[:200],
                )
                if b["assigned_shop_id"]:
                    create_notification(
                        conn, role="workshop", shop_id=b["assigned_shop_id"], booking_code=code, category="warranty",
                        title=f"Warranty Claim ({code})",
                        message=desc[:180],
                    )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])}, HTTPStatus.CREATED)

        # ── Workshop Portal Actions ──────────────────────────────────────────

        # Atomic Workshop Acceptance (Prevents Concurrent Double-Acceptance)
        match_ws_acc = re.match(r"^/api/workshop/bookings/([^/]+)/accept$", path)
        if match_ws_acc:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_acc.group(1)).upper()
            mech_name = str(data.get("assigned_mechanic_name", "")).strip()[:80]
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                if not shop or shop["is_suspended"]:
                    return self.send_json({"error": "Workshop is suspended or unavailable."}, HTTPStatus.FORBIDDEN)
                if shop["commission_paused"]:
                    return self.send_json({"error": "New job assignments are paused for your workshop due to pending MECH commission settlement. Please contact Admin."}, HTTPStatus.FORBIDDEN)
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if b["assigned_shop_id"] == s["shop_id"]:
                    return self.send_json({"booking": serialize_booking(conn, b, viewer_role="workshop")})

                ok_cap, cap_err = shop_meets_booking_capabilities(conn, shop, b)
                if not ok_cap:
                    return self.send_json({"error": cap_err}, HTTPStatus.FORBIDDEN)

                sh_clean = sanitize_shop(shop)
                if get_shop_active_jobs_count(conn, shop["id"]) >= sh_clean["max_active_jobs"]:
                    return self.send_json({"error": f"Workshop has reached its maximum active jobs limit ({sh_clean['max_active_jobs']}). Complete an active job or increase capacity in Workshop Profile."}, HTTPStatus.CONFLICT)

                t = now_iso()
                snap_rate, snap_base = resolve_shop_commission_rule(conn, shop_id=s["shop_id"])
                appt_st = "CONFIRMED" if b["service_mode"] in ("home", "in_workshop") else ""
                cur = conn.execute(
                    """
                    UPDATE bookings
                    SET assigned_shop_id = ?, assigned_mechanic_name = ?, accepted_at = ?,
                        appointment_status = ?, commission_rate_snapshot = ?, commission_base_snapshot = ?,
                        repair_status = 'ACCEPTED', status = 'ACCEPTED', updated_at = ?
                    WHERE id = ? AND assigned_shop_id IS NULL AND status IN ('REQUESTED', 'SEARCHING_WORKSHOP')
                    """,
                    (s["shop_id"], mech_name or shop["owner_name"], t, appt_st, snap_rate, snap_base, t, b["id"]),
                )
                if cur.rowcount != 1:
                    return self.send_json({"error": "Another workshop has already accepted this booking, or it is no longer open."}, HTTPStatus.CONFLICT)

                record_status_change(conn, b["id"], b["status"], "ACCEPTED", s["user_id"], "workshop", shop["shop_name"], f"Accepted by {shop['shop_name']}")
                log_audit(conn, s["user_id"], "workshop", shop["shop_name"], "BOOKING_ACCEPTED", "booking", code, f"shop_id={s['shop_id']}")
                create_notification(
                    conn, user_id=b["user_id"], role="customer", booking_code=code, category="accepted",
                    title=f"Mechanic Coming — Accepted by {shop['shop_name']} ({code})",
                    message=f"{shop['shop_name']} accepted your {b['service_mode'].replace('_', ' ')} request. Your mechanic ({mech_name or shop['owner_name']}) is assigned and on the way!",
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        match_ws_rej = re.match(r"^/api/workshop/bookings/([^/]+)/reject$", path)
        if match_ws_rej:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_rej.group(1)).upper()
            reason = str(data.get("reason", "Workshop unavailable")).strip()[:200] or "Workshop unavailable"
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                shop = conn.execute("SELECT shop_name FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                sh_name = shop["shop_name"] if shop else s["username"]
                try:
                    rej_ids = json.loads(b["rejected_shop_ids_json"] or "[]")
                except Exception:
                    rej_ids = []
                if s["shop_id"] not in rej_ids:
                    rej_ids.append(s["shop_id"])
                t = now_iso()
                if b["assigned_shop_id"] == s["shop_id"]:
                    if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] == "COMPLETED":
                        return self.send_json({"error": "Cannot release a booking after repair has started or completed."}, HTTPStatus.BAD_REQUEST)
                    conn.execute(
                        "UPDATE bookings SET assigned_shop_id = NULL, preferred_shop_id = NULL, assigned_mechanic_name = '', rejected_shop_ids_json = ?, rejection_reason = ?, repair_status = 'NOT_STARTED', status = 'REJECTED', updated_at = ? WHERE id = ?",
                        (json.dumps(rej_ids), reason, t, b["id"]),
                    )
                    record_status_change(conn, b["id"], b["status"], "REJECTED", s["user_id"], "workshop", sh_name, f"Workshop rejected/released job: {reason}")
                    create_notification(
                        conn, user_id=b["user_id"], role="customer", booking_code=code, category="rejected",
                        title=f"Workshop Unavailable ({code})",
                        message=f"{sh_name} could not take your request ({reason}). Please choose another eligible workshop.",
                    )
                elif b["preferred_shop_id"] == s["shop_id"] and b["assigned_shop_id"] is None:
                    conn.execute(
                        "UPDATE bookings SET preferred_shop_id = NULL, rejected_shop_ids_json = ?, rejection_reason = ?, status = 'REJECTED', updated_at = ? WHERE id = ?",
                        (json.dumps(rej_ids), reason, t, b["id"]),
                    )
                    record_status_change(conn, b["id"], b["status"], "REJECTED", s["user_id"], "workshop", sh_name, f"Selected workshop rejected request: {reason}")
                    create_notification(
                        conn, user_id=b["user_id"], role="customer", booking_code=code, category="rejected",
                        title=f"{sh_name} Declined Request ({code})",
                        message=f"Reason: {reason}. You can select another available workshop right away.",
                    )
                else:
                    log_audit(conn, s["user_id"], "workshop", sh_name, "WORKSHOP_DECLINED_NEARBY", "booking", code, reason)
                return self.send_json({"ok": True, "booking_code": code, "reason": reason})

        # Workshop Propose Alternative Appointment (In-Home / In-Workshop)
        match_ws_propose = re.match(r"^/api/workshop/bookings/([^/]+)/propose-time$", path)
        if match_ws_propose:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_propose.group(1)).upper()
            p_date = str(data.get("proposed_date", "")).strip()[:20]
            p_slot = str(data.get("proposed_slot", "")).strip()[:60]
            p_note = str(data.get("proposal_note", "")).strip()[:240]
            if not p_slot and not p_date:
                return self.send_json({"error": "Please specify a proposed appointment date or time slot."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                if not shop or shop["is_suspended"]:
                    return self.send_json({"error": "Workshop is suspended or unavailable."}, HTTPStatus.FORBIDDEN)
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if b["service_mode"] == "roadside":
                    return self.send_json({"error": "SOS emergency requests require immediate acceptance or rejection, not rescheduling."}, HTTPStatus.BAD_REQUEST)
                if b["assigned_shop_id"] is not None and b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking is assigned to another workshop."}, HTTPStatus.FORBIDDEN)
                if b["repair_status"] in ("REPAIR_IN_PROGRESS", "REPAIR_COMPLETED") or b["status"] in TERMINAL_STATUSES:
                    return self.send_json({"error": "Cannot reschedule a booking that is already in repair or closed."}, HTTPStatus.BAD_REQUEST)
                ok_cap, cap_err = shop_meets_booking_capabilities(conn, shop, b)
                if not ok_cap:
                    return self.send_json({"error": cap_err}, HTTPStatus.FORBIDDEN)
                t = now_iso()
                conn.execute(
                    """
                    UPDATE bookings
                    SET assigned_shop_id = ?, proposed_date = ?, proposed_slot = ?, proposal_note = ?,
                        appointment_status = 'PROPOSED', status = 'APPOINTMENT_PROPOSED', updated_at = ?
                    WHERE id = ?
                    """,
                    (s["shop_id"], p_date, p_slot, p_note, t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "APPOINTMENT_PROPOSED", s["user_id"], "workshop", shop["shop_name"], f"Proposed appointment: {p_date} {p_slot}. {p_note}".strip())
                create_notification(
                    conn, user_id=b["user_id"], role="customer", booking_code=code, category="appointment",
                    title=f"Alternative Time Proposed ({code})",
                    message=f"{shop['shop_name']} proposed {p_date} {p_slot}. {p_note}".strip(),
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # Workshop Vehicle Handover Intake & Return Condition (In-Workshop Services)
        match_ws_ho = re.match(r"^/api/workshop/bookings/([^/]+)/handover$", path)
        if match_ws_ho:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_ho.group(1)).upper()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                existing_ho = conn.execute("SELECT * FROM vehicle_handovers WHERE booking_id = ?", (b["id"],)).fetchone()
                t = now_iso()
                odo = existing_ho["odometer_km"] if existing_ho else b["odometer_km"]
                if data.get("odometer_km") not in (None, ""):
                    try:
                        odo = parse_bdt_amount(data.get("odometer_km"), "Odometer (km)", max_val=2_000_000)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                ret_odo = existing_ho["return_odometer_km"] if existing_ho else None
                if data.get("return_odometer_km") not in (None, ""):
                    try:
                        ret_odo = parse_bdt_amount(data.get("return_odometer_km"), "Return odometer (km)", max_val=2_000_000)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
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
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if existing_ho:
                    conn.execute(
                        """
                        UPDATE vehicle_handovers
                        SET odometer_km = ?, fuel_level = ?, existing_damage = ?, visible_condition = ?,
                            accessories_keys = ?, test_drive_authorized = ?, handover_photo_paths_json = ?,
                            return_odometer_km = ?, return_condition = ?, returned_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (odo, fuel, dmg, vis, acc, td_auth, json.dumps(ho_photos), ret_odo, ret_cond, returned_at, t, existing_ho["id"]),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO vehicle_handovers
                        (booking_id, shop_id, odometer_km, fuel_level, existing_damage, visible_condition,
                         accessories_keys, test_drive_authorized, handover_photo_paths_json,
                         return_odometer_km, return_condition, returned_at, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (b["id"], s["shop_id"], odo, fuel, dmg, vis, acc, td_auth, json.dumps(ho_photos), ret_odo, ret_cond, returned_at, t, t),
                    )
                log_audit(conn, s["user_id"], "workshop", s["username"], "VEHICLE_HANDOVER_RECORDED", "booking", code, f"odo={odo} fuel={fuel} returned={bool(returned_at)}")
                create_notification(
                    conn, user_id=b["user_id"], role="customer", booking_code=code, category="handover",
                    title=f"Vehicle Handover Recorded ({code})",
                    message="Workshop recorded your vehicle handover & condition details. Please review and acknowledge in Active Bookings.",
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # Workshop Reply to Verified Customer Review
        match_ws_rev_reply = re.match(r"^/api/workshop/reviews/([^/]+)/reply$", path)
        if match_ws_rev_reply:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_rev_reply.group(1)).upper()
            reply_txt = str(data.get("reply", "")).strip()[:500]
            if len(reply_txt) < 2:
                return self.send_json({"error": "Please enter a reply message (at least 2 characters)."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ? AND assigned_shop_id = ?", (code, s["shop_id"])).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["rating_score"] is None:
                    return self.send_json({"error": "Customer has not submitted a review for this booking yet."}, HTTPStatus.BAD_REQUEST)
                conn.execute("UPDATE bookings SET workshop_reply = ?, workshop_replied_at = ? WHERE id = ?", (reply_txt, now_iso(), b["id"]))
                _hot_cache_clear()
                create_notification(
                    conn, user_id=b["user_id"], role="customer", booking_code=code, category="review",
                    title=f"Workshop Replied to Your Review ({code})",
                    message=reply_txt[:200],
                )
                return self.send_json({"ok": True, "booking_code": code, "workshop_reply": reply_txt})

        # Workshop Confirm Initial Estimate (No Extra Charge)
        match_ws_conf = re.match(r"^/api/workshop/bookings/([^/]+)/confirm-estimate$", path)
        if match_ws_conf:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_conf.group(1)).upper()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["status"] in TERMINAL_STATUSES or b["payment_status"] == "PAID":
                    return self.send_json({"error": "Booking is already closed or paid."}, HTTPStatus.BAD_REQUEST)
                if b["quote_status"] == "PENDING_CUSTOMER":
                    return self.send_json({"error": "A revised quotation is currently awaiting customer consent."}, HTTPStatus.BAD_REQUEST)
                t = now_iso()
                conn.execute(
                    "UPDATE quotation_versions SET status = 'APPROVED', customer_consent_accepted = 1 WHERE booking_id = ? AND version_num = 1 AND status = 'ESTIMATE'",
                    (b["id"],),
                )
                conn.execute(
                    "UPDATE bookings SET quote_status = 'APPROVED', repair_status = 'QUOTE_APPROVED', status = 'IN_PROGRESS', updated_at = ? WHERE id = ?",
                    (t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "IN_PROGRESS", s["user_id"], "workshop", s["username"], "Workshop confirmed initial estimate with no extra charges")
                create_notification(
                    conn, user_id=b["user_id"], role="customer", booking_code=code, category="quote",
                    title=f"Bill Confirmed & Repair Starting ({code})",
                    message="Workshop inspected your vehicle and confirmed the upfront estimate is accurate. Work is starting now.",
                )
                log_audit(conn, s["user_id"], "workshop", s["username"], "ESTIMATE_CONFIRMED", "booking", code, "Confirmed initial estimate")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # Workshop Submit Structured Diagnosis Report
        match_ws_diag = re.match(r"^/api/workshop/bookings/([^/]+)/diagnosis$", path)
        if match_ws_diag:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_diag.group(1)).upper()
            outcome = str(data.get("outcome_type", "")).strip().upper()
            findings = str(data.get("findings", "")).strip()[:800]
            checks = str(data.get("checks_performed", "")).strip()[:800]
            rec_work = str(data.get("recommended_work", "")).strip()[:600]
            req_parts = str(data.get("required_parts", "")).strip()[:400]
            req_equip = str(data.get("required_equipment", "")).strip()[:300]
            next_step = str(data.get("next_diagnostic_step", "")).strip()[:500]

            if outcome not in VALID_DIAGNOSIS_OUTCOMES:
                return self.send_json({"error": f"Invalid diagnosis outcome. Must be one of: {', '.join(sorted(VALID_DIAGNOSIS_OUTCOMES))}."}, HTTPStatus.BAD_REQUEST)
            if len(findings) < 5 or len(checks) < 5:
                return self.send_json({"error": "Inspection findings and checks performed are required (at least 5 characters each)."}, HTTPStatus.BAD_REQUEST)
            if outcome == "ROOT_CAUSE_NOT_IDENTIFIED":
                if len(next_step) < 5:
                    return self.send_json(
                        {"error": "When root cause is not identified, you must document the next recommended diagnostic step — never claim diagnosis is complete."},
                        HTTPStatus.BAD_REQUEST,
                    )
                if not rec_work:
                    rec_work = f"Root cause not yet confirmed; next step: {next_step}"
            elif len(rec_work) < 3:
                return self.send_json({"error": "Recommended work is required."}, HTTPStatus.BAD_REQUEST)

            try:
                est_cost = parse_bdt_amount(data.get("estimated_repair_cost", 0), "Estimated repair cost", max_val=5_000_000)
            except ValueError as e:
                return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["status"] in TERMINAL_STATUSES:
                    return self.send_json({"error": "Booking is already closed."}, HTTPStatus.BAD_REQUEST)

                saved_diag_photos = []
                raw_photos = data.get("photo_data_list") or []
                if data.get("photo_data"):
                    raw_photos = [data["photo_data"]] + (raw_photos if isinstance(raw_photos, list) else [])
                if isinstance(raw_photos, list):
                    for p_url in raw_photos[:4]:
                        if p_url:
                            try:
                                fp = save_photo_data_url(p_url, b["booking_code"], tag="diag")
                            except ValueError as e:
                                return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                            if fp:
                                saved_diag_photos.append(fp)
                                conn.execute(
                                    "INSERT INTO work_photos (booking_id, photo_type, file_path, uploaded_by_user_id, uploaded_by_role, caption, created_at) VALUES (?, 'BEFORE_SERVICE', ?, ?, 'workshop', 'Diagnosis inspection photo', ?)",
                                    (b["id"], fp, s["user_id"], now_iso()),
                                )
                                if not b["before_photo_path"]:
                                    conn.execute("UPDATE bookings SET before_photo_path = ? WHERE id = ?", (fp, b["id"]))

                t = now_iso()
                conn.execute(
                    """
                    INSERT INTO diagnosis_reports
                    (booking_id, shop_id, outcome_type, findings, checks_performed, recommended_work,
                     required_parts, estimated_repair_cost, required_equipment, next_diagnostic_step, photo_paths_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        b["id"],
                        s["shop_id"],
                        outcome,
                        findings,
                        checks,
                        rec_work,
                        req_parts,
                        est_cost,
                        req_equip,
                        next_step,
                        json.dumps(saved_diag_photos),
                        t,
                    ),
                )
                conn.execute(
                    "UPDATE bookings SET inspection_findings = ?, additional_problems = ?, repair_status = 'INSPECTION_IN_PROGRESS', status = 'IN_PROGRESS', updated_at = ? WHERE id = ?",
                    (findings, rec_work, t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "IN_PROGRESS", s["user_id"], "workshop", s["username"], f"Diagnosis report ({outcome}): {findings[:120]}")
                log_audit(conn, s["user_id"], "workshop", s["username"], "DIAGNOSIS_SUBMITTED", "booking", code, outcome)

                # Optionally create repair quotation right away if requested and root cause IS identified
                if data.get("create_quotation") and outcome != "ROOT_CAUSE_NOT_IDENTIFIED":
                    b_fresh = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                    try:
                        create_quotation_version(
                            conn,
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
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")}, HTTPStatus.CREATED)

        # Workshop Propose / Revise Structured Line-Item Quotation
        match_ws_quote = re.match(r"^/api/workshop/bookings/([^/]+)/quotations$", path)
        if match_ws_quote:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_quote.group(1)).upper()
            tamper_pre = reject_tampered_client_financials(data)
            if tamper_pre and "server-calculated" not in tamper_pre:
                return self.send_json({"error": tamper_pre}, HTTPStatus.BAD_REQUEST)

            reason = str(data.get("reason", "")).strip()
            if len(reason) < 4:
                return self.send_json({"error": "A clear explanation/reason for the quotation is mandatory (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["status"] in TERMINAL_STATUSES or b["repair_status"] == "REPAIR_COMPLETED" or b["payment_status"] in ("PAYMENT_VERIFICATION_PENDING", "PAID"):
                    return self.send_json({"error": "Cannot revise billing after repair is completed or payment is submitted."}, HTTPStatus.BAD_REQUEST)

                try:
                    _, q_totals, _ = create_quotation_version(
                        conn,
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
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                tamper_post = reject_tampered_client_financials(data, computed_total=q_totals["total"])
                if tamper_post:
                    conn.rollback()
                    return self.send_json({"error": tamper_post}, HTTPStatus.BAD_REQUEST)

                create_notification(
                    conn, user_id=b["user_id"], role="customer", booking_code=code, category="quote",
                    title=f"Revised Quotation Awaiting Approval ({code})",
                    message=f"Updated total: ৳{q_totals['total']}. Reason: {reason[:160]}",
                )

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # Workshop Request Second Visit / Additional Transportation
        match_ws_sv = re.match(r"^/api/workshop/bookings/([^/]+)/second-visit$", path)
        if match_ws_sv:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_sv.group(1)).upper()
            reason_cat = str(data.get("reason_category", "UNAVAILABLE_PARTS")).strip().upper()
            fault_party = str(data.get("fault_party", "GENUINE_PARTS_OR_EQUIPMENT")).strip().upper()
            return_slot = str(data.get("expected_return_slot", "")).strip()[:80]
            explanation = str(data.get("explanation", "")).strip()[:600]

            if reason_cat not in VALID_SECOND_VISIT_REASONS:
                return self.send_json({"error": "Invalid second-visit reason category."}, HTTPStatus.BAD_REQUEST)
            if not return_slot or len(explanation) < 5:
                return self.send_json({"error": "Expected return time/ETA and clear explanation are mandatory."}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["status"] in TERMINAL_STATUSES or b["repair_status"] == "REPAIR_COMPLETED":
                    return self.send_json({"error": "Booking is already completed or closed."}, HTTPStatus.BAD_REQUEST)

                # Enforce NO duplicate diagnosis fee on second visit!
                if "diagnosis_fee" in data and data.get("diagnosis_fee") not in (None, ""):
                    try:
                        sent_df = parse_bdt_amount(data.get("diagnosis_fee"), "Diagnosis fee")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    if sent_df > int(b["diagnosis_fee"] or 0):
                        return self.send_json({"error": "Duplicate or increased diagnosis fee is prohibited on a second visit for the same booking."}, HTTPStatus.BAD_REQUEST)

                try:
                    req_transport = parse_bdt_amount(data.get("additional_transport_fee", 0), "Additional transport fee", max_val=100_000)
                    towing_fee = parse_bdt_amount(data.get("towing_transfer_fee", 0), "Towing/transfer fee", max_val=200_000)
                    add_labor = parse_bdt_amount(data.get("additional_labor", b["labor_cost"]), "Repair labour charge", max_val=2_000_000)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                # Enforce Responsibility Rule: Workshop fault -> ৳0 additional transport fee!
                is_workshop_fault = (
                    fault_party in WORKSHOP_FAULT_PARTIES
                    or reason_cat in ("WORKSHOP_FORGOT_STANDARD_TOOLS", "OUTSIDE_DECLARED_CAPABILITY")
                )
                effective_transport = 0 if is_workshop_fault else (req_transport + towing_fee)

                raw_parts = data.get("part_items") or data.get("required_parts") or []
                part_items_list = raw_parts if isinstance(raw_parts, list) else []

                try:
                    _, q_totals, qv_id = create_quotation_version(
                        conn,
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
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                conn.execute("UPDATE additional_visit_requests SET status = 'SUPERSEDED' WHERE booking_id = ? AND status = 'PENDING_CUSTOMER'", (b["id"],))
                conn.execute(
                    """
                    INSERT INTO additional_visit_requests
                    (booking_id, shop_id, quotation_version_id, reason_category, fault_party, required_parts_json,
                     parts_total, additional_labor, additional_transport_fee, towing_transfer_fee,
                     expected_return_slot, explanation, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_CUSTOMER', ?)
                    """,
                    (
                        b["id"],
                        s["shop_id"],
                        qv_id,
                        reason_cat,
                        fault_party,
                        json.dumps(part_items_list, ensure_ascii=False),
                        q_totals["parts_cost"],
                        q_totals["labor_cost"],
                        0 if is_workshop_fault else req_transport,
                        0 if is_workshop_fault else towing_fee,
                        return_slot,
                        explanation,
                        now_iso(),
                    ),
                )
                log_audit(
                    conn,
                    s["user_id"],
                    "workshop",
                    s["username"],
                    "SECOND_VISIT_REQUESTED",
                    "booking",
                    code,
                    f"reason={reason_cat}, fault={fault_party}, transport=৳{effective_transport}",
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")}, HTTPStatus.CREATED)

        # Workshop Confirm Payment Received (Immediate PAID + COMPLETED — No Admin Approval Wait)
        match_ws_cash = re.match(r"^/api/workshop/bookings/([^/]+)/(?:record-cash|confirm-payment)$", path)
        if match_ws_cash:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_cash.group(1)).upper()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["repair_status"] not in ("REPAIR_COMPLETED", "CLOSED_WITHOUT_REPAIR"):
                    return self.send_json({"error": "Repair completion OTP must be verified before confirming payment."}, HTTPStatus.BAD_REQUEST)
                if b["payment_status"] == "PAID":
                    return self.send_json({"booking": serialize_booking(conn, b, viewer_role="workshop")})

                totals = compute_booking_approved_totals(b)
                t = now_iso()
                pending_p = conn.execute(
                    "SELECT * FROM payments WHERE booking_id = ? AND status = 'PAYMENT_VERIFICATION_PENDING' ORDER BY id DESC LIMIT 1",
                    (b["id"],),
                ).fetchone()

                if pending_p:
                    eff_method = pending_p["payment_method"] or b["payment_method"] or "Cash"
                    conn.execute(
                        "UPDATE payments SET status = 'PAID', verification_note = 'Payment confirmed directly by Workshop', verified_at = ? WHERE id = ?",
                        (t, pending_p["id"]),
                    )
                else:
                    req_method = str(data.get("payment_method", "")).strip()
                    eff_method = req_method if req_method in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer") else (b["payment_method"] or "Cash")
                    conn.execute(
                        """
                        INSERT INTO payments (booking_id, invoice_number, payment_method, transaction_ref, amount, status, submitted_by_user_id, verification_note, verified_at, created_at)
                        VALUES (?, ?, ?, 'WORKSHOP_CONFIRMED', ?, 'PAID', ?, 'Payment confirmed directly by Workshop', ?, ?)
                        """,
                        (b["id"], b["invoice_number"] or f"INV-{b['booking_code']}", eff_method, totals["total"], s["user_id"], t, t),
                    )

                final_st = "CLOSED_WITHOUT_REPAIR" if b["repair_status"] == "CLOSED_WITHOUT_REPAIR" else "COMPLETED"
                upd_cur = conn.execute(
                    "UPDATE bookings SET workshop_cash_received = 1, payment_method = ?, payment_status = 'PAID', status = ?, updated_at = ? WHERE id = ? AND payment_status != 'PAID'",
                    (eff_method, final_st, t, b["id"]),
                )
                if upd_cur.rowcount != 1:
                    row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                    return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})
                upsert_workshop_settlement(conn, b, totals["total"])
                notify_payment_disbursed(conn, b, totals["total"], eff_method)
                if "old_parts_returned" in data:
                    conn.execute("UPDATE bookings SET old_parts_returned = ? WHERE id = ?", (1 if data["old_parts_returned"] else 0, b["id"]))
                record_status_change(
                    conn,
                    b["id"],
                    b["status"],
                    final_st,
                    s["user_id"],
                    "workshop",
                    s["username"],
                    f"Workshop confirmed ৳{totals['total']} ({eff_method}) payment received; order completed immediately",
                )
                log_audit(conn, s["user_id"], "workshop", s["username"], "WORKSHOP_PAYMENT_CONFIRMED", "booking", code, f"৳{totals['total']} via {eff_method}")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                send_payment_receipt_email(conn, row, totals["total"], eff_method)
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # ── Ultra-Simple 3-Button Workshop Actions (Decline, 1-Field Quick Bill, 1-Tap OTP + Paid) ──
        match_ws_decline = re.match(r"^/api/workshop/bookings/([^/]+)/decline$", path)
        if match_ws_decline:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_decline.group(1)).upper()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] is not None:
                    return self.send_json({"error": "Booking is no longer open to decline."}, HTTPStatus.BAD_REQUEST)
                try:
                    rej_ids = json.loads(b["rejected_shop_ids_json"] or "[]")
                except Exception:
                    rej_ids = []
                if int(s["shop_id"]) not in rej_ids:
                    rej_ids.append(int(s["shop_id"]))
                t = now_iso()
                pref_next = None if b["preferred_shop_id"] == s["shop_id"] else b["preferred_shop_id"]
                conn.execute(
                    "UPDATE bookings SET preferred_shop_id = ?, rejected_shop_ids_json = ?, updated_at = ? WHERE id = ?",
                    (pref_next, json.dumps(rej_ids), t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], b["status"], s["user_id"], "workshop", s["username"], "Chosen workshop was busy and released request to marketplace")
                return self.send_json({"ok": True, "booking_code": code})

        match_ws_qbill = re.match(r"^/api/workshop/bookings/([^/]+)/quick-bill$", path)
        if match_ws_qbill:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_qbill.group(1)).upper()
            try:
                total_amt = parse_bdt_amount(data.get("total_amount", 0), "Total bill amount", max_val=2_000_000, allow_zero=False)
            except ValueError as e:
                return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            note = str(data.get("note", "")).strip()[:240] or "Workshop final repair & parts quote"
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["status"] in TERMINAL_STATUSES:
                    return self.send_json({"error": "Cannot send bill for a closed booking."}, HTTPStatus.BAD_REQUEST)
                v_fee = int(b["visit_fee"] or 0)
                d_fee = int(b["diagnosis_fee"] or 0)
                labor_part = max(0, total_amt - v_fee - d_fee)
                items = [{"item_type": "labor", "description": note, "quantity": 1, "unit_price": labor_part, "amount": labor_part}]
                next_ver, q_totals, _ = create_quotation_version(
                    conn, b, s["user_id"], "workshop", s["username"],
                    parts_cost=0, labor_cost=labor_part, inspection_charge=0, other_charges=0,
                    additional_visit_fee=int(b["additional_visit_fee"] or 0),
                    reason=note, items=items,
                )
                t = now_iso()
                conn.execute(
                    "UPDATE bookings SET repair_status = 'QUOTE_PENDING', status = 'AWAITING_CUSTOMER_APPROVAL', quote_status = 'PENDING_CUSTOMER', updated_at = ? WHERE id = ?",
                    (t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "AWAITING_CUSTOMER_APPROVAL", s["user_id"], "workshop", s["username"], f"Quick bill V{next_ver} sent: ৳{q_totals['total']} ({note})")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        match_ws_qfinish = re.match(r"^/api/workshop/bookings/([^/]+)/quick-finish$", path)
        if match_ws_qfinish:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_qfinish.group(1)).upper()
            otp_digits = validate_otp_digits(data.get("otp_code", ""))
            if not otp_digits:
                return self.send_json({"error": "Please enter the customer's 4-digit completion OTP."}, HTTPStatus.BAD_REQUEST)
            pm = str(data.get("payment_method", "Cash")).strip()
            if pm not in ("Cash", "bKash_Manual", "Nagad_Manual", "Bank_Transfer"):
                pm = "Cash"
            notes = str(data.get("completion_notes", "")).strip()[:300] or "Repair completed and payment confirmed via Workshop Quick Mode."
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["status"] in TERMINAL_STATUSES and b["payment_status"] == "PAID":
                    return self.send_json({"booking": serialize_booking(conn, b, viewer_role="workshop")})
                if int(b["otp_attempts"] or 0) >= 8:
                    return self.send_json({"error": "Too many wrong OTP attempts. Please contact MECH Admin."}, HTTPStatus.TOO_MANY_REQUESTS)
                if not hmac.compare_digest(otp_digits, str(b["completion_code"] or "")):
                    conn.execute("UPDATE bookings SET otp_attempts = otp_attempts + 1 WHERE id = ?", (b["id"],))
                    return self.send_json({"error": "Incorrect 4-digit OTP. Ask the customer for their exact 4-digit MECH OTP."}, HTTPStatus.BAD_REQUEST)

                # Optional after-photo (never blocks low-end workshop phones!)
                after_path = b["after_photo_path"] or ""
                if data.get("after_photo_data"):
                    try:
                        after_path = save_photo_data_url(data["after_photo_data"], b["booking_code"], tag="after")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                totals = compute_booking_approved_totals(b)
                t = now_iso()
                w_days = int(b["warranty_days"] or 3)
                w_exp = (dhaka_now() + timedelta(days=w_days)).strftime("%Y-%m-%d")
                qf_cur = conn.execute(
                    """
                    UPDATE bookings
                    SET otp_verified = 1, otp_used = 1, completion_code = '', after_photo_path = ?, completion_notes = ?,
                        completed_repair_at = ?, repair_status = 'REPAIR_COMPLETED',
                        workshop_cash_received = 1, payment_method = ?, payment_status = 'PAID',
                        status = 'COMPLETED', warranty_expires_at = ?, updated_at = ?
                    WHERE id = ? AND NOT (status = 'COMPLETED' AND payment_status = 'PAID')
                    """,
                    (after_path, notes, t, pm, w_exp, t, b["id"]),
                )
                if qf_cur.rowcount != 1:
                    row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                    return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})
                conn.execute(
                    """
                    INSERT INTO payments (booking_id, invoice_number, payment_method, transaction_ref, amount, status, submitted_by_user_id, verification_note, verified_at, created_at)
                    VALUES (?, ?, ?, 'WORKSHOP_QUICK_FINISH', ?, 'PAID', ?, 'OTP verified & payment confirmed in 1 step', ?, ?)
                    """,
                    (b["id"], b["invoice_number"] or f"INV-{b['booking_code']}", pm, totals["total"], s["user_id"], t, t),
                )
                upsert_workshop_settlement(conn, b, totals["total"])
                notify_payment_disbursed(conn, b, totals["total"], pm)
                if "old_parts_returned" in data:
                    conn.execute("UPDATE bookings SET old_parts_returned = ? WHERE id = ?", (1 if data["old_parts_returned"] else 0, b["id"]))
                record_status_change(conn, b["id"], b["status"], "COMPLETED", s["user_id"], "workshop", s["username"], f"OTP verified & ৳{totals['total']} ({pm}) confirmed in Quick Mode")
                log_audit(conn, s["user_id"], "workshop", s["username"], "WORKSHOP_QUICK_FINISH", "booking", code, f"OTP OK + ৳{totals['total']} ({pm})")
                _hot_cache_clear()
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                send_payment_receipt_email(conn, row, totals["total"], pm)
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # ── In-Job Customer <-> Workshop Chat ─────────────────────────────────
        match_msg_post = re.match(r"^/api/bookings/([^/]+)/messages$", path)
        if match_msg_post:
            code = urllib.parse.unquote(match_msg_post.group(1)).upper()
            msg_text = str(data.get("message", "")).strip()[:500]
            t_sec = str(data.get("tracking_secret", "")).strip()
            if len(msg_text) < 1:
                return self.send_json({"error": "Message cannot be empty."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                sender_role = ""
                sender_name = b["customer_name"]
                if sess and sess["role"] == "workshop" and b["assigned_shop_id"] == sess.get("shop_id"):
                    sender_role = "workshop"
                    sh = conn.execute("SELECT shop_name FROM partner_shops WHERE id = ?", (sess["shop_id"],)).fetchone()
                    sender_name = sh["shop_name"] if sh else sess["username"]
                elif sess and sess["role"] == "admin":
                    sender_role = "admin"
                    sender_name = "MECH Support"
                elif is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    sender_role = "customer"
                    sender_name = b["customer_name"]
                else:
                    return self.send_json({"error": "Not authorised to send message on this booking."}, HTTPStatus.FORBIDDEN)
                t = now_iso()
                cur = conn.execute(
                    "INSERT INTO booking_messages (booking_id, sender_role, sender_name, message, created_at) VALUES (?, ?, ?, ?, ?)",
                    (b["id"], sender_role, sender_name, msg_text, t),
                )
                if sender_role == "customer" and b["assigned_shop_id"]:
                    create_notification(conn, role="workshop", shop_id=b["assigned_shop_id"], booking_code=code, category="chat", title=f"Message from {sender_name} ({code})", message=msg_text[:140])
                elif sender_role in ("workshop", "admin"):
                    create_notification(conn, user_id=b["user_id"], role="customer", booking_code=code, category="chat", title=f"Message from {sender_name} ({code})", message=msg_text[:140])
                return self.send_json({"message": dict(conn.execute("SELECT * FROM booking_messages WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

        # ── Workshop Operational & Pricing Self-Management Routes ─────────────
        if path == "/api/workshop/snooze":
            s = self._require_role({"workshop"})
            if not s:
                return
            mins = int(data.get("minutes") or 0)
            with get_conn() as conn:
                if mins <= 0:
                    conn.execute("UPDATE partner_shops SET snooze_until = '', is_available = 1 WHERE id = ?", (s["shop_id"],))
                    _hot_cache_clear()
                    return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone())})
                mins = min(480, mins)
                su = (dhaka_now() + timedelta(minutes=mins)).isoformat(timespec="seconds")
                conn.execute("UPDATE partner_shops SET snooze_until = ? WHERE id = ?", (su, s["shop_id"]))
                _hot_cache_clear()
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone())})

        if path == "/api/workshop/password":
            s = self._require_role({"workshop"})
            if not s:
                return
            cur_pw = str(data.get("current_password", "")).strip()
            new_pw_raw = data.get("new_password")
            pw_err = validate_password_policy(new_pw_raw, "New password")
            if pw_err:
                return self.send_json({"error": pw_err}, HTTPStatus.BAD_REQUEST)
            new_pw = str(new_pw_raw).strip()
            with get_conn() as conn:
                u = conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone()
                if not u or not verify_password(cur_pw, u["password_hash"]):
                    return self.send_json({"error": "Current password is incorrect."}, HTTPStatus.BAD_REQUEST)
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_pw), u["id"]))
                conn.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?", (u["id"], s.get("token", "")))
                _cache_session_del(user_id=u["id"])
                log_audit(conn, u["id"], "workshop", u["username"], "WORKSHOP_PASSWORD_CHANGED", "user", u["id"], "Self-service password update")
                return self.send_json({"ok": True})

        if path == "/api/workshop/problem-prices":
            s = self._require_role({"workshop"})
            if not s:
                return
            raw_prices = data.get("problem_prices")
            if not isinstance(raw_prices, dict):
                return self.send_json({"error": "problem_prices object is required."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                sh = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                if not sh or not sh["allow_custom_pricing"]:
                    return self.send_json({"error": "Admin has not granted Custom Problem Pricing permission to your workshop yet."}, HTTPStatus.FORBIDDEN)
                clean_pp = {}
                for pid, val in list(raw_prices.items())[:100]:
                    if val not in (None, ""):
                        try:
                            clean_pp[str(pid)[:60]] = parse_bdt_amount(val, f"Price ({pid})", max_val=500_000)
                        except ValueError as e:
                            return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                try:
                    cp = json.loads(sh["custom_pricing_json"] or "{}")
                    if not isinstance(cp, dict):
                        cp = {}
                except Exception:
                    cp = {}
                cp["problem_prices"] = clean_pp
                conn.execute("UPDATE partner_shops SET custom_pricing_json = ? WHERE id = ?", (json.dumps(cp), sh["id"]))
                _hot_cache_clear()
                log_audit(conn, s["user_id"], "workshop", s["username"], "WORKSHOP_CUSTOM_PROBLEM_PRICES", "shop", sh["id"], f"count={len(clean_pp)}")
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sh["id"],)).fetchone())})

        match_ws_transfer = re.match(r"^/api/workshop/bookings/([^/]+)/transfer-to-bay$", path)
        if match_ws_transfer:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_transfer.group(1)).upper()
            note = str(data.get("reason", "")).strip()[:250] or "Requires heavy garage bay / hydraulic lift"
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ? AND assigned_shop_id = ?", (code, s["shop_id"])).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                conn.execute(
                    "UPDATE bookings SET transferred_to_workshop = 1, service_mode = 'in_workshop', repair_status = 'VEHICLE_AT_WORKSHOP', updated_at = ? WHERE id = ?",
                    (now_iso(), b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], b["status"], s["user_id"], "workshop", s["username"], f"Transferred to Workshop Bay: {note}")
                create_notification(conn, user_id=b["user_id"], role="customer", booking_code=code, category="booking", title=f"Transferred to Workshop Bay ({code})", message=note)
                return self.send_json({"booking": serialize_booking(conn, conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone(), viewer_role="workshop")})

        match_ws_rep_cust = re.match(r"^/api/workshop/bookings/([^/]+)/report-customer$", path)
        if match_ws_rep_cust:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_rep_cust.group(1)).upper()
            flag = str(data.get("issue_type", "NO_SHOW")).strip().upper()[:40]
            note = str(data.get("note", "")).strip()[:300]
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ? AND assigned_shop_id = ?", (code, s["shop_id"])).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                conn.execute("UPDATE bookings SET customer_issue_flag = ?, updated_at = ? WHERE id = ?", (flag, now_iso(), b["id"]))
                create_notification(conn, role="admin", booking_code=code, category="alert", title=f"Workshop Flagged Customer ({flag} · {code})", message=f"{b['customer_name']} ({b['customer_phone']}): {note or flag}")
                log_audit(conn, s["user_id"], "workshop", s["username"], "CUSTOMER_FLAGGED", "booking", code, f"{flag}: {note}")
                return self.send_json({"booking": serialize_booking(conn, conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone(), viewer_role="workshop")})

        # ── Admin POST endpoints ─────────────────────────────────────────────
        if path.startswith("/api/admin/") or path in ("/api/shops", "/api/ads"):
            s = self._require_role({"admin"}, hide_as_not_found=True)
            if not s:
                return

            if path == "/api/shops":
                shop_name = str(data.get("shop_name", "")).strip()[:120]
                owner_name, on_err = validate_person_name(data.get("owner_name", ""), "Owner name")
                if on_err:
                    return self.send_json({"error": on_err}, HTTPStatus.BAD_REQUEST)
                norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
                if ph_err:
                    return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
                zone = str(data.get("zone", "")).strip().lower()
                address = str(data.get("address", "")).strip()[:250]
                username = str(data.get("username", "")).strip().lower()
                password = str(data.get("password", "")).strip()
                raw_caps = data.get("capabilities")
                caps = [c for c in raw_caps if c in ALL_WORKSHOP_CAPABILITIES] if isinstance(raw_caps, list) and raw_caps else list(ALL_WORKSHOP_CAPABILITIES)

                if len(shop_name) < 2 or zone not in VALID_ZONES or len(address) < 4:
                    return self.send_json({"error": "Valid workshop name, operating zone, and address are required."}, HTTPStatus.BAD_REQUEST)
                z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
                lat = float(data["lat"]) if data.get("lat") not in (None, "") else z_lat
                lng = float(data["lng"]) if data.get("lng") not in (None, "") else z_lng

                with get_conn() as conn:
                    if not username:
                        username = f"shop{(conn.execute('SELECT MAX(id) FROM partner_shops').fetchone()[0] or 0) + 1}"
                    if len(password) < 8 or len(password) > 128:
                        return self.send_json({"error": "Workshop password must be between 8 and 128 characters."}, HTTPStatus.BAD_REQUEST)
                    if conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (username,)).fetchone():
                        return self.send_json({"error": "Workshop login username is already taken."}, HTTPStatus.CONFLICT)
                    t = now_iso()
                    cur = conn.execute(
                        """
                        INSERT INTO partner_shops
                        (shop_name, owner_name, phone, zone, address, supports_car, supports_bike,
                         supports_sos, supports_home, supports_in_workshop, capabilities_json,
                         is_available, is_online, is_suspended, verification_status, payout_account, lat, lng, username, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 'UNVERIFIED', ?, ?, ?, ?, ?)
                        """,
                        (
                            shop_name,
                            owner_name,
                            norm_phone,
                            zone,
                            address,
                            1 if data.get("supports_car", True) else 0,
                            1 if data.get("supports_bike", True) else 0,
                            1 if data.get("supports_sos", True) else 0,
                            1 if data.get("supports_home", True) else 0,
                            1 if data.get("supports_in_workshop", True) else 0,
                            json.dumps(caps),
                            str(data.get("payout_account", "bKash / Bank")).strip()[:80],
                            lat,
                            lng,
                            username,
                            t,
                        ),
                    )
                    sid = cur.lastrowid
                    conn.execute(
                        "INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at) VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)",
                        (owner_name, norm_phone, username, hash_password(password), sid, t),
                    )
                    _hot_cache_clear()
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "SHOP_CREATED", "partner_shop", sid, f"{shop_name} (UNVERIFIED)")
                    return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone())}, HTTPStatus.CREATED)

            if path == "/api/ads":
                badge = str(data.get("badge", "NOTICE")).strip()[:40] or "NOTICE"
                title = str(data.get("title", "")).strip()[:160]
                subtitle = str(data.get("subtitle", "")).strip()[:300]
                if not title or not subtitle:
                    return self.send_json({"error": "Title and subtitle are required."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    cur = conn.execute(
                        "INSERT INTO ads (badge, title, subtitle, cta_text, target_filter, bg_style, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                        (badge, title, subtitle, str(data.get("cta_text", "Book Now")).strip()[:40], str(data.get("target_filter", "all"))[:30], str(data.get("bg_style", "slate"))[:20], now_iso()),
                    )
                    return self.send_json({"ad": dict(conn.execute("SELECT * FROM ads WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

            if path == "/api/admin/vouchers":
                code = str(data.get("code", "")).strip().upper()
                d_type = str(data.get("discount_type", "flat")).strip()
                try:
                    d_val = parse_bdt_amount(data.get("discount_value", 0), "Discount value", max_val=100 if d_type == "percent" else 100_000, allow_zero=False)
                    max_d = parse_bdt_amount(data.get("max_discount", 0), "Max discount", max_val=100_000)
                    u_lim = parse_bdt_amount(data.get("usage_limit", 0), "Usage limit", max_val=1_000_000)
                    p_lim = parse_bdt_amount(data.get("per_user_limit", 1), "Per-user limit", max_val=1000, allow_zero=False)
                    min_b = parse_bdt_amount(data.get("min_bill", 0), "Minimum bill", max_val=1_000_000)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                exp = str(data.get("expires_at", "")).strip()[:20]
                desc = str(data.get("description", "")).strip()[:200]
                if not code or not re.match(r"^[A-Z0-9_-]{3,24}$", code):
                    return self.send_json({"error": "Voucher code must be 3–24 uppercase letters/numbers."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    try:
                        cur = conn.execute(
                            "INSERT INTO vouchers (code, discount_type, discount_value, max_discount, usage_limit, per_user_limit, used_count, min_bill, expires_at, description, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 1, ?)",
                            (code, d_type if d_type in ("flat", "percent") else "flat", d_val, max_d, u_lim, p_lim, min_b, exp, desc, now_iso()),
                        )
                    except DBIntegrityError:
                        return self.send_json({"error": "Voucher code already exists."}, HTTPStatus.CONFLICT)
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "VOUCHER_CREATED", "voucher", code, desc)
                    return self.send_json({"voucher": dict(conn.execute("SELECT * FROM vouchers WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

            if path == "/api/admin/catalog":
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
                    return self.send_json({"error": "Valid vehicle type (car/bike) and problem title are required."}, HTTPStatus.BAD_REQUEST)
                if not raw_sid:
                    raw_sid = f"{veh}-{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:24]}"
                try:
                    price = parse_bdt_amount(data.get("price", 0), "Estimated price", max_val=500_000)
                    w_days = parse_bdt_amount(data.get("warranty_days", 3), "Warranty days", max_val=365)
                    d_ord = parse_bdt_amount(data.get("display_order", 100), "Display order", max_val=10_000)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                img_path = ""
                if data.get("image_data"):
                    try:
                        img_path = save_photo_data_url(data["image_data"], f"svc_{raw_sid}", tag="cat")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                with get_conn() as conn:
                    existing_sc = conn.execute("SELECT image_path FROM service_catalog WHERE id = ?", (raw_sid,)).fetchone()
                    final_img = img_path or (existing_sc["image_path"] if existing_sc else "")
                    conn.execute(
                        """
                        INSERT INTO service_catalog
                        (id, vehicle, category_label, title, title_bn, description, description_bn, price, featured, tag, accent, icon, image_path, required_capability, display_order, warranty_days, photos_required, is_active)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '#CC5828', ?, ?, ?, ?, ?, 1, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            vehicle = excluded.vehicle,
                            category_label = excluded.category_label,
                            title = excluded.title,
                            title_bn = excluded.title_bn,
                            description = excluded.description,
                            description_bn = excluded.description_bn,
                            price = excluded.price,
                            featured = excluded.featured,
                            tag = excluded.tag,
                            image_path = excluded.image_path,
                            required_capability = excluded.required_capability,
                            display_order = excluded.display_order,
                            warranty_days = excluded.warranty_days,
                            is_active = excluded.is_active
                        """,
                        (
                            raw_sid,
                            veh,
                            "Motorcycle Service" if veh == "bike" else "Car Service",
                            title,
                            title_bn,
                            desc,
                            desc_bn,
                            price,
                            1 if data.get("featured") else 0,
                            str(data.get("tag", "Service"))[:30],
                            str(data.get("icon", "wrench"))[:24],
                            final_img,
                            req_cap,
                            d_ord,
                            w_days,
                            1 if data.get("is_active", True) else 0,
                        ),
                    )
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "CATALOG_UPSERT", "service", raw_sid, f"price=৳{price}, cap={req_cap}")
                    _hot_cache_clear()
                    return self.send_json({"service": dict(conn.execute("SELECT * FROM service_catalog WHERE id = ?", (raw_sid,)).fetchone())})

            match_adm_corr = re.match(r"^/api/admin/bookings/([^/]+)/bill-correction$", path)
            if match_adm_corr:
                code = urllib.parse.unquote(match_adm_corr.group(1)).upper()
                reason = str(data.get("reason", "")).strip()
                if len(reason) < 4:
                    return self.send_json({"error": "Audit reason is mandatory for Admin bill corrections."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                    if not b:
                        return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                    try:
                        create_quotation_version(
                            conn,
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
                            conn.execute("UPDATE bookings SET platform_commission = ? WHERE id = ?", (comm_val, b["id"]))
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                    return self.send_json({"booking": serialize_booking(conn, row, viewer_role="admin")})

            match_reset_otp = re.match(r"^/api/admin/bookings/([^/]+)/reset-otp$", path)
            if match_reset_otp:
                code = urllib.parse.unquote(match_reset_otp.group(1)).upper()
                new_otp = f"{random.randint(1000, 9999)}"
                with get_conn() as conn:
                    b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                    if not b:
                        return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                    if b["repair_status"] == "REPAIR_COMPLETED":
                        return self.send_json({"error": "Repair is already completed; cannot re-enable completion OTP."}, HTTPStatus.BAD_REQUEST)
                    conn.execute("UPDATE bookings SET completion_code = ?, otp_attempts = 0, otp_used = 0, updated_at = ? WHERE id = ?", (new_otp, now_iso(), b["id"]))
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "OTP_RESET", "booking", code, "Reset locked OTP attempts")
                    return self.send_json({"ok": True})

            if path == "/api/admin/refunds":
                payment_id = data.get("payment_id")
                booking_code = str(data.get("booking_code", "")).strip().upper()
                reason = str(data.get("reason", "")).strip()[:300]
                try:
                    amount = parse_bdt_amount(data.get("amount", 0), "Refund amount", max_val=5_000_000, allow_zero=False)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if not booking_code or len(reason) < 4:
                    return self.send_json({"error": "Booking code, valid refund amount, and reason are required."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (booking_code,)).fetchone()
                    if not b:
                        return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                    cur = conn.execute(
                        "INSERT INTO refunds (payment_id, booking_id, amount, reason, status, processed_by_admin_id, created_at) VALUES (?, ?, ?, ?, 'REFUND_PENDING', ?, ?)",
                        (payment_id, b["id"], amount, reason, s.get("user_id"), now_iso()),
                    )
                    conn.execute("UPDATE bookings SET payment_status = 'REFUND_PENDING', status = 'REFUND_PENDING', updated_at = ? WHERE id = ?", (now_iso(), b["id"]))
                    record_status_change(conn, b["id"], b["status"], "REFUND_PENDING", s.get("user_id"), "admin", s["username"], f"Refund initiated: ৳{amount} ({reason})")
                    return self.send_json({"refund": dict(conn.execute("SELECT * FROM refunds WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

            if path == "/api/admin/settings/test-email":
                to_addr, em_err = validate_email_addr(data.get("email", ""))
                if em_err or not to_addr:
                    return self.send_json({"error": em_err or "Please enter a valid recipient email address."}, HTTPStatus.BAD_REQUEST)
                ok, info = _send_email_sync(
                    to_addr,
                    "MECH Email System Test — Connected!",
                    "Your MECH Bangladesh zero-cost email receipt & OTP system is working properly.",
                    "<div style='font-family:Arial,sans-serif;padding:20px;'><h2 style='color:#181e24;'>MECH Email Connected!</h2><p>Automated payment receipts and 6-digit Email OTPs are active.</p></div>",
                )
                if not ok:
                    return self.send_json({"error": info}, HTTPStatus.BAD_REQUEST)
                return self.send_json({"ok": True, "message": f"Test email sent to {to_addr} ({info})."})

            # Admin Quick Intake: Log Direct WhatsApp / Phone Customer Booking into DB
            if path == "/api/admin/bookings/whatsapp":
                raw_cname = str(data.get("customer_name", "")).strip()
                raw_cphone = str(data.get("customer_phone", "")).strip()
                zone = str(data.get("zone", "bashundhara")).strip().lower()
                service_mode = str(data.get("service_mode", "home")).strip().lower()
                vehicle_type = str(data.get("vehicle_type", "car")).strip().lower()
                vehicle_model = str(data.get("vehicle_model", "")).strip()[:120]
                vehicle_plate = str(data.get("vehicle_plate", "")).strip()[:40]
                address_text = str(data.get("address_text", "")).strip()[:300]
                issue_category = str(data.get("issue_category", "")).strip()[:160] or "WhatsApp Mechanic Request"
                issue_notes = str(data.get("issue_notes", "")).strip()[:600]
                assigned_shop_id = data.get("assigned_shop_id")

                customer_name, name_err = validate_person_name(raw_cname, "Customer name")
                if name_err:
                    return self.send_json({"error": name_err}, HTTPStatus.BAD_REQUEST)
                customer_phone, ph_err = validate_bd_phone(raw_cphone)
                if ph_err:
                    return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
                if is_phone_blocked(conn, customer_phone):
                    return self.send_json({"error": "This mobile number is restricted by MECH Admin."}, HTTPStatus.FORBIDDEN)
                if len(address_text) < 4:
                    return self.send_json({"error": "Please enter customer address (at least 4 characters)."}, HTTPStatus.BAD_REQUEST)
                if zone not in VALID_ZONES:
                    zone = "bashundhara"
                if service_mode not in VALID_MODES:
                    service_mode = "home"
                if vehicle_type not in VALID_VEHICLES:
                    vehicle_type = "car"

                with get_conn() as conn:
                    uid = find_or_create_whatsapp_customer(conn, customer_name, customer_phone, zone=zone, address_text=address_text)
                    diag_pricing = get_diagnosis_pricing(conn, vehicle_type, service_mode, zone)
                    visit_fee = diag_pricing["visit_fee"]
                    diagnosis_fee = diag_pricing["diagnosis_fee"]
                    booking_code = generate_booking_code(conn)
                    invoice_number = f"INV-{booking_code}"
                    tracking_secret = secrets.token_hex(12)
                    completion_code = f"{random.randint(1000, 9999)}"
                    t = now_iso()
                    z_lat, z_lng = ZONE_COORDS.get(zone, (23.8191, 90.4368))
                    shop_id_int = int(assigned_shop_id) if assigned_shop_id not in (None, "", 0, "0") else None
                    init_status = "ACCEPTED" if shop_id_int else "SEARCHING_WORKSHOP"
                    init_repair = "ACCEPTED" if shop_id_int else "NOT_STARTED"

                    cur = conn.execute(
                        """
                        INSERT INTO bookings (
                            user_id, service_id, booking_type, booking_code, tracking_secret, completion_code, otp_used,
                            customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model, vehicle_plate,
                            issue_category, issue_notes, address_text, lat, lng, scheduled_slot,
                            current_quote_version, visit_fee, diagnosis_fee, additional_visit_fee,
                            service_issue_price, labor_cost, quote_note, quote_status, repair_status,
                            bill_condition_accepted, escalated_to_shop, payment_method, payment_status,
                            assigned_shop_id, accepted_at, invoice_number, warranty_days, status,
                            booking_source, whatsapp_phone, created_at, updated_at
                        ) VALUES (
                            ?, '', 'diagnosis', ?, ?, ?, 0,
                            ?, ?, ?, ?, ?, ?, ?,
                            ?, ?, ?, ?, ?, 'Within 45–60 Mins',
                            1, ?, ?, 0,
                            0, 0, 'Logged from WhatsApp chat by Admin', 'ESTIMATE', ?,
                            1, ?, 'Cash', 'PAYMENT_PENDING',
                            ?, ?, ?, 3, ?,
                            'WHATSAPP_ADMIN', ?, ?, ?
                        )
                        """,
                        (
                            uid, booking_code, tracking_secret, completion_code,
                            customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model, vehicle_plate,
                            issue_category, issue_notes, address_text, z_lat, z_lng,
                            visit_fee, diagnosis_fee, init_repair,
                            1 if service_mode == "in_workshop" else 0,
                            shop_id_int, t if shop_id_int else "", invoice_number, init_status,
                            customer_phone, t, t,
                        ),
                    )
                    b_id = cur.lastrowid
                    conn.execute(
                        "INSERT INTO booking_issues (booking_id, problem_id, problem_name_snapshot, problem_name_bn_snapshot, customer_description, estimated_price_snapshot, created_at) VALUES (?, 'whatsapp-admin', ?, '', ?, 0, ?)",
                        (b_id, issue_category, issue_notes, t),
                    )
                    conn.execute(
                        """
                        INSERT INTO quotation_versions
                        (booking_id, version_num, previous_total, visit_fee, diagnosis_fee, additional_visit_fee,
                         parts_cost, labor_cost, inspection_charge, other_charges, membership_discount, voucher_discount,
                         new_total, reason, status, created_by_user_id, created_by_role, created_by_name, created_at)
                        VALUES (?, 1, 0, ?, ?, 0, 0, 0, 0, 0, 0, 0, ?, 'WhatsApp Admin Intake', 'ESTIMATE', ?, 'admin', ?, ?)
                        """,
                        (b_id, visit_fee, diagnosis_fee, visit_fee + diagnosis_fee, s.get("user_id"), s["username"], t),
                    )
                    record_status_change(conn, b_id, "", init_status, s.get("user_id"), "admin", s["username"], "Logged from WhatsApp chat into customer account")
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "ADMIN_WHATSAPP_BOOKING", "booking", booking_code, f"Customer={customer_phone} LinkedUID={uid}")

                    wa_reply = (
                        f"Assalamu Alaikum {customer_name}! Your MECH booking is confirmed.\n"
                        f"Booking Code: {booking_code}\n"
                        f"Completion OTP (share only after repair is done): {completion_code}\n"
                        f"You can view your full service history anytime at MECH using your phone number {customer_phone}."
                    )
                    b_row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b_id,)).fetchone()
                    return self.send_json(
                        {
                            "booking": serialize_booking(conn, b_row, viewer_role="admin"),
                            "whatsapp_reply_url": build_whatsapp_url(customer_phone, wa_reply),
                        },
                        HTTPStatus.CREATED,
                    )

            # Admin: Record Workshop Commission Payment
            match_comm_pay = re.match(r"^/api/admin/workshops/(\d+)/commission-payment$", path)
            if match_comm_pay:
                shop_id = int(match_comm_pay.group(1))
                try:
                    amount = parse_bdt_amount(data.get("amount", 0), "Commission payment amount", max_val=5_000_000, allow_zero=False)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                pm = str(data.get("payment_method", "bKash")).strip()[:40] or "bKash"
                ref = str(data.get("reference", "")).strip()[:100]
                note = str(data.get("note", "")).strip()[:250]
                with get_conn() as conn:
                    sh = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                    if not sh:
                        return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                    t = now_iso()
                    cur = conn.execute(
                        "INSERT INTO workshop_commission_payments (shop_id, amount, payment_method, reference, note, recorded_by_admin_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (shop_id, amount, pm, ref, note, s.get("user_id"), t),
                    )
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "WORKSHOP_COMMISSION_PAID", "shop", shop_id, f"৳{amount} via {pm} ref={ref}")
                    return self.send_json({"payment": dict(conn.execute("SELECT * FROM workshop_commission_payments WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

            # Admin: Blocked Phone Blacklist (Anti-Prank / Non-Payment Shield)
            if path == "/api/admin/blocked-phones":
                norm_ph, ph_err = validate_bd_phone(data.get("phone", ""))
                if ph_err:
                    return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
                reason = str(data.get("reason", "Repeated no-show / prank booking")).strip()[:200]
                with get_conn() as conn:
                    conn.execute(
                        "INSERT INTO blocked_phones (phone, reason, blocked_by_admin_id, created_at) VALUES (?, ?, ?, ?) ON CONFLICT(phone) DO UPDATE SET reason = excluded.reason",
                        (norm_ph, reason, s.get("user_id"), now_iso()),
                    )
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "PHONE_BLOCKED", "blocked_phone", norm_ph, reason)
                    return self.send_json({"blocked_phones": [dict(r) for r in conn.execute("SELECT * FROM blocked_phones ORDER BY created_at DESC").fetchall()]}, HTTPStatus.CREATED)

            # Admin: Generate Zero-Cost 6-Digit One-Time Password Reset Code
            match_reset_code = re.match(r"^/api/admin/users/(\d+)/reset-code$", path)
            if match_reset_code:
                uid = int(match_reset_code.group(1))
                with get_conn() as conn:
                    u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                    if not u:
                        return self.send_json({"error": "User not found."}, HTTPStatus.NOT_FOUND)
                    norm_phone, ph_err = validate_bd_phone(u["phone"])
                    if ph_err:
                        return self.send_json({"error": "This user does not have a valid Bangladesh mobile number on file."}, HTTPStatus.BAD_REQUEST)
                    code_6 = f"{secrets.randbelow(900000) + 100000}"
                    t = now_iso()
                    exp = (dhaka_now() + timedelta(minutes=15)).isoformat(timespec="seconds")
                    conn.execute("UPDATE password_reset_codes SET used = 1 WHERE user_id = ? AND used = 0", (uid,))
                    conn.execute(
                        "INSERT INTO password_reset_codes (user_id, phone, code_hash, expires_at, used, issued_by_admin_id, created_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
                        (uid, norm_phone, hash_password(code_6), exp, s.get("user_id"), t),
                    )
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "PASSWORD_RESET_CODE_ISSUED", "user", uid, f"Issued 15-min reset code for {norm_phone}")
                    wa_msg = f"MECH Password Reset Code: {code_6}\nValid for 15 minutes. Open MECH Sign In -> Forgot Password, enter your phone ({norm_phone}) and this code to set a new password."
                    return self.send_json({
                        "user_id": uid,
                        "phone": norm_phone,
                        "reset_code": code_6,
                        "expires_at": exp,
                        "whatsapp_url": build_whatsapp_url(norm_phone, wa_msg),
                    }, HTTPStatus.CREATED)

        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)

    # ── PATCH / PUT ──────────────────────────────────────────────────────────

    def do_PUT(self):
        return self.do_PATCH()

    def do_PATCH(self):
        self._req_t0 = time.perf_counter()
        _hot_cache_clear()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not self._check_origin():
            return
        if not self._check_rate_limit("api_patch", 120, 60):
            return
        sess = self._get_session()
        if path.startswith("/api/technician"):
            return self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)
        if path.startswith("/api/admin/") and (not sess or sess["role"] != "admin"):
            return self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)
        if not sess:
            return self.send_json({"error": "Authentication required."}, HTTPStatus.UNAUTHORIZED)
        if not self._check_csrf_if_authenticated(sess):
            return

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
        if data is None or not isinstance(data, dict):
            return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

        # ── Customer Profile Update ──────────────────────────────────────────
        if path == "/api/customer/profile":
            s = self._require_role({"customer"})
            if not s:
                return
            name, name_err = validate_person_name(data.get("name", ""))
            if name_err:
                return self.send_json({"error": name_err}, HTTPStatus.BAD_REQUEST)
            norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
            if ph_err:
                return self.send_json({"error": ph_err}, HTTPStatus.BAD_REQUEST)
            email, em_err = validate_email_addr(data.get("email", ""))
            if em_err:
                return self.send_json({"error": em_err}, HTTPStatus.BAD_REQUEST)

            def_zone = str(data.get("default_zone", "bashundhara")).strip().lower()
            def_addr = str(data.get("default_address", "")).strip()[:250]
            def_land = str(data.get("default_landmark", "")).strip()[:150]
            saved_addrs = data.get("saved_addresses") if isinstance(data.get("saved_addresses"), list) else None

            with get_conn() as conn:
                u_cur = conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone()
                if not u_cur:
                    return self.send_json({"error": "Account not found."}, HTTPStatus.NOT_FOUND)
                if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ? AND id != ? AND email != ''", (email, s["user_id"])).fetchone():
                    return self.send_json({"error": "Email is already linked to another account."}, HTTPStatus.CONFLICT)

                cur_email = (u_cur["email"] or "").strip().lower()
                email_verified_val = int(u_cur["email_verified"] or 0)
                if email != cur_email:
                    if email:
                        raw_em_otp = re.sub(r"\s+", "", str(data.get("otp_code") or data.get("email_otp_code") or "").strip())
                        if not re.match(r"^\d{6}$", raw_em_otp):
                            return self.send_json({"error": "A 6-digit email verification OTP is required to change your email address."}, HTTPStatus.BAD_REQUEST)
                        ok_otp, otp_err = verify_and_consume_email_otp(conn, email, raw_em_otp, ("email_change", "verify"))
                        if not ok_otp:
                            return self.send_json({"error": otp_err}, HTTPStatus.BAD_REQUEST)
                        email_verified_val = 1
                    else:
                        email_verified_val = 0

                cur_phone = normalize_phone(u_cur["phone"] or "")
                phone_verified_val = int(u_cur["phone_verified"] or 0) if "phone_verified" in u_cur.keys() else 0
                if normalize_phone(norm_phone) != cur_phone:
                    phone_verified_val = 0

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
                    conn.execute(
                        "UPDATE users SET name = ?, phone = ?, phone_verified = ?, email = ?, email_verified = ?, default_zone = ?, default_address = ?, default_landmark = ?, saved_addresses_json = ? WHERE id = ?",
                        (name, norm_phone, phone_verified_val, email, email_verified_val, def_zone if def_zone in VALID_ZONES else "bashundhara", def_addr, def_land, json.dumps(clean_addrs), s["user_id"]),
                    )
                else:
                    conn.execute(
                        "UPDATE users SET name = ?, phone = ?, phone_verified = ?, email = ?, email_verified = ?, default_zone = ?, default_address = ?, default_landmark = ? WHERE id = ?",
                        (name, norm_phone, phone_verified_val, email, email_verified_val, def_zone if def_zone in VALID_ZONES else "bashundhara", def_addr, def_land, s["user_id"]),
                    )
                u = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone())
                return self.send_json({"user": u})

        match_veh_patch = re.match(r"^/api/customer/vehicles/(\d+)$", path)
        if match_veh_patch:
            s = self._require_role({"customer"})
            if not s:
                return
            vid = int(match_veh_patch.group(1))
            with get_conn() as conn:
                vp = conn.execute("SELECT * FROM vehicle_profiles WHERE id = ? AND user_id = ?", (vid, s["user_id"])).fetchone()
                if not vp:
                    return self.send_json({"error": "Vehicle not found."}, HTTPStatus.NOT_FOUND)
                updates = {}
                if "brand_model" in data and len(str(data["brand_model"]).strip()) >= 2:
                    updates["brand_model"] = str(data["brand_model"]).strip()[:100]
                if "plate_number" in data:
                    updates["plate_number"] = str(data["plate_number"] or "").strip()[:40]
                if "year" in data:
                    yr = str(data["year"] or "").strip()[:10]
                    if yr and not re.match(r"^(19|20)\d{2}$", yr):
                        return self.send_json({"error": "Vehicle year must be 4 digits."}, HTTPStatus.BAD_REQUEST)
                    updates["year"] = yr
                if "odometer_km" in data and data["odometer_km"] not in (None, ""):
                    try:
                        updates["odometer_km"] = parse_bdt_amount(data["odometer_km"], "Odometer", max_val=2_000_000)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "next_oil_km" in data and data["next_oil_km"] not in (None, ""):
                    try:
                        updates["next_oil_km"] = parse_bdt_amount(data["next_oil_km"], "Next oil change (km)", max_val=2_000_000)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "tax_token_expiry" in data:
                    updates["tax_token_expiry"] = str(data["tax_token_expiry"] or "").strip()[:20]
                if "fitness_expiry" in data:
                    updates["fitness_expiry"] = str(data["fitness_expiry"] or "").strip()[:20]
                if "notes" in data:
                    updates["notes"] = str(data["notes"] or "").strip()[:200]
                if "fuel_type" in data:
                    updates["fuel_type"] = str(data["fuel_type"] or "").strip()[:40]
                if "transmission" in data:
                    updates["transmission"] = str(data["transmission"] or "").strip()[:40]
                if "engine_cc" in data:
                    updates["engine_cc"] = str(data["engine_cc"] or "").strip()[:40]
                if data.get("photo_data"):
                    try:
                        updates["photo_path"] = save_photo_data_url(data["photo_data"], f"veh_{s['user_id']}_{vid}", tag="v")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "brand_model" in updates:
                    ms = lookup_best_vehicle_spec(updates["brand_model"], vehicle_type=vp["vehicle_type"])
                    if ms:
                        updates.setdefault("fuel_type", ms.get("fuel_type", ""))
                        updates.setdefault("transmission", ms.get("transmission", ""))
                        updates.setdefault("engine_cc", ms.get("engine_cc", ""))
                        updates["specs_json"] = json.dumps(ms)
                if updates:
                    set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                    conn.execute(f"UPDATE vehicle_profiles SET {set_sql} WHERE id = ? AND user_id = ?", list(updates.values()) + [vid, s["user_id"]])
                v_out = dict(conn.execute("SELECT * FROM vehicle_profiles WHERE id = ?", (vid,)).fetchone())
                try:
                    v_out["specs"] = json.loads(v_out.get("specs_json") or "{}")
                except Exception:
                    v_out["specs"] = {}
                return self.send_json({"vehicle": v_out})

        # ── Workshop Online Status, Profile Self-Management & Progress ───────
        if path == "/api/workshop/status":
            s = self._require_role({"workshop"})
            if not s:
                return
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                if shop["is_suspended"]:
                    return self.send_json({"error": "Workshop is suspended by Admin."}, HTTPStatus.FORBIDDEN)
                is_online = 1 if data.get("is_online") else 0
                is_avail = 1 if data.get("is_available", is_online) else 0
                lat = float(data["lat"]) if data.get("lat") not in (None, "") else shop["lat"]
                lng = float(data["lng"]) if data.get("lng") not in (None, "") else shop["lng"]
                conn.execute("UPDATE partner_shops SET is_online = ?, is_available = ?, lat = ?, lng = ? WHERE id = ?", (is_online, is_avail, lat, lng, s["shop_id"]))
                _hot_cache_clear()
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone())})

        if path == "/api/workshop/profile":
            s = self._require_role({"workshop"})
            if not s:
                return
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                if not shop:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                if shop["is_suspended"]:
                    return self.send_json({"error": "Suspended workshop cannot edit profile."}, HTTPStatus.FORBIDDEN)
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
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "max_active_jobs" in data and data["max_active_jobs"] not in (None, ""):
                    try:
                        updates["max_active_jobs"] = parse_positive_qty(data["max_active_jobs"], "Max active jobs", max_qty=50)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "response_window_mins" in data and data["response_window_mins"] not in (None, ""):
                    try:
                        rw = parse_positive_qty(data["response_window_mins"], "SOS response window (mins)", max_qty=60)
                        updates["response_window_mins"] = max(3, rw)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "avg_eta_mins" in data and data["avg_eta_mins"] not in (None, ""):
                    try:
                        updates["avg_eta_mins"] = parse_positive_qty(data["avg_eta_mins"], "Average ETA (mins)", max_qty=180)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                for bcol in ("supports_car", "supports_bike", "supports_sos", "supports_home", "supports_in_workshop", "is_available"):
                    if bcol in data:
                        updates[bcol] = 1 if data[bcol] else 0
                if "capabilities" in data and isinstance(data["capabilities"], list):
                    valid_caps = [str(c) for c in data["capabilities"] if c in ALL_WORKSHOP_CAPABILITIES]
                    updates["capabilities_json"] = json.dumps(valid_caps or ["general_repair"])
                if "service_areas" in data and isinstance(data["service_areas"], list):
                    valid_areas = [str(z).lower() for z in data["service_areas"] if str(z).lower() in VALID_ZONES]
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
                                return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    updates["custom_pricing_json"] = json.dumps(clean_cp)
                if data.get("logo_data"):
                    try:
                        updates["logo_path"] = save_photo_data_url(data["logo_data"], f"ws_logo_{shop['id']}", tag="logo")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if data.get("cover_data"):
                    try:
                        updates["cover_path"] = save_photo_data_url(data["cover_data"], f"ws_cover_{shop['id']}", tag="cover")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                gallery = list(sh_clean.get("gallery") or [])
                if data.get("add_gallery_data"):
                    if len(gallery) >= 8:
                        return self.send_json({"error": "Maximum 8 gallery photos allowed per workshop."}, HTTPStatus.BAD_REQUEST)
                    try:
                        gp = save_photo_data_url(data["add_gallery_data"], f"ws_gal_{shop['id']}", tag="gal")
                        gallery.append(gp)
                        updates["gallery_json"] = json.dumps(gallery)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if data.get("remove_gallery_path"):
                    rem = str(data["remove_gallery_path"]).strip()
                    gallery = [g for g in gallery if g != rem]
                    updates["gallery_json"] = json.dumps(gallery)

                if not updates:
                    return self.send_json({"error": "No valid workshop profile fields provided."}, HTTPStatus.BAD_REQUEST)
                set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                conn.execute(f"UPDATE partner_shops SET {set_sql} WHERE id = ?", list(updates.values()) + [shop["id"]])
                log_audit(conn, s["user_id"], "workshop", s["username"], "WORKSHOP_PROFILE_UPDATED", "shop", shop["id"], ",".join(sorted(updates.keys())))
                _hot_cache_clear()
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop["id"],)).fetchone())})

        match_ws_prog = re.match(r"^/api/workshop/bookings/([^/]+)/status$", path)
        if match_ws_prog:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_prog.group(1)).upper()
            next_repair = str(data.get("repair_status") or data.get("status") or "").strip().upper()
            note = str(data.get("note", "")).strip()[:250]
            mech_name = str(data.get("assigned_mechanic_name", "")).strip()[:80]
            allowed_ws_repair = {"ARRIVED", "INSPECTION_IN_PROGRESS", "WAITING_FOR_PARTS", "REPAIR_IN_PROGRESS"}
            if next_repair not in allowed_ws_repair:
                return self.send_json({"error": f"Allowed workshop progress transitions: {', '.join(sorted(allowed_ws_repair))}."}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if b["assigned_shop_id"] != s.get("shop_id"):
                    return self.send_json({"error": "Job not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
                if b["repair_status"] in ("REPAIR_COMPLETED", "CLOSED_WITHOUT_REPAIR") or b["status"] in TERMINAL_STATUSES:
                    return self.send_json({"error": "Cannot revert progress after repair completion or closure."}, HTTPStatus.BAD_REQUEST)

                # Block re-dispatch / repair while second-visit or revised quotation awaits customer consent!
                if b["repair_status"] == "SECOND_VISIT_APPROVAL_PENDING":
                    return self.send_json(
                        {"error": "Second-visit request is awaiting customer approval. Cannot re-dispatch or resume repair until customer responds."},
                        HTTPStatus.BAD_REQUEST,
                    )
                if next_repair in ("WAITING_FOR_PARTS", "REPAIR_IN_PROGRESS") and b["quote_status"] in ("PENDING_CUSTOMER", "REJECTED", "CLARIFICATION_REQUESTED"):
                    return self.send_json(
                        {"error": "Customer must approve the quotation before starting parts procurement or repair work."},
                        HTTPStatus.BAD_REQUEST,
                    )
                if next_repair == "REPAIR_IN_PROGRESS" and b["booking_type"] == "diagnosis" and b["quote_status"] != "APPROVED":
                    return self.send_json(
                        {"error": "For diagnosis bookings, submit diagnosis and get customer approval on the repair quotation before starting repair."},
                        HTTPStatus.BAD_REQUEST,
                    )

                t = now_iso()
                final_mech = mech_name or b["assigned_mechanic_name"]
                conn.execute(
                    "UPDATE bookings SET repair_status = ?, status = 'IN_PROGRESS', assigned_mechanic_name = ?, updated_at = ? WHERE id = ?",
                    (next_repair, final_mech, t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "IN_PROGRESS", s.get("user_id"), "workshop", s["username"], f"Progress -> {next_repair}. {note}".strip())
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # ── Admin PATCH Routes ───────────────────────────────────────────────
        s = self._require_role({"admin"})
        if not s:
            return

        if path == "/api/admin/settings/visit-fees":
            with get_conn() as conn:
                fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                try:
                    for m in VALID_MODES:
                        if m in data and isinstance(data[m], dict):
                            for v in VALID_VEHICLES:
                                if v in data[m]:
                                    fees[m][v] = parse_bdt_amount(data[m][v], f"Visit fee ({m}/{v})", max_val=50_000)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                set_setting(conn, "visit_fees", fees)
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "VISIT_FEES_UPDATED", "settings", "visit_fees", json.dumps(fees))
                return self.send_json({"visit_fees": fees})

        if path == "/api/admin/settings/diagnosis-pricing":
            with get_conn() as conn:
                cfg = get_setting(conn, "diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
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
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                set_setting(conn, "diagnosis_config", cfg)
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "DIAGNOSIS_PRICING_UPDATED", "settings", "diagnosis_config", "Updated diagnosis fees & scopes")
                return self.send_json({"diagnosis_config": cfg})

        if path == "/api/admin/settings/membership":
            with get_conn() as conn:
                plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                try:
                    for pid in ("free", "silver", "gold", "platinum"):
                        if pid in data and isinstance(data[pid], dict):
                            for k in ("price", "discount_pct", "free_visits", "warranty_days"):
                                if k in data[pid]:
                                    max_lim = 100 if k == "discount_pct" else 100_000
                                    plans[pid][k] = parse_bdt_amount(data[pid][k], f"{pid} {k}", max_val=max_lim)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                set_setting(conn, "membership_plans", plans)
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "MEMBERSHIP_UPDATED", "settings", "membership_plans", json.dumps(plans))
                return self.send_json({"membership_plans": plans})

        if path == "/api/admin/settings/google-auth":
            g_cid = str(data.get("google_client_id", "")).strip()[:200]
            with get_conn() as conn:
                set_setting(conn, "google_client_id", g_cid)
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "GOOGLE_AUTH_UPDATED", "settings", "google_client_id", "Updated Google Client ID" if g_cid else "Cleared Google Client ID")
                return self.send_json({"google_client_id": g_cid})

        if path == "/api/admin/settings/whatsapp":
            raw_wa = str(data.get("whatsapp_business_phone", "")).strip()
            wa_phone, wa_err = validate_bd_phone(raw_wa)
            if wa_err:
                return self.send_json({"error": wa_err}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                set_setting(conn, "whatsapp_business_phone", wa_phone)
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "WHATSAPP_NUMBER_UPDATED", "settings", "whatsapp_business_phone", wa_phone)
                return self.send_json({"whatsapp_business_phone": wa_phone})

        if path == "/api/admin/settings/commission":
            with get_conn() as conn:
                cfg = get_commission_config(conn)
                if "default_rate_pct" in data and data["default_rate_pct"] not in (None, ""):
                    try:
                        rate_val = float(data["default_rate_pct"])
                        if math.isnan(rate_val) or math.isinf(rate_val) or rate_val < 0 or rate_val > 50:
                            raise ValueError()
                        cfg["default_rate_pct"] = round(rate_val, 2)
                    except Exception:
                        return self.send_json({"error": "Commission percentage must be a number between 0 and 50."}, HTTPStatus.BAD_REQUEST)
                if "calculation_base" in data:
                    base_val = str(data["calculation_base"] or "").strip().lower()
                    if base_val not in VALID_COMMISSION_BASES:
                        return self.send_json({"error": f"Invalid calculation_base. Choose one of: {', '.join(sorted(VALID_COMMISSION_BASES))}."}, HTTPStatus.BAD_REQUEST)
                    cfg["calculation_base"] = base_val
                if "settlement_cycle" in data:
                    cyc = str(data["settlement_cycle"] or "").strip().lower()
                    if cyc not in ("weekly", "biweekly", "monthly"):
                        return self.send_json({"error": "Settlement cycle must be weekly, biweekly, or monthly."}, HTTPStatus.BAD_REQUEST)
                    cfg["settlement_cycle"] = cyc
                cfg["configured"] = True
                set_setting(conn, "commission_config", cfg)
                log_audit(conn, s.get("user_id"), "admin", s["username"], "COMMISSION_CONFIG_UPDATED", "settings", "commission_config", json.dumps(cfg))
                return self.send_json({"commission_config": cfg})

        match_ws_comm = re.match(r"^/api/admin/workshops/(\d+)/commission$", path)
        if match_ws_comm:
            shop_id = int(match_ws_comm.group(1))
            with get_conn() as conn:
                sh = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                if not sh:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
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
                            return self.send_json({"error": "Commission override must be between 0 and 50% (or empty to use platform default)."}, HTTPStatus.BAD_REQUEST)
                elif "commission_rate_pct" in data:
                    try:
                        val = parse_bdt_amount(data["commission_rate_pct"], "Commission rate %", max_val=50)
                        updates["commission_rate_pct"] = val
                        updates["commission_rate_override"] = float(val)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "commission_paused" in data:
                    updates["commission_paused"] = 1 if data["commission_paused"] else 0
                if not updates:
                    return self.send_json({"error": "No commission updates provided."}, HTTPStatus.BAD_REQUEST)
                set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                conn.execute(f"UPDATE partner_shops SET {set_sql} WHERE id = ?", list(updates.values()) + [shop_id])
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "WORKSHOP_COMMISSION_UPDATED", "shop", shop_id, json.dumps(updates))
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone())})

        match_cat_upd = re.match(r"^/api/admin/catalog/([^/]+)$", path)
        if match_cat_upd:
            cid = urllib.parse.unquote(match_cat_upd.group(1))
            with get_conn() as conn:
                sc = conn.execute("SELECT * FROM service_catalog WHERE id = ?", (cid,)).fetchone()
                if not sc:
                    return self.send_json({"error": "Catalog item not found."}, HTTPStatus.NOT_FOUND)
                updates = {}
                try:
                    if "price" in data:
                        updates["price"] = parse_bdt_amount(data["price"], "Estimated price", max_val=500_000)
                    if "warranty_days" in data:
                        updates["warranty_days"] = parse_bdt_amount(data["warranty_days"], "Warranty days", max_val=365)
                    if "display_order" in data:
                        updates["display_order"] = parse_bdt_amount(data["display_order"], "Display order", max_val=10_000)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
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
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if updates:
                    set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                    conn.execute(f"UPDATE service_catalog SET {set_sql} WHERE id = ?", list(updates.values()) + [cid])
                    _hot_cache_clear()
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "CATALOG_ITEM_UPDATED", "service", cid, json.dumps(updates))
                return self.send_json({"service": dict(conn.execute("SELECT * FROM service_catalog WHERE id = ?", (cid,)).fetchone())})

        match_memsub_verify = re.match(r"^/api/admin/membership-subscriptions/(\d+)$", path)
        if match_memsub_verify:
            ms_id = int(match_memsub_verify.group(1))
            new_st = str(data.get("status", "")).strip().upper()
            note = str(data.get("admin_note", "")).strip()[:200]
            if new_st not in ("VERIFIED", "REJECTED"):
                return self.send_json({"error": "Status must be VERIFIED or REJECTED."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                ms = conn.execute("SELECT * FROM membership_subscriptions WHERE id = ?", (ms_id,)).fetchone()
                if not ms:
                    return self.send_json({"error": "Subscription request not found."}, HTTPStatus.NOT_FOUND)
                t = now_iso()
                conn.execute(
                    "UPDATE membership_subscriptions SET status = ?, admin_note = ?, reviewed_by_admin_id = ?, reviewed_at = ? WHERE id = ?",
                    (new_st, note, s.get("user_id"), t, ms_id),
                )
                if new_st == "VERIFIED":
                    exp = (dhaka_now() + timedelta(days=30)).isoformat(timespec="seconds")
                    conn.execute(
                        "UPDATE users SET membership_plan = ?, membership_since = ?, membership_expires_at = ? WHERE id = ?",
                        (ms["plan_id"], t, exp, ms["user_id"]),
                    )
                log_audit(conn, s.get("user_id"), "admin", s["username"], f"MEMBERSHIP_SUB_{new_st}", "membership_subscription", ms_id, f"plan={ms['plan_id']} {note}".strip())
                return self.send_json({"subscription": dict(conn.execute("SELECT * FROM membership_subscriptions WHERE id = ?", (ms_id,)).fetchone())})

        match_rev_mod = re.match(r"^/api/admin/reviews/([^/]+)$", path)
        if match_rev_mod:
            code = urllib.parse.unquote(match_rev_mod.group(1)).upper()
            pub = 1 if data.get("is_review_public", True) else 0
            with get_conn() as conn:
                conn.execute("UPDATE bookings SET is_review_public = ? WHERE UPPER(booking_code) = ?", (pub, code))
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "REVIEW_VISIBILITY_CHANGED", "booking", code, f"public={pub}")
                return self.send_json({"ok": True})

        match_user_role = re.match(r"^/api/admin/users/(\d+)/role$", path)
        if match_user_role:
            uid = int(match_user_role.group(1))
            new_role = str(data.get("role", "")).strip().lower()
            zone = str(data.get("zone", "bashundhara")).strip().lower()
            mem_plan = str(data.get("membership_plan", "")).strip().lower()
            is_susp = data.get("is_suspended")
            if new_role and new_role not in VALID_ROLES:
                return self.send_json({"error": "Invalid role. Allowed roles: customer, workshop, admin."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                if not u:
                    return self.send_json({"error": "User not found."}, HTTPStatus.NOT_FOUND)
                eff_role = new_role or u["role"]
                shop_id_val = u["shop_id"]
                if eff_role == "workshop" and not shop_id_val:
                    z_lat, z_lng = ZONE_COORDS.get(zone if zone in VALID_ZONES else "bashundhara")
                    cur = conn.execute(
                        """
                        INSERT INTO partner_shops
                        (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, is_available,
                         is_online, is_suspended, verification_status, payout_account, lat, lng, created_at)
                        VALUES (?, ?, ?, ?, 'Partner Location', 1, 1, 1, 0, 0, 'UNVERIFIED', 'bKash / Bank', ?, ?, ?)
                        """,
                        (f"{u['name']} Workshop", u["name"], u["phone"], zone if zone in VALID_ZONES else "bashundhara", z_lat, z_lng, now_iso()),
                    )
                    shop_id_val = cur.lastrowid
                conn.execute("UPDATE users SET role = ?, shop_id = ? WHERE id = ?", (eff_role, shop_id_val, uid))
                conn.execute("UPDATE sessions SET role = ?, shop_id = ? WHERE user_id = ?", (eff_role, shop_id_val, uid))
                _cache_session_del(user_id=uid)
                if is_susp is not None:
                    conn.execute("UPDATE users SET is_suspended = ? WHERE id = ?", (1 if is_susp else 0, uid))
                    if is_susp:
                        conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
                        _cache_session_del(user_id=uid)
                if mem_plan in ("free", "silver", "gold", "platinum") and mem_plan != (u["membership_plan"] or "free"):
                    exp = (dhaka_now() + timedelta(days=30)).isoformat(timespec="seconds") if mem_plan != "free" else ""
                    conn.execute("UPDATE users SET membership_plan = ?, membership_since = ?, membership_expires_at = ? WHERE id = ?", (mem_plan, now_iso(), exp, uid))
                log_audit(conn, s.get("user_id"), "admin", s["username"], "USER_UPDATED", "user", uid, f"{u['username']} -> role={eff_role}")
                return self.send_json({"user": sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())})

        match_shop_pricing = re.match(r"^/api/admin/shops/(\d+)/pricing-permission$", path)
        if match_shop_pricing:
            sid = int(match_shop_pricing.group(1))
            allow_cp = 1 if data.get("allow_custom_pricing") else 0
            with get_conn() as conn:
                sh = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone()
                if not sh:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                conn.execute("UPDATE partner_shops SET allow_custom_pricing = ? WHERE id = ?", (allow_cp, sid))
                _hot_cache_clear()
                create_notification(
                    conn, role="workshop", shop_id=sid, booking_code="ADMIN", category="pricing",
                    title="Custom Pricing Permission " + ("Granted" if allow_cp else "Revoked"),
                    message="You can now set per-problem custom BDT prices in Services & Pricing." if allow_cp else "Problem pricing reverted to standard MECH catalogue pricing.",
                )
                log_audit(conn, s.get("user_id"), "admin", s["username"], "SHOP_CUSTOM_PRICING_PERM", "partner_shop", sid, f"allow_custom_pricing={allow_cp}")
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone())})

        match_shop_verify = re.match(r"^/api/admin/shops/(\d+)/verify$", path)
        if match_shop_verify:
            sid = int(match_shop_verify.group(1))
            vstat = str(data.get("verification_status", "")).strip().upper()
            doc_note = str(data.get("verification_doc_note", "")).strip()[:250]
            susp = data.get("is_suspended")
            raw_caps = data.get("capabilities")
            with get_conn() as conn:
                sh = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone()
                if not sh:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                if vstat in ("UNVERIFIED", "PENDING_REVIEW", "VERIFIED", "REJECTED"):
                    conn.execute("UPDATE partner_shops SET verification_status = ?, verification_doc_note = ? WHERE id = ?", (vstat, doc_note or sh["verification_doc_note"], sid))
                if susp is not None:
                    conn.execute("UPDATE partner_shops SET is_suspended = ?, is_online = CASE WHEN ? = 1 THEN 0 ELSE is_online END WHERE id = ?", (1 if susp else 0, 1 if susp else 0, sid))
                if isinstance(raw_caps, list):
                    clean_caps = [c for c in raw_caps if c in ALL_WORKSHOP_CAPABILITIES]
                    conn.execute("UPDATE partner_shops SET capabilities_json = ? WHERE id = ?", (json.dumps(clean_caps), sid))
                if "supports_car" in data:
                    conn.execute("UPDATE partner_shops SET supports_car = ? WHERE id = ?", (1 if data["supports_car"] else 0, sid))
                if "supports_bike" in data:
                    conn.execute("UPDATE partner_shops SET supports_bike = ? WHERE id = ?", (1 if data["supports_bike"] else 0, sid))
                if "supports_sos" in data:
                    conn.execute("UPDATE partner_shops SET supports_sos = ? WHERE id = ?", (1 if data["supports_sos"] else 0, sid))
                if "supports_home" in data:
                    conn.execute("UPDATE partner_shops SET supports_home = ? WHERE id = ?", (1 if data["supports_home"] else 0, sid))
                if "supports_in_workshop" in data:
                    conn.execute("UPDATE partner_shops SET supports_in_workshop = ? WHERE id = ?", (1 if data["supports_in_workshop"] else 0, sid))
                if "zone" in data and str(data["zone"]).lower() in VALID_ZONES:
                    zn = str(data["zone"]).lower()
                    z_lat, z_lng = ZONE_COORDS[zn]
                    conn.execute("UPDATE partner_shops SET zone = ?, lat = ?, lng = ? WHERE id = ?", (zn, z_lat, z_lng, sid))
                _hot_cache_clear()
                log_audit(conn, s.get("user_id"), "admin", s["username"], "SHOP_UPDATED", "partner_shop", sid, f"status={vstat or sh['verification_status']}")
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone())})

        match_pay_verify = re.match(r"^/api/admin/payments/(\d+)$", path)
        if match_pay_verify:
            pid = int(match_pay_verify.group(1))
            raw_st = str(data.get("status", "")).strip().upper()
            new_st = "PAID" if raw_st in ("PAID", "VERIFIED") else ("REJECTED" if raw_st == "REJECTED" else "")
            note = str(data.get("verification_note", "")).strip()[:250]
            if not new_st:
                return self.send_json({"error": "Status must be PAID (or VERIFIED) or REJECTED."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                p = conn.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
                if not p:
                    return self.send_json({"error": "Payment record not found."}, HTTPStatus.NOT_FOUND)
                if p["status"] == new_st:
                    return self.send_json({"payment": dict(p)})
                b = conn.execute("SELECT * FROM bookings WHERE id = ?", (p["booking_id"],)).fetchone()
                t = now_iso()
                conn.execute("UPDATE payments SET status = ?, verified_by_admin_id = ?, verification_note = ?, verified_at = ? WHERE id = ?", (new_st, s.get("user_id"), note, t, pid))
                if new_st == "PAID":
                    final_b_status = "CLOSED_WITHOUT_REPAIR" if b["repair_status"] == "CLOSED_WITHOUT_REPAIR" else "COMPLETED"
                    conn.execute("UPDATE bookings SET payment_status = 'PAID', status = ?, updated_at = ? WHERE id = ?", (final_b_status, t, b["id"]))
                    record_status_change(conn, b["id"], b["status"], final_b_status, s.get("user_id"), "admin", s["username"], f"Payment #{pid} verified PAID; order closed")
                    upsert_workshop_settlement(conn, b, p["amount"])
                    notify_payment_disbursed(conn, b, p["amount"], p["payment_method"])
                else:
                    conn.execute("UPDATE bookings SET payment_status = 'REJECTED', updated_at = ? WHERE id = ?", (t, b["id"]))
                log_audit(conn, s.get("user_id"), "admin", s["username"], f"PAYMENT_{new_st}", "payment", pid, note)
                return self.send_json({"payment": dict(conn.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone())})

        match_settle_upd = re.match(r"^/api/admin/settlements/(\d+)$", path)
        if match_settle_upd:
            stid = int(match_settle_upd.group(1))
            new_st = str(data.get("status", "SETTLED")).strip().upper()
            pref = str(data.get("payout_reference", "")).strip()[:100]
            if new_st not in ("PENDING", "SETTLED"):
                return self.send_json({"error": "Settlement status must be PENDING or SETTLED."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                ws = conn.execute("SELECT * FROM workshop_settlements WHERE id = ?", (stid,)).fetchone()
                if not ws:
                    return self.send_json({"error": "Settlement not found."}, HTTPStatus.NOT_FOUND)
                t = now_iso() if new_st == "SETTLED" else ""
                conn.execute(
                    "UPDATE workshop_settlements SET status = ?, payout_reference = ?, settled_by_admin_id = ?, settled_at = ? WHERE id = ?",
                    (new_st, pref, s.get("user_id"), t, stid),
                )
                conn.execute("UPDATE bookings SET shop_payout_status = ? WHERE id = ?", (new_st, ws["booking_id"]))
                log_audit(conn, s.get("user_id"), "admin", s["username"], "SETTLEMENT_UPDATED", "settlement", stid, f"{new_st} ref={pref}")
                return self.send_json({"settlement": dict(conn.execute("SELECT * FROM workshop_settlements WHERE id = ?", (stid,)).fetchone())})

        match_refund_upd = re.match(r"^/api/admin/refunds/(\d+)$", path)
        if match_refund_upd:
            rid = int(match_refund_upd.group(1))
            with get_conn() as conn:
                rf = conn.execute("SELECT * FROM refunds WHERE id = ?", (rid,)).fetchone()
                if not rf:
                    return self.send_json({"error": "Refund not found."}, HTTPStatus.NOT_FOUND)
                conn.execute("UPDATE refunds SET status = 'REFUNDED', processed_at = ? WHERE id = ?", (now_iso(), rid))
                conn.execute("UPDATE bookings SET status = 'REFUNDED', payment_status = 'REFUNDED', updated_at = ? WHERE id = ?", (now_iso(), rf["booking_id"]))
                return self.send_json({"refund": dict(conn.execute("SELECT * FROM refunds WHERE id = ?", (rid,)).fetchone())})

        match_comp_upd = re.match(r"^/api/admin/complaints/(\d+)$", path)
        if match_comp_upd:
            cid = int(match_comp_upd.group(1))
            st = str(data.get("status", "RESOLVED")).strip().upper()
            res_note = str(data.get("admin_resolution", "")).strip()[:500]
            with get_conn() as conn:
                conn.execute(
                    "UPDATE complaints SET status = ?, admin_resolution = ?, resolved_by_admin_id = ?, resolved_at = ? WHERE id = ?",
                    (st, res_note, s.get("user_id"), now_iso(), cid),
                )
                log_audit(conn, s.get("user_id"), "admin", s["username"], "COMPLAINT_UPDATED", "complaint", cid, f"{st}: {res_note}")
                return self.send_json({"complaint": dict(conn.execute("SELECT * FROM complaints WHERE id = ?", (cid,)).fetchone())})

        match_wc_upd = re.match(r"^/api/admin/warranty-claims/(\d+)$", path)
        if match_wc_upd:
            wid = int(match_wc_upd.group(1))
            st = str(data.get("status", "APPROVED")).strip().upper()
            note = str(data.get("admin_note", "")).strip()[:400]
            with get_conn() as conn:
                conn.execute("UPDATE warranty_claims SET status = ?, admin_note = ?, resolved_at = ? WHERE id = ?", (st, note, now_iso(), wid))
                return self.send_json({"claim": dict(conn.execute("SELECT * FROM warranty_claims WHERE id = ?", (wid,)).fetchone())})

        match_booking = re.match(r"^/api/bookings/([^/]+)$", path)
        if match_booking:
            code = urllib.parse.unquote(match_booking.group(1)).upper()
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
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
                        fields["platform_commission"] = parse_bdt_amount(data["platform_commission"], "Platform commission", max_val=500_000)
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if "shop_payout_status" in data and str(data["shop_payout_status"]).upper() in ("PENDING", "SETTLED"):
                    norm_ps = str(data["shop_payout_status"]).upper()
                    fields["shop_payout_status"] = norm_ps
                    conn.execute(
                        "UPDATE workshop_settlements SET status = ?, settled_by_admin_id = ?, settled_at = ? WHERE booking_id = ?",
                        (norm_ps, s.get("user_id"), now_iso() if norm_ps == "SETTLED" else "", existing["id"]),
                    )
                if "escalated_to_shop" in data:
                    fields["escalated_to_shop"] = 1 if data["escalated_to_shop"] else 0
                if not fields:
                    return self.send_json({"error": "No valid admin dispatch fields."}, HTTPStatus.BAD_REQUEST)
                fields["updated_at"] = now_iso()
                set_sql = ", ".join(f"{k} = ?" for k in fields.keys())
                conn.execute(f"UPDATE bookings SET {set_sql} WHERE id = ?", list(fields.values()) + [existing["id"]])
                if "status" in fields and fields["status"] != existing["status"]:
                    record_status_change(conn, existing["id"], existing["status"], fields["status"], s.get("user_id"), "admin", s["username"], "Admin dispatch update")
                log_audit(conn, s.get("user_id"), "admin", s["username"], "ADMIN_BOOKING_UPDATE", "booking", code, json.dumps({k: v for k, v in fields.items() if k != "updated_at"}))
                return self.send_json({"booking": serialize_booking(conn, conn.execute("SELECT * FROM bookings WHERE id = ?", (existing["id"],)).fetchone(), viewer_role="admin")})

        match_ad = re.match(r"^/api/ads/(\d+)$", path)
        if match_ad:
            ad_id = int(match_ad.group(1))
            with get_conn() as conn:
                conn.execute("UPDATE ads SET is_active = ? WHERE id = ?", (1 if data.get("is_active") else 0, ad_id))
                return self.send_json({"ad": dict(conn.execute("SELECT * FROM ads WHERE id = ?", (ad_id,)).fetchone())})

        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)

    # ── DELETE ───────────────────────────────────────────────────────────────

    def do_DELETE(self):
        self._req_t0 = time.perf_counter()
        _hot_cache_clear()
        parsed = urllib.parse.urlparse(self.path)
        if not self._check_origin():
            return
        if not self._check_rate_limit("api_delete", 60, 60):
            return
        sess = self._get_session()
        if parsed.path.startswith("/api/admin/") and (not sess or sess["role"] != "admin"):
            return self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)
        if not sess:
            return self.send_json({"error": "Authentication required."}, HTTPStatus.UNAUTHORIZED)
        if not self._check_csrf_if_authenticated(sess):
            return

        match_cust_veh = re.match(r"^/api/customer/vehicles/(\d+)$", parsed.path)
        if match_cust_veh:
            if sess["role"] != "customer":
                return self.send_json({"error": "Customer role required."}, HTTPStatus.FORBIDDEN)
            vid = int(match_cust_veh.group(1))
            with get_conn() as conn:
                vp = conn.execute("SELECT id FROM vehicle_profiles WHERE id = ? AND user_id = ?", (vid, sess["user_id"])).fetchone()
                if not vp:
                    return self.send_json({"error": "Vehicle not found."}, HTTPStatus.NOT_FOUND)
                conn.execute("UPDATE bookings SET vehicle_profile_id = NULL WHERE vehicle_profile_id = ?", (vid,))
                conn.execute("DELETE FROM vehicle_profiles WHERE id = ? AND user_id = ?", (vid, sess["user_id"]))
                return self.send_json({"deleted": True})

        if sess["role"] != "admin":
            return self.send_json({"error": "Admin authorisation required."}, HTTPStatus.FORBIDDEN)
        match_ad = re.match(r"^/api/ads/(\d+)$", parsed.path)
        if match_ad:
            with get_conn() as conn:
                conn.execute("DELETE FROM ads WHERE id = ?", (int(match_ad.group(1)),))
            return self.send_json({"deleted": True})
        match_v = re.match(r"^/api/admin/vouchers/(\d+)$", parsed.path)
        if match_v:
            with get_conn() as conn:
                conn.execute("DELETE FROM vouchers WHERE id = ?", (int(match_v.group(1)),))
            return self.send_json({"deleted": True})
        match_cat_del = re.match(r"^/api/admin/catalog/([^/]+)$", parsed.path)
        if match_cat_del:
            cid = urllib.parse.unquote(match_cat_del.group(1))
            with get_conn() as conn:
                conn.execute("UPDATE service_catalog SET is_active = 0 WHERE id = ?", (cid,))
            return self.send_json({"deleted": True})
        match_bp_del = re.match(r"^/api/admin/blocked-phones/([^/]+)$", parsed.path)
        if match_bp_del:
            ph_target = urllib.parse.unquote(match_bp_del.group(1)).strip()
            with get_conn() as conn:
                conn.execute("DELETE FROM blocked_phones WHERE phone = ?", (ph_target,))
            return self.send_json({"deleted": True})
        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)


