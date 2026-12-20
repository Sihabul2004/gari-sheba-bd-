"""Native Django Views for MECH HTML Portals, Static Assets, Uploads & SEO."""
import hashlib
import html
import json
import os
import threading
from http import HTTPStatus
from django.http import HttpResponse, HttpResponsePermanentRedirect
from django.middleware.csrf import get_token
from django.views.decorators.http import require_GET

from core.db import UPLOADS_DIR, get_conn, load_media_file
from core.http import check_rate_limit, get_session, json_response, require_role
from core.services import (
    ADMIN_PATH,
    PUBLIC_DIR,
    STATIC_MIME_TYPES,
    is_booking_customer_owner,
)


_ASSET_MEM_CACHE = {}
_ASSET_MEM_LOCK = threading.Lock()


def _read_public_asset_cached(real_target):
    st = os.stat(real_target)
    mtime = st.st_mtime_ns
    with _ASSET_MEM_LOCK:
        cached = _ASSET_MEM_CACHE.get(real_target)
        if cached and cached[0] == mtime:
            return cached[1], cached[2]
    with open(real_target, "rb") as f:
        raw = f.read()
    etag = f'"{hashlib.md5(raw).hexdigest()[:16]}"'
    with _ASSET_MEM_LOCK:
        _ASSET_MEM_CACHE[real_target] = (mtime, raw, etag)
    return raw, etag


def _can_view_upload(filename, sess, tracking_secret):
    rel = f"/uploads/{filename}"
    if filename.startswith("svc_"):
        return True
    with get_conn(readonly=True) as conn:
        if conn.execute("SELECT 1 FROM service_catalog WHERE image_path = ? LIMIT 1", (rel,)).fetchone():
            return True
        if filename.startswith(("ws_logo_", "ws_cover_", "ws_gal_")):
            ws_pub = conn.execute(
                "SELECT 1 FROM partner_shops WHERE logo_path = ? OR cover_path = ? OR gallery_json LIKE ? LIMIT 1",
                (rel, rel, f"%{rel}%"),
            ).fetchone()
            if ws_pub:
                return True
        if filename.startswith("ws_lic_"):
            ws_lic = conn.execute("SELECT id FROM partner_shops WHERE license_photo_path = ? LIMIT 1", (rel,)).fetchone()
            if ws_lic and sess and (sess["role"] == "admin" or (sess["role"] == "workshop" and sess["shop_id"] == ws_lic["id"])):
                return True
            return False
        if filename.startswith("veh_"):
            vp = conn.execute("SELECT id, user_id FROM vehicle_profiles WHERE photo_path = ? LIMIT 1", (rel,)).fetchone()
            if vp and sess:
                if sess["role"] == "admin" or (sess["role"] == "customer" and sess["user_id"] == vp["user_id"]):
                    return True
                if sess["role"] == "workshop":
                    has_job = conn.execute(
                        "SELECT 1 FROM bookings WHERE vehicle_profile_id = ? AND assigned_shop_id = ? LIMIT 1",
                        (vp["id"], sess["shop_id"]),
                    ).fetchone()
                    if has_job:
                        return True
            return False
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
            for dr in conn.execute("SELECT booking_id, photo_paths_json FROM diagnosis_reports").fetchall():
                if rel in (dr["photo_paths_json"] or ""):
                    b = conn.execute("SELECT * FROM bookings WHERE id = ?", (dr["booking_id"],)).fetchone()
                    break
        if not b:
            for ho in conn.execute("SELECT booking_id, handover_photo_paths_json FROM vehicle_handovers").fetchall():
                if rel in (ho["handover_photo_paths_json"] or ""):
                    b = conn.execute("SELECT * FROM bookings WHERE id = ?", (ho["booking_id"],)).fetchone()
                    break
        if not b:
            return False
        if sess:
            if sess["role"] == "admin":
                return True
            if sess["role"] == "workshop" and sess["shop_id"] == b["assigned_shop_id"]:
                return True
        if is_booking_customer_owner(conn, b, sess=sess, tracking_secret=tracking_secret):
            return True
    return False


@require_GET
def serve_robots(request):
    body = b"User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /admin\nDisallow: /workshop\n"
    resp = HttpResponse(body, content_type="text/plain; charset=utf-8")
    resp["Cache-Control"] = "public, max-age=3600"
    return resp


@require_GET
def serve_upload(request, filename):
    rl = check_rate_limit(request, "uploads", 240, 60)
    if rl:
        return rl
    fname = os.path.basename(filename)
    sess = get_session(request)
    t_sec = request.GET.get("secret", "")
    if not _can_view_upload(fname, sess, t_sec):
        return json_response({"error": "Not authorised to view this file."}, HTTPStatus.FORBIDDEN)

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
        return json_response({"error": "File not found."}, HTTPStatus.NOT_FOUND)
    resp = HttpResponse(raw, content_type=ctype)
    resp["Cache-Control"] = "private, max-age=300"
    return resp


@require_GET
def serve_public_asset(request, **_kwargs):
    clean_path = request.path
    if clean_path in ("/v3", "/v3.html"):
        return HttpResponsePermanentRedirect("/")
    if clean_path in ("/technician", "/technician.html", "/technician.js") or clean_path.startswith("/api/"):
        return json_response({"error": "Not found."}, HTTPStatus.NOT_FOUND)

    public_map = {
        "": "index.html",
        "/": "index.html",
        "/index.html": "index.html",
        "/manifest.json": "manifest.json",
        "/sw.js": "sw.js",
        "/login": "login.html",
        "/login.html": "login.html",
        "/login.js": "login.js",
        "/styles.css": "styles.css",
        "/ui-components.js": "ui-components.js",
        "/i18n.js": "i18n.js",
        "/app.js": "app.js",
        "/logo.jpg": "logo.jpg",
        "/hero-bay.webp": "hero-bay.webp",
        "/favicon.ico": "logo.jpg",
    }
    workshop_map = {
        "/workshop": "workshop.html",
        "/workshop.html": "workshop.html",
        "/workshop.js": "workshop.js",
    }
    admin_map = {
        ADMIN_PATH: "admin.html",
        "/admin.js": "admin.js",
    }
    if ADMIN_PATH == "/admin":
        admin_map["/admin.html"] = "admin.html"

    target_name = None
    if clean_path in public_map:
        target_name = public_map[clean_path]
    elif clean_path in workshop_map:
        ws_sess, err_resp = require_role(request, {"workshop"})
        if err_resp:
            return err_resp
        target_name = workshop_map[clean_path]
    elif clean_path in admin_map:
        sess = get_session(request)
        if not sess or sess["role"] != "admin":
            return json_response({"error": "Not found."}, HTTPStatus.NOT_FOUND)
        target_name = admin_map[clean_path]
    else:
        return json_response({"error": "Not found."}, HTTPStatus.NOT_FOUND)

    real_target = os.path.realpath(os.path.join(PUBLIC_DIR, target_name))
    if not real_target.startswith(PUBLIC_DIR + os.sep) or not os.path.isfile(real_target):
        return json_response({"error": "Not found."}, HTTPStatus.NOT_FOUND)

    ext = os.path.splitext(real_target)[1].lower()
    ctype = STATIC_MIME_TYPES.get(ext, "application/octet-stream")
    raw, etag = _read_public_asset_cached(real_target)

    if target_name == "index.html":
        get_token(request)
        try:
            from marketplace.views_public import build_home_bootstrap_dict

            boot_dict = build_home_bootstrap_dict(request)
            boot_attr = html.escape(json.dumps(boot_dict, separators=(",", ":"), ensure_ascii=False), quote=True)
            meta_bytes = f'<meta name="mech-boot" content="{boot_attr}" />\n</head>'.encode("utf-8")
            raw = raw.replace(b"</head>", meta_bytes, 1)
        except Exception:
            pass
        resp = HttpResponse(raw, content_type=ctype)
        resp["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp["Pragma"] = "no-cache"
        return resp

    if (request.META.get("HTTP_IF_NONE_MATCH") or "").strip() == etag:
        resp = HttpResponse(status=HTTPStatus.NOT_MODIFIED)
        resp["ETag"] = etag
        resp["Cache-Control"] = "public, max-age=86400" if ext in (".jpg", ".jpeg", ".png", ".webp", ".ico") else "public, max-age=3600, stale-while-revalidate=86400"
        return resp

    resp = HttpResponse(raw, content_type=ctype)
    resp["ETag"] = etag
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".ico"):
        resp["Cache-Control"] = "public, max-age=86400"
    elif ext in (".css", ".js"):
        resp["Cache-Control"] = "public, max-age=3600, stale-while-revalidate=86400"
    else:
        get_token(request)
        resp["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp["Pragma"] = "no-cache"
    return resp


def api_fallback_view(request, **_kwargs):
    """Return consistent JSON 404 for unknown /api/* paths."""
    return json_response({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)
