"""MECH Core Services, Rate Limiting, Caches, Email Engine, Upload Safety & Domain Serialization."""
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
import smtplib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.message import EmailMessage
import sys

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
    BASE_DIR,
    DATA_DIR,
    DB_ENGINE,
    DB_PATH,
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
    get_conn,
    get_setting,
    hash_password,
    init_db,
    load_media_file,
    log_audit,
    normalize_phone,
    now_iso,
    parse_bdt_amount,
    parse_positive_qty,
    set_setting,
    store_media_file,
    validate_bd_phone,
    validate_otp_digits,
    verify_password,
)
from core.vehicle_specs import lookup_best_vehicle_spec, search_vehicle_specs

PUBLIC_DIR = os.path.realpath(os.path.join(BASE_DIR, "public"))
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "")
ADMIN_PATH = "/" + os.environ.get("ADMIN_PATH", "admin").strip("/")
if ADMIN_PATH in ("/", "/login", "/workshop", "/api"):
    ADMIN_PATH = "/admin"
ALLOWED_ORIGINS = {
    o.strip().rstrip("/").lower()
    for o in os.environ.get("ALLOWED_ORIGINS", "").split(",")
    if o.strip()
}
IS_EPHEMERAL_ENV = bool(os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"))

from core.middleware import CSP_HEADER  # noqa: F401


def phone_candidates(raw_phone):
    """Return indexed lookup variants for a normalized BD phone number."""
    norm = normalize_phone(raw_phone)
    if not norm:
        return []
    cands = [norm]
    if norm.startswith("01") and len(norm) == 11:
        cands.extend([f"+88{norm}", f"88{norm}"])
    return cands

STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by (bucket, ip)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._hits = {}

    def allow(self, bucket, ip, max_requests, window_seconds):
        now = time.monotonic()
        cutoff = now - window_seconds
        key = (bucket, ip)
        with self._lock:
            arr = [ts for ts in self._hits.get(key, ()) if ts > cutoff]
            if len(arr) >= max_requests:
                retry_after = max(1, int(arr[0] + window_seconds - now))
                self._hits[key] = arr
                return False, retry_after
            arr.append(now)
            self._hits[key] = arr
            if len(self._hits) > 5000:
                self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > cutoff}
            return True, 0


RATE_LIMITER = RateLimiter()

# Thread-safe Stale-While-Revalidate hot-data cache for public read endpoints
_HOT_CACHE = {}
_HOT_CACHE_LOCK = threading.Lock()
_HOT_REFRESH_INFLIGHT = set()
_HOT_CACHE_TTL = 180.0
_HOT_CACHE_STALE_TTL = 86400.0
_HOT_CACHE_EPOCH = 0


def _hot_cache_epoch():
    return _HOT_CACHE_EPOCH


def _hot_cache_get(key):
    now = time.monotonic()
    with _HOT_CACHE_LOCK:
        entry = _HOT_CACHE.get(key)
        if not entry:
            return None
        val, ts = entry
        age = now - ts
        if age <= _HOT_CACHE_TTL:
            return val
        if "test" in sys.argv or age > _HOT_CACHE_STALE_TTL:
            _HOT_CACHE.pop(key, None)
            return None
        # Stale-While-Revalidate: return stale value in 0ms while caller/bg refreshes
        return val


def _hot_cache_is_stale(key):
    if "test" in sys.argv:
        return True
    now = time.monotonic()
    with _HOT_CACHE_LOCK:
        entry = _HOT_CACHE.get(key)
        if not entry:
            return True
        _, ts = entry
        return (now - ts) > _HOT_CACHE_TTL


def _hot_cache_get_swr(key, builder_fn):
    """Return cached value immediately (even if stale up to 24h) and refresh stale entries in background."""
    if "test" in sys.argv:
        return builder_fn()
    val = _hot_cache_get(key)
    if val is not None:
        if _hot_cache_is_stale(key):
            should_spawn = False
            with _HOT_CACHE_LOCK:
                if key not in _HOT_REFRESH_INFLIGHT:
                    _HOT_REFRESH_INFLIGHT.add(key)
                    should_spawn = True
            if should_spawn:
                def _bg_refresh():
                    from django.db import close_old_connections
                    try:
                        close_old_connections()
                        fresh = builder_fn()
                        _hot_cache_set(key, fresh)
                    except Exception:
                        pass
                    finally:
                        with _HOT_CACHE_LOCK:
                            _HOT_REFRESH_INFLIGHT.discard(key)

                threading.Thread(target=_bg_refresh, daemon=True).start()
        return val
    fresh = builder_fn()
    _hot_cache_set(key, fresh)
    return fresh


def _hot_cache_set(key, val):
    with _HOT_CACHE_LOCK:
        _HOT_CACHE[key] = (val, time.monotonic())
        if not str(key).endswith("_etag_hash"):
            _HOT_CACHE.pop(f"{key}_etag_hash", None)


def _hot_cache_clear():
    global _HOT_CACHE_EPOCH
    with _HOT_CACHE_LOCK:
        _HOT_CACHE.clear()
        _HOT_CACHE_EPOCH += 1


# Thread-safe in-memory session cache (TTL 30s) to eliminate duplicate DB round-trips per request
_SESSION_CACHE = {}
_SESSION_CACHE_LOCK = threading.Lock()
_SESSION_CACHE_TTL = 180.0


def _cache_session_set(token, sess_dict):
    with _SESSION_CACHE_LOCK:
        if len(_SESSION_CACHE) > 2000:
            _SESSION_CACHE.clear()
        _SESSION_CACHE[token] = (dict(sess_dict), time.monotonic())


def _cache_session_get(token):
    now = time.monotonic()
    with _SESSION_CACHE_LOCK:
        entry = _SESSION_CACHE.get(token)
        if not entry:
            return None
        sess_dict, ts = entry
        if (now - ts) > _SESSION_CACHE_TTL:
            _SESSION_CACHE.pop(token, None)
            return None
        return dict(sess_dict)


def _cache_session_del(token=None, user_id=None):
    with _SESSION_CACHE_LOCK:
        if token is not None:
            _SESSION_CACHE.pop(token, None)
        if user_id is not None:
            stale = [k for k, (v, _) in _SESSION_CACHE.items() if v.get("user_id") == user_id]
            for k in stale:
                _SESSION_CACHE.pop(k, None)

VALID_ZONES = {"bashundhara", "300ft", "100ft", "dhanmondi"}


def normalize_area_value(raw, default=""):
    """Normalize any free-form service area (e.g. Mirpur, Uttara, Bashundhara R/A)."""
    clean = re.sub(r"\s+", " ", str(raw or "").strip())[:60]
    if len(clean) < 2:
        return default
    low = clean.lower()
    if low in ZONE_COORDS:
        return low
    for k, lbl in ZONE_LABELS.items():
        if low == lbl.lower():
            return k
    return low


def format_area_label(raw):
    """Display-friendly area label for known slugs or custom workshop areas."""
    s = str(raw or "").strip()
    if not s:
        return "Dhaka"
    low = s.lower()
    if low in ZONE_LABELS:
        return ZONE_LABELS[low]
    return s.title() if s == low else s


def lookup_area_coords(raw):
    """Best-effort coordinates for known area keywords; None if unknown."""
    low = str(raw or "").strip().lower()
    if not low:
        return None
    if low in ZONE_COORDS:
        return ZONE_COORDS[low]
    for k, coords in ZONE_COORDS.items():
        if k in low or ZONE_LABELS.get(k, "").lower() in low:
            return coords
    return None
VALID_MODES = {"home", "roadside", "in_workshop"}
VALID_VEHICLES = {"car", "bike"}
# Strictly 3 portals only: customer, workshop, admin (NO separate technician portal/role)
VALID_ROLES = {"customer", "workshop", "admin"}

VALID_BOOKING_STATUSES = {
    "REQUESTED",
    "SEARCHING_WORKSHOP",
    "APPOINTMENT_PROPOSED",
    "ACCEPTED",
    "IN_PROGRESS",
    "AWAITING_CUSTOMER_APPROVAL",
    "REPAIR_COMPLETED",
    "PAYMENT_PENDING",
    "COMPLETED",
    "REJECTED",
    "CANCELLED",
    "DISPUTED",
    "CLOSED_WITHOUT_REPAIR",
    "REFUND_PENDING",
    "REFUNDED",
}

VALID_REPAIR_STATUSES = {
    "NOT_STARTED",
    "ACCEPTED",
    "ARRIVED",
    "INSPECTION_IN_PROGRESS",
    "QUOTE_PENDING",
    "QUOTE_APPROVED",
    "WAITING_FOR_PARTS",
    "SECOND_VISIT_APPROVAL_PENDING",
    "SECOND_VISIT_SCHEDULED",
    "REPAIR_IN_PROGRESS",
    "WORK_COMPLETION_SUBMITTED",
    "REPAIR_COMPLETED",
    "CLOSED_WITHOUT_REPAIR",
}

VALID_PAYMENT_STATUSES = {
    "PAYMENT_PENDING",
    "PAYMENT_VERIFICATION_PENDING",
    "PAID",
    "REJECTED",
    "REFUND_PENDING",
    "REFUNDED",
}

VALID_DIAGNOSIS_OUTCOMES = {
    "IMMEDIATE_REPAIR_POSSIBLE",
    "PARTS_REQUIRED",
    "SPECIALIST_TOOLS_REQUIRED",
    "WORKSHOP_TRANSFER_REQUIRED",
    "ROOT_CAUSE_NOT_IDENTIFIED",
}

VALID_SECOND_VISIT_REASONS = {
    "UNAVAILABLE_PARTS",
    "SPECIALIST_EQUIPMENT_NEEDED",
    "WORKSHOP_BAY_TRANSFER",
    "CUSTOMER_RESCHEDULED",
    "WORKSHOP_FORGOT_STANDARD_TOOLS",
    "OUTSIDE_DECLARED_CAPABILITY",
}

WORKSHOP_FAULT_PARTIES = {
    "WORKSHOP_FORGOT_TOOLS",
    "OUTSIDE_DECLARED_CAPABILITY",
    "WORKSHOP_NEGLIGENCE",
}

TERMINAL_STATUSES = {"COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"}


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
    code = f"MECH-{next_num}"
    while conn.execute("SELECT 1 FROM bookings WHERE booking_code = ?", (code,)).fetchone():
        next_num += 1
        code = f"MECH-{next_num}"
    return code


def verify_image_magic_bytes(raw_bytes):
    """Ensure uploaded bytes are genuinely PNG, JPEG, or WEBP via file magic headers."""
    if not raw_bytes or len(raw_bytes) < 12:
        return ""
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "webp"
    return ""


def save_photo_data_url(data_url, prefix_code, tag="photo"):
    if not data_url or not isinstance(data_url, str):
        return ""
    match = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)$", data_url.strip())
    if not match:
        raise ValueError("Invalid image format. Only valid PNG, JPG, or WEBP images are allowed.")
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except Exception:
        raise ValueError("Corrupted base64 image payload.")
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Photo exceeds 4 MB size limit.")
    real_ext = verify_image_magic_bytes(raw)
    if not real_ext:
        raise ValueError("Uploaded file failed image signature verification (must be real PNG, JPG, or WEBP).")
    clean_prefix = re.sub(r"[^A-Za-z0-9_-]", "", str(prefix_code or "img"))[:32]
    clean_tag = re.sub(r"[^a-z0-9_]", "", str(tag or "photo").lower())[:20]
    safe_name = f"{clean_prefix}_{clean_tag}_{secrets.token_hex(4)}.{real_ext}"
    full_path = os.path.join(UPLOADS_DIR, safe_name)
    with open(full_path, "wb") as f:
        f.write(raw)
    mime_map = {"png": "image/png", "webp": "image/webp", "jpg": "image/jpeg"}
    try:
        store_media_file(safe_name, mime_map.get(real_ext, "image/jpeg"), raw)
    except Exception:
        pass
    return f"/uploads/{safe_name}"


def get_whatsapp_business_phone(conn):
    saved = str(get_setting(conn, "whatsapp_business_phone", DEFAULT_WHATSAPP_PHONE) or "").strip()
    valid, err = validate_bd_phone(saved)
    return valid if not err and valid else DEFAULT_WHATSAPP_PHONE


def build_whatsapp_url(phone, text):
    norm = normalize_phone(phone)
    wa_num = f"88{norm}" if norm.startswith("01") and len(norm) == 11 else re.sub(r"\D", "", str(phone or ""))
    return f"https://wa.me/{wa_num}?text={urllib.parse.quote(str(text or ''), safe='')}"


# ── Zero-Cost Async Email Engine (Brevo / Resend / Apps Script HTTPS OR SMTP) ──

def get_email_provider_status():
    if os.environ.get("BREVO_API_KEY", "").strip():
        return {"configured": True, "provider": "Brevo HTTPS API (Free 300/day)"}
    if os.environ.get("EMAIL_WEBHOOK_URL", "").strip():
        return {"configured": True, "provider": "Gmail Apps Script HTTPS Webhook (Free)"}
    if os.environ.get("RESEND_API_KEY", "").strip():
        return {"configured": True, "provider": "Resend API (Free Tier)"}
    if os.environ.get("SMTP_USER", "").strip() and os.environ.get("SMTP_PASS", "").strip():
        return {"configured": True, "provider": f"SMTP ({os.environ.get('SMTP_HOST', 'smtp.gmail.com')})"}
    return {"configured": False, "provider": "Not configured (set BREVO_API_KEY, RESEND_API_KEY, or EMAIL_WEBHOOK_URL)"}


def _send_email_sync(to_email, subject, text_body, html_body=""):
    to_addr = str(to_email or "").strip()
    if not to_addr or "@" not in to_addr:
        return False, "Missing recipient email"

    brevo_key = os.environ.get("BREVO_API_KEY", "").strip()
    webhook_url = os.environ.get("EMAIL_WEBHOOK_URL", "").strip()
    resend_key = os.environ.get("RESEND_API_KEY", "").strip()
    from_addr = os.environ.get("EMAIL_FROM", "").strip()

    if brevo_key:
        sender_email = os.environ.get("BREVO_SENDER_EMAIL", "").strip() or (from_addr if "@" in from_addr and "<" not in from_addr else "") or os.environ.get("SMTP_USER", "").strip()
        if not sender_email:
            return False, "BREVO_SENDER_EMAIL not set"
        payload = {
            "sender": {"name": "MECH Bangladesh", "email": sender_email},
            "to": [{"email": to_addr}],
            "subject": subject,
            "textContent": text_body,
        }
        if html_body:
            payload["htmlContent"] = html_body
        req = urllib.request.Request(
            "https://api.brevo.com/v3/smtp/email",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "api-key": brevo_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "MECH-BD/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return 200 <= resp.status < 300, f"Brevo HTTP {resp.status}"
        except Exception as e:
            return False, f"Brevo error: {e}"

    if webhook_url:
        payload = {
            "to": to_addr,
            "subject": subject,
            "text": text_body,
            "html": html_body or text_body,
            "secret": os.environ.get("EMAIL_WEBHOOK_SECRET", "").strip(),
        }
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "MECH-BD/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return 200 <= resp.status < 300, f"Webhook HTTP {resp.status}"
        except Exception as e:
            return False, f"Webhook error: {e}"

    if resend_key:
        sender = from_addr or "MECH Bangladesh <onboarding@resend.dev>"
        payload = {
            "from": sender,
            "to": [to_addr],
            "subject": subject,
            "text": text_body,
        }
        if html_body:
            payload["html"] = html_body
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {resend_key}",
                "Content-Type": "application/json",
                "User-Agent": "MECH-BD/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return 200 <= resp.status < 300, f"Resend HTTP {resp.status}"
        except Exception as e:
            return False, f"Resend error: {e}"

    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASS", "").strip()
    if smtp_user and smtp_pass:
        smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
        smtp_port = int(os.environ.get("SMTP_PORT", "465").strip() or "465")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_addr or f"MECH Bangladesh <{smtp_user}>"
        msg["To"] = to_addr
        msg.set_content(text_body)
        if html_body:
            msg.add_alternative(html_body, subtype="html")
        try:
            if smtp_port == 465:
                with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=8) as srv:
                    srv.login(smtp_user, smtp_pass)
                    srv.send_message(msg)
            else:
                with smtplib.SMTP(smtp_host, smtp_port, timeout=8) as srv:
                    srv.starttls()
                    srv.login(smtp_user, smtp_pass)
                    srv.send_message(msg)
            return True, "SMTP sent"
        except Exception as e:
            return False, f"SMTP error: {e}"

    return False, "No email provider configured"


def send_mech_email_async(to_email, subject, text_body, html_body=""):
    """Fire-and-forget email delivery in a background daemon thread (0ms API latency)."""
    if not to_email or "@" not in str(to_email):
        return False
    if not get_email_provider_status()["configured"]:
        return False
    t = threading.Thread(
        target=_send_email_sync,
        args=(to_email, subject, text_body, html_body),
        daemon=True,
    )
    t.start()
    return True


def send_payment_receipt_email(conn, booking_row, amount_bdt, payment_method):
    """Automatically email customer an official payment receipt when Workshop confirms payment."""
    if not booking_row or not booking_row["user_id"]:
        return False
    u = conn.execute("SELECT name, email FROM users WHERE id = ?", (booking_row["user_id"],)).fetchone()
    if not u or not u["email"]:
        return False
    shop_name = "MECH Partner Workshop"
    if booking_row["assigned_shop_id"]:
        sh = conn.execute("SELECT shop_name FROM partner_shops WHERE id = ?", (booking_row["assigned_shop_id"],)).fetchone()
        if sh:
            shop_name = sh["shop_name"]
    code = booking_row["booking_code"]
    inv = booking_row["invoice_number"] or f"INV-{code}"
    w_exp = booking_row["warranty_expires_at"] or f"{booking_row['warranty_days']} days"
    subject = f"MECH Payment Receipt — {code} (৳{amount_bdt:,} Confirmed)"
    text_body = (
        f"Assalamu Alaikum {u['name']},\n\n"
        f"Your payment has been confirmed on MECH Bangladesh.\n"
        f"Booking Code: {code}\n"
        f"Invoice Number: {inv}\n"
        f"Partner Workshop: {shop_name}\n"
        f"Vehicle: {booking_row['vehicle_model'] or booking_row['vehicle_type']}\n"
        f"Confirmed Amount Paid: ৳{amount_bdt:,}\n"
        f"Payment Method: {payment_method}\n"
        f"Workmanship Warranty: Valid until {w_exp}\n\n"
        f"ANTI-FRAUD CHECK: If you paid a different amount than ৳{amount_bdt:,}, please sign in at "
        f"https://gari-sheba-bd.onrender.com and report it under Complaints & Support immediately.\n\n"
        f"Thank you for trusting MECH Bangladesh."
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;">
      <div style="background:#181e24;color:#ffffff;padding:20px 24px;">
        <div style="font-size:12px;letter-spacing:1px;color:#ff8b5c;font-weight:700;">MECH BANGLADESH · OFFICIAL RECEIPT</div>
        <h2 style="margin:6px 0 0;font-size:20px;">Payment Confirmed: ৳{amount_bdt:,}</h2>
      </div>
      <div style="padding:22px 24px;color:#1e293b;font-size:14px;line-height:1.6;">
        <p style="margin-top:0;">Assalamu Alaikum <strong>{u['name']}</strong>,</p>
        <p><strong>{shop_name}</strong> has confirmed receipt of your payment for booking <strong>{code}</strong>.</p>
        <table style="width:100%;border-collapse:collapse;margin:16px 0;font-size:13.5px;">
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Invoice</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:600;">{inv}</td></tr>
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Vehicle</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;">{booking_row['vehicle_model'] or booking_row['vehicle_type']}</td></tr>
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Payment Method</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;">{payment_method}</td></tr>
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Warranty</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;">{w_exp}</td></tr>
          <tr><td style="padding:10px 0;font-weight:700;">Confirmed Amount</td><td style="padding:10px 0;text-align:right;font-weight:700;color:#b84a1e;font-size:16px;">৳{amount_bdt:,}</td></tr>
        </table>
        <div style="background:#fef9ec;border:1px solid #f59e0b;border-radius:8px;padding:12px;font-size:12.5px;color:#78350f;">
          <strong>Paid a different amount?</strong> If the workshop collected more or less than ৳{amount_bdt:,}, please open
          <a href="https://gari-sheba-bd.onrender.com" style="color:#b84a1e;font-weight:600;">MECH Complaints &amp; Support</a> immediately.
        </div>
      </div>
    </div>
    """
    sent = send_mech_email_async(u["email"], subject, text_body, html_body)
    if sent:
        log_audit(conn, booking_row["user_id"], "system", "MECH Mailer", "PAYMENT_RECEIPT_EMAILED", "booking", code, f"Receipt emailed to {u['email']} (৳{amount_bdt})")
    return sent


def find_or_create_whatsapp_customer(conn, customer_name, customer_phone, zone="bashundhara", address_text=""):
    """Link to existing customer account matching phone, or create one so WhatsApp history lives in the website DB."""
    norm = normalize_phone(customer_phone)
    for row in conn.execute("SELECT * FROM users WHERE role = 'customer'").fetchall():
        if normalize_phone(row["phone"]) == norm:
            if address_text and not row["default_address"]:
                conn.execute("UPDATE users SET default_address = ?, default_zone = ? WHERE id = ?", (address_text, zone, row["id"]))
            return row["id"]
    base_uname = f"wa_{norm}"
    uname = base_uname
    n = 1
    while conn.execute("SELECT 1 FROM users WHERE LOWER(username) = ?", (uname.lower(),)).fetchone():
        uname = f"{base_uname}_{n}"
        n += 1
    t = now_iso()
    cur = conn.execute(
        """
        INSERT INTO users (name, phone, email, default_zone, default_address, default_landmark, username, password_hash, role, membership_plan, membership_since, created_at)
        VALUES (?, ?, '', ?, ?, '', ?, ?, 'customer', 'free', ?, ?)
        """,
        (customer_name, customer_phone, zone if zone in VALID_ZONES else "bashundhara", address_text[:250], uname, hash_password(secrets.token_hex(16)), t, t),
    )
    return cur.lastrowid


def validate_person_name(raw_name, label="Full name"):
    s = str(raw_name or "").strip()
    if len(s) < 2 or len(s) > 100:
        return "", f"{label} must be between 2 and 100 characters."
    if not re.search(r"[A-Za-z\u0980-\u09FF]", s):
        return "", f"{label} must include letters."
    return s, ""


def validate_email_addr(raw_email):
    s = str(raw_email or "").strip().lower()
    if not s:
        return "", ""
    if len(s) > 120 or not re.match(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$", s):
        return "", "Please enter a valid email address (e.g. name@example.com)."
    return s, ""


def reject_tampered_client_financials(data, computed_total=None):
    """Reject client payloads attempting to inject unauthorized discounts or manipulated totals."""
    for forbidden_key in ("discount", "voucher_discount", "membership_discount", "override_total", "manipulated_total"):
        if forbidden_key in data and data.get(forbidden_key) not in (None, ""):
            return f"Client-side '{forbidden_key}' override is not permitted. Discounts and totals are calculated strictly on the server."
    for total_key in ("total", "new_total", "final_total", "approved_total"):
        if total_key in data and data.get(total_key) not in (None, ""):
            try:
                sent_tot = parse_bdt_amount(data.get(total_key), field_label=total_key)
            except ValueError as e:
                return str(e)
            if computed_total is not None and sent_tot != computed_total:
                return f"Manipulated client total (৳{sent_tot}) rejected; server-calculated total is ৳{computed_total}."
    return ""


def sanitize_user(row):
    if not row:
        return None
    d = dict(row)
    d.pop("password_hash", None)
    d.pop("password", None)
    d.pop("google_sub", None)
    try:
        sa = json.loads(d.get("saved_addresses_json") or "[]")
        d["saved_addresses"] = sa if isinstance(sa, list) else []
    except Exception:
        d["saved_addresses"] = []
    return d


def is_phone_blocked(conn, raw_phone):
    norm = normalize_phone(raw_phone)
    if not norm:
        return False
    row = conn.execute("SELECT 1 FROM blocked_phones WHERE phone = ? LIMIT 1", (norm,)).fetchone()
    return bool(row)


def is_shop_snoozed(shop_row):
    su = str((shop_row.get("snooze_until") if isinstance(shop_row, dict) else (shop_row["snooze_until"] if "snooze_until" in shop_row.keys() else "")) or "").strip()
    if not su:
        return False
    return su > now_iso()


def resolve_problem_price_for_shop(svc_row, shop_row=None):
    base_price = int(svc_row["price"] or 0)
    if not shop_row:
        return base_price
    allowed = bool(shop_row["allow_custom_pricing"]) if "allow_custom_pricing" in shop_row.keys() else False
    if not allowed:
        return base_price
    try:
        cp = json.loads((shop_row["custom_pricing_json"] if "custom_pricing_json" in shop_row.keys() else "") or "{}")
        pprices = cp.get("problem_prices") if isinstance(cp, dict) else None
        if isinstance(pprices, dict) and str(svc_row["id"]) in pprices:
            val = pprices[str(svc_row["id"])]
            if val not in (None, ""):
                return max(0, int(val))
    except Exception:
        pass
    return base_price


def parse_shop_capabilities(shop_row):
    raw = shop_row["capabilities_json"] if shop_row and "capabilities_json" in shop_row.keys() else ""
    if not raw:
        return list(ALL_WORKSHOP_CAPABILITIES)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(c) for c in parsed if c in ALL_WORKSHOP_CAPABILITIES]
    except Exception:
        pass
    return list(ALL_WORKSHOP_CAPABILITIES)


def sanitize_shop(row):
    if not row:
        return None
    d = dict(row)
    d.pop("password", None)
    d["capabilities"] = parse_shop_capabilities(row)
    for jkey, outkey, fallback in (
        ("gallery_json", "gallery", []),
        ("holidays_json", "holidays", []),
        ("mechanics_json", "mechanics", []),
        ("service_areas_json", "service_areas", []),
        ("custom_pricing_json", "custom_pricing", {}),
    ):
        try:
            parsed = json.loads(d.get(jkey) or json.dumps(fallback))
            d[outkey] = parsed if isinstance(parsed, type(fallback)) else fallback
        except Exception:
            d[outkey] = fallback
    if not d.get("service_areas") and d.get("zone"):
        d["service_areas"] = [d["zone"]]
    d["operating_hours"] = d.get("operating_hours") or "8:00 AM - 11:00 PM"
    d["max_active_jobs"] = max(1, int(d.get("max_active_jobs") or 5))
    d["response_window_mins"] = max(3, int(d.get("response_window_mins") or 10))
    d["allow_custom_pricing"] = bool(d.get("allow_custom_pricing"))
    d["snooze_until"] = str(d.get("snooze_until") or "")
    d["is_snoozed"] = is_shop_snoozed(d)
    d["license_photo_path"] = str(d.get("license_photo_path") or "")
    d["bkash_number"] = str(d.get("bkash_number") or "")
    d["nagad_number"] = str(d.get("nagad_number") or "")
    cp = d.get("custom_pricing") if isinstance(d.get("custom_pricing"), dict) else {}
    d["problem_prices"] = cp.get("problem_prices") if isinstance(cp.get("problem_prices"), dict) else {}
    return d


def get_shop_active_jobs_count(conn, shop_id):
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE assigned_shop_id = ? AND status NOT IN ('COMPLETED', 'CANCELLED', 'CLOSED_WITHOUT_REPAIR', 'REFUNDED', 'REJECTED')",
            (shop_id,),
        ).fetchone()[0]
    )


def get_catalog_capabilities_map(conn):
    """Return cached {service_id: required_capability} map (0 SQL queries on cache hit)."""
    cached = _hot_cache_get("catalog_caps_map")
    if cached is not None:
        return cached
    cap_map = {
        r["id"]: r["required_capability"]
        for r in conn.execute("SELECT id, required_capability FROM service_catalog").fetchall()
        if r["required_capability"]
    }
    _hot_cache_set("catalog_caps_map", cap_map)
    return cap_map


def booking_required_capabilities(conn, booking_row, catalog_caps_map=None, issue_pids=None):
    """Return the set of workshop capabilities required by a booking's selected catalog issues."""
    req = set()
    if issue_pids is None:
        issues = conn.execute("SELECT problem_id FROM booking_issues WHERE booking_id = ?", (booking_row["id"],)).fetchall()
        pids = [iss["problem_id"] for iss in issues]
    else:
        pids = issue_pids
    cap_map = catalog_caps_map if catalog_caps_map is not None else get_catalog_capabilities_map(conn)
    for pid in pids:
        if pid and pid not in ("other", "preliminary-diagnosis", "legacy-issue"):
            cap = cap_map.get(pid)
            if cap:
                req.add(cap)
    return req


def shop_supports_service_mode(shop_row, service_mode):
    mode = str(service_mode or "").strip().lower()
    if mode == "roadside":
        return bool(shop_row["supports_sos"]) if "supports_sos" in shop_row.keys() else True
    if mode == "home":
        return bool(shop_row["supports_home"]) if "supports_home" in shop_row.keys() else True
    if mode == "in_workshop":
        return bool(shop_row["supports_in_workshop"]) if "supports_in_workshop" in shop_row.keys() else True
    return True


def shop_meets_booking_capabilities(conn, shop_row, booking_row, catalog_caps_map=None, issue_pids=None):
    if booking_row["vehicle_type"] == "car" and not shop_row["supports_car"]:
        return False, "Workshop does not service Cars."
    if booking_row["vehicle_type"] == "bike" and not shop_row["supports_bike"]:
        return False, "Workshop does not service Motorcycles."
    b_mode = booking_row["service_mode"]
    if not shop_supports_service_mode(shop_row, b_mode):
        mode_lbl = {"roadside": "SOS Roadside", "home": "In-Home", "in_workshop": "In-Workshop"}.get(b_mode, b_mode)
        return False, f"This workshop is not registered for {mode_lbl} service."
    shop_caps = set(parse_shop_capabilities(shop_row))
    req_caps = booking_required_capabilities(conn, booking_row, catalog_caps_map=catalog_caps_map, issue_pids=issue_pids)
    missing = req_caps - shop_caps
    if missing:
        return False, f"Workshop lacks required capability: {', '.join(sorted(missing))}."
    return True, ""


DEFAULT_GOOGLE_CLIENT_ID = "626024783843-nkgcj7slpb5vse6sugfeqpinvqabtqcj.apps.googleusercontent.com"


def get_google_client_id(conn):
    env_cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    if env_cid:
        return env_cid
    saved = str(get_setting(conn, "google_client_id", "") or "").strip()
    return saved or DEFAULT_GOOGLE_CLIENT_ID


def orm_get_google_client_id():
    env_cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    if env_cid:
        return env_cid
    saved = str(orm_get_setting("google_client_id", "") or "").strip()
    return saved or DEFAULT_GOOGLE_CLIENT_ID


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


def _load_all_platform_settings_cached():
    from core.models import PlatformSetting

    def _fetch():
        parsed = {}
        for k, raw in PlatformSetting.objects.values_list("key", "value_json"):
            if not raw:
                continue
            try:
                parsed[k] = json.loads(raw)
            except Exception:
                pass
        return parsed

    if "test" in sys.argv:
        return _fetch()
    return _hot_cache_get_swr("platform_settings_all", _fetch)


_DB_READ_POOL = None
_DB_READ_POOL_PID = None
_DB_READ_POOL_LOCK = threading.Lock()
_DB_READ_POOL_SIZE = 6


def _reset_pools_after_fork():
    global _DB_READ_POOL, _DB_READ_POOL_PID, _DB_READ_POOL_LOCK, _HOT_CACHE_LOCK
    _DB_READ_POOL = None
    _DB_READ_POOL_PID = None
    _DB_READ_POOL_LOCK = threading.Lock()
    _HOT_CACHE_LOCK = threading.Lock()
    _HOT_REFRESH_INFLIGHT.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_pools_after_fork)


def _get_db_read_pool():
    global _DB_READ_POOL, _DB_READ_POOL_PID
    cur_pid = os.getpid()
    if _DB_READ_POOL is None or _DB_READ_POOL_PID != cur_pid:
        with _DB_READ_POOL_LOCK:
            if _DB_READ_POOL is None or _DB_READ_POOL_PID != cur_pid:
                _DB_READ_POOL = ThreadPoolExecutor(
                    max_workers=_DB_READ_POOL_SIZE,
                    thread_name_prefix=f"mech-dbread-{cur_pid}",
                )
                _DB_READ_POOL_PID = cur_pid
    return _DB_READ_POOL


def prewarm_db_read_pool():
    """Open warm thread-local PostgreSQL connections across all read-pool threads on boot."""
    if not USE_POSTGRES or "test" in sys.argv:
        return
    pool = _get_db_read_pool()
    barrier = threading.Barrier(_DB_READ_POOL_SIZE)

    def _warm():
        from django.db import close_old_connections, connection

        try:
            barrier.wait(timeout=4.0)
        except Exception:
            pass
        try:
            close_old_connections()
            connection.ensure_connection()
        except Exception:
            pass

    futs = [pool.submit(_warm) for _ in range(_DB_READ_POOL_SIZE)]
    for f in futs:
        try:
            f.result(timeout=10.0)
        except Exception:
            pass


def orm_parallel_reads(tasks_dict):
    """Execute independent read-only ORM callables concurrently on PostgreSQL (sequential in tests/SQLite/transactions)."""
    from django.db import close_old_connections, connection

    if (
        not USE_POSTGRES
        or "test" in sys.argv
        or len(tasks_dict) <= 1
        or connection.in_atomic_block
    ):
        return {k: fn() for k, fn in tasks_dict.items()}

    pool = _get_db_read_pool()

    def _runner(fn):
        close_old_connections()
        return fn()

    futures = {k: pool.submit(_runner, fn) for k, fn in tasks_dict.items()}
    out = {}
    for k, fut in futures.items():
        try:
            out[k] = fut.result(timeout=12.0)
        except Exception:
            close_old_connections()
            out[k] = tasks_dict[k]()
    return out


def orm_get_setting(key, default_val):
    all_s = _load_all_platform_settings_cached()
    return all_s[key] if key in all_s else default_val


def orm_get_all_settings(defaults_map=None):
    all_s = _load_all_platform_settings_cached()
    out = dict(defaults_map or {})
    for k, val in all_s.items():
        if defaults_map is not None and k not in defaults_map:
            continue
        out[k] = val
    return out


def orm_get_whatsapp_business_phone():
    saved = str(orm_get_setting("whatsapp_business_phone", DEFAULT_WHATSAPP_PHONE) or "").strip()
    valid, err = validate_bd_phone(saved)
    return valid if not err and valid else DEFAULT_WHATSAPP_PHONE


def orm_is_phone_blocked(raw_phone):
    from core.models import BlockedPhone
    norm = normalize_phone(raw_phone)
    if not norm:
        return False
    return BlockedPhone.objects.filter(phone=norm).exists()


def orm_derive_unique_username(raw_hint):
    from core.models import User
    base = re.sub(r"[^a-z0-9_.-]", "", str(raw_hint or "").lower().split("@")[0])[:24]
    if len(base) < 3 or base == ADMIN_USER.lower():
        base = f"user_{secrets.token_hex(3)}"
    cand = base
    suffix = 1
    while User.objects.filter(username__iexact=cand).exists():
        suffix += 1
        cand = f"{base[:20]}_{suffix}"
    return cand


def orm_create_notification(user_id=None, role="customer", shop_id=None, booking_code="", category="booking", title="", message=""):
    from core.models import Notification
    Notification.objects.create(
        user_id=user_id,
        role=role,
        shop_id=shop_id,
        booking_code=booking_code,
        category=category,
        title=str(title)[:140],
        message=str(message)[:400],
        is_read=0,
        created_at=now_iso(),
    )


def orm_log_audit(actor_user_id, actor_role, actor_name, action, target_type, target_id, details=""):
    from core.models import AuditLog
    AuditLog.objects.create(
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        actor_name=actor_name or "",
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        details=details or "",
        created_at=now_iso(),
    )


def record_status_change(conn, booking_id, from_status, to_status, actor_uid, actor_role, actor_name, note=""):
    conn.execute(
        """
        INSERT INTO booking_status_history
        (booking_id, from_status, to_status, changed_by_user_id, changed_by_role, changed_by_name, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (booking_id, from_status, to_status, actor_uid, actor_role, actor_name, note, now_iso()),
    )


def upsert_workshop_settlement(conn, booking_row, gross_amount):
    if not booking_row["assigned_shop_id"]:
        return
    totals = compute_booking_approved_totals(booking_row)
    comm_calc, rate_pct, calc_base = compute_booking_commission(conn, booking_row, totals=totals)
    existing_comm = int(booking_row["platform_commission"] or 0)
    comm = existing_comm if existing_comm > 0 else comm_calc
    if booking_row["commission_rate_snapshot"] is None or not booking_row["commission_base_snapshot"]:
        conn.execute(
            "UPDATE bookings SET platform_commission = ?, commission_rate_snapshot = ?, commission_base_snapshot = ? WHERE id = ?",
            (comm, rate_pct, calc_base, booking_row["id"]),
        )
    elif existing_comm != comm:
        conn.execute("UPDATE bookings SET platform_commission = ? WHERE id = ?", (comm, booking_row["id"]))
    net = max(0, int(gross_amount) - comm)
    conn.execute(
        """
        INSERT INTO workshop_settlements (booking_id, shop_id, gross_amount, platform_commission, net_shop_payout, status, created_at)
        VALUES (?, ?, ?, ?, ?, 'PENDING', ?)
        ON CONFLICT(booking_id) DO UPDATE SET
            gross_amount = excluded.gross_amount,
            platform_commission = excluded.platform_commission,
            net_shop_payout = excluded.net_shop_payout
        """,
        (booking_row["id"], booking_row["assigned_shop_id"], int(gross_amount), comm, net, now_iso()),
    )


def verify_and_consume_email_otp(conn, email_addr, raw_code, purposes, max_attempts=5):
    """Verify a 6-digit email OTP with per-code failed attempt caps, burning the code on success or cap exceeded."""
    clean_code = re.sub(r"\s+", "", str(raw_code or "").strip())
    if not email_addr or not re.match(r"^\d{6}$", clean_code):
        return False, "Valid email and 6-digit OTP code are required."
    p_tuple = tuple(purposes) if isinstance(purposes, (list, tuple, set)) else (purposes,)
    ph = _in_clause(p_tuple)
    now_str = now_iso()
    rows = conn.execute(
        f"SELECT * FROM email_otp_codes WHERE LOWER(email) = ? AND purpose IN ({ph}) AND used = 0 ORDER BY id DESC LIMIT 5",
        (str(email_addr).strip().lower(),) + p_tuple,
    ).fetchall()
    if not rows:
        return False, "Invalid or expired 6-digit OTP code. Please request a fresh code."
    matched = None
    for r in rows:
        att = int(r["attempts"] or 0) if "attempts" in r.keys() else 0
        if att >= max_attempts:
            conn.execute("UPDATE email_otp_codes SET used = 1 WHERE id = ?", (r["id"],))
            continue
        if r["expires_at"] >= now_str and verify_password(clean_code, r["code_hash"]):
            matched = r
            break
    if matched:
        conn.execute("UPDATE email_otp_codes SET used = 1 WHERE id = ?", (matched["id"],))
        return True, ""
    latest = rows[0]
    cur_att = int(latest["attempts"] or 0) if "attempts" in latest.keys() else 0
    next_att = cur_att + 1
    burn = 1 if next_att >= max_attempts else 0
    conn.execute("UPDATE email_otp_codes SET attempts = ?, used = ? WHERE id = ?", (next_att, burn, latest["id"]))
    if burn:
        return False, "Too many wrong OTP attempts. Please request a fresh 6-digit code."
    return False, f"Invalid or expired 6-digit OTP code ({max_attempts - next_att} attempts remaining)."


def orm_verify_and_consume_email_otp(email_addr, raw_code, purposes, max_attempts=5):
    """ORM version of verify_and_consume_email_otp with 5-attempt lockout."""
    from core.models import EmailOtpCode
    clean_code = re.sub(r"\s+", "", str(raw_code or "").strip())
    if not email_addr or not re.match(r"^\d{6}$", clean_code):
        return False, "Valid email and 6-digit OTP code are required."
    p_tuple = tuple(purposes) if isinstance(purposes, (list, tuple, set)) else (purposes,)
    now_str = now_iso()
    rows = list(
        EmailOtpCode.objects.filter(
            email__iexact=str(email_addr).strip().lower(),
            purpose__in=p_tuple,
            used=0,
        ).order_by("-id")[:5]
    )
    if not rows:
        return False, "Invalid or expired 6-digit OTP code. Please request a fresh code."
    matched = None
    for r in rows:
        att = int(r.attempts or 0)
        if att >= max_attempts:
            EmailOtpCode.objects.filter(id=r.id).update(used=1)
            continue
        if r.expires_at >= now_str and verify_password(clean_code, r.code_hash):
            matched = r
            break
    if matched:
        EmailOtpCode.objects.filter(id=matched.id).update(used=1)
        return True, ""
    latest = rows[0]
    next_att = int(latest.attempts or 0) + 1
    burn = 1 if next_att >= max_attempts else 0
    EmailOtpCode.objects.filter(id=latest.id).update(attempts=next_att, used=burn)
    if burn:
        return False, "Too many wrong OTP attempts. Please request a fresh 6-digit code."
    return False, f"Invalid or expired 6-digit OTP code ({max_attempts - next_att} attempts remaining)."


def link_customer_bookings_by_phone(conn, user_id, phone):
    """Deprecated unverified phone auto-linking disabled: unverified phones must never grant booking ownership."""
    return


def is_booking_customer_owner(conn, booking_row, sess=None, tracking_secret="", viewer_role=None, viewer_uid=None):
    """Verify if the requester is the legitimate customer owner of booking_row (strictly via user_id or tracking_secret)."""
    role = viewer_role if viewer_role is not None else (sess["role"] if sess else "public")
    uid = viewer_uid if viewer_uid is not None else (sess.get("user_id") if sess else None)

    if role == "workshop":
        return False

    if role == "customer" and uid and booking_row["user_id"] == uid:
        return True

    if role in ("public", "customer") and tracking_secret:
        if booking_row["tracking_secret"] and hmac.compare_digest(str(booking_row["tracking_secret"]), str(tracking_secret)):
            return True

    return False


def _in_clause(ids):
    """Build parameterized (?, ?, ...) placeholder string for non-empty integer ID lists."""
    return ",".join("?" for _ in ids)


def serialize_bookings_batch(
    conn,
    rows,
    viewer_role="public",
    viewer_uid=None,
    tracking_secret="",
    distance_map=None,
    include_details=True,
    preloaded_shops=None,
    preloaded_payments=None,
    preloaded_complaints=None,
    preloaded_wclaims=None,
    full_detail_ids=None,
):
    """
    Serialize multiple bookings in constant SQL queries instead of N+1 per-booking round-trips.
    include_details can be True (all details), False (minimal), or "summary" (issues + quotes, ideal for Admin bootstrap).
    """
    if not rows:
        return []
    booking_ids = [int(r["id"]) for r in rows]
    ph_b = _in_clause(booking_ids)
    b_tuple = tuple(booking_ids)

    # Determine ownership upfront and split masked non-owner vs full-visible booking IDs
    owner_flags = {}
    visible_ids = []
    for r in rows:
        bid = int(r["id"])
        is_owner = False
        if viewer_role == "customer" and viewer_uid and r["user_id"] == viewer_uid:
            is_owner = True
        if not is_owner and viewer_role in ("public", "customer") and tracking_secret:
            if r["tracking_secret"] and hmac.compare_digest(str(r["tracking_secret"]), str(tracking_secret)):
                is_owner = True
        owner_flags[bid] = is_owner
        if not (viewer_role in ("public", "customer") and not is_owner):
            visible_ids.append(bid)

    # Preload shops
    shops_map = dict(preloaded_shops) if preloaded_shops is not None else {}
    needed_shop_ids = sorted({int(r["assigned_shop_id"]) for r in rows if r["assigned_shop_id"] and int(r["assigned_shop_id"]) not in shops_map})
    if needed_shop_ids:
        for sr in conn.execute(f"SELECT * FROM partner_shops WHERE id IN ({_in_clause(needed_shop_ids)})", tuple(needed_shop_ids)).fetchall():
            shops_map[int(sr["id"])] = sanitize_shop(sr)

    # Preload vehicle_profiles (skip in "summary" mode to avoid payload/query overhead)
    vp_map = {}
    if include_details != "summary":
        vp_ids = sorted({int(r["vehicle_profile_id"]) for r in rows if r["vehicle_profile_id"] and int(r["id"]) in visible_ids})
        if vp_ids:
            for vr in conn.execute(f"SELECT * FROM vehicle_profiles WHERE id IN ({_in_clause(vp_ids)})", tuple(vp_ids)).fetchall():
                vd = dict(vr)
                try:
                    vd["specs"] = json.loads(vd.get("specs_json") or "{}")
                except Exception:
                    vd["specs"] = {}
                vp_map[int(vr["id"])] = vd

    issues_by_b = {}
    quotes_by_b = {}
    qitems_by_qv = {}
    diag_by_b = {}
    sv_by_b = {}
    hist_by_b = {}
    photos_by_b = {}
    pays_by_b = {}
    comps_by_b = {}
    wclaims_by_b = {}
    ho_by_b = {}
    msgs_by_b = {}

    if visible_ids:
        ph_v = _in_clause(visible_ids)
        v_tuple = tuple(visible_ids)
        for ir in conn.execute(f"SELECT * FROM booking_issues WHERE booking_id IN ({ph_v}) ORDER BY id ASC", v_tuple).fetchall():
            issues_by_b.setdefault(int(ir["booking_id"]), []).append(dict(ir))

        if include_details in (True, "summary"):
            qv_rows = conn.execute(f"SELECT * FROM quotation_versions WHERE booking_id IN ({ph_v}) ORDER BY version_num ASC", v_tuple).fetchall()
            qv_ids = [int(q["id"]) for q in qv_rows]
            if qv_ids:
                for qi in conn.execute(f"SELECT * FROM quotation_items WHERE quotation_version_id IN ({_in_clause(qv_ids)}) ORDER BY id ASC", tuple(qv_ids)).fetchall():
                    qitems_by_qv.setdefault(int(qi["quotation_version_id"]), []).append(dict(qi))
            for qv in qv_rows:
                qd = dict(qv)
                qd["items"] = qitems_by_qv.get(int(qv["id"]), [])
                quotes_by_b.setdefault(int(qv["booking_id"]), []).append(qd)

        if include_details is True:
            for dr in conn.execute(f"SELECT * FROM diagnosis_reports WHERE booking_id IN ({ph_v}) ORDER BY id DESC", v_tuple).fetchall():
                dd = dict(dr)
                try:
                    dd["photo_paths"] = json.loads(dd.get("photo_paths_json") or "[]")
                except Exception:
                    dd["photo_paths"] = []
                diag_by_b.setdefault(int(dr["booking_id"]), []).append(dd)

            for sv in conn.execute(f"SELECT * FROM additional_visit_requests WHERE booking_id IN ({ph_v}) ORDER BY id DESC", v_tuple).fetchall():
                sd = dict(sv)
                try:
                    sd["required_parts"] = json.loads(sd.get("required_parts_json") or "[]")
                except Exception:
                    sd["required_parts"] = []
                sv_by_b.setdefault(int(sv["booking_id"]), []).append(sd)

            for hr in conn.execute(f"SELECT * FROM booking_status_history WHERE booking_id IN ({ph_v}) ORDER BY id ASC", v_tuple).fetchall():
                hist_by_b.setdefault(int(hr["booking_id"]), []).append(dict(hr))

            for pr in conn.execute(f"SELECT * FROM work_photos WHERE booking_id IN ({ph_v}) ORDER BY id ASC", v_tuple).fetchall():
                photos_by_b.setdefault(int(pr["booking_id"]), []).append(dict(pr))

            for ho in conn.execute(f"SELECT * FROM vehicle_handovers WHERE booking_id IN ({ph_v})", v_tuple).fetchall():
                hd = dict(ho)
                try:
                    hd["handover_photo_paths"] = json.loads(hd.get("handover_photo_paths_json") or "[]")
                except Exception:
                    hd["handover_photo_paths"] = []
                ho_by_b[int(ho["booking_id"])] = hd

            for mr in conn.execute(f"SELECT * FROM booking_messages WHERE booking_id IN ({ph_v}) ORDER BY id ASC", v_tuple).fetchall():
                lst = msgs_by_b.setdefault(int(mr["booking_id"]), [])
                if len(lst) < 60:
                    lst.append(dict(mr))

        # Reuse preloaded payments/complaints/warranty claims when provided (e.g., admin bootstrap)
        if preloaded_payments is not None:
            for p in preloaded_payments:
                pays_by_b.setdefault(int(p["booking_id"]), []).append(p)
        elif include_details is True:
            for pr in conn.execute(f"SELECT * FROM payments WHERE booking_id IN ({ph_v}) ORDER BY id DESC", v_tuple).fetchall():
                pays_by_b.setdefault(int(pr["booking_id"]), []).append(dict(pr))

        if preloaded_complaints is not None:
            for c in preloaded_complaints:
                comps_by_b.setdefault(int(c["booking_id"]), []).append(c)
        elif include_details is True:
            for cr in conn.execute(f"SELECT * FROM complaints WHERE booking_id IN ({ph_v}) ORDER BY id DESC", v_tuple).fetchall():
                comps_by_b.setdefault(int(cr["booking_id"]), []).append(dict(cr))

        if preloaded_wclaims is not None:
            for w in preloaded_wclaims:
                wclaims_by_b.setdefault(int(w["booking_id"]), []).append(w)
        elif include_details is True:
            for wr in conn.execute(f"SELECT * FROM warranty_claims WHERE booking_id IN ({ph_v}) ORDER BY id DESC", v_tuple).fetchall():
                wclaims_by_b.setdefault(int(wr["booking_id"]), []).append(dict(wr))

        if include_details is False:
            pq_rows = conn.execute(
                f"""
                SELECT * FROM quotation_versions
                WHERE booking_id IN ({ph_v}) AND status IN ('PENDING_CUSTOMER', 'CLARIFICATION_REQUESTED')
                ORDER BY version_num DESC
                """,
                v_tuple,
            ).fetchall()
            for qv in pq_rows:
                quotes_by_b.setdefault(int(qv["booking_id"]), []).append(dict(qv))

    cur_now = now_iso()
    out = []
    for row in rows:
        data = dict(row)
        bid = int(data["id"])
        totals = compute_booking_approved_totals(row)
        data.update(totals)
        data["approved_total"] = totals["total"]
        data["total_bill"] = totals["total"]
        data["shop_net_payout"] = max(0, totals["total"] - int(data.get("platform_commission") or 0))
        data["zone_label"] = ZONE_LABELS.get(data.get("zone", ""), data.get("zone", ""))

        try:
            data["reported_symptoms"] = json.loads(data.get("reported_symptoms_json") or "[]")
        except Exception:
            data["reported_symptoms"] = []
        try:
            data["rejected_shop_ids"] = json.loads(data.get("rejected_shop_ids_json") or "[]")
        except Exception:
            data["rejected_shop_ids"] = []

        sos_deadline = str(data.get("sos_response_deadline") or "").strip()
        data["sos_timed_out"] = bool(
            data.get("service_mode") == "roadside"
            and not data.get("assigned_shop_id")
            and data.get("status") in ("REQUESTED", "SEARCHING_WORKSHOP")
            and sos_deadline
            and sos_deadline < cur_now
        )

        if not data.get("before_photo_path") and data.get("photo_path"):
            data["before_photo_path"] = data["photo_path"]

        if data.get("lat") is not None and data.get("lng") is not None:
            data["maps_url"] = f"https://www.google.com/maps?q={data['lat']},{data['lng']}"
        else:
            data["maps_url"] = ""

        is_owner = owner_flags[bid]
        if not is_owner or viewer_role in ("workshop", "admin") or data.get("otp_used") or data.get("otp_verified"):
            data.pop("completion_code", None)
        if viewer_role != "admin" and not is_owner:
            data.pop("tracking_secret", None)

        if viewer_role in ("public", "customer") and not is_owner:
            out.append({
                "booking_code": data.get("booking_code"),
                "status": data.get("status"),
                "repair_status": data.get("repair_status"),
                "service_mode": data.get("service_mode"),
                "vehicle_type": data.get("vehicle_type"),
                "zone": data.get("zone"),
                "zone_label": data.get("zone_label"),
                "appointment_status": data.get("appointment_status") or "",
                "payment_status": data.get("payment_status"),
                "created_at": data.get("created_at"),
                "updated_at": data.get("updated_at"),
                "requires_secret": True,
                "customer_name": "Customer",
                "customer_phone": "***",
                "address_text": data.get("zone_label") or "",
            })
            continue

        vp_details = None
        if include_details != "summary" and (full_detail_ids is None or bid in full_detail_ids):
            if data.get("vehicle_profile_id"):
                vp_details = vp_map.get(int(data["vehicle_profile_id"]))
            if not vp_details and data.get("vehicle_model"):
                matched_spec = lookup_best_vehicle_spec(data.get("vehicle_model"), vehicle_type=data.get("vehicle_type"))
                if matched_spec:
                    vp_details = {
                        "brand_model": matched_spec.get("display_name") or matched_spec["model"],
                        "vehicle_type": matched_spec["vehicle_type"],
                        "fuel_type": matched_spec.get("fuel_type", ""),
                        "transmission": matched_spec.get("transmission", ""),
                        "engine_cc": matched_spec.get("engine_cc", ""),
                        "photo_path": "",
                        "specs": matched_spec,
                    }
        data["vehicle_profile_details"] = vp_details

        sh_id = data.get("assigned_shop_id")
        if sh_id:
            sh_clean = shops_map.get(int(sh_id))
            if sh_clean and viewer_role == "public" and not is_owner:
                sh_copy = dict(sh_clean)
                sh_copy["phone"] = "***"
                sh_copy["address"] = ZONE_LABELS.get(sh_copy.get("zone", ""), "")
                data["assigned_shop"] = sh_copy
            else:
                data["assigned_shop"] = sh_clean
        else:
            data["assigned_shop"] = None

        dist_val = distance_map.get(bid) if distance_map else None
        if dist_val is not None:
            data["distance_km"] = round(dist_val, 2)

        data["issues"] = issues_by_b.get(bid, [])
        q_list = quotes_by_b.get(bid, [])
        pending_qv = None
        if include_details in (True, "summary"):
            data["quotation_versions"] = q_list
            for qd in q_list:
                if qd.get("status") in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"):
                    pending_qv = qd
        else:
            pending_qv = q_list[0] if q_list else None

        if include_details is True:
            data["diagnosis_reports"] = diag_by_b.get(bid, [])
            data["additional_visit_requests"] = sv_by_b.get(bid, [])
            data["status_history"] = hist_by_b.get(bid, [])
            data["work_photos"] = photos_by_b.get(bid, [])
            data["payments"] = pays_by_b.get(bid, [])
            data["complaints"] = comps_by_b.get(bid, [])
            data["warranty_claims"] = wclaims_by_b.get(bid, [])
            data["vehicle_handover"] = ho_by_b.get(bid)
            data["messages"] = msgs_by_b.get(bid, [])
        elif include_details == "summary":
            data["diagnosis_reports"] = []
            data["additional_visit_requests"] = []
            data["status_history"] = []
            data["work_photos"] = []
            data["payments"] = pays_by_b.get(bid, [])
            data["complaints"] = comps_by_b.get(bid, [])
            data["warranty_claims"] = wclaims_by_b.get(bid, [])
            data["vehicle_handover"] = None
            data["messages"] = []

        data["pending_quotation"] = pending_qv
        data["proposed_total"] = int(pending_qv["new_total"]) if pending_qv else totals["total"]

        v1_total = 0
        max_q_total = totals["total"]
        for qv_item in (data.get("quotation_versions") or []):
            if int(qv_item.get("version_num") or 0) == 1:
                v1_total = int(qv_item.get("new_total") or 0)
            max_q_total = max(max_q_total, int(qv_item.get("new_total") or 0))
        data["quote_spike_flag"] = bool(v1_total > 0 and max_q_total > max(2000, v1_total * 3))
        out.append(data)
    return out


def serialize_booking(conn, row, viewer_role="public", viewer_uid=None, tracking_secret="", distance_km=None, include_details=True):
    dmap = {int(row["id"]): distance_km} if (row and distance_km is not None) else None
    res = serialize_bookings_batch(
        conn,
        [row] if row else [],
        viewer_role=viewer_role,
        viewer_uid=viewer_uid,
        tracking_secret=tracking_secret,
        distance_map=dmap,
        include_details=include_details,
    )
    return res[0] if res else None


def notify_payment_disbursed(conn, b_row, amount, method_label):
    """Notify Customer, Workshop, and Admin synchronously when a job becomes PAID / Disbursed."""
    code = b_row["booking_code"]
    msg = f"Payment of ৳{amount} ({method_label}) is Paid & Disbursed. Order {code} is now COMPLETED and moved to Work History."
    if b_row["user_id"]:
        create_notification(
            conn, user_id=b_row["user_id"], role="customer", booking_code=code, category="disbursed",
            title=f"Paid & Disbursed ({code})", message=msg,
        )
    if b_row["assigned_shop_id"]:
        create_notification(
            conn, role="workshop", shop_id=b_row["assigned_shop_id"], booking_code=code, category="disbursed",
            title=f"Payment Disbursed ({code})",
            message=f"৳{amount} ({method_label}) confirmed for {b_row['customer_name']}. Moved to Work History.",
        )
    create_notification(
        conn, role="admin", booking_code=code, category="disbursed",
        title=f"Disbursed & Completed ({code})",
        message=f"{code} settled for ৳{amount} via {method_label} across Customer, Workshop & Admin.",
    )


def is_booking_fully_settled(b_row):
    st = b_row["status"]
    pst = b_row["payment_status"]
    if st in ("CANCELLED", "REFUNDED"):
        return True
    if st in ("COMPLETED", "CLOSED_WITHOUT_REPAIR") and pst in ("PAID", "REFUNDED"):
        return True
    return False


def find_active_unpaid_booking(conn, user_id=None, phone=""):
    rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
    norm = normalize_phone(phone)
    for r in rows:
        if is_booking_fully_settled(r):
            continue
        if user_id and r["user_id"] == user_id:
            return r
        if norm and normalize_phone(r["customer_phone"]) == norm:
            return r
    return None


def compute_workshop_score(conn, shop_row, dist_km, active_cnt=None):
    """Score workshops by distance, verification status, availability, and active workload."""
    if active_cnt is None:
        active_cnt = conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE assigned_shop_id = ? AND status NOT IN ('COMPLETED', 'CANCELLED', 'CLOSED_WITHOUT_REPAIR', 'REFUNDED')",
            (shop_row["id"],),
        ).fetchone()[0]
    ver_bonus = 0 if shop_row["verification_status"] == "VERIFIED" else 8
    avail_bonus = 0 if shop_row["is_available"] else 15
    return dist_km + (active_cnt * 2.5) + ver_bonus + avail_bonus


# ── Pure Django ORM Domain & Serialization Helpers (Phase 3+) ────────────────

def orm_generate_booking_code():
    from core.models import Booking
    last = Booking.objects.order_by("-id").values_list("id", "booking_code").first()
    if not last:
        return "MECH-1001"
    last_id, last_code = last
    num = 1000 + int(last_id)
    try:
        m = re.search(r"(\d+)$", str(last_code or ""))
        if m:
            num = max(num, int(m.group(1)))
    except Exception:
        pass
    return f"MECH-{num + 1}"


def orm_get_shop_active_jobs_count(shop_id):
    from core.models import Booking
    return (
        Booking.objects.filter(assigned_shop_id=shop_id)
        .exclude(status__in=("COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED"))
        .count()
    )


def orm_get_catalog_capabilities_map():
    from core.models import ServiceCatalog
    cached = _hot_cache_get("catalog_caps_map")
    if cached is not None:
        return cached
    cap_map = {
        row["id"]: row["required_capability"]
        for row in ServiceCatalog.objects.values("id", "required_capability")
        if row["required_capability"]
    }
    _hot_cache_set("catalog_caps_map", cap_map)
    return cap_map


def orm_shop_meets_booking_capabilities(shop_row, booking_row, catalog_caps_map=None, issue_pids=None):
    from core.models import BookingIssue
    if booking_row["vehicle_type"] == "car" and not shop_row["supports_car"]:
        return False, "Workshop does not service Cars."
    if booking_row["vehicle_type"] == "bike" and not shop_row["supports_bike"]:
        return False, "Workshop does not service Motorcycles."
    b_mode = booking_row["service_mode"]
    if not shop_supports_service_mode(shop_row, b_mode):
        mode_lbl = {"roadside": "SOS Roadside", "home": "In-Home", "in_workshop": "In-Workshop"}.get(b_mode, b_mode)
        return False, f"This workshop is not registered for {mode_lbl} service."
    shop_caps = set(parse_shop_capabilities(shop_row))
    if issue_pids is None:
        pids = list(BookingIssue.objects.filter(booking_id=booking_row["id"]).values_list("problem_id", flat=True))
    else:
        pids = issue_pids
    cap_map = catalog_caps_map if catalog_caps_map is not None else orm_get_catalog_capabilities_map()
    req_caps = {
        cap_map[pid]
        for pid in pids
        if pid and pid not in ("other", "preliminary-diagnosis", "legacy-issue") and cap_map.get(pid)
    }
    missing = req_caps - shop_caps
    if missing:
        return False, f"Workshop lacks required capability: {', '.join(sorted(missing))}."
    return True, ""


def orm_record_status_change(booking_id, from_status, to_status, actor_uid, actor_role, actor_name, note=""):
    from core.models import BookingStatusHistory
    BookingStatusHistory.objects.create(
        booking_id=booking_id,
        from_status=from_status or "",
        to_status=to_status,
        changed_by_user_id=actor_uid,
        changed_by_role=actor_role,
        changed_by_name=actor_name or "",
        note=note or "",
        created_at=now_iso(),
    )


def orm_upsert_workshop_settlement(booking_row, gross_amount):
    from core.billing import orm_compute_booking_commission
    from core.models import Booking, WorkshopSettlement

    if not booking_row["assigned_shop_id"]:
        return
    totals = compute_booking_approved_totals(booking_row)
    comm_calc, rate_pct, calc_base = orm_compute_booking_commission(booking_row, totals=totals)
    existing_comm = int(booking_row["platform_commission"] or 0)
    comm = existing_comm if existing_comm > 0 else comm_calc
    if booking_row["commission_rate_snapshot"] is None or not booking_row["commission_base_snapshot"]:
        Booking.objects.filter(id=booking_row["id"]).update(
            platform_commission=comm,
            commission_rate_snapshot=rate_pct,
            commission_base_snapshot=calc_base,
        )
    net = max(0, int(gross_amount) - comm)
    WorkshopSettlement.objects.update_or_create(
        booking_id=booking_row["id"],
        defaults={
            "shop_id": booking_row["assigned_shop_id"],
            "gross_amount": int(gross_amount),
            "platform_commission": comm,
            "net_shop_payout": net,
            "status": "PENDING",
            "created_at": now_iso(),
        },
    )


def orm_notify_payment_disbursed(b_row, amount, method_label):
    code = b_row["booking_code"]
    msg = f"Payment of ৳{amount} ({method_label}) is Paid & Disbursed. Order {code} is now COMPLETED and moved to Work History."
    if b_row["user_id"]:
        orm_create_notification(
            user_id=b_row["user_id"], role="customer", booking_code=code, category="disbursed",
            title=f"Paid & Disbursed ({code})", message=msg,
        )
    if b_row["assigned_shop_id"]:
        orm_create_notification(
            role="workshop", shop_id=b_row["assigned_shop_id"], booking_code=code, category="disbursed",
            title=f"Payment Disbursed ({code})",
            message=f"৳{amount} ({method_label}) confirmed for {b_row['customer_name']}. Moved to Work History.",
        )
    orm_create_notification(
        role="admin", booking_code=code, category="disbursed",
        title=f"Disbursed & Completed ({code})",
        message=f"{code} settled for ৳{amount} via {method_label} across Customer, Workshop & Admin.",
    )


def orm_find_active_unpaid_booking(user_id=None, phone=""):
    from django.db.models import Q
    from core.models import Booking
    norm = normalize_phone(phone)
    q = Q()
    if user_id:
        q |= Q(user_id=user_id)
    if norm:
        cands = phone_candidates(norm)
        if cands:
            q |= Q(customer_phone__in=cands)
    if not q:
        return None
    qs = (
        Booking.objects.filter(q)
        .exclude(status__in=("CANCELLED", "REFUNDED"))
        .exclude(status__in=("COMPLETED", "CLOSED_WITHOUT_REPAIR"), payment_status__in=("PAID", "REFUNDED"))
        .order_by("-id")
        .values()
    )
    for r in qs:
        if is_booking_fully_settled(r):
            continue
        return r
    return None


def _probe_child_tables_exist(detail_ids, need_pays=True, need_comps=True, need_wclaims=True):
    from django.db import connection
    if not detail_ids:
        return set()
    ph = ",".join("%s" for _ in detail_ids)
    checks = [
        ("diag", f"EXISTS(SELECT 1 FROM diagnosis_reports WHERE booking_id IN ({ph}))", detail_ids),
        ("sv", f"EXISTS(SELECT 1 FROM additional_visit_requests WHERE booking_id IN ({ph}))", detail_ids),
        ("hist", f"EXISTS(SELECT 1 FROM booking_status_history WHERE booking_id IN ({ph}))", detail_ids),
        ("photos", f"EXISTS(SELECT 1 FROM work_photos WHERE booking_id IN ({ph}))", detail_ids),
        ("ho", f"EXISTS(SELECT 1 FROM vehicle_handovers WHERE booking_id IN ({ph}))", detail_ids),
        ("msgs", f"EXISTS(SELECT 1 FROM booking_messages WHERE booking_id IN ({ph}))", detail_ids),
    ]
    if need_pays:
        checks.append(("pays", f"EXISTS(SELECT 1 FROM payments WHERE booking_id IN ({ph}))", detail_ids))
    if need_comps:
        checks.append(("comps", f"EXISTS(SELECT 1 FROM complaints WHERE booking_id IN ({ph}))", detail_ids))
    if need_wclaims:
        checks.append(("wclaims", f"EXISTS(SELECT 1 FROM warranty_claims WHERE booking_id IN ({ph}))", detail_ids))
    sql = "SELECT " + ", ".join(f"CASE WHEN {expr} THEN 1 ELSE 0 END" for _, expr, _ in checks)
    params = []
    for _, _, p in checks:
        params.extend(p)
    with connection.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
    return {checks[i][0] for i, v in enumerate(row or ()) if v}


def orm_serialize_bookings_batch(
    rows,
    viewer_role="public",
    viewer_uid=None,
    tracking_secret="",
    distance_map=None,
    include_details=True,
    preloaded_shops=None,
    preloaded_payments=None,
    preloaded_complaints=None,
    preloaded_wclaims=None,
    preloaded_vehicles=None,
    full_detail_ids=None,
):
    from core.models import (
        AdditionalVisitRequest,
        BookingIssue,
        BookingMessage,
        BookingStatusHistory,
        Complaint,
        DiagnosisReport,
        PartnerShop,
        Payment,
        QuotationItem,
        QuotationVersion,
        VehicleHandover,
        VehicleProfile,
        WarrantyClaim,
        WorkPhoto,
    )

    if not rows:
        return []
    booking_ids = [int(r["id"]) for r in rows]

    owner_flags = {}
    visible_ids = []
    for r in rows:
        bid = int(r["id"])
        is_owner = False
        if viewer_role == "customer" and viewer_uid and r["user_id"] == viewer_uid:
            is_owner = True
        if not is_owner and viewer_role in ("public", "customer") and tracking_secret:
            if r["tracking_secret"] and hmac.compare_digest(str(r["tracking_secret"]), str(tracking_secret)):
                is_owner = True
        owner_flags[bid] = is_owner
        if not (viewer_role in ("public", "customer") and not is_owner):
            visible_ids.append(bid)

    shops_map = dict(preloaded_shops) if preloaded_shops is not None else {}
    needed_shop_ids = sorted({int(r["assigned_shop_id"]) for r in rows if r["assigned_shop_id"] and int(r["assigned_shop_id"]) not in shops_map})
    if needed_shop_ids:
        for sr in PartnerShop.objects.filter(id__in=needed_shop_ids).values():
            shops_map[int(sr["id"])] = sanitize_shop(sr)

    vp_map = dict(preloaded_vehicles) if preloaded_vehicles is not None else {}
    if include_details != "summary":
        vp_ids = sorted({
            int(r["vehicle_profile_id"])
            for r in rows
            if r["vehicle_profile_id"]
            and int(r["id"]) in visible_ids
            and int(r["vehicle_profile_id"]) not in vp_map
            and (full_detail_ids is None or int(r["id"]) in full_detail_ids)
        })
        if vp_ids:
            for vd in VehicleProfile.objects.filter(id__in=vp_ids).values():
                try:
                    vd["specs"] = json.loads(vd.get("specs_json") or "{}")
                except Exception:
                    vd["specs"] = {}
                vp_map[int(vd["id"])] = vd

    issues_by_b, quotes_by_b, qitems_by_qv = {}, {}, {}
    diag_by_b, sv_by_b, hist_by_b, photos_by_b = {}, {}, {}, {}
    pays_by_b, comps_by_b, wclaims_by_b, ho_by_b, msgs_by_b = {}, {}, {}, {}, {}

    if visible_ids:
        read_jobs = {
            "issues": lambda: list(BookingIssue.objects.filter(booking_id__in=visible_ids).order_by("id").values()),
        }
        if include_details in (True, "summary"):
            def _fetch_qvs():
                rows_qv = list(QuotationVersion.objects.filter(booking_id__in=visible_ids).order_by("version_num").values())
                ids_qv = [int(q["id"]) for q in rows_qv]
                rows_qi = (
                    list(QuotationItem.objects.filter(quotation_version_id__in=ids_qv).order_by("id").values())
                    if ids_qv
                    else []
                )
                return rows_qv, rows_qi

            read_jobs["qvs"] = _fetch_qvs
        elif include_details is False:
            read_jobs["qvs_pending"] = lambda: list(
                QuotationVersion.objects.filter(
                    booking_id__in=visible_ids, status__in=("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED")
                ).order_by("-version_num").values()
            )

        detail_ids = (
            [bid for bid in visible_ids if bid in full_detail_ids]
            if (include_details is True and full_detail_ids is not None)
            else (visible_ids if include_details is True else [])
        )
        if detail_ids:
            existing_tables = _probe_child_tables_exist(
                detail_ids,
                need_pays=(preloaded_payments is None),
                need_comps=(preloaded_complaints is None),
                need_wclaims=(preloaded_wclaims is None),
            )
            if "diag" in existing_tables:
                read_jobs["diag"] = lambda: list(DiagnosisReport.objects.filter(booking_id__in=detail_ids).order_by("-id").values())
            if "sv" in existing_tables:
                read_jobs["sv"] = lambda: list(AdditionalVisitRequest.objects.filter(booking_id__in=detail_ids).order_by("-id").values())
            if "hist" in existing_tables:
                read_jobs["hist"] = lambda: list(BookingStatusHistory.objects.filter(booking_id__in=detail_ids).order_by("id").values())
            if "photos" in existing_tables:
                read_jobs["photos"] = lambda: list(WorkPhoto.objects.filter(booking_id__in=detail_ids).order_by("id").values())
            if "ho" in existing_tables:
                read_jobs["ho"] = lambda: list(VehicleHandover.objects.filter(booking_id__in=detail_ids).values())
            if "msgs" in existing_tables:
                read_jobs["msgs"] = lambda: list(BookingMessage.objects.filter(booking_id__in=detail_ids).order_by("id").values())
            if preloaded_payments is None and "pays" in existing_tables:
                read_jobs["pays"] = lambda: list(Payment.objects.filter(booking_id__in=detail_ids).order_by("-id").values())
            if preloaded_complaints is None and "comps" in existing_tables:
                read_jobs["comps"] = lambda: list(Complaint.objects.filter(booking_id__in=detail_ids).order_by("-id").values())
            if preloaded_wclaims is None and "wclaims" in existing_tables:
                read_jobs["wclaims"] = lambda: list(WarrantyClaim.objects.filter(booking_id__in=detail_ids).order_by("-id").values())

        batch_res = orm_parallel_reads(read_jobs)

        for ir in batch_res["issues"]:
            issues_by_b.setdefault(int(ir["booking_id"]), []).append(ir)

        if "qvs" in batch_res:
            qv_rows, qi_rows = batch_res["qvs"]
            for qi in qi_rows:
                qitems_by_qv.setdefault(int(qi["quotation_version_id"]), []).append(qi)
            for qv in qv_rows:
                qv["items"] = qitems_by_qv.get(int(qv["id"]), [])
                quotes_by_b.setdefault(int(qv["booking_id"]), []).append(qv)
        elif "qvs_pending" in batch_res:
            for qv in batch_res["qvs_pending"]:
                quotes_by_b.setdefault(int(qv["booking_id"]), []).append(qv)

        if include_details is True and detail_ids:
            for dd in batch_res.get("diag", []):
                try:
                    dd["photo_paths"] = json.loads(dd.get("photo_paths_json") or "[]")
                except Exception:
                    dd["photo_paths"] = []
                diag_by_b.setdefault(int(dd["booking_id"]), []).append(dd)

            for sd in batch_res.get("sv", []):
                try:
                    sd["required_parts"] = json.loads(sd.get("required_parts_json") or "[]")
                except Exception:
                    sd["required_parts"] = []
                sv_by_b.setdefault(int(sd["booking_id"]), []).append(sd)

            for hr in batch_res.get("hist", []):
                hist_by_b.setdefault(int(hr["booking_id"]), []).append(hr)

            for pr in batch_res.get("photos", []):
                photos_by_b.setdefault(int(pr["booking_id"]), []).append(pr)

            for hd in batch_res.get("ho", []):
                try:
                    hd["handover_photo_paths"] = json.loads(hd.get("handover_photo_paths_json") or "[]")
                except Exception:
                    hd["handover_photo_paths"] = []
                ho_by_b[int(hd["booking_id"])] = hd

            for mr in batch_res.get("msgs", []):
                lst = msgs_by_b.setdefault(int(mr["booking_id"]), [])
                if len(lst) < 60:
                    lst.append(mr)

        for p in (preloaded_payments if preloaded_payments is not None else batch_res.get("pays", [])):
            pays_by_b.setdefault(int(p["booking_id"]), []).append(p)

        for c in (preloaded_complaints if preloaded_complaints is not None else batch_res.get("comps", [])):
            comps_by_b.setdefault(int(c["booking_id"]), []).append(c)

        for w in (preloaded_wclaims if preloaded_wclaims is not None else batch_res.get("wclaims", [])):
            wclaims_by_b.setdefault(int(w["booking_id"]), []).append(w)

    cur_now = now_iso()
    out = []
    for row in rows:
        data = dict(row)
        bid = int(data["id"])
        totals = compute_booking_approved_totals(row)
        data.update(totals)
        data["approved_total"] = totals["total"]
        data["total_bill"] = totals["total"]
        data["shop_net_payout"] = max(0, totals["total"] - int(data.get("platform_commission") or 0))
        data["zone_label"] = ZONE_LABELS.get(data.get("zone", ""), data.get("zone", ""))

        try:
            data["reported_symptoms"] = json.loads(data.get("reported_symptoms_json") or "[]")
        except Exception:
            data["reported_symptoms"] = []
        try:
            data["rejected_shop_ids"] = json.loads(data.get("rejected_shop_ids_json") or "[]")
        except Exception:
            data["rejected_shop_ids"] = []

        sos_deadline = str(data.get("sos_response_deadline") or "").strip()
        data["sos_timed_out"] = bool(
            data.get("service_mode") == "roadside"
            and not data.get("assigned_shop_id")
            and data.get("status") in ("REQUESTED", "SEARCHING_WORKSHOP")
            and sos_deadline
            and sos_deadline < cur_now
        )

        if not data.get("before_photo_path") and data.get("photo_path"):
            data["before_photo_path"] = data["photo_path"]

        if data.get("lat") is not None and data.get("lng") is not None:
            data["maps_url"] = f"https://www.google.com/maps?q={data['lat']},{data['lng']}"
        else:
            data["maps_url"] = ""

        is_owner = owner_flags[bid]
        if not is_owner or viewer_role in ("workshop", "admin") or data.get("otp_used") or data.get("otp_verified"):
            data.pop("completion_code", None)
        if viewer_role != "admin" and not is_owner:
            data.pop("tracking_secret", None)

        if viewer_role in ("public", "customer") and not is_owner:
            out.append({
                "booking_code": data.get("booking_code"),
                "status": data.get("status"),
                "repair_status": data.get("repair_status"),
                "service_mode": data.get("service_mode"),
                "vehicle_type": data.get("vehicle_type"),
                "zone": data.get("zone"),
                "zone_label": data.get("zone_label"),
                "appointment_status": data.get("appointment_status") or "",
                "payment_status": data.get("payment_status"),
                "created_at": data.get("created_at"),
                "updated_at": data.get("updated_at"),
                "requires_secret": True,
                "customer_name": "Customer",
                "customer_phone": "***",
                "address_text": data.get("zone_label") or "",
            })
            continue

        vp_details = None
        if include_details != "summary" and (full_detail_ids is None or bid in full_detail_ids):
            if data.get("vehicle_profile_id"):
                vp_details = vp_map.get(int(data["vehicle_profile_id"]))
            if not vp_details and data.get("vehicle_model"):
                matched_spec = lookup_best_vehicle_spec(data.get("vehicle_model"), vehicle_type=data.get("vehicle_type"))
                if matched_spec:
                    vp_details = {
                        "brand_model": matched_spec.get("display_name") or matched_spec["model"],
                        "vehicle_type": matched_spec["vehicle_type"],
                        "fuel_type": matched_spec.get("fuel_type", ""),
                        "transmission": matched_spec.get("transmission", ""),
                        "engine_cc": matched_spec.get("engine_cc", ""),
                        "photo_path": "",
                        "specs": matched_spec,
                    }
        data["vehicle_profile_details"] = vp_details

        sh_id = data.get("assigned_shop_id")
        if sh_id:
            sh_clean = shops_map.get(int(sh_id))
            if sh_clean and viewer_role == "public" and not is_owner:
                sh_copy = dict(sh_clean)
                sh_copy["phone"] = "***"
                sh_copy["address"] = ZONE_LABELS.get(sh_copy.get("zone", ""), "")
                data["assigned_shop"] = sh_copy
            else:
                data["assigned_shop"] = sh_clean
        else:
            data["assigned_shop"] = None

        dist_val = distance_map.get(bid) if distance_map else None
        if dist_val is not None:
            data["distance_km"] = round(dist_val, 2)

        data["issues"] = issues_by_b.get(bid, [])
        q_list = quotes_by_b.get(bid, [])
        pending_qv = None
        if include_details in (True, "summary"):
            data["quotation_versions"] = q_list
            for qd in q_list:
                if qd.get("status") in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"):
                    pending_qv = qd
        else:
            pending_qv = q_list[0] if q_list else None

        if include_details is True:
            data["diagnosis_reports"] = diag_by_b.get(bid, [])
            data["additional_visit_requests"] = sv_by_b.get(bid, [])
            data["status_history"] = hist_by_b.get(bid, [])
            data["work_photos"] = photos_by_b.get(bid, [])
            data["payments"] = pays_by_b.get(bid, [])
            data["complaints"] = comps_by_b.get(bid, [])
            data["warranty_claims"] = wclaims_by_b.get(bid, [])
            data["vehicle_handover"] = ho_by_b.get(bid)
            data["messages"] = msgs_by_b.get(bid, [])
        elif include_details == "summary":
            data["diagnosis_reports"] = []
            data["additional_visit_requests"] = []
            data["status_history"] = []
            data["work_photos"] = []
            data["payments"] = pays_by_b.get(bid, [])
            data["complaints"] = comps_by_b.get(bid, [])
            data["warranty_claims"] = wclaims_by_b.get(bid, [])
            data["vehicle_handover"] = None
            data["messages"] = []

        data["pending_quotation"] = pending_qv
        data["proposed_total"] = int(pending_qv["new_total"]) if pending_qv else totals["total"]

        v1_total = 0
        max_q_total = totals["total"]
        for qv_item in (data.get("quotation_versions") or []):
            if int(qv_item.get("version_num") or 0) == 1:
                v1_total = int(qv_item.get("new_total") or 0)
            max_q_total = max(max_q_total, int(qv_item.get("new_total") or 0))
        data["quote_spike_flag"] = bool(v1_total > 0 and max_q_total > max(2000, v1_total * 3))
        out.append(data)
    return out


def orm_serialize_booking(row, viewer_role="public", viewer_uid=None, tracking_secret="", distance_km=None, include_details=True):
    dmap = {int(row["id"]): distance_km} if (row and distance_km is not None) else None
    res = orm_serialize_bookings_batch(
        [row] if row else [],
        viewer_role=viewer_role,
        viewer_uid=viewer_uid,
        tracking_secret=tracking_secret,
        distance_map=dmap,
        include_details=include_details,
    )
    return res[0] if res else None


def orm_compute_workshop_score(shop_row, dist_km, active_cnt=None):
    if active_cnt is None:
        active_cnt = orm_get_shop_active_jobs_count(shop_row["id"])
    ver_bonus = 0 if shop_row["verification_status"] == "VERIFIED" else 8
    avail_bonus = 0 if shop_row["is_available"] else 15
    return dist_km + (active_cnt * 2.5) + ver_bonus + avail_bonus


def orm_send_payment_receipt_email(booking_row, amount_bdt, payment_method):
    """ORM version of send_payment_receipt_email without opening a raw sqlite connection."""
    from core.models import PartnerShop, User
    uid = booking_row.get("user_id") if isinstance(booking_row, dict) else booking_row["user_id"]
    if not uid:
        return False
    u = User.objects.filter(id=uid).values("name", "email").first()
    if not u or not u["email"]:
        return False
    shop_name = "MECH Partner Workshop"
    sid = booking_row.get("assigned_shop_id") if isinstance(booking_row, dict) else booking_row["assigned_shop_id"]
    if sid:
        sh = PartnerShop.objects.filter(id=sid).values("shop_name").first()
        if sh:
            shop_name = sh["shop_name"]
    code = booking_row["booking_code"]
    inv = booking_row.get("invoice_number") or f"INV-{code}"
    w_exp = booking_row.get("warranty_expires_at") or f"{booking_row.get('warranty_days', 0)} days"
    subject = f"MECH Payment Receipt — {code} (৳{amount_bdt:,} Confirmed)"
    veh = booking_row.get("vehicle_model") or booking_row.get("vehicle_type") or ""
    text_body = (
        f"Assalamu Alaikum {u['name']},\n\n"
        f"Your payment has been confirmed on MECH Bangladesh.\n"
        f"Booking Code: {code}\n"
        f"Invoice Number: {inv}\n"
        f"Partner Workshop: {shop_name}\n"
        f"Vehicle: {veh}\n"
        f"Confirmed Amount Paid: ৳{amount_bdt:,}\n"
        f"Payment Method: {payment_method}\n"
        f"Workmanship Warranty: Valid until {w_exp}\n\n"
        f"ANTI-FRAUD CHECK: If you paid a different amount than ৳{amount_bdt:,}, please sign in at "
        f"https://gari-sheba-bd.onrender.com and report it under Complaints & Support immediately.\n\n"
        f"Thank you for trusting MECH Bangladesh."
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;">
      <div style="background:#181e24;color:#ffffff;padding:20px 24px;">
        <div style="font-size:12px;letter-spacing:1px;color:#ff8b5c;font-weight:700;">MECH BANGLADESH · OFFICIAL RECEIPT</div>
        <h2 style="margin:6px 0 0;font-size:20px;">Payment Confirmed: ৳{amount_bdt:,}</h2>
      </div>
      <div style="padding:22px 24px;color:#1e293b;font-size:14px;line-height:1.6;">
        <p style="margin-top:0;">Assalamu Alaikum <strong>{u['name']}</strong>,</p>
        <p><strong>{shop_name}</strong> has confirmed receipt of your payment for booking <strong>{code}</strong>.</p>
        <table style="width:100%;border-collapse:collapse;margin:16px 0;font-size:13.5px;">
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Invoice</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:600;">{inv}</td></tr>
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Vehicle</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;">{veh}</td></tr>
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Payment Method</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;">{payment_method}</td></tr>
          <tr><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;color:#64748b;">Warranty</td><td style="padding:8px 0;border-bottom:1px solid #e2e8f0;text-align:right;">{w_exp}</td></tr>
          <tr><td style="padding:10px 0;font-weight:700;">Confirmed Amount</td><td style="padding:10px 0;text-align:right;font-weight:700;color:#b84a1e;font-size:16px;">৳{amount_bdt:,}</td></tr>
        </table>
        <div style="background:#fef9ec;border:1px solid #f59e0b;border-radius:8px;padding:12px;font-size:12.5px;color:#78350f;">
          <strong>Paid a different amount?</strong> If the workshop collected more or less than ৳{amount_bdt:,}, please open
          <a href="https://gari-sheba-bd.onrender.com" style="color:#b84a1e;font-weight:600;">MECH Complaints &amp; Support</a> immediately.
        </div>
      </div>
    </div>
    """
    sent = send_mech_email_async(u["email"], subject, text_body, html_body)
    if sent:
        orm_log_audit(uid, "system", "MECH Mailer", "PAYMENT_RECEIPT_EMAILED", "booking", code, f"Receipt emailed to {u['email']} (৳{amount_bdt})")
    return sent


def orm_set_setting(key, val):
    from core.models import PlatformSetting
    PlatformSetting.objects.update_or_create(
        key=key,
        defaults={
            "value_json": json.dumps(val, ensure_ascii=False),
            "updated_at": now_iso(),
        },
    )
    _hot_cache_clear()


def orm_find_or_create_whatsapp_customer(customer_name, customer_phone, zone="bashundhara", address_text=""):
    """ORM equivalent of find_or_create_whatsapp_customer."""
    from core.models import User
    norm = normalize_phone(customer_phone)
    cands = phone_candidates(norm)
    row = (
        User.objects.filter(role="customer", phone__in=cands)
        .order_by("id")
        .values("id", "phone", "default_address")
        .first()
        if cands
        else None
    )
    if row:
        if address_text and not row["default_address"]:
            User.objects.filter(id=row["id"]).update(
                default_address=address_text[:250],
                default_zone=zone if zone in VALID_ZONES else "bashundhara",
            )
        return row["id"]
    base_uname = f"wa_{norm}"
    uname = base_uname
    n = 1
    while User.objects.filter(username__iexact=uname).exists():
        uname = f"{base_uname}_{n}"
        n += 1
    t = now_iso()
    u = User.objects.create(
        name=customer_name,
        phone=customer_phone,
        email="",
        default_zone=zone if zone in VALID_ZONES else "bashundhara",
        default_address=address_text[:250],
        default_landmark="",
        username=uname,
        password_hash=hash_password(secrets.token_hex(16)),
        role="customer",
        membership_plan="free",
        membership_since=t,
        created_at=t,
    )
    return u.id
