"""HTTP Request/Response, Session Cookie, CSRF, and Rate-Limiting helpers for Django views."""
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
from datetime import datetime, timedelta
from functools import wraps
from http import HTTPStatus
from django.contrib.auth import logout as django_logout
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware, RejectRequest, get_token

from core.db import dhaka_now, get_conn, now_iso
from core.middleware import is_https_request
from core.services import (
    RATE_LIMITER,
    VALID_ROLES,
    _cache_session_del,
    _cache_session_get,
    _cache_session_set,
)


def _valid_ip_str(raw):
    try:
        return str(ipaddress.ip_address(str(raw or "").strip()))
    except ValueError:
        return ""


def client_ip(request):
    """
    Resolve client IP safely without trusting spoofed left-most X-Forwarded-For entries.
    Only reads X-Forwarded-For (from the right, matching configured proxy hops) when behind a trusted proxy.
    """
    remote = _valid_ip_str(request.META.get("REMOTE_ADDR", "")) or (request.META.get("REMOTE_ADDR") or "").strip()
    trust_proxy = bool(
        os.environ.get("RENDER")
        or os.environ.get("RENDER_EXTERNAL_URL")
        or os.environ.get("TRUST_PROXY_HEADERS", "").strip() == "1"
        or os.environ.get("TRUSTED_PROXY_COUNT", "").strip()
    )
    if trust_proxy:
        try:
            hops = max(1, int(os.environ.get("TRUSTED_PROXY_COUNT", "1") or "1"))
        except ValueError:
            hops = 1
        xff = (request.META.get("HTTP_X_FORWARDED_FOR") or "").strip()
        if xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            if parts:
                idx = max(0, len(parts) - hops)
                cand = _valid_ip_str(parts[idx])
                if cand:
                    return cand
    return remote or "local"


def check_rate_limit(request, bucket, max_requests, window_seconds, key=None):
    rl_key = str(key or "").strip().lower() or client_ip(request)
    allowed, retry_after = RATE_LIMITER.allow(bucket, rl_key, max_requests, window_seconds)
    if not allowed:
        resp = JsonResponse(
            {"error": "Too many requests. Please slow down and try again shortly."},
            status=HTTPStatus.TOO_MANY_REQUESTS,
            json_dumps_params={"ensure_ascii": False},
        )
        resp["Retry-After"] = str(retry_after)
        resp["Cache-Control"] = "no-store"
        return resp
    return None


def json_response(payload, status=HTTPStatus.OK):
    resp = JsonResponse(payload, status=int(status), json_dumps_params={"ensure_ascii": False})
    resp["Cache-Control"] = "no-store"
    return resp


def json_with_cookie(request, payload, token, csrf_token, status=HTTPStatus.OK):
    resp = json_response(payload, status=status)
    if request is not None and hasattr(request, "session") and request.session.get("mech_role"):
        get_token(request)
        return resp
    sec = is_https_request(request)
    resp.set_cookie("gc_session", token, httponly=True, path="/", samesite="Strict", secure=sec)
    resp.set_cookie("gc_csrf", csrf_token, httponly=False, path="/", samesite="Strict", secure=sec)
    return resp


def read_json_body(request):
    raw = request.body
    if not raw or len(raw) > 10 * 1024 * 1024:
        return None
    return json.loads(raw.decode("utf-8"))


def get_session(request):
    dj_sess = getattr(request, "session", None)
    if dj_sess is not None:
        role = dj_sess.get("mech_role")
        if role in VALID_ROLES:
            return {
                "token": dj_sess.session_key or "",
                "user_id": dj_sess.get("mech_user_id"),
                "role": role,
                "shop_id": dj_sess.get("mech_shop_id"),
                "technician_id": None,
                "username": dj_sess.get("mech_username", ""),
                "csrf_token": get_token(request),
            }

    token = (request.COOKIES.get("gc_session") or "").strip()
    if not token:
        return None
    cached = _cache_session_get(token)
    if cached is not None:
        if cached.get("expires_at", "") >= now_iso() and cached.get("role") in VALID_ROLES:
            return cached
        _cache_session_del(token=token)
    with get_conn(readonly=True) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE token = ?", (token,)).fetchone()
        if not row:
            return None
        if row["expires_at"] < now_iso() or row["role"] not in VALID_ROLES:
            _cache_session_del(token=token)
            return None
        sess_dict = dict(row)
        sess_dict["_legacy_csrf"] = True
        _cache_session_set(token, sess_dict)
        return sess_dict


def create_session(role, user_id=None, shop_id=None, username="", conn=None, request=None):
    if request is not None and hasattr(request, "session"):
        from core.auth import login_mech_session
        return login_mech_session(
            request,
            role=role,
            user_id=user_id,
            shop_id=shop_id,
            username=username,
            conn=conn,
        )

    token = secrets.token_hex(32)
    csrf_token = secrets.token_hex(24)
    exp = (dhaka_now() + timedelta(days=7)).isoformat(timespec="seconds")
    created_at = now_iso()
    sql = """
        INSERT INTO sessions (token, user_id, role, shop_id, technician_id, username, csrf_token, expires_at, created_at)
        VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)
    """
    params = (token, user_id, role, shop_id, username, csrf_token, exp, created_at)
    if conn is not None:
        conn.execute(sql, params)
    else:
        with get_conn() as c:
            c.execute(sql, params)
    _cache_session_set(
        token,
        {
            "token": token,
            "user_id": user_id,
            "role": role,
            "shop_id": shop_id,
            "technician_id": None,
            "username": username,
            "csrf_token": csrf_token,
            "expires_at": exp,
            "created_at": created_at,
            "_legacy_csrf": True,
        },
    )
    return token, csrf_token


def clear_session(request):
    token = (request.COOKIES.get("gc_session") or "").strip()
    if token:
        _cache_session_del(token=token)
        with get_conn() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    if hasattr(request, "session"):
        django_logout(request)


def check_csrf_if_authenticated(request, sess):
    if not sess:
        return None
    if sess.get("_legacy_csrf"):
        sent = (request.META.get("HTTP_X_CSRF_TOKEN") or "").strip()
        if not sent or not hmac.compare_digest(sent, sess["csrf_token"]):
            return json_response(
                {"error": "Invalid or missing CSRF token. Refresh the page and retry."},
                HTTPStatus.FORBIDDEN,
            )
        return None
    try:
        CsrfViewMiddleware(lambda r: None)._check_token(request)
    except RejectRequest:
        return json_response(
            {"error": "Invalid or missing CSRF token. Refresh the page and retry."},
            HTTPStatus.FORBIDDEN,
        )
    return None


def require_role(request, allowed_roles, hide_as_not_found=False):
    sess = get_session(request)
    if sess and sess["role"] in allowed_roles:
        return sess, None
    if hide_as_not_found:
        return None, json_response({"error": "Not found."}, HTTPStatus.NOT_FOUND)
    accept = request.META.get("HTTP_ACCEPT", "")
    if "text/html" in accept and request.method == "GET":
        import urllib.parse
        next_path = request.get_full_path()
        if not next_path.startswith("/") or next_path.startswith("//"):
            next_path = "/"
        return None, HttpResponseRedirect(f"/login?next={urllib.parse.quote(next_path, safe='/')}")
    return None, json_response(
        {"error": "Authorisation required."},
        HTTPStatus.UNAUTHORIZED if not sess else HTTPStatus.FORBIDDEN,
    )


def role_required(*allowed_roles, hide_as_not_found=False):
    """Decorator enforcing MECH role permissions on plain Django view functions."""
    allowed = set(allowed_roles)

    def _decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            sess, err = require_role(request, allowed, hide_as_not_found=hide_as_not_found)
            if err is not None:
                return err
            request.mech_session = sess
            return view_func(request, *args, **kwargs)

        return _wrapped

    return _decorator


def rate_limit_api(bucket, max_requests, window_seconds, methods=None):
    """Decorator applying MECH's trusted-IP rate limiter to a Django view."""
    allowed_methods = {m.upper() for m in methods} if methods else None

    def _decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if allowed_methods is None or request.method.upper() in allowed_methods:
                rl = check_rate_limit(request, bucket, max_requests, window_seconds)
                if rl is not None:
                    return rl
            return view_func(request, *args, **kwargs)

        return _wrapped

    return _decorator


def parse_json_object_body(request):
    """Read and validate a JSON object body, returning `(dict, None)` or `(None, error_response)`."""
    try:
        data = read_json_body(request)
    except Exception:
        return None, json_response({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
    if data is None or not isinstance(data, dict):
        return None, json_response({"error": "JSON object body required."}, HTTPStatus.BAD_REQUEST)
    return data, None
