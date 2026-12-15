"""Django URL Routing for MECH Portals, Public Assets, Uploads & REST APIs."""
from django.urls import path, re_path

from core.services import ADMIN_PATH
from marketplace.views_api import (
    admin_api_view,
    api_fallback_view,
    workshop_api_view,
)
from marketplace.views_bookings import (
    booking_ack_handover_view,
    booking_admin_patch_view,
    booking_apply_voucher_view,
    booking_cancel_view,
    booking_complaints_view,
    booking_decline_repair_view,
    booking_invoice_view,
    booking_messages_view,
    booking_photos_view,
    booking_quote_response_view,
    booking_rate_view,
    booking_respond_appointment_view,
    booking_second_visit_response_view,
    booking_submit_completion_view,
    booking_submit_payment_view,
    booking_switch_workshop_view,
    booking_warranty_claim_view,
    bookings_claim_view,
    bookings_collection_view,
    bookings_quick_view,
    bookings_share_view,
    bookings_track_view,
    bookings_whatsapp_view,
)
from marketplace.views_auth import (
    auth_config_view,
    email_otp_send_view,
    email_otp_verify_view,
    google_auth_view,
    login_view,
    logout_view,
    me_view,
    register_view,
    reset_password_view,
)
from marketplace.views_customer import (
    customer_membership_view,
    customer_profile_view,
    customer_vehicle_detail_view,
    customer_vehicles_view,
    notifications_read_view,
    notifications_view,
    vouchers_validate_view,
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

    # ── Authentication & Profile APIs (ORM, no csrf_exempt) ──────────────────
    path("api/auth/config", auth_config_view),
    path("api/auth/google", google_auth_view),
    path("api/auth/email-otp/send", email_otp_send_view),
    path("api/auth/email-otp/verify", email_otp_verify_view),
    path("api/auth/reset-password", reset_password_view),
    path("api/register", register_view),
    path("api/login", login_view),
    path("api/logout", logout_view),
    path("api/me", me_view),

    # ── Notifications, Customer Garage, Vouchers (ORM, no csrf_exempt) ───────
    path("api/notifications", notifications_view),
    path("api/notifications/read", notifications_read_view),
    path("api/customer/profile", customer_profile_view),
    path("api/customer/vehicles", customer_vehicles_view),
    path("api/customer/vehicles/<int:vehicle_id>", customer_vehicle_detail_view),
    path("api/customer/membership", customer_membership_view),
    path("api/vouchers/validate", vouchers_validate_view),
    # ── Bookings Lifecycle APIs (ORM, no csrf_exempt) ────────────────────────
    path("api/bookings", bookings_collection_view),
    path("api/bookings/quick", bookings_quick_view),
    path("api/bookings/whatsapp", bookings_whatsapp_view),
    path("api/bookings/track", bookings_track_view),
    path("api/bookings/claim", bookings_claim_view),
    path("api/bookings/share", bookings_share_view),
    path("api/bookings/<str:code>/invoice", booking_invoice_view),
    path("api/bookings/<str:code>/messages", booking_messages_view),
    path("api/bookings/<str:code>/cancel", booking_cancel_view),
    path("api/bookings/<str:code>/decline-repair", booking_decline_repair_view),
    path("api/bookings/<str:code>/quote-response", booking_quote_response_view),
    path("api/bookings/<str:code>/second-visit-response", booking_second_visit_response_view),
    path("api/bookings/<str:code>/apply-voucher", booking_apply_voucher_view),
    path("api/bookings/<str:code>/photos", booking_photos_view),
    path("api/bookings/<str:code>/submit-completion", booking_submit_completion_view),
    path("api/bookings/<str:code>/switch-workshop", booking_switch_workshop_view),
    path("api/bookings/<str:code>/respond-appointment", booking_respond_appointment_view),
    path("api/bookings/<str:code>/ack-handover", booking_ack_handover_view),
    path("api/bookings/<str:code>/submit-payment", booking_submit_payment_view),
    path("api/bookings/<str:code>/rate", booking_rate_view),
    path("api/bookings/<str:code>/complaints", booking_complaints_view),
    path("api/bookings/<str:code>/warranty-claim", booking_warranty_claim_view),
    path("api/bookings/<str:code>", booking_admin_patch_view),

    # ── Workshop Portal APIs ─────────────────────────────────────────────────
    re_path(r"^api/workshop/.+$", workshop_api_view),

    # ── Admin Operations APIs ────────────────────────────────────────────────
    path("api/shops", admin_api_view),
    re_path(r"^api/admin/.+$", admin_api_view),

    # ── Strict Catch-All (Allowlisted Static or JSON 404) ────────────────────
    re_path(r"^api/.*$", api_fallback_view),
    re_path(r"^.+$", serve_public_asset),
]
