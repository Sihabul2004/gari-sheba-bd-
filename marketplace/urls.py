"""Django URL Routing for MECH Portals, Public Assets, Uploads & REST APIs."""
from django.urls import path, re_path

from core.services import ADMIN_PATH
from marketplace.views_api import (
    admin_api_view,
    api_fallback_view,
    auth_api_view,
    booking_api_view,
    customer_api_view,
    workshop_api_view,
)
from marketplace.views_pages import serve_public_asset, serve_robots, serve_upload
from marketplace.views_public import (
    ads_collection_view,
    catalog_view,
    health_view,
    partners_apply_view,
    reviews_view,
    vehicle_specs_view,
    workshop_detail_view,
    workshops_discover_view,
)

_admin_slug = ADMIN_PATH.strip("/") or "admin"

urlpatterns = [
    # ── SEO & Protected Media Uploads ────────────────────────────────────────
    path("robots.txt", serve_robots),
    path("uploads/<str:filename>", serve_upload),

    # ── Public & Portal HTML / PWA / Static Assets ───────────────────────────
    path("", serve_public_asset),
    path("index.html", serve_public_asset),
    path("v3", serve_public_asset),
    path("manifest.json", serve_public_asset),
    path("sw.js", serve_public_asset),
    path("login", serve_public_asset),
    path("login.html", serve_public_asset),
    path("login.js", serve_public_asset),
    path("styles.css", serve_public_asset),
    path("ui-components.js", serve_public_asset),
    path("i18n.js", serve_public_asset),
    path("app.js", serve_public_asset),
    path("logo.jpg", serve_public_asset),
    path("favicon.ico", serve_public_asset),
    path("workshop", serve_public_asset),
    path("workshop.html", serve_public_asset),
    path("workshop.js", serve_public_asset),
    path(_admin_slug, serve_public_asset),
    path("admin.js", serve_public_asset),

    # ── Public Discovery & Marketplace APIs (ORM, no csrf_exempt) ──────────
    path("api/health", health_view),
    path("api/vehicles/specs", vehicle_specs_view),
    path("api/catalog", catalog_view),
    path("api/workshops/discover", workshops_discover_view),
    path("api/workshops/<int:shop_id>", workshop_detail_view),
    path("api/reviews", reviews_view),
    path("api/partners/apply", partners_apply_view),
    path("api/ads", ads_collection_view),
    re_path(r"^api/ads/\d+$", admin_api_view),

    # ── Authentication & Profile APIs ────────────────────────────────────────
    path("api/auth/config", auth_api_view),
    path("api/auth/google", auth_api_view),
    path("api/auth/email-otp/send", auth_api_view),
    path("api/auth/email-otp/verify", auth_api_view),
    path("api/auth/reset-password", auth_api_view),
    path("api/register", auth_api_view),
    path("api/login", auth_api_view),
    path("api/logout", auth_api_view),
    path("api/me", auth_api_view),

    # ── Notifications, Customer Garage, Vouchers & Bookings ──────────────────
    path("api/notifications", customer_api_view),
    path("api/notifications/read", customer_api_view),
    path("api/customer/profile", customer_api_view),
    path("api/customer/vehicles", customer_api_view),
    re_path(r"^api/customer/vehicles/\d+$", customer_api_view),
    path("api/customer/membership", customer_api_view),
    path("api/vouchers/validate", customer_api_view),
    path("api/bookings", booking_api_view),
    path("api/bookings/quick", booking_api_view),
    path("api/bookings/whatsapp", booking_api_view),
    path("api/bookings/track", booking_api_view),
    path("api/bookings/claim", booking_api_view),
    path("api/bookings/share", booking_api_view),
    re_path(r"^api/bookings/.+$", booking_api_view),

    # ── Workshop Portal APIs ─────────────────────────────────────────────────
    re_path(r"^api/workshop/.+$", workshop_api_view),

    # ── Admin Operations APIs ────────────────────────────────────────────────
    path("api/shops", admin_api_view),
    re_path(r"^api/admin/.+$", admin_api_view),

    # ── Strict Catch-All (Allowlisted Static or JSON 404) ────────────────────
    re_path(r"^api/.*$", api_fallback_view),
    re_path(r"^.+$", serve_public_asset),
]
