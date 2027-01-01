"""MECH Security Headers, CORS Origin, Technician-Block & Timing Middleware."""
import os
import time
import urllib.parse
from django.http import HttpResponse, JsonResponse

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self' https://accounts.google.com/gsi/client https://accounts.google.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com/gsi/style; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: https://*.googleusercontent.com https://*.gstatic.com; "
    "connect-src 'self' https://accounts.google.com https://oauth2.googleapis.com https://www.googleapis.com; "
    "frame-src https://accounts.google.com https://www.openstreetmap.org; "
    "object-src 'none'; "
    "worker-src 'self'; "
    "manifest-src 'self'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

ALLOWED_ORIGINS = {
    o.strip().rstrip("/").lower()
    for o in os.environ.get("ALLOWED_ORIGINS", "").split(",")
    if o.strip()
}


def is_origin_allowed(request, origin):
    if not origin:
        return True
    clean_origin = origin.strip().rstrip("/").lower()
    if clean_origin in ALLOWED_ORIGINS:
        return True
    host = (request.META.get("HTTP_HOST") or "").strip().lower()
    if not host:
        return False
    parsed = urllib.parse.urlparse(clean_origin)
    return parsed.scheme in ("http", "https") and parsed.netloc == host


def is_https_request(request):
    return (
        request.is_secure()
        or request.META.get("HTTP_X_FORWARDED_PROTO", "").lower() == "https"
    )


class MechSecurityHeadersMiddleware:
    """Applies MECH security headers, strict CORS origin checks, timing, and technician-route 404 blocking."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        t0 = time.perf_counter()
        request._mech_t0 = t0
        clean_path = request.path

        # Block any legacy/separate technician portal or API strictly (3 portals only)
        if clean_path in ("/technician", "/technician.html", "/technician.js") or clean_path.startswith("/api/technician"):
            return JsonResponse({"error": "Not found."}, status=404)

        origin = request.META.get("HTTP_ORIGIN", "").strip()
        if request.method == "OPTIONS":
            if origin and not is_origin_allowed(request, origin):
                return JsonResponse({"error": "Origin not allowed."}, status=403)
            resp = HttpResponse(status=204)
            if origin:
                resp["Access-Control-Allow-Origin"] = origin
                resp["Access-Control-Allow-Credentials"] = "true"
                resp["Access-Control-Allow-Methods"] = "GET, POST, PATCH, PUT, DELETE, OPTIONS"
                resp["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
                resp["Vary"] = "Origin"
            return self._attach_headers(request, resp, t0)

        if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin and not is_origin_allowed(request, origin):
            resp = JsonResponse({"error": "Cross-origin request blocked by CORS policy."}, status=403)
            return self._attach_headers(request, resp, t0)

        response = self.get_response(request)
        return self._attach_headers(request, response, t0)

    def _attach_headers(self, request, resp, t0):
        resp["X-Content-Type-Options"] = "nosniff"
        resp["X-Frame-Options"] = "DENY"
        resp["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(self)"
        resp["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
        resp["Content-Security-Policy"] = CSP_HEADER
        resp["Server"] = "MECH"
        if is_https_request(request):
            resp["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        origin = request.META.get("HTTP_ORIGIN", "").strip()
        if origin and is_origin_allowed(request, origin):
            resp["Access-Control-Allow-Origin"] = origin
            resp["Access-Control-Allow-Credentials"] = "true"
            resp["Vary"] = "Origin"
        resp["Server-Timing"] = f"app;dur={(time.perf_counter() - t0) * 1000:.1f}"
        return resp
