import base64
import hmac
import json
import math
import os
import random
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from billing import (
    approve_pending_quotation,
    compute_totals,
    compute_voucher_discount,
    create_quotation_version,
    get_membership_benefits,
    get_user_membership_summary,
    sync_voucher_used_count,
    validate_voucher,
)
from db import (
    BASE_DIR,
    DATA_DIR,
    DB_PATH,
    DEFAULT_MEMBERSHIP_PLANS,
    DEFAULT_VISIT_FEES,
    UPLOADS_DIR,
    ZONE_COORDS,
    build_backup_zip_bytes,
    get_conn,
    get_setting,
    hash_password,
    init_db,
    log_audit,
    normalize_phone,
    now_iso,
    set_setting,
    verify_password,
)

PUBLIC_DIR = os.path.join(BASE_DIR, "public")
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "")
IS_EPHEMERAL_ENV = bool(os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"))

VALID_ZONES = {"bashundhara", "dhanmondi"}
VALID_MODES = {"home", "roadside", "in_workshop"}
VALID_VEHICLES = {"car", "bike"}
VALID_ROLES = {"customer", "technician", "workshop", "admin"}
VALID_STATUSES = {
    "REQUESTED",
    "SEARCHING_WORKSHOP",
    "ACCEPTED",
    "TECHNICIAN_ASSIGNED",
    "EN_ROUTE",
    "ARRIVED",
    "INSPECTION_IN_PROGRESS",
    "QUOTE_PENDING_CUSTOMER",
    "QUOTE_APPROVED",
    "REPAIR_IN_PROGRESS",
    "COMPLETION_SUBMITTED",
    "CUSTOMER_CONFIRMATION_PENDING",
    "COMPLETED",
    "CANCELLED",
    "REJECTED",
    "DISPUTED",
    "REFUND_PENDING",
    "REFUNDED",
}

TERMINAL_STATUSES = {"COMPLETED", "CANCELLED", "REJECTED", "REFUNDED"}


def haversine_km(lat1, lng1, lat2, lng2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def generate_booking_code(conn):
    row = conn.execute("SELECT MAX(id) AS max_id FROM bookings").fetchone()
    next_num = 1001 + (row["max_id"] or 0)
    return f"MECH-{next_num}"


def save_photo_data_url(data_url, booking_code, tag="photo"):
    if not data_url or not isinstance(data_url, str):
        return ""
    match = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=]+)$", data_url.strip())
    if not match:
        raise ValueError("Invalid image format. Only PNG, JPG, or WEBP allowed.")
    ext = "jpg" if match.group(1) == "jpeg" else match.group(1)
    raw = base64.b64decode(match.group(2))
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Photo exceeds 4 MB size limit.")
    safe_name = f"{booking_code}_{tag}_{secrets.token_hex(4)}.{ext}"
    full_path = os.path.join(UPLOADS_DIR, safe_name)
    with open(full_path, "wb") as f:
        f.write(raw)
    return f"/uploads/{safe_name}"


def sanitize_user(row):
    if not row:
        return None
    d = dict(row)
    d.pop("password_hash", None)
    d.pop("password", None)
    d.pop("google_sub", None)
    return d


def get_google_client_id(conn):
    env_cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    if env_cid:
        return env_cid
    return str(get_setting(conn, "google_client_id", "") or "").strip()


def derive_unique_username(conn, raw_hint):
    base = re.sub(r"[^a-z0-9_.-]", "", str(raw_hint or "").lower().split("@")[0])[:24]
    if len(base) < 3 or base == ADMIN_USER.lower():
        base = f"user_{secrets.token_hex(3)}"
    cand = base
    suffix = 1
    while conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (cand,)).fetchone():
        suffix += 1
        cand = f"{base[:20]}_{suffix}"
    return cand


def sanitize_shop(row):
    if not row:
        return None
    d = dict(row)
    d.pop("password", None)
    return d


def record_status_change(conn, booking_id, from_status, to_status, actor_uid, actor_role, actor_name, note=""):
    conn.execute(
        """
        INSERT INTO booking_status_history
        (booking_id, from_status, to_status, changed_by_user_id, changed_by_role, changed_by_name, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (booking_id, from_status, to_status, actor_uid, actor_role, actor_name, note, now_iso()),
    )


def link_customer_bookings_by_phone(conn, user_id, phone):
    """Link any guest bookings with matching normalized phone to this customer user_id."""
    norm = normalize_phone(phone)
    if not user_id or not norm:
        return
    for r in conn.execute("SELECT id, customer_phone FROM bookings WHERE user_id IS NULL").fetchall():
        if normalize_phone(r["customer_phone"]) == norm:
            conn.execute("UPDATE bookings SET user_id = ? WHERE id = ?", (user_id, r["id"]))


def is_booking_customer_owner(conn, booking_row, sess=None, tracking_secret="", viewer_role=None, viewer_uid=None):
    """Verify if the requester is the legitimate customer owner of booking_row."""
    role = viewer_role if viewer_role is not None else (sess["role"] if sess else "public")
    uid = viewer_uid if viewer_uid is not None else (sess.get("user_id") if sess else None)

    # Workshop and Technician sessions never count as customer owners
    if role in ("workshop", "technician"):
        return False

    if role == "customer" and uid:
        if booking_row["user_id"] == uid:
            return True
        u = conn.execute("SELECT phone FROM users WHERE id = ?", (uid,)).fetchone()
        if u and normalize_phone(u["phone"]) and normalize_phone(u["phone"]) == normalize_phone(booking_row["customer_phone"]):
            if not booking_row["user_id"]:
                conn.execute("UPDATE bookings SET user_id = ? WHERE id = ?", (uid, booking_row["id"]))
            return True

    if role in ("public", "customer") and tracking_secret:
        if hmac.compare_digest(str(booking_row["tracking_secret"] or ""), str(tracking_secret)):
            return True

    return False


def serialize_booking(conn, row, viewer_role="public", viewer_uid=None, tracking_secret="", distance_km=None, include_details=True):
    data = dict(row)
    totals = compute_totals(
        data.get("visit_fee"),
        data.get("parts_cost"),
        data.get("labor_cost"),
        data.get("inspection_charge"),
        data.get("other_charges"),
        data.get("membership_discount"),
        data.get("voucher_discount"),
    )
    data.update(totals)
    data["approved_total"] = totals["total"]
    data["total_bill"] = totals["total"]
    data["shop_net_payout"] = max(0, totals["total"] - int(data.get("platform_commission") or 0))

    if not data.get("before_photo_path") and data.get("photo_path"):
        data["before_photo_path"] = data["photo_path"]

    if data.get("lat") is not None and data.get("lng") is not None:
        data["maps_url"] = f"https://www.google.com/maps?q={data['lat']},{data['lng']}"
    else:
        data["maps_url"] = ""

    # Strictly protect 4-digit completion OTP: ONLY customer owner sees it (never workshop/tech/admin)!
    is_owner = is_booking_customer_owner(
        conn,
        row,
        viewer_role=viewer_role,
        viewer_uid=viewer_uid,
        tracking_secret=tracking_secret,
    )
    if not is_owner or viewer_role in ("workshop", "technician", "admin"):
        data.pop("completion_code", None)

    if viewer_role != "admin" and not is_owner:
        data.pop("tracking_secret", None)

    # Privacy for unauthenticated public view without secret
    if viewer_role == "public" and not is_owner:
        data["customer_phone"] = "***"
        data["address_text"] = f"{data.get('zone', '').upper()} Area"

    if data.get("assigned_shop_id"):
        sh = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (data["assigned_shop_id"],)).fetchone()
        data["assigned_shop"] = sanitize_shop(sh)
    else:
        data["assigned_shop"] = None

    if data.get("assigned_technician_id"):
        tp = conn.execute("SELECT * FROM technician_profiles WHERE id = ?", (data["assigned_technician_id"],)).fetchone()
        data["assigned_technician"] = dict(tp) if tp else None
    else:
        data["assigned_technician"] = None

    if distance_km is not None:
        data["distance_km"] = round(distance_km, 2)

    pending_qv = None
    if include_details:
        qvs = conn.execute(
            "SELECT * FROM quotation_versions WHERE booking_id = ? ORDER BY version_num ASC",
            (data["id"],),
        ).fetchall()
        versions = []
        for qv in qvs:
            q_dict = dict(qv)
            items = conn.execute("SELECT * FROM quotation_items WHERE quotation_version_id = ?", (qv["id"],)).fetchall()
            q_dict["items"] = [dict(i) for i in items]
            versions.append(q_dict)
            if q_dict.get("status") in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"):
                pending_qv = q_dict
        data["quotation_versions"] = versions

        hist = conn.execute(
            "SELECT * FROM booking_status_history WHERE booking_id = ? ORDER BY id ASC",
            (data["id"],),
        ).fetchall()
        data["status_history"] = [dict(h) for h in hist]

        photos = conn.execute(
            "SELECT * FROM work_photos WHERE booking_id = ? ORDER BY id ASC",
            (data["id"],),
        ).fetchall()
        data["work_photos"] = [dict(p) for p in photos]

        pays = conn.execute(
            "SELECT * FROM payments WHERE booking_id = ? ORDER BY id DESC",
            (data["id"],),
        ).fetchall()
        data["payments"] = [dict(p) for p in pays]

        comps = conn.execute("SELECT * FROM complaints WHERE booking_id = ? ORDER BY id DESC", (data["id"],)).fetchall()
        data["complaints"] = [dict(c) for c in comps]

        w_claims = conn.execute("SELECT * FROM warranty_claims WHERE booking_id = ? ORDER BY id DESC", (data["id"],)).fetchall()
        data["warranty_claims"] = [dict(w) for w in w_claims]
    else:
        pq = conn.execute(
            """
            SELECT * FROM quotation_versions
            WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')
            ORDER BY version_num DESC LIMIT 1
            """,
            (data["id"],),
        ).fetchone()
        if pq:
            pending_qv = dict(pq)

    data["pending_quotation"] = pending_qv
    data["proposed_total"] = int(pending_qv["new_total"]) if pending_qv else totals["total"]
    return data


def find_active_unpaid_booking(conn, user_id=None, phone=""):
    rows = conn.execute(
        "SELECT * FROM bookings WHERE status NOT IN ('COMPLETED', 'CANCELLED', 'REJECTED', 'REFUNDED') OR payment_status != 'VERIFIED' ORDER BY id DESC"
    ).fetchall()
    norm = normalize_phone(phone)
    for r in rows:
        # Ignore completed+rejected/cancelled or legacy GC-1001 if already paid
        if r["status"] in TERMINAL_STATUSES and r["payment_status"] == "VERIFIED":
            continue
        if r["status"] in ("CANCELLED", "REJECTED", "REFUNDED"):
            continue
        if user_id and r["user_id"] == user_id:
            return r
        if norm and normalize_phone(r["customer_phone"]) == norm:
            return r
    return None


def compute_workshop_score(conn, shop_row, dist_km):
    """Score workshops by distance, verification status, availability, and active workload."""
    active_cnt = conn.execute(
        "SELECT COUNT(*) FROM bookings WHERE assigned_shop_id = ? AND status NOT IN ('COMPLETED', 'CANCELLED', 'REJECTED', 'REFUNDED')",
        (shop_row["id"],),
    ).fetchone()[0]
    ver_bonus = 0 if shop_row["verification_status"] == "VERIFIED" else 8
    avail_bonus = 0 if shop_row["is_available"] else 15
    return dist_km + (active_cnt * 2.5) + ver_bonus + avail_bonus


class AppHandler(SimpleHTTPRequestHandler):

    def log_message(self, format, *args):
        # Avoid leaking sensitive query params in logs
        pass

    def _client_ip(self):
        fwd = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        return fwd or (self.client_address[0] if self.client_address else "local")

    def _is_https(self):
        return self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def _get_session(self):
        cookie_header = self.headers.get("Cookie", "")
        token = ""
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("gc_session="):
                token = part[len("gc_session="):]
                break
        if not token:
            return None
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE token = ?", (token,)).fetchone()
            if not row:
                return None
            if row["expires_at"] < now_iso():
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                return None
            return dict(row)

    def _create_session(self, role, user_id=None, shop_id=None, technician_id=None, username="", conn=None):
        token = secrets.token_hex(32)
        csrf_token = secrets.token_hex(24)
        exp = (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds")
        sql = """
            INSERT INTO sessions (token, user_id, role, shop_id, technician_id, username, csrf_token, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (token, user_id, role, shop_id, technician_id, username, csrf_token, exp, now_iso())
        if conn is not None:
            conn.execute(sql, params)
        else:
            with get_conn() as c:
                c.execute(sql, params)
        return token, csrf_token

    def _clear_session(self):
        cookie_header = self.headers.get("Cookie", "")
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("gc_session="):
                token = part[len("gc_session="):]
                with get_conn() as conn:
                    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def _check_csrf_if_authenticated(self, sess):
        """Enforce X-CSRF-Token on state-changing requests when using cookie auth."""
        if not sess:
            return True
        sent = self.headers.get("X-CSRF-Token", "").strip()
        if not sent or not hmac.compare_digest(sent, sess["csrf_token"]):
            self.send_json({"error": "Invalid or missing CSRF token. Refresh the page and retry."}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def _require_role(self, allowed_roles):
        sess = self._get_session()
        if sess and sess["role"] in allowed_roles:
            return sess
        accept = self.headers.get("Accept", "")
        if "text/html" in accept and self.command == "GET":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login")
            self.end_headers()
        else:
            self.send_json({"error": "Authorisation required."}, HTTPStatus.UNAUTHORIZED if not sess else HTTPStatus.FORBIDDEN)
        return None

    def send_response(self, code, message=None):
        self._has_cache_control = False
        super().send_response(code, message)

    def send_header(self, keyword, value):
        if keyword.lower() == "cache-control":
            self._has_cache_control = True
        super().send_header(keyword, value)

    def end_headers(self):
        if not getattr(self, "_has_cache_control", False):
            clean = urllib.parse.urlparse(self.path).path.lower()
            if clean in ("", "/", "/login", "/workshop", "/technician", "/admin") or clean.endswith((".html", ".js", ".css")):
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
        super().end_headers()

    def send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json_with_cookie(self, payload, token, csrf_token, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        sec = "; Secure" if self._is_https() else ""
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Set-Cookie", f"gc_session={token}; HttpOnly; Path=/; SameSite=Strict{sec}")
        self.send_header("Set-Cookie", f"gc_csrf={csrf_token}; Path=/; SameSite=Strict{sec}")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0 or length > 10 * 1024 * 1024:
            return None
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def translate_path(self, path):
        clean_path = urllib.parse.urlparse(path).path
        if clean_path in ("/admin", "/admin.html"):
            return os.path.join(PUBLIC_DIR, "admin.html")
        if clean_path in ("/workshop", "/workshop.html"):
            return os.path.join(PUBLIC_DIR, "workshop.html")
        if clean_path in ("/technician", "/technician.html"):
            return os.path.join(PUBLIC_DIR, "technician.html")
        if clean_path in ("/login", "/login.html"):
            return os.path.join(PUBLIC_DIR, "login.html")
        if clean_path in ("/", ""):
            return os.path.join(PUBLIC_DIR, "index.html")
        rel = clean_path.lstrip("/").replace("/", os.sep)
        return os.path.join(PUBLIC_DIR, rel)

    def _can_view_upload(self, filename, sess, tracking_secret):
        rel = f"/uploads/{filename}"
        with get_conn() as conn:
            # Check work_photos or bookings columns
            b = conn.execute(
                """
                SELECT b.* FROM bookings b
                LEFT JOIN work_photos wp ON wp.booking_id = b.id
                WHERE b.photo_path = ? OR b.before_photo_path = ? OR b.after_photo_path = ? OR wp.file_path = ?
                LIMIT 1
                """,
                (rel, rel, rel, rel),
            ).fetchone()
            if not b:
                # Could be technician profile avatar
                tp = conn.execute("SELECT id FROM technician_profiles WHERE photo_path = ?", (rel,)).fetchone()
                return bool(tp)
            if sess:
                if sess["role"] == "admin":
                    return True
                if sess["role"] == "workshop" and sess["shop_id"] == b["assigned_shop_id"]:
                    return True
                if sess["role"] == "technician" and sess["technician_id"] == b["assigned_technician_id"]:
                    return True
            if is_booking_customer_owner(conn, b, sess=sess, tracking_secret=tracking_secret):
                return True
        return False

    # ── GET ──────────────────────────────────────────────────────────────────

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        sess = self._get_session()

        # Protect private uploaded photos!
        if path.startswith("/uploads/"):
            fname = os.path.basename(path[len("/uploads/"):])
            t_sec = qs.get("secret", [""])[0]
            if not self._can_view_upload(fname, sess, t_sec):
                return self.send_json({"error": "Not authorised to view this file."}, HTTPStatus.FORBIDDEN)
            full_file = os.path.join(UPLOADS_DIR, fname)
            if not os.path.isfile(full_file):
                return self.send_json({"error": "File not found."}, HTTPStatus.NOT_FOUND)
            ext = os.path.splitext(fname)[1].lower()
            ctype = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
            with open(full_file, "rb") as f:
                raw = f.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, max-age=300")
            self.end_headers()
            self.wfile.write(raw)
            return

        # Role-protected HTML & API routes
        if path in ("/admin", "/admin.html") or path.startswith("/api/admin/") or path in ("/api/bookings", "/api/shops"):
            if not self._require_role({"admin"}):
                return
        if path in ("/workshop", "/workshop.html") or path.startswith("/api/workshop/"):
            if not self._require_role({"workshop"}):
                return
        if path in ("/technician", "/technician.html") or path.startswith("/api/technician/"):
            if not self._require_role({"technician"}):
                return

        if path == "/api/health":
            return self.send_json({"ok": True, "brand": "Mech", "hours": "8:00 AM - 11:00 PM", "zones": ["bashundhara", "dhanmondi"]})

        if path == "/api/catalog":
            with get_conn() as conn:
                services = [dict(r) for r in conn.execute("SELECT * FROM service_catalog WHERE is_active = 1 ORDER BY rowid ASC").fetchall()]
                visit_fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                return self.send_json({"services": services, "visit_fees": visit_fees, "membership_plans": plans})

        if path == "/api/ads":
            include_all = qs.get("all", [""])[0] == "1" and sess and sess["role"] == "admin"
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT * FROM ads ORDER BY id DESC" if include_all else "SELECT * FROM ads WHERE is_active = 1 ORDER BY id ASC"
                ).fetchall()
                return self.send_json({"ads": [dict(r) for r in rows]})

        if path == "/api/auth/config":
            with get_conn() as conn:
                return self.send_json({"google_client_id": get_google_client_id(conn)})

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
                        "shop_name": r["shop_name"] or "Mech Partner Workshop",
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
            with get_conn() as conn:
                plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                g_cid = get_google_client_id(conn)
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
                        if sess["role"] == "customer":
                            link_customer_bookings_by_phone(conn, u["id"], u["phone"])
                        user_data = sanitize_user(u)
                        mem_status = get_user_membership_summary(conn, u["id"])
                        vehicles = [
                            dict(v)
                            for v in conn.execute("SELECT * FROM vehicle_profiles WHERE user_id = ? ORDER BY id DESC", (u["id"],)).fetchall()
                        ]
                        norm = normalize_phone(u["phone"])
                        rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
                        for r in rows:
                            if r["user_id"] == u["id"] or (norm and normalize_phone(r["customer_phone"]) == norm):
                                sb = serialize_booking(conn, r, viewer_role=sess["role"], viewer_uid=u["id"])
                                history.append(sb)
                                if not active_booking and (sb["status"] not in TERMINAL_STATUSES or sb["payment_status"] != "VERIFIED"):
                                    active_booking = sb

                return self.send_json({
                    "authenticated": True,
                    "role": sess["role"],
                    "username": sess["username"],
                    "shop_id": sess.get("shop_id"),
                    "technician_id": sess.get("technician_id"),
                    "csrf_token": sess["csrf_token"],
                    "user": user_data,
                    "vehicles": vehicles,
                    "services_taken": len(history),
                    "completed_count": sum(1 for h in history if h["status"] == "COMPLETED"),
                    "unrated_completed": [
                        {"booking_code": h["booking_code"], "issue_category": h["issue_category"], "vehicle_type": h["vehicle_type"], "vehicle_model": h.get("vehicle_model") or "", "shop_name": h.get("assigned_shop", {}).get("shop_name") if h.get("assigned_shop") else ""}
                        for h in history
                        if h["status"] == "COMPLETED" and not h.get("rating_score")
                    ],
                    "active_booking": active_booking,
                    "history": history,
                    "membership_plans": plans,
                    "membership_status": mem_status,
                    "google_client_id": g_cid,
                })

        if path == "/api/bookings/track":
            code = (qs.get("code", [""])[0]).strip().upper()
            phone = (qs.get("phone", [""])[0]).strip()
            t_sec = (qs.get("secret", [""])[0]).strip()
            v_role = sess["role"] if sess else "public"
            v_uid = sess.get("user_id") if sess else None
            with get_conn() as conn:
                row = None
                if code:
                    row = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                elif phone:
                    digits = re.sub(r"\D", "", phone)[-8:]
                    for r in conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall():
                        if digits and digits in re.sub(r"\D", "", r["customer_phone"]):
                            # Require login or tracking secret for phone lookup unless admin
                            if (sess and (sess["role"] == "admin" or r["user_id"] == v_uid)) or (
                                t_sec and hmac.compare_digest(str(r["tracking_secret"]), t_sec)
                            ):
                                row = r
                                break
                            # Return limited non-PII status snapshot for unauthenticated phone query
                            row = r
                            break
                if not row:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role=v_role, viewer_uid=v_uid, tracking_secret=t_sec)})

        # ── Invoice endpoint ─────────────────────────────────────────────────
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
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                if not shop:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                s_lat = shop["lat"] if shop["lat"] is not None else ZONE_COORDS.get(shop["zone"], (23.8103, 90.4125))[0]
                s_lng = shop["lng"] if shop["lng"] is not None else ZONE_COORDS.get(shop["zone"], (23.8103, 90.4125))[1]

                nearby = []
                if shop["is_online"] and not shop["is_suspended"]:
                    open_rows = conn.execute(
                        "SELECT * FROM bookings WHERE assigned_shop_id IS NULL AND status IN ('REQUESTED', 'SEARCHING_WORKSHOP') ORDER BY id DESC"
                    ).fetchall()
                    for r in open_rows:
                        if r["vehicle_type"] == "car" and not shop["supports_car"]:
                            continue
                        if r["vehicle_type"] == "bike" and not shop["supports_bike"]:
                            continue
                        b_lat = r["lat"] if r["lat"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[0]
                        b_lng = r["lng"] if r["lng"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[1]
                        dist = haversine_km(float(s_lat), float(s_lng), float(b_lat), float(b_lng))
                        if dist <= 25.0:
                            nearby.append((compute_workshop_score(conn, shop, dist), serialize_booking(conn, r, viewer_role="workshop", distance_km=dist)))
                    nearby.sort(key=lambda x: x[0])
                    nearby = [item for _, item in nearby]

                active_jobs = []
                for r in conn.execute("SELECT * FROM bookings WHERE assigned_shop_id = ? ORDER BY id DESC", (shop_id,)).fetchall():
                    b_lat = r["lat"] if r["lat"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[0]
                    b_lng = r["lng"] if r["lng"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[1]
                    dist = haversine_km(float(s_lat), float(s_lng), float(b_lat), float(b_lng))
                    active_jobs.append(serialize_booking(conn, r, viewer_role="workshop", distance_km=dist))

                techs = [
                    dict(t)
                    for t in conn.execute("SELECT * FROM technician_profiles WHERE shop_id = ? ORDER BY id DESC", (shop_id,)).fetchall()
                ]
                settlements = [
                    dict(st)
                    for st in conn.execute(
                        "SELECT ws.*, b.booking_code FROM workshop_settlements ws JOIN bookings b ON b.id = ws.booking_id WHERE ws.shop_id = ? ORDER BY ws.id DESC",
                        (shop_id,),
                    ).fetchall()
                ]
                return self.send_json({
                    "shop": sanitize_shop(shop),
                    "radius_km": 25,
                    "nearby_requests": nearby,
                    "active_jobs": active_jobs,
                    "technicians": techs,
                    "settlements": settlements,
                })

        # ── Technician GET endpoints (Strictly own assigned jobs only!) ──────
        if path == "/api/technician/jobs":
            tech_id = sess.get("technician_id")
            with get_conn() as conn:
                tp = conn.execute("SELECT * FROM technician_profiles WHERE id = ?", (tech_id,)).fetchone()
                if not tp:
                    return self.send_json({"error": "Technician profile not found."}, HTTPStatus.NOT_FOUND)
                shop = conn.execute("SELECT id, shop_name, phone, zone, address, verification_status FROM partner_shops WHERE id = ?", (tp["shop_id"],)).fetchone()
                rows = conn.execute(
                    "SELECT * FROM bookings WHERE assigned_technician_id = ? ORDER BY id DESC",
                    (tech_id,),
                ).fetchall()
                jobs = []
                for r in rows:
                    jb = serialize_booking(conn, r, viewer_role="technician")
                    # Hide workshop settlement/commission financial internals from technician
                    jb.pop("platform_commission", None)
                    jb.pop("shop_net_payout", None)
                    jobs.append(jb)
                return self.send_json({"technician": dict(tp), "shop": dict(shop) if shop else None, "jobs": jobs})

        # ── Admin GET endpoints ──────────────────────────────────────────────
        if path == "/api/bookings":
            zone = (qs.get("zone", [""])[0]).strip().lower()
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT * FROM bookings WHERE zone = ? ORDER BY id DESC" if zone in VALID_ZONES else "SELECT * FROM bookings ORDER BY id DESC",
                    ((zone,) if zone in VALID_ZONES else ()),
                ).fetchall()
                return self.send_json({"bookings": [serialize_booking(conn, r, viewer_role="admin") for r in rows]})

        if path == "/api/shops":
            with get_conn() as conn:
                rows = conn.execute("SELECT * FROM partner_shops ORDER BY zone ASC, id ASC").fetchall()
                return self.send_json({"shops": [sanitize_shop(r) for r in rows]})

        if path == "/api/admin/users":
            with get_conn() as conn:
                rows = conn.execute("SELECT * FROM users ORDER BY id DESC").fetchall()
                return self.send_json({"users": [sanitize_user(r) for r in rows]})

        if path == "/api/admin/technicians":
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT tp.*, ps.shop_name FROM technician_profiles tp LEFT JOIN partner_shops ps ON ps.id = tp.shop_id ORDER BY tp.id DESC"
                ).fetchall()
                return self.send_json({"technicians": [dict(r) for r in rows]})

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
                })

        if path == "/api/admin/analytics":
            with get_conn() as conn:
                total_bookings = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
                completed = conn.execute("SELECT COUNT(*) FROM bookings WHERE status = 'COMPLETED'").fetchone()[0]
                open_complaints = conn.execute("SELECT COUNT(*) FROM complaints WHERE status IN ('OPEN', 'INVESTIGATING')").fetchone()[0]
                pending_payments = conn.execute("SELECT COUNT(*) FROM payments WHERE status = 'PENDING_VERIFICATION'").fetchone()[0]
                verified_rev = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE status = 'VERIFIED'").fetchone()[0]
                audits = [dict(a) for a in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 40").fetchall()]
                return self.send_json({
                    "total_bookings": total_bookings,
                    "completed": completed,
                    "open_complaints": open_complaints,
                    "pending_payments": pending_payments,
                    "verified_revenue": verified_rev,
                    "ephemeral_storage": IS_EPHEMERAL_ENV,
                    "audit_logs": audits,
                })

        if path == "/api/admin/backup":
            zip_bytes = build_backup_zip_bytes()
            fname = f"mech_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(zip_bytes)))
            self.end_headers()
            self.wfile.write(zip_bytes)
            return

        return super().do_GET()

    # ── POST ─────────────────────────────────────────────────────────────────

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        sess = self._get_session()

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

        # Enforce CSRF for authenticated cookie sessions on state-changing API calls
        if path not in ("/api/login", "/api/register", "/api/auth/google") and sess:
            if not self._check_csrf_if_authenticated(sess):
                return

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
        if data is None:
            return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

        # ── Registration (Always role = 'customer', supports Gmail/Email or Username) ──
        if path == "/api/register":
            name = str(data.get("name", "")).strip()
            phone = str(data.get("phone", "")).strip()
            email = str(data.get("email", "")).strip().lower()
            raw_username = str(data.get("username", "")).strip().lower()
            password = str(data.get("password", "")).strip()
            def_zone = str(data.get("default_zone", "bashundhara")).strip().lower()
            def_addr = str(data.get("default_address", "")).strip()

            if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
                return self.send_json({"error": "Please enter a valid email / Gmail address."}, HTTPStatus.BAD_REQUEST)
            if not name or not phone or len(password) < 6:
                return self.send_json(
                    {"error": "Full name, mobile number, and a password (min 6 characters) are required."},
                    HTTPStatus.BAD_REQUEST,
                )

            with get_conn() as conn:
                if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ? AND email != ''", (email,)).fetchone():
                    return self.send_json({"error": "An account with this email / Gmail already exists. Please sign in."}, HTTPStatus.CONFLICT)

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
                    INSERT INTO users (name, phone, email, default_zone, default_address, username, password_hash, role, shop_id, membership_plan, membership_since, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'customer', NULL, 'free', ?, ?)
                    """,
                    (
                        name,
                        phone,
                        email,
                        def_zone if def_zone in VALID_ZONES else "bashundhara",
                        def_addr,
                        username,
                        hash_password(password),
                        t,
                        t,
                    ),
                )
                uid = cur.lastrowid
                link_customer_bookings_by_phone(conn, uid, phone)
                user = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
                token, csrf = self._create_session("customer", user_id=uid, username=username, conn=conn)
            return self.send_json_with_cookie({"user": user, "role": "customer", "csrf_token": csrf, "redirect": "/"}, token, csrf, HTTPStatus.CREATED)

        # ── Unified Login (Username, Gmail/Email, or Phone) with Rate Limiting ──
        if path == "/api/login":
            identifier = str(data.get("username", "")).strip()
            password = str(data.get("password", "")).strip()
            ip_key = f"{self._client_ip()}:{identifier.lower()}"

            with get_conn() as conn:
                att = conn.execute("SELECT * FROM login_attempts WHERE ip_key = ?", (ip_key,)).fetchone()
                if att and att["locked_until"] and att["locked_until"] > now_iso():
                    return self.send_json({"error": "Too many failed login attempts. Try again in 5 minutes."}, HTTPStatus.TOO_MANY_REQUESTS)

            # 1. Super-Admin env credentials
            if ADMIN_PASS and identifier == ADMIN_USER and hmac.compare_digest(password, ADMIN_PASS):
                with get_conn() as conn:
                    conn.execute("DELETE FROM login_attempts WHERE ip_key = ?", (ip_key,))
                token, csrf = self._create_session("admin", username=identifier)
                return self.send_json_with_cookie({"role": "admin", "csrf_token": csrf, "redirect": "/admin"}, token, csrf)

            # 2. Users table (customer / technician / workshop / admin — match username, Gmail/email, or phone)
            if identifier and password:
                with get_conn() as conn:
                    ident_low = identifier.lower()
                    norm_ph = normalize_phone(identifier)
                    u = conn.execute(
                        "SELECT * FROM users WHERE LOWER(username) = ? OR (email != '' AND LOWER(email) = ?) LIMIT 1",
                        (ident_low, ident_low),
                    ).fetchone()
                    if not u and len(norm_ph) >= 10:
                        for cand_u in conn.execute("SELECT * FROM users WHERE phone != '' ORDER BY id ASC").fetchall():
                            if normalize_phone(cand_u["phone"]) == norm_ph:
                                u = cand_u
                                break

                    if u and not u["is_suspended"] and verify_password(password, u["password_hash"]):
                        conn.execute("DELETE FROM login_attempts WHERE ip_key = ?", (ip_key,))
                        if u["role"] == "customer":
                            link_customer_bookings_by_phone(conn, u["id"], u["phone"])
                        tech_id = None
                        if u["role"] == "technician":
                            tp = conn.execute("SELECT id FROM technician_profiles WHERE user_id = ?", (u["id"],)).fetchone()
                            tech_id = tp["id"] if tp else None
                        redirect = {
                            "admin": "/admin",
                            "workshop": "/workshop",
                            "technician": "/technician",
                        }.get(u["role"], "/")
                        token, csrf = self._create_session(u["role"], user_id=u["id"], shop_id=u["shop_id"], technician_id=tech_id, username=u["username"], conn=conn)
                        return self.send_json_with_cookie(
                            {"role": u["role"], "user": sanitize_user(u), "csrf_token": csrf, "redirect": redirect},
                            token,
                            csrf,
                        )

                    prev_cnt = att["attempts"] if att else 0
                    new_cnt = prev_cnt + 1
                    locked = (datetime.now() + timedelta(minutes=5)).isoformat(timespec="seconds") if new_cnt >= 5 else ""
                    conn.execute(
                        "INSERT INTO login_attempts (ip_key, attempts, locked_until, updated_at) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(ip_key) DO UPDATE SET attempts = ?, locked_until = ?, updated_at = ?",
                        (ip_key, new_cnt, locked, now_iso(), new_cnt, locked, now_iso()),
                    )

            return self.send_json({"error": "Invalid email, username, or password."}, HTTPStatus.UNAUTHORIZED)

        # ── Official Google Sign-In (OAuth ID Token Verification) ────────────
        if path == "/api/auth/google":
            cred = str(data.get("credential", "")).strip()
            if not cred:
                return self.send_json({"error": "Google credential token required."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                g_cid = get_google_client_id(conn)
                if not g_cid:
                    return self.send_json(
                        {"error": "Google OAuth Client ID is not configured yet. Sign in with your Gmail & password, or set GOOGLE_CLIENT_ID in Admin Settings."},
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
                    "SELECT * FROM users WHERE (google_sub != '' AND google_sub = ?) OR (email != '' AND LOWER(email) = ?) LIMIT 1",
                    (g_sub, g_email),
                ).fetchone()
                if u:
                    if u["is_suspended"]:
                        return self.send_json({"error": "Account is suspended."}, HTTPStatus.FORBIDDEN)
                    conn.execute(
                        "UPDATE users SET google_sub = ?, email = ?, avatar_url = COALESCE(NULLIF(?, ''), avatar_url) WHERE id = ?",
                        (g_sub, g_email, g_pic, u["id"]),
                    )
                    u = conn.execute("SELECT * FROM users WHERE id = ?", (u["id"],)).fetchone()
                else:
                    uname = derive_unique_username(conn, g_email)
                    t = now_iso()
                    cur = conn.execute(
                        """
                        INSERT INTO users (name, phone, email, google_sub, avatar_url, default_zone, username, password_hash, role, membership_plan, membership_since, created_at)
                        VALUES (?, '', ?, ?, ?, 'bashundhara', ?, ?, 'customer', 'free', ?, ?)
                        """,
                        (g_name, g_email, g_sub, g_pic, uname, hash_password(secrets.token_hex(16)), t, t),
                    )
                    u = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()

                tech_id = None
                if u["role"] == "technician":
                    tp = conn.execute("SELECT id FROM technician_profiles WHERE user_id = ?", (u["id"],)).fetchone()
                    tech_id = tp["id"] if tp else None
                redirect = {"admin": "/admin", "workshop": "/workshop", "technician": "/technician"}.get(u["role"], "/")
                token, csrf = self._create_session(u["role"], user_id=u["id"], shop_id=u["shop_id"], technician_id=tech_id, username=u["username"], conn=conn)
                return self.send_json_with_cookie(
                    {"role": u["role"], "user": sanitize_user(u), "csrf_token": csrf, "redirect": redirect},
                    token,
                    csrf,
                )

        # ── Customer Vehicles ────────────────────────────────────────────────
        if path == "/api/customer/vehicles":
            s = self._require_role({"customer"})
            if not s:
                return
            v_type = str(data.get("vehicle_type", "")).strip().lower()
            brand_model = str(data.get("brand_model", "")).strip()
            plate = str(data.get("plate_number", "")).strip()
            year = str(data.get("year", "")).strip()
            notes = str(data.get("notes", "")).strip()
            if v_type not in VALID_VEHICLES or not brand_model:
                return self.send_json({"error": "Vehicle type and brand/model are required."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                cur = conn.execute(
                    "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, plate_number, year, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (s["user_id"], v_type, brand_model, plate, year, notes, now_iso()),
                )
                vp = dict(conn.execute("SELECT * FROM vehicle_profiles WHERE id = ?", (cur.lastrowid,)).fetchone())
                return self.send_json({"vehicle": vp}, HTTPStatus.CREATED)

        # ── Customer Membership Subscription & Payment Verification ──────────
        if path == "/api/customer/membership":
            s = self._require_role({"customer"})
            if not s:
                return
            plan = str(data.get("plan", "")).strip().lower()
            method = str(data.get("payment_method", "bKash_Manual")).strip()
            tx_ref = str(data.get("transaction_ref", "")).strip()
            sender_phone = str(data.get("sender_phone", "")).strip()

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

                # Replace any previous unverified request so user doesn't create duplicates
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
            subtotal = max(0, int(data.get("subtotal") or 0))
            phone = str(data.get("phone", "")).strip()
            with get_conn() as conn:
                v, disc, err = validate_voucher(conn, code, subtotal, user_id=sess["user_id"] if sess else None, phone=phone)
                if err:
                    return self.send_json({"error": err}, HTTPStatus.BAD_REQUEST)
                return self.send_json({"voucher": dict(v), "discount": disc})

        # ── Create Booking (Requires Customer Login + Server-side pricing + V1 quote) ─
        if path == "/api/bookings":
            if not sess or not sess.get("user_id"):
                return self.send_json(
                    {"error": "Please sign in or create your customer account to confirm and request a mechanic.", "login_required": True},
                    HTTPStatus.UNAUTHORIZED,
                )
            if sess["role"] != "customer":
                return self.send_json(
                    {"error": f"Signed in as {sess['role']} ({sess['username']}). Please sign in with a Customer account to request a mechanic."},
                    HTTPStatus.FORBIDDEN,
                )

            uid = sess["user_id"]
            customer_name = str(data.get("customer_name", "")).strip()
            customer_phone = str(data.get("customer_phone", "")).strip()
            zone = str(data.get("zone", "")).strip().lower()
            service_mode = str(data.get("service_mode", "")).strip().lower()
            vehicle_type = str(data.get("vehicle_type", "")).strip().lower()
            vehicle_model = str(data.get("vehicle_model", "")).strip()
            vehicle_plate = str(data.get("vehicle_plate", "")).strip()
            vehicle_profile_id = data.get("vehicle_profile_id")
            save_to_garage = bool(data.get("save_vehicle_to_garage", False))
            service_id = str(data.get("service_id", "")).strip()
            issue_category = str(data.get("issue_category", "")).strip()
            issue_notes = str(data.get("issue_notes", "")).strip()
            address_text = str(data.get("address_text", "")).strip()
            landmark = str(data.get("landmark", "")).strip()
            scheduled_date = str(data.get("scheduled_date", "")).strip()
            scheduled_slot = str(data.get("scheduled_slot", "")).strip()
            payment_method = str(data.get("payment_method", "bKash_Manual")).strip()
            voucher_code = str(data.get("voucher_code", "")).strip().upper()
            bill_condition_accepted = bool(data.get("bill_condition_accepted", False))
            lat = data.get("lat")
            lng = data.get("lng")

            with get_conn() as conn:
                u_row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                if not customer_name and u_row:
                    customer_name = u_row["name"]
                if not customer_phone and u_row:
                    customer_phone = u_row["phone"]

                if not customer_name or not customer_phone or not address_text or not (issue_category or service_id):
                    return self.send_json({"error": "Name, phone, issue, and location are required."}, HTTPStatus.BAD_REQUEST)
                if not bill_condition_accepted:
                    return self.send_json({"error": "You must accept that final repair cost may change after inspection."}, HTTPStatus.BAD_REQUEST)
                if zone not in VALID_ZONES or service_mode not in VALID_MODES or vehicle_type not in VALID_VEHICLES:
                    return self.send_json({"error": "Invalid zone, service mode, or vehicle type."}, HTTPStatus.BAD_REQUEST)

                # Save missing profile phone / default address back to customer profile automatically
                if u_row:
                    upd_phone = u_row["phone"] or customer_phone
                    upd_addr = u_row["default_address"] or address_text
                    upd_land = u_row["default_landmark"] or landmark
                    conn.execute(
                        "UPDATE users SET phone = ?, default_zone = ?, default_address = ?, default_landmark = ? WHERE id = ?",
                        (upd_phone, zone, upd_addr, upd_land, uid),
                    )

                # If customer chose a saved vehicle, verify ownership and pull model if blank
                resolved_vp_id = None
                if vehicle_profile_id:
                    vp_row = conn.execute("SELECT * FROM vehicle_profiles WHERE id = ? AND user_id = ?", (int(vehicle_profile_id), uid)).fetchone()
                    if vp_row:
                        resolved_vp_id = vp_row["id"]
                        vehicle_type = vp_row["vehicle_type"]
                        if not vehicle_model:
                            vehicle_model = f"{vp_row['brand_model']}{' (' + vp_row['plate_number'] + ')' if vp_row['plate_number'] else ''}"
                elif save_to_garage and vehicle_model:
                    vp_cur = conn.execute(
                        "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, plate_number, year, notes, created_at) VALUES (?, ?, ?, ?, '', '', ?)",
                        (uid, vehicle_type, vehicle_model, vehicle_plate, now_iso()),
                    )
                    resolved_vp_id = vp_cur.lastrowid

                active_existing = find_active_unpaid_booking(conn, user_id=uid, phone=customer_phone)
                if active_existing:
                    return self.send_json(
                        {
                            "error": f"Active booking {active_existing['booking_code']} is still open/unpaid. Complete and pay for it before creating a new booking.",
                            "active_booking_code": active_existing["booking_code"],
                        },
                        HTTPStatus.CONFLICT,
                    )

                # Never trust frontend price — look up service_catalog and visit_fees from DB!
                svc_row = None
                if service_id:
                    svc_row = conn.execute("SELECT * FROM service_catalog WHERE id = ? AND is_active = 1", (service_id,)).fetchone()
                if not svc_row and issue_category:
                    svc_row = conn.execute(
                        "SELECT * FROM service_catalog WHERE LOWER(title) = ? AND vehicle = ? LIMIT 1",
                        (issue_category.lower(), vehicle_type),
                    ).fetchone()

                service_price = int(svc_row["price"]) if svc_row else 300
                final_issue_title = svc_row["title"] if svc_row else issue_category
                final_svc_id = svc_row["id"] if svc_row else ""

                visit_fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                base_visit_fee = int(visit_fees.get(service_mode, {}).get(vehicle_type, 0))
                mem = get_membership_benefits(conn, uid, base_visit_fee, service_price)

                subtotal = mem["visit_fee"] + service_price
                eligible_for_voucher = max(0, subtotal - mem["membership_discount"])
                voucher_discount = 0
                applied_voucher = ""
                v_row = None
                if voucher_code:
                    v_row, voucher_discount, v_err = validate_voucher(conn, voucher_code, eligible_for_voucher, user_id=uid, phone=customer_phone)
                    if v_err:
                        return self.send_json({"error": v_err}, HTTPStatus.BAD_REQUEST)
                    applied_voucher = v_row["code"]

                totals = compute_totals(mem["visit_fee"], 0, service_price, 0, 0, mem["membership_discount"], voucher_discount)
                booking_code = generate_booking_code(conn)
                invoice_number = f"INV-{booking_code}"
                tracking_secret = secrets.token_hex(12)
                completion_code = f"{random.randint(1000, 9999)}"
                default_slot = "Immediate SOS" if service_mode == "roadside" else ("Workshop Bay" if service_mode == "in_workshop" else "04:00 PM - 06:00 PM")
                t = now_iso()

                photo_path = ""
                if data.get("photo_data"):
                    try:
                        photo_path = save_photo_data_url(data["photo_data"], booking_code, tag="cust")
                    except ValueError as e:
                        return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                cur = conn.execute(
                    """
                    INSERT INTO bookings (
                        user_id, vehicle_profile_id, service_id, booking_code, tracking_secret, completion_code,
                        customer_name, customer_phone, zone, service_mode, vehicle_type, vehicle_model,
                        issue_category, issue_notes, address_text, landmark, lat, lng, scheduled_date, scheduled_slot,
                        photo_path, before_photo_path, current_quote_version, visit_fee, service_issue_price,
                        labor_cost, voucher_code, voucher_discount, membership_discount, membership_free_visit_used,
                        quote_note, quote_status, bill_condition_accepted, escalated_to_shop, payment_method,
                        payment_status, invoice_number, warranty_days, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, 'ESTIMATE', 1, ?, ?, 'UNPAID', ?, ?, 'SEARCHING_WORKSHOP', ?, ?)
                    """,
                    (
                        uid,
                        resolved_vp_id,
                        final_svc_id,
                        booking_code,
                        tracking_secret,
                        completion_code,
                        customer_name,
                        customer_phone,
                        zone,
                        service_mode,
                        vehicle_type,
                        vehicle_model,
                        final_issue_title,
                        issue_notes,
                        address_text,
                        landmark,
                        float(lat) if lat not in (None, "") else None,
                        float(lng) if lng not in (None, "") else None,
                        scheduled_date,
                        scheduled_slot or default_slot,
                        photo_path,
                        photo_path,
                        totals["visit_fee"],
                        service_price,
                        totals["labor_cost"],
                        applied_voucher,
                        totals["voucher_discount"],
                        totals["membership_discount"],
                        mem["free_visit_used"],
                        "Initial service estimate",
                        1 if service_mode == "in_workshop" else 0,
                        payment_method if payment_method in ("Cash", "bKash_Manual", "Nagad_Manual", "bKash", "Nagad") else "bKash_Manual",
                        invoice_number,
                        max(mem["warranty_days"], int(svc_row["warranty_days"]) if svc_row else 3),
                        t,
                        t,
                    ),
                )
                b_id = cur.lastrowid

                # Record Estimate V1 in quotation_versions + items
                qv_cur = conn.execute(
                    """
                    INSERT INTO quotation_versions
                    (booking_id, version_num, previous_total, visit_fee, parts_cost, labor_cost, inspection_charge, other_charges,
                     membership_discount, voucher_discount, new_total, reason, status, created_by_user_id, created_by_role, created_by_name, created_at)
                    VALUES (?, 1, 0, ?, 0, ?, 0, 0, ?, ?, ?, 'Initial booking estimate', 'ESTIMATE', ?, ?, ?, ?)
                    """,
                    (
                        b_id, totals["visit_fee"], totals["labor_cost"], totals["membership_discount"],
                        totals["voucher_discount"], totals["total"], uid, "customer", customer_name, t,
                    ),
                )
                qv_id = qv_cur.lastrowid
                if totals["visit_fee"] > 0:
                    conn.execute("INSERT INTO quotation_items (quotation_version_id, item_type, description, amount) VALUES (?, 'visit', 'Visit Fee', ?)", (qv_id, totals["visit_fee"]))
                conn.execute("INSERT INTO quotation_items (quotation_version_id, item_type, description, amount) VALUES (?, 'labor', ?, ?)", (qv_id, final_issue_title, totals["labor_cost"]))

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
                    conn.execute("UPDATE vouchers SET used_count = used_count + 1 WHERE id = ?", (v_row["id"],))

                record_status_change(conn, b_id, "REQUESTED", "SEARCHING_WORKSHOP", uid, "customer", customer_name, "Booking created and broadcast to nearby workshops")

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b_id,)).fetchone()
                serialized = serialize_booking(conn, row, viewer_role="customer", viewer_uid=uid, tracking_secret=tracking_secret)
                return self.send_json({"booking": serialized, "tracking_secret": tracking_secret}, HTTPStatus.CREATED)

        # ── Customer Cancel Booking ──────────────────────────────────────────
        match_cancel = re.match(r"^/api/bookings/([^/]+)/cancel$", path)
        if match_cancel:
            code = urllib.parse.unquote(match_cancel.group(1)).upper()
            reason = str(data.get("reason", "Cancelled by customer")).strip()
            t_sec = str(data.get("tracking_secret", "")).strip()
            if sess and sess["role"] in ("workshop", "technician"):
                return self.send_json(
                    {"error": f"Signed in as {sess['role']} ({sess['username']}). Switch to a Customer account or Incognito window to cancel as customer."},
                    HTTPStatus.FORBIDDEN,
                )
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                is_owner = is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec)
                if not is_owner and (not sess or sess["role"] != "admin"):
                    return self.send_json({"error": "Not authorised to cancel this booking."}, HTTPStatus.FORBIDDEN)
                if b["status"] in ("REPAIR_IN_PROGRESS", "COMPLETION_SUBMITTED", "COMPLETED"):
                    return self.send_json({"error": "Cannot cancel after repair work has begun."}, HTTPStatus.BAD_REQUEST)
                old_v = conn.execute("SELECT voucher_id FROM voucher_redemptions WHERE booking_id = ?", (b["id"],)).fetchall()
                conn.execute("DELETE FROM voucher_redemptions WHERE booking_id = ?", (b["id"],))
                for ov in old_v:
                    sync_voucher_used_count(conn, ov["voucher_id"])
                conn.execute("UPDATE bookings SET status = 'CANCELLED', updated_at = ? WHERE id = ?", (now_iso(), b["id"]))
                record_status_change(conn, b["id"], b["status"], "CANCELLED", sess.get("user_id") if sess else None, sess["role"] if sess else "customer", b["customer_name"], reason)
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Quotation Response (Approve w/ Consent / Reject / Clarify) ──
        match_qresp = re.match(r"^/api/bookings/([^/]+)/quote-response$", path)
        if match_qresp:
            code = urllib.parse.unquote(match_qresp.group(1)).upper()
            action = str(data.get("action", "")).strip().lower()  # approve | reject | clarify
            note = str(data.get("note", "")).strip()
            t_sec = str(data.get("tracking_secret", "")).strip()
            if action not in ("approve", "reject", "clarify"):
                return self.send_json({"error": "Action must be approve, reject, or clarify."}, HTTPStatus.BAD_REQUEST)
            if sess and sess["role"] in ("workshop", "technician", "admin"):
                return self.send_json(
                    {"error": f"This browser is signed in as {sess['role']} ({sess['username']}). Please sign in as the Customer (or use an Incognito window) to confirm updated billing consent."},
                    HTTPStatus.FORBIDDEN,
                )
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                is_owner = is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec)
                if not is_owner:
                    return self.send_json({"error": "Only the customer who owns this booking can respond to quotations."}, HTTPStatus.FORBIDDEN)
                if b["quote_status"] not in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"):
                    return self.send_json({"error": "No quotation is currently awaiting your response."}, HTTPStatus.BAD_REQUEST)

                if action == "approve":
                    if not data.get("updated_consent_accepted"):
                        return self.send_json(
                            {"error": "Please confirm your consent to the updated billing breakdown before approving."},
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
                    conn.execute("UPDATE bookings SET quote_status = 'CLARIFICATION_REQUESTED', status = 'QUOTE_PENDING_CUSTOMER', updated_at = ? WHERE id = ?", (t, b["id"]))
                    record_status_change(conn, b["id"], b["status"], "QUOTE_PENDING_CUSTOMER", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Customer requested clarification: {note}")
                else:
                    # Reject: keep bookings' approved bill untouched; only mark the proposed version REJECTED!
                    t = now_iso()
                    b_st = "DISPUTED" if data.get("dispute") else "INSPECTION_IN_PROGRESS"
                    conn.execute(
                        """
                        UPDATE quotation_versions
                        SET status = 'REJECTED', customer_action_by = ?, customer_action_at = ?, customer_note = ?
                        WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')
                        """,
                        (sess.get("user_id") if sess else b["user_id"], t, note, b["id"]),
                    )
                    conn.execute("UPDATE bookings SET quote_status = 'REJECTED', status = ?, updated_at = ? WHERE id = ?", (b_st, t, b["id"]))
                    record_status_change(conn, b["id"], b["status"], b_st, sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Customer rejected revised quotation {note}".strip())
                    log_audit(conn, sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], "QUOTATION_REJECTED", "booking", b["booking_code"], note or "Rejected revised quote")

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
                if b["payment_status"] in ("PENDING_VERIFICATION", "VERIFIED"):
                    return self.send_json({"error": "Cannot apply voucher after payment has been submitted."}, HTTPStatus.BAD_REQUEST)

                # Validate against pending quote subtotal if a revised quote is currently pending, else approved subtotal
                pq = conn.execute(
                    "SELECT * FROM quotation_versions WHERE booking_id = ? AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED') ORDER BY version_num DESC LIMIT 1",
                    (b["id"],),
                ).fetchone()
                approved_sub_after_mem = max(
                    0,
                    int(b["visit_fee"]) + int(b["parts_cost"]) + int(b["labor_cost"]) + int(b["inspection_charge"]) + int(b["other_charges"]) - int(b["membership_discount"] or 0),
                )
                check_sub = approved_sub_after_mem
                if pq:
                    check_sub = max(
                        approved_sub_after_mem,
                        int(pq["visit_fee"]) + int(pq["parts_cost"]) + int(pq["labor_cost"]) + int(pq["inspection_charge"]) + int(pq["other_charges"]) - int(pq["membership_discount"] or 0),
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

                # Also recalculate pending quotation's voucher discount & new_total if one is awaiting approval
                if pq:
                    pq_sub_after_mem = max(
                        0,
                        int(pq["visit_fee"]) + int(pq["parts_cost"]) + int(pq["labor_cost"]) + int(pq["inspection_charge"]) + int(pq["other_charges"]) - int(pq["membership_discount"] or 0),
                    )
                    pq_disc = compute_voucher_discount(v_row, pq_sub_after_mem)
                    pq_tot = compute_totals(pq["visit_fee"], pq["parts_cost"], pq["labor_cost"], pq["inspection_charge"], pq["other_charges"], pq["membership_discount"], pq_disc)
                    conn.execute(
                        "UPDATE quotation_versions SET voucher_discount = ?, new_total = ? WHERE id = ?",
                        (pq_tot["voucher_discount"], pq_tot["total"], pq["id"]),
                    )

                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Upload Work Photos (Customer, Workshop, Technician) ──────────────
        match_photos = re.match(r"^/api/bookings/([^/]+)/photos$", path)
        if match_photos:
            code = urllib.parse.unquote(match_photos.group(1)).upper()
            photo_type = str(data.get("photo_type", "BEFORE_SERVICE")).strip().upper()
            caption = str(data.get("caption", "")).strip()
            if photo_type not in ("CUSTOMER_ISSUE", "BEFORE_SERVICE", "AFTER_SERVICE"):
                return self.send_json({"error": "Invalid photo type."}, HTTPStatus.BAD_REQUEST)
            if not sess or sess["role"] not in ("workshop", "technician", "admin"):
                return self.send_json({"error": "Only authorised workshop, technician, or admin can upload service photos."}, HTTPStatus.FORBIDDEN)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if sess["role"] == "workshop" and b["assigned_shop_id"] != sess["shop_id"]:
                    return self.send_json({"error": "Booking not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
                if sess["role"] == "technician" and b["assigned_technician_id"] != sess["technician_id"]:
                    return self.send_json({"error": "Booking not assigned to you."}, HTTPStatus.FORBIDDEN)

                try:
                    fpath = save_photo_data_url(data.get("photo_data", ""), b["booking_code"], tag=photo_type.lower())
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                if not fpath:
                    return self.send_json({"error": "Photo data required."}, HTTPStatus.BAD_REQUEST)

                t = now_iso()
                conn.execute(
                    "INSERT INTO work_photos (booking_id, photo_type, file_path, uploaded_by_user_id, uploaded_by_role, caption, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (b["id"], photo_type, fpath, sess.get("user_id"), sess["role"], caption, t),
                )
                if photo_type == "BEFORE_SERVICE":
                    conn.execute("UPDATE bookings SET before_photo_path = ?, updated_at = ? WHERE id = ?", (fpath, t, b["id"]))
                elif photo_type == "AFTER_SERVICE":
                    conn.execute("UPDATE bookings SET after_photo_path = ?, updated_at = ? WHERE id = ?", (fpath, t, b["id"]))
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role=sess["role"], viewer_uid=sess.get("user_id"))})

        # ── Submit Completion with OTP (Workshop / Technician) ───────────────
        match_comp = re.match(r"^/api/bookings/([^/]+)/submit-completion$", path)
        if match_comp:
            if not sess or sess["role"] not in ("workshop", "technician", "admin"):
                return self.send_json({"error": "Authorisation required."}, HTTPStatus.FORBIDDEN)
            code = urllib.parse.unquote(match_comp.group(1)).upper()
            entered_otp = str(data.get("otp", "")).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if sess["role"] == "workshop" and b["assigned_shop_id"] != sess["shop_id"]:
                    return self.send_json({"error": "Not assigned to your workshop."}, HTTPStatus.FORBIDDEN)
                if sess["role"] == "technician" and b["assigned_technician_id"] != sess["technician_id"]:
                    return self.send_json({"error": "Not assigned to you."}, HTTPStatus.FORBIDDEN)
                if b["quote_status"] in ("PENDING_CUSTOMER", "REJECTED", "CLARIFICATION_REQUESTED"):
                    return self.send_json({"error": "Cannot submit completion while a quotation awaits customer approval."}, HTTPStatus.BAD_REQUEST)
                if b["otp_attempts"] >= 5 and sess["role"] != "admin":
                    return self.send_json({"error": "OTP locked after 5 wrong attempts. Contact Admin to reset."}, HTTPStatus.TOO_MANY_REQUESTS)

                # Enforce mandatory before/after photos if service requires them
                svc = conn.execute("SELECT photos_required FROM service_catalog WHERE id = ?", (b["service_id"],)).fetchone() if b["service_id"] else None
                if svc and svc["photos_required"]:
                    if not b["before_photo_path"] or not b["after_photo_path"]:
                        return self.send_json({"error": "Both Before-Service and After-Service photos are mandatory before completion."}, HTTPStatus.BAD_REQUEST)

                if not entered_otp or not hmac.compare_digest(entered_otp, b["completion_code"]):
                    new_att = int(b["otp_attempts"]) + 1
                    conn.execute("UPDATE bookings SET otp_attempts = ?, updated_at = ? WHERE id = ?", (new_att, now_iso(), b["id"]))
                    return self.send_json({"error": f"Invalid 4-digit OTP ({5 - new_att} attempts remaining)."}, HTTPStatus.BAD_REQUEST)

                t = now_iso()
                w_days = int(b["warranty_days"] or 3)
                w_exp = (datetime.now() + timedelta(days=w_days)).strftime("%Y-%m-%d")
                w_terms = f"{w_days}-day Mech Workmanship Warranty on approved repair items; excludes physical damage or unrelated wear."
                conn.execute(
                    """
                    UPDATE bookings
                    SET otp_verified = 1, status = 'CUSTOMER_CONFIRMATION_PENDING', warranty_expires_at = ?, warranty_terms = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (w_exp, w_terms, t, b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "CUSTOMER_CONFIRMATION_PENDING", sess.get("user_id"), sess["role"], sess["username"], "Completion submitted with valid customer OTP")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role=sess["role"], viewer_uid=sess.get("user_id"))})

        # ── Customer Submit Payment (Cash or Manual Digital Ref) ─────────────
        match_pay = re.match(r"^/api/bookings/([^/]+)/submit-payment$", path)
        if match_pay:
            code = urllib.parse.unquote(match_pay.group(1)).upper()
            method = str(data.get("payment_method", "Cash")).strip()
            tx_ref = str(data.get("transaction_ref", "")).strip()
            t_sec = str(data.get("tracking_secret", "")).strip()
            if method not in ("Cash", "bKash_Manual", "Nagad_Manual"):
                return self.send_json({"error": "Invalid payment method."}, HTTPStatus.BAD_REQUEST)
            if method != "Cash" and len(tx_ref) < 4:
                return self.send_json({"error": "Please enter the bKash/Nagad Transaction ID for verification."}, HTTPStatus.BAD_REQUEST)
            if sess and sess["role"] in ("workshop", "technician"):
                return self.send_json(
                    {"error": f"Signed in as {sess['role']} ({sess['username']}). Switch to the Customer account to submit payment."},
                    HTTPStatus.FORBIDDEN,
                )

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                is_owner = is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec)
                if not is_owner:
                    return self.send_json({"error": "Not authorised."}, HTTPStatus.FORBIDDEN)
                if b["payment_status"] in ("PENDING_VERIFICATION", "VERIFIED"):
                    return self.send_json({"error": "Payment has already been submitted for verification."}, HTTPStatus.BAD_REQUEST)
                if b["quote_status"] in ("PENDING_CUSTOMER", "REJECTED", "CLARIFICATION_REQUESTED"):
                    return self.send_json({"error": "Please approve or resolve the quotation before paying."}, HTTPStatus.BAD_REQUEST)
                if not b["otp_verified"]:
                    return self.send_json({"error": "Technician must verify your 4-digit completion OTP after finishing repair before payment."}, HTTPStatus.BAD_REQUEST)

                totals = compute_totals(b["visit_fee"], b["parts_cost"], b["labor_cost"], b["inspection_charge"], b["other_charges"], b["membership_discount"], b["voucher_discount"])
                t = now_iso()
                conn.execute(
                    """
                    INSERT INTO payments (booking_id, invoice_number, payment_method, transaction_ref, amount, status, submitted_by_user_id, created_at)
                    VALUES (?, ?, ?, ?, ?, 'PENDING_VERIFICATION', ?, ?)
                    """,
                    (b["id"], b["invoice_number"] or f"INV-{b['booking_code']}", method, tx_ref or "CASH_AT_SPOT", totals["total"], sess.get("user_id") if sess else b["user_id"], t),
                )
                conn.execute(
                    "UPDATE bookings SET payment_method = ?, payment_status = 'PENDING_VERIFICATION', updated_at = ? WHERE id = ?",
                    (method, t, b["id"]),
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Post-Completion Rating ──────────────────────────────────
        match_rate = re.match(r"^/api/bookings/([^/]+)/rate$", path)
        if match_rate:
            code = urllib.parse.unquote(match_rate.group(1)).upper()
            score = int(data.get("rating") or 0)
            comment = str(data.get("comment", "")).strip()
            t_sec = str(data.get("tracking_secret", "")).strip()
            if score < 1 or score > 5:
                return self.send_json({"error": "Rating must be between 1 and 5."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not is_booking_customer_owner(conn, b, sess=sess, tracking_secret=t_sec):
                    return self.send_json({"error": "Only the customer can rate this service."}, HTTPStatus.FORBIDDEN)
                if b["status"] != "COMPLETED":
                    return self.send_json({"error": "Ratings can only be submitted after booking is COMPLETED."}, HTTPStatus.BAD_REQUEST)
                conn.execute("UPDATE bookings SET rating_score = ?, rating_comment = ?, rated_at = ? WHERE id = ?", (score, comment, now_iso(), b["id"]))
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])})

        # ── Customer Complaint & Warranty Claim ──────────────────────────────
        match_comp_sub = re.match(r"^/api/bookings/([^/]+)/complaints$", path)
        if match_comp_sub:
            code = urllib.parse.unquote(match_comp_sub.group(1)).upper()
            cat = str(data.get("category", "BILLING_DISPUTE")).strip().upper()
            desc = str(data.get("description", "")).strip()
            t_sec = str(data.get("tracking_secret", "")).strip()
            if not desc:
                return self.send_json({"error": "Complaint description is required."}, HTTPStatus.BAD_REQUEST)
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
                if cat == "BILLING_DISPUTE" and b["status"] != "COMPLETED":
                    conn.execute("UPDATE bookings SET status = 'DISPUTED', updated_at = ? WHERE id = ?", (now_iso(), b["id"]))
                    record_status_change(conn, b["id"], b["status"], "DISPUTED", sess.get("user_id") if sess else b["user_id"], "customer", b["customer_name"], f"Dispute opened: {desc}")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])}, HTTPStatus.CREATED)

        match_wc_sub = re.match(r"^/api/bookings/([^/]+)/warranty-claim$", path)
        if match_wc_sub:
            code = urllib.parse.unquote(match_wc_sub.group(1)).upper()
            desc = str(data.get("issue_description", "")).strip()
            t_sec = str(data.get("tracking_secret", "")).strip()
            if not desc:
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
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="customer", viewer_uid=row["user_id"], tracking_secret=row["tracking_secret"])}, HTTPStatus.CREATED)

        # ── Workshop Portal Actions ──────────────────────────────────────────
        match_ws_acc = re.match(r"^/api/workshop/bookings/([^/]+)/accept$", path)
        if match_ws_acc:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_acc.group(1)).upper()
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                if not shop or shop["is_suspended"]:
                    return self.send_json({"error": "Workshop is suspended."}, HTTPStatus.FORBIDDEN)
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if b["assigned_shop_id"] and b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Another workshop already accepted this job."}, HTTPStatus.CONFLICT)
                conn.execute("UPDATE bookings SET assigned_shop_id = ?, status = 'ACCEPTED', updated_at = ? WHERE id = ?", (s["shop_id"], now_iso(), b["id"]))
                record_status_change(conn, b["id"], b["status"], "ACCEPTED", s["user_id"], "workshop", shop["shop_name"], "Workshop accepted request")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        match_ws_rej = re.match(r"^/api/workshop/bookings/([^/]+)/reject$", path)
        if match_ws_rej:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_rej.group(1)).upper()
            reason = str(data.get("reason", "Workshop unavailable")).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if b["assigned_shop_id"] == s["shop_id"]:
                    conn.execute("UPDATE bookings SET assigned_shop_id = NULL, assigned_technician_id = NULL, status = 'SEARCHING_WORKSHOP', updated_at = ? WHERE id = ?", (now_iso(), b["id"]))
                    record_status_change(conn, b["id"], b["status"], "SEARCHING_WORKSHOP", s["user_id"], "workshop", s["username"], f"Workshop declined/released job: {reason}")
                else:
                    log_audit(conn, s["user_id"], "workshop", s["username"], "WORKSHOP_DECLINED_NEARBY", "booking", code, reason)
                return self.send_json({"ok": True})

        if path == "/api/workshop/technicians":
            s = self._require_role({"workshop"})
            if not s:
                return
            name = str(data.get("name", "")).strip()
            phone = str(data.get("phone", "")).strip()
            uname = str(data.get("username", "")).strip().lower()
            pwd = str(data.get("password", "mech123")).strip()
            skills = str(data.get("skills", "")).strip()
            vtypes = str(data.get("vehicle_types", "car,bike")).strip()
            yrs = max(0, int(data.get("experience_years") or 1))
            if not name or not phone or not uname or len(pwd) < 6:
                return self.send_json({"error": "Technician name, phone, username, and 6+ char password required."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                if conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (uname,)).fetchone():
                    return self.send_json({"error": "Username already exists."}, HTTPStatus.CONFLICT)
                t = now_iso()
                u_cur = conn.execute(
                    "INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at) VALUES (?, ?, ?, ?, 'technician', ?, 'free', ?)",
                    (name, phone, uname, hash_password(pwd), s["shop_id"], t),
                )
                tp_cur = conn.execute(
                    """
                    INSERT INTO technician_profiles (user_id, shop_id, name, phone, vehicle_types, skills, experience_years, verification_status, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'UNVERIFIED', 1, ?)
                    """,
                    (u_cur.lastrowid, s["shop_id"], name, phone, vtypes, skills, yrs, t),
                )
                return self.send_json({"technician": dict(conn.execute("SELECT * FROM technician_profiles WHERE id = ?", (tp_cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

        match_assign_tech = re.match(r"^/api/workshop/bookings/([^/]+)/assign-technician$", path)
        if match_assign_tech:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_assign_tech.group(1)).upper()
            tech_id = int(data.get("technician_id") or 0)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                tp = conn.execute("SELECT * FROM technician_profiles WHERE id = ? AND shop_id = ?", (tech_id, s["shop_id"])).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"] or not tp:
                    return self.send_json({"error": "Booking or technician not found for your workshop."}, HTTPStatus.NOT_FOUND)
                conn.execute(
                    "UPDATE bookings SET assigned_technician_id = ?, assigned_mechanic_name = ?, status = 'TECHNICIAN_ASSIGNED', updated_at = ? WHERE id = ?",
                    (tp["id"], tp["name"], now_iso(), b["id"]),
                )
                record_status_change(conn, b["id"], b["status"], "TECHNICIAN_ASSIGNED", s["user_id"], "workshop", s["username"], f"Assigned technician {tp['name']}")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # ── Workshop Confirm Initial Estimate (No Extra Charge) ──────────────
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
                if b["status"] in TERMINAL_STATUSES or b["payment_status"] == "VERIFIED":
                    return self.send_json({"error": "Booking is already closed or paid."}, HTTPStatus.BAD_REQUEST)
                if b["quote_status"] == "PENDING_CUSTOMER":
                    return self.send_json({"error": "A revised quotation is currently awaiting customer consent."}, HTTPStatus.BAD_REQUEST)
                t = now_iso()
                conn.execute(
                    "UPDATE quotation_versions SET status = 'APPROVED' WHERE booking_id = ? AND version_num = 1 AND status = 'ESTIMATE'",
                    (b["id"],),
                )
                next_st = "QUOTE_APPROVED" if b["status"] in ("ACCEPTED", "TECHNICIAN_ASSIGNED", "EN_ROUTE", "ARRIVED", "INSPECTION_IN_PROGRESS") else b["status"]
                conn.execute("UPDATE bookings SET quote_status = 'APPROVED', status = ?, updated_at = ? WHERE id = ?", (next_st, t, b["id"]))
                if next_st != b["status"]:
                    record_status_change(conn, b["id"], b["status"], next_st, s["user_id"], "workshop", s["username"], "Workshop confirmed initial estimate with no extra charges")
                log_audit(conn, s["user_id"], "workshop", s["username"], "ESTIMATE_CONFIRMED", "booking", code, "Confirmed initial estimate")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # ── Workshop Propose / Revise Quotation ──────────────────────────────
        match_ws_quote = re.match(r"^/api/workshop/bookings/([^/]+)/quotations$", path)
        if match_ws_quote:
            s = self._require_role({"workshop"})
            if not s:
                return
            code = urllib.parse.unquote(match_ws_quote.group(1)).upper()
            reason = str(data.get("reason", "")).strip()
            if not reason:
                return self.send_json({"error": "A clear explanation/reason for the revised quotation is mandatory."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_shop_id"] != s["shop_id"]:
                    return self.send_json({"error": "Booking not found for your workshop."}, HTTPStatus.NOT_FOUND)
                if b["status"] in TERMINAL_STATUSES or b["payment_status"] in ("PENDING_VERIFICATION", "VERIFIED"):
                    return self.send_json({"error": "Cannot revise billing after order is completed, cancelled, or payment submitted."}, HTTPStatus.BAD_REQUEST)
                create_quotation_version(
                    conn,
                    b,
                    actor_user_id=s["user_id"],
                    actor_role="workshop",
                    actor_name=s["username"],
                    parts_cost=data.get("parts_cost", b["parts_cost"]),
                    labor_cost=data.get("labor_cost", b["labor_cost"]),
                    inspection_charge=data.get("inspection_charge", b["inspection_charge"]),
                    other_charges=data.get("other_charges", b["other_charges"]),
                    reason=reason,
                    items=data.get("items"),
                    is_admin_correction=False,
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="workshop")})

        # ── Technician Submit Field Findings ─────────────────────────────────
        match_tech_rep = re.match(r"^/api/technician/jobs/([^/]+)/inspection$", path)
        if match_tech_rep:
            s = self._require_role({"technician"})
            if not s:
                return
            code = urllib.parse.unquote(match_tech_rep.group(1)).upper()
            findings = str(data.get("inspection_findings", "")).strip()
            extra = str(data.get("additional_problems", "")).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b or b["assigned_technician_id"] != s["technician_id"]:
                    return self.send_json({"error": "Job not assigned to you."}, HTTPStatus.FORBIDDEN)
                conn.execute(
                    "UPDATE bookings SET inspection_findings = ?, additional_problems = ?, updated_at = ? WHERE id = ?",
                    (findings, extra, now_iso(), b["id"]),
                )
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role="technician")})

        # ── Admin POST endpoints ─────────────────────────────────────────────
        if path.startswith("/api/admin/") or path in ("/api/shops", "/api/ads"):
            s = self._require_role({"admin"})
            if not s:
                return

            if path == "/api/shops":
                shop_name = str(data.get("shop_name", "")).strip()
                owner_name = str(data.get("owner_name", "")).strip()
                phone = str(data.get("phone", "")).strip()
                zone = str(data.get("zone", "")).strip().lower()
                address = str(data.get("address", "")).strip()
                username = str(data.get("username", "")).strip().lower()
                password = str(data.get("password", "")).strip()
                if not shop_name or not owner_name or not phone or zone not in VALID_ZONES or not address:
                    return self.send_json({"error": "All partner shop fields are required."}, HTTPStatus.BAD_REQUEST)
                z_lat, z_lng = ZONE_COORDS.get(zone, (23.8103, 90.4125))
                lat = float(data["lat"]) if data.get("lat") not in (None, "") else z_lat
                lng = float(data["lng"]) if data.get("lng") not in (None, "") else z_lng
                with get_conn() as conn:
                    if not username:
                        username = f"shop{(conn.execute('SELECT MAX(id) FROM partner_shops').fetchone()[0] or 0) + 1}"
                    if not password or len(password) < 6:
                        password = "mech123"
                    if conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (username,)).fetchone():
                        return self.send_json({"error": "Username already taken."}, HTTPStatus.CONFLICT)
                    t = now_iso()
                    # New workshops always start UNVERIFIED until Admin verifies docs!
                    cur = conn.execute(
                        """
                        INSERT INTO partner_shops
                        (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, is_available,
                         is_online, is_suspended, verification_status, payout_account, lat, lng, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 'UNVERIFIED', ?, ?, ?, ?)
                        """,
                        (
                            shop_name, owner_name, phone, zone, address,
                            1 if data.get("supports_car", True) else 0,
                            1 if data.get("supports_bike", True) else 0,
                            str(data.get("payout_account", "bKash / Bank")).strip(),
                            lat, lng, t,
                        ),
                    )
                    sid = cur.lastrowid
                    conn.execute(
                        "INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at) VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)",
                        (owner_name, phone, username, hash_password(password), sid, t),
                    )
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "SHOP_CREATED", "partner_shop", sid, f"{shop_name} (UNVERIFIED)")
                    return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone())}, HTTPStatus.CREATED)

            if path == "/api/ads":
                badge = str(data.get("badge", "PROMO")).strip() or "PROMO"
                title = str(data.get("title", "")).strip()
                subtitle = str(data.get("subtitle", "")).strip()
                if not title or not subtitle:
                    return self.send_json({"error": "Title and subtitle required."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    cur = conn.execute(
                        "INSERT INTO ads (badge, title, subtitle, cta_text, target_filter, bg_style, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                        (badge, title, subtitle, str(data.get("cta_text", "Book Now")).strip(), str(data.get("target_filter", "all")), str(data.get("bg_style", "orange")), now_iso()),
                    )
                    return self.send_json({"ad": dict(conn.execute("SELECT * FROM ads WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

            if path == "/api/admin/vouchers":
                code = str(data.get("code", "")).strip().upper()
                d_type = str(data.get("discount_type", "flat")).strip()
                d_val = max(0, int(data.get("discount_value") or 0))
                max_d = max(0, int(data.get("max_discount") or 0))
                u_lim = max(0, int(data.get("usage_limit") or 0))
                p_lim = max(0, int(data.get("per_user_limit") or 1))
                min_b = max(0, int(data.get("min_bill") or 0))
                exp = str(data.get("expires_at", "")).strip()
                desc = str(data.get("description", "")).strip()
                if not code or d_val <= 0:
                    return self.send_json({"error": "Code and discount value required."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    try:
                        cur = conn.execute(
                            "INSERT INTO vouchers (code, discount_type, discount_value, max_discount, usage_limit, per_user_limit, used_count, min_bill, expires_at, description, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 1, ?)",
                            (code, d_type if d_type in ("flat", "percent") else "flat", d_val, max_d, u_lim, p_lim, min_b, exp, desc, now_iso()),
                        )
                    except sqlite3.IntegrityError:
                        return self.send_json({"error": "Voucher code already exists."}, HTTPStatus.CONFLICT)
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "VOUCHER_CREATED", "voucher", code, desc)
                    return self.send_json({"voucher": dict(conn.execute("SELECT * FROM vouchers WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

            if path == "/api/admin/catalog":
                sid = str(data.get("id", "")).strip().lower()
                veh = str(data.get("vehicle", "bike")).strip().lower()
                title = str(data.get("title", "")).strip()
                title_bn = str(data.get("title_bn", title)).strip()
                desc = str(data.get("description", "")).strip()
                desc_bn = str(data.get("description_bn", desc)).strip()
                price = max(0, int(data.get("price") or 0))
                w_days = max(0, int(data.get("warranty_days") or 3))
                if not sid or veh not in VALID_VEHICLES or not title:
                    return self.send_json({"error": "Service id, vehicle type, and title required."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO service_catalog (id, vehicle, category_label, title, title_bn, description, description_bn, price, featured, tag, accent, icon, warranty_days, photos_required, is_active)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '#d95b26', 'wrench', ?, 1, 1)
                        ON CONFLICT(id) DO UPDATE SET price = excluded.price, title = excluded.title, description = excluded.description, warranty_days = excluded.warranty_days
                        """,
                        (sid, veh, "Bike Service" if veh == "bike" else "Car Service", title, title_bn, desc, desc_bn, price, 1 if data.get("featured") else 0, str(data.get("tag", "Service")), w_days),
                    )
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "CATALOG_UPSERT", "service", sid, f"price=৳{price}, warranty={w_days}d")
                    return self.send_json({"service": dict(conn.execute("SELECT * FROM service_catalog WHERE id = ?", (sid,)).fetchone())})

            match_adm_corr = re.match(r"^/api/admin/bookings/([^/]+)/bill-correction$", path)
            if match_adm_corr:
                code = urllib.parse.unquote(match_adm_corr.group(1)).upper()
                reason = str(data.get("reason", "")).strip()
                if not reason:
                    return self.send_json({"error": "Audit reason is mandatory for Admin bill corrections."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                    if not b:
                        return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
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
                        reason=reason,
                        is_admin_correction=True,
                    )
                    if "platform_commission" in data:
                        conn.execute("UPDATE bookings SET platform_commission = ? WHERE id = ?", (max(0, int(data["platform_commission"] or 0)), b["id"]))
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
                    conn.execute("UPDATE bookings SET completion_code = ?, otp_attempts = 0, updated_at = ? WHERE id = ?", (new_otp, now_iso(), b["id"]))
                    log_audit(conn, s.get("user_id"), "admin", s["username"], "OTP_RESET", "booking", code, "Reset locked OTP attempts")
                    return self.send_json({"ok": True})

            if path == "/api/admin/refunds":
                payment_id = data.get("payment_id")
                booking_code = str(data.get("booking_code", "")).strip().upper()
                amount = max(0, int(data.get("amount") or 0))
                reason = str(data.get("reason", "")).strip()
                if not booking_code or amount <= 0 or not reason:
                    return self.send_json({"error": "Booking code, amount, and reason required."}, HTTPStatus.BAD_REQUEST)
                with get_conn() as conn:
                    b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (booking_code,)).fetchone()
                    if not b:
                        return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                    cur = conn.execute(
                        "INSERT INTO refunds (payment_id, booking_id, amount, reason, status, processed_by_admin_id, created_at) VALUES (?, ?, ?, ?, 'REFUND_PENDING', ?, ?)",
                        (payment_id, b["id"], amount, reason, s.get("user_id"), now_iso()),
                    )
                    conn.execute("UPDATE bookings SET status = 'REFUND_PENDING', updated_at = ? WHERE id = ?", (now_iso(), b["id"]))
                    record_status_change(conn, b["id"], b["status"], "REFUND_PENDING", s.get("user_id"), "admin", s["username"], f"Refund initiated: ৳{amount} ({reason})")
                    return self.send_json({"refund": dict(conn.execute("SELECT * FROM refunds WHERE id = ?", (cur.lastrowid,)).fetchone())}, HTTPStatus.CREATED)

        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)

    # ── PATCH / PUT ──────────────────────────────────────────────────────────

    def do_PUT(self):
        return self.do_PATCH()

    def do_PATCH(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        sess = self._get_session()
        if not sess:
            return self.send_json({"error": "Authentication required."}, HTTPStatus.UNAUTHORIZED)
        if not self._check_csrf_if_authenticated(sess):
            return

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
        if data is None:
            return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

        # ── Customer Profile Update ──────────────────────────────────────────
        if path == "/api/customer/profile":
            s = self._require_role({"customer"})
            if not s:
                return
            name = str(data.get("name", "")).strip()
            phone = str(data.get("phone", "")).strip()
            email = str(data.get("email", "")).strip().lower()
            def_zone = str(data.get("default_zone", "bashundhara")).strip().lower()
            def_addr = str(data.get("default_address", "")).strip()
            def_land = str(data.get("default_landmark", "")).strip()
            if not name or not phone:
                return self.send_json({"error": "Name and mobile number are required."}, HTTPStatus.BAD_REQUEST)
            if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
                return self.send_json({"error": "Please enter a valid email address."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                if email and conn.execute("SELECT id FROM users WHERE LOWER(email) = ? AND id != ? AND email != ''", (email, s["user_id"])).fetchone():
                    return self.send_json({"error": "Email is already linked to another account."}, HTTPStatus.CONFLICT)
                conn.execute(
                    "UPDATE users SET name = ?, phone = ?, email = ?, default_zone = ?, default_address = ?, default_landmark = ? WHERE id = ?",
                    (name, phone, email, def_zone if def_zone in VALID_ZONES else "bashundhara", def_addr, def_land, s["user_id"]),
                )
                link_customer_bookings_by_phone(conn, s["user_id"], phone)
                u = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone())
                return self.send_json({"user": u})

        # ── Workshop Status & Job Progress ───────────────────────────────────
        if path == "/api/workshop/status":
            s = self._require_role({"workshop"})
            if not s:
                return
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone()
                is_online = 1 if data.get("is_online") else 0
                is_avail = 1 if data.get("is_available", is_online) else 0
                lat = float(data["lat"]) if data.get("lat") not in (None, "") else shop["lat"]
                lng = float(data["lng"]) if data.get("lng") not in (None, "") else shop["lng"]
                conn.execute("UPDATE partner_shops SET is_online = ?, is_available = ?, lat = ?, lng = ? WHERE id = ?", (is_online, is_avail, lat, lng, s["shop_id"]))
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (s["shop_id"],)).fetchone())})

        match_ws_prog = re.match(r"^/api/workshop/bookings/([^/]+)/status$", path)
        match_tech_prog = re.match(r"^/api/technician/jobs/([^/]+)/status$", path)
        if match_ws_prog or match_tech_prog:
            is_tech = bool(match_tech_prog)
            s = self._require_role({"technician"} if is_tech else {"workshop"})
            if not s:
                return
            code = urllib.parse.unquote((match_tech_prog or match_ws_prog).group(1)).upper()
            next_status = str(data.get("status", "")).strip().upper()
            note = str(data.get("note", "")).strip()
            allowed_field = {"EN_ROUTE", "ARRIVED", "INSPECTION_IN_PROGRESS", "REPAIR_IN_PROGRESS"}
            if next_status not in allowed_field:
                return self.send_json({"error": f"Allowed field transitions: {', '.join(sorted(allowed_field))}"}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if is_tech and b["assigned_technician_id"] != s.get("technician_id"):
                    return self.send_json({"error": "Job not assigned to you."}, HTTPStatus.FORBIDDEN)
                if not is_tech and b["assigned_shop_id"] != s.get("shop_id"):
                    return self.send_json({"error": "Job not assigned to your workshop."}, HTTPStatus.FORBIDDEN)

                # Critical business rule: cannot start additional chargeable repair if revised quote awaits customer approval or was rejected!
                if next_status == "REPAIR_IN_PROGRESS" and b["quote_status"] in ("PENDING_CUSTOMER", "REJECTED", "CLARIFICATION_REQUESTED"):
                    return self.send_json(
                        {"error": "Customer must approve the revised quotation before starting repair work."},
                        HTTPStatus.BAD_REQUEST,
                    )

                conn.execute("UPDATE bookings SET status = ?, updated_at = ? WHERE id = ?", (next_status, now_iso(), b["id"]))
                record_status_change(conn, b["id"], b["status"], next_status, s.get("user_id"), s["role"], s["username"], note or f"Updated by {s['role']}")
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
                return self.send_json({"booking": serialize_booking(conn, row, viewer_role=s["role"])})

        # ── Admin Routes ─────────────────────────────────────────────────────
        s = self._require_role({"admin"})
        if not s:
            return

        if path == "/api/admin/settings/visit-fees":
            with get_conn() as conn:
                fees = get_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
                for m in VALID_MODES:
                    if m in data and isinstance(data[m], dict):
                        for v in VALID_VEHICLES:
                            if v in data[m]:
                                fees[m][v] = max(0, int(data[m][v] or 0))
                set_setting(conn, "visit_fees", fees)
                log_audit(conn, s.get("user_id"), "admin", s["username"], "VISIT_FEES_UPDATED", "settings", "visit_fees", json.dumps(fees))
                return self.send_json({"visit_fees": fees})

        if path == "/api/admin/settings/membership":
            with get_conn() as conn:
                plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
                for pid in ("free", "silver", "gold"):
                    if pid in data and isinstance(data[pid], dict):
                        for k in ("price", "discount_pct", "free_visits", "warranty_days"):
                            if k in data[pid]:
                                plans[pid][k] = max(0, int(data[pid][k] or 0))
                set_setting(conn, "membership_plans", plans)
                log_audit(conn, s.get("user_id"), "admin", s["username"], "MEMBERSHIP_UPDATED", "settings", "membership_plans", json.dumps(plans))
                return self.send_json({"membership_plans": plans})

        if path == "/api/admin/settings/google-auth":
            g_cid = str(data.get("google_client_id", "")).strip()
            with get_conn() as conn:
                set_setting(conn, "google_client_id", g_cid)
                log_audit(conn, s.get("user_id"), "admin", s["username"], "GOOGLE_AUTH_UPDATED", "settings", "google_client_id", "Updated Google Client ID" if g_cid else "Cleared Google Client ID")
                return self.send_json({"google_client_id": g_cid})

        match_memsub_verify = re.match(r"^/api/admin/membership-subscriptions/(\d+)$", path)
        if match_memsub_verify:
            ms_id = int(match_memsub_verify.group(1))
            new_st = str(data.get("status", "")).strip().upper()
            note = str(data.get("admin_note", "")).strip()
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
                    exp = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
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
                log_audit(conn, s.get("user_id"), "admin", s["username"], "REVIEW_VISIBILITY_CHANGED", "booking", code, f"public={pub}")
                return self.send_json({"ok": True})

        match_user_role = re.match(r"^/api/admin/users/(\d+)/role$", path)
        if match_user_role:
            uid = int(match_user_role.group(1))
            new_role = str(data.get("role", "")).strip().lower()
            zone = str(data.get("zone", "bashundhara")).strip().lower()
            mem_plan = str(data.get("membership_plan", "")).strip().lower()
            if new_role not in VALID_ROLES:
                return self.send_json({"error": "Invalid role."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                if not u:
                    return self.send_json({"error": "User not found."}, HTTPStatus.NOT_FOUND)
                shop_id_val = u["shop_id"]
                if new_role == "workshop" and not shop_id_val:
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
                conn.execute("UPDATE users SET role = ?, shop_id = ? WHERE id = ?", (new_role, shop_id_val, uid))
                conn.execute("UPDATE sessions SET role = ?, shop_id = ? WHERE user_id = ?", (new_role, shop_id_val, uid))
                if mem_plan in ("free", "silver", "gold") and mem_plan != (u["membership_plan"] or "free"):
                    exp = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds") if mem_plan != "free" else ""
                    conn.execute("UPDATE users SET membership_plan = ?, membership_since = ?, membership_expires_at = ? WHERE id = ?", (mem_plan, now_iso(), exp, uid))
                log_audit(conn, s.get("user_id"), "admin", s["username"], "USER_ROLE_CHANGED", "user", uid, f"{u['username']} -> role={new_role}, plan={mem_plan or u['membership_plan']}")
                return self.send_json({"user": sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())})

        match_shop_verify = re.match(r"^/api/admin/shops/(\d+)/verify$", path)
        if match_shop_verify:
            sid = int(match_shop_verify.group(1))
            vstat = str(data.get("verification_status", "")).strip().upper()
            doc_note = str(data.get("verification_doc_note", "")).strip()
            susp = data.get("is_suspended")
            with get_conn() as conn:
                sh = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone()
                if not sh:
                    return self.send_json({"error": "Shop not found."}, HTTPStatus.NOT_FOUND)
                if vstat in ("UNVERIFIED", "PENDING_REVIEW", "VERIFIED", "REJECTED"):
                    conn.execute("UPDATE partner_shops SET verification_status = ?, verification_doc_note = ? WHERE id = ?", (vstat, doc_note or sh["verification_doc_note"], sid))
                if susp is not None:
                    conn.execute("UPDATE partner_shops SET is_suspended = ?, is_online = 0 WHERE id = ?", (1 if susp else 0, sid))
                log_audit(conn, s.get("user_id"), "admin", s["username"], "SHOP_VERIFICATION_UPDATED", "partner_shop", sid, f"status={vstat or sh['verification_status']}, suspended={susp}")
                return self.send_json({"shop": sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (sid,)).fetchone())})

        match_tech_verify = re.match(r"^/api/admin/technicians/(\d+)/verify$", path)
        if match_tech_verify:
            tid = int(match_tech_verify.group(1))
            vstat = str(data.get("verification_status", "")).strip().upper()
            with get_conn() as conn:
                tp = conn.execute("SELECT * FROM technician_profiles WHERE id = ?", (tid,)).fetchone()
                if not tp or vstat not in ("UNVERIFIED", "VERIFIED"):
                    return self.send_json({"error": "Invalid technician or status."}, HTTPStatus.BAD_REQUEST)
                conn.execute("UPDATE technician_profiles SET verification_status = ? WHERE id = ?", (vstat, tid))
                log_audit(conn, s.get("user_id"), "admin", s["username"], "TECH_VERIFICATION_UPDATED", "technician", tid, vstat)
                return self.send_json({"technician": dict(conn.execute("SELECT * FROM technician_profiles WHERE id = ?", (tid,)).fetchone())})

        match_pay_verify = re.match(r"^/api/admin/payments/(\d+)$", path)
        if match_pay_verify:
            pid = int(match_pay_verify.group(1))
            new_st = str(data.get("status", "")).strip().upper()
            note = str(data.get("verification_note", "")).strip()
            if new_st not in ("VERIFIED", "REJECTED"):
                return self.send_json({"error": "Status must be VERIFIED or REJECTED."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                p = conn.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
                if not p:
                    return self.send_json({"error": "Payment record not found."}, HTTPStatus.NOT_FOUND)
                if p["status"] == new_st:
                    return self.send_json({"payment": dict(p)})
                b = conn.execute("SELECT * FROM bookings WHERE id = ?", (p["booking_id"],)).fetchone()
                t = now_iso()
                conn.execute("UPDATE payments SET status = ?, verified_by_admin_id = ?, verification_note = ?, verified_at = ? WHERE id = ?", (new_st, s.get("user_id"), note, t, pid))
                if new_st == "VERIFIED":
                    conn.execute("UPDATE bookings SET payment_status = 'VERIFIED', status = 'COMPLETED', updated_at = ? WHERE id = ?", (t, b["id"]))
                    record_status_change(conn, b["id"], b["status"], "COMPLETED", s.get("user_id"), "admin", s["username"], f"Payment #{pid} verified; order completed")
                    if b["assigned_shop_id"]:
                        comm = int(b["platform_commission"] or 0)
                        net = max(0, int(p["amount"]) - comm)
                        conn.execute(
                            """
                            INSERT INTO workshop_settlements (booking_id, shop_id, gross_amount, platform_commission, net_shop_payout, status, created_at)
                            VALUES (?, ?, ?, ?, ?, 'PENDING', ?)
                            ON CONFLICT(booking_id) DO UPDATE SET gross_amount = excluded.gross_amount, platform_commission = excluded.platform_commission, net_shop_payout = excluded.net_shop_payout
                            """,
                            (b["id"], b["assigned_shop_id"], p["amount"], comm, net, t),
                        )
                    if b["assigned_technician_id"]:
                        conn.execute("UPDATE technician_profiles SET completed_jobs = completed_jobs + 1 WHERE id = ?", (b["assigned_technician_id"],))
                else:
                    conn.execute("UPDATE bookings SET payment_status = 'REJECTED', updated_at = ? WHERE id = ?", (t, b["id"]))
                log_audit(conn, s.get("user_id"), "admin", s["username"], f"PAYMENT_{new_st}", "payment", pid, note)
                return self.send_json({"payment": dict(conn.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone())})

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
            res_note = str(data.get("admin_resolution", "")).strip()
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
            note = str(data.get("admin_note", "")).strip()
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
                if "status" in data and data["status"] in VALID_STATUSES:
                    fields["status"] = data["status"]
                if "assigned_shop_id" in data:
                    fields["assigned_shop_id"] = int(data["assigned_shop_id"]) if data["assigned_shop_id"] else None
                if "assigned_technician_id" in data:
                    tid = int(data["assigned_technician_id"]) if data["assigned_technician_id"] else None
                    fields["assigned_technician_id"] = tid
                    if tid:
                        tp = conn.execute("SELECT name FROM technician_profiles WHERE id = ?", (tid,)).fetchone()
                        if tp:
                            fields["assigned_mechanic_name"] = tp["name"]
                if "assigned_mechanic_name" in data:
                    fields["assigned_mechanic_name"] = str(data["assigned_mechanic_name"]).strip()
                if "platform_commission" in data:
                    fields["platform_commission"] = max(0, int(data["platform_commission"] or 0))
                if "shop_payout_status" in data and data["shop_payout_status"] in ("PENDING", "SETTLED", "pending", "settled"):
                    norm_ps = data["shop_payout_status"].upper()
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

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        sess = self._get_session()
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
        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    init_db()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"Mech server listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
