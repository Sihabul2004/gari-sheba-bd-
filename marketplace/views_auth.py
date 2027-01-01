"""Plain Django ORM Views for Authentication, Session, OTP & Profile Bootstrap (Group 2 of Phase 3)."""
import json
import re
import secrets
import time
import urllib.parse
import urllib.request
from datetime import timedelta
from http import HTTPStatus

from django.contrib.auth import authenticate
from django.db import transaction
from django.middleware.csrf import get_token
from django.views.decorators.http import require_GET, require_POST

from core.auth import invalidate_user_sessions
from core.billing import orm_get_user_membership_summary
from core.db import (
    DEFAULT_MEMBERSHIP_PLANS,
    dhaka_now,
    hash_password,
    is_production_env,
    normalize_phone,
    now_iso,
    validate_bd_phone,
    validate_password_policy,
    verify_password,
)
from core.http import (
    check_rate_limit,
    clear_session,
    create_session,
    get_session,
    json_response,
    json_with_cookie,
    parse_json_object_body,
    rate_limit_api,
)
from core.models import Booking, EmailOtpCode, LoginAttempt, MembershipSubscription, PasswordResetCode, User, VehicleProfile
from core.services import (
    ADMIN_PATH,
    ADMIN_USER,
    IS_EPHEMERAL_ENV,
    VALID_ROLES,
    VALID_ZONES,
    _hot_cache_clear,
    get_email_provider_status,
    is_booking_fully_settled,
    normalize_area_value,
    orm_derive_unique_username,
    orm_get_all_settings,
    orm_get_google_client_id,
    orm_get_whatsapp_business_phone,
    orm_is_phone_blocked,
    orm_log_audit,
    orm_parallel_reads,
    orm_serialize_bookings_batch,
    orm_verify_and_consume_email_otp,
    phone_candidates,
    sanitize_user,
    send_mech_email_async,
    validate_email_addr,
    validate_person_name,
)


@require_GET
@rate_limit_api("api_get", 240, 60)
def auth_config_view(request):
    return json_response({
        "google_client_id": orm_get_google_client_id(),
        "whatsapp_business_phone": orm_get_whatsapp_business_phone(),
        "csrf_token": get_token(request),
    })


def _build_me_dict(request):
    sess = get_session(request)
    all_cfg = orm_get_all_settings({
        "membership_plans": DEFAULT_MEMBERSHIP_PLANS,
        "google_client_id": "",
    })
    plans = all_cfg.get("membership_plans", DEFAULT_MEMBERSHIP_PLANS)
    g_cid = orm_get_google_client_id()

    if not sess:
        return {
            "authenticated": False,
            "role": None,
            "csrf_token": get_token(request),
            "membership_plans": plans,
            "membership_status": orm_get_user_membership_summary(None),
            "google_client_id": g_cid,
        }

    user_data = None
    vehicles = []
    history = []
    active_booking = None
    mem_status = orm_get_user_membership_summary(None)

    if sess.get("user_id"):
        uid = sess["user_id"]
        if sess["role"] == "customer":
            me_fetched = orm_parallel_reads({
                "user": lambda: User.objects.filter(id=uid).values().first(),
                "pending_sub": lambda: (
                    MembershipSubscription.objects.filter(user_id=uid, status="PENDING_VERIFICATION")
                    .order_by("-id")
                    .values()
                    .first()
                ),
                "vehicles": lambda: list(VehicleProfile.objects.filter(user_id=uid).order_by("-id").values()),
                "bookings": lambda: list(Booking.objects.filter(user_id=uid).order_by("-id").values()[:120]),
            })
            u = me_fetched["user"]
            if u:
                user_data = sanitize_user(u)
                rows = me_fetched["bookings"]
                mem_status = orm_get_user_membership_summary(
                    uid,
                    user_row=u,
                    pending_sub=me_fetched["pending_sub"],
                    user_bookings=rows,
                )
                vp_map = {}
                for vd in me_fetched["vehicles"]:
                    try:
                        vd["specs"] = json.loads(vd.get("specs_json") or "{}")
                    except Exception:
                        vd["specs"] = {}
                    vehicles.append(vd)
                    vp_map[int(vd["id"])] = vd
                active_row = next((r for r in rows if not is_booking_fully_settled(r)), None)
                full_ids = {int(active_row["id"])} if active_row else set()
                history = orm_serialize_bookings_batch(
                    rows,
                    viewer_role=sess["role"],
                    viewer_uid=u["id"],
                    preloaded_vehicles=vp_map,
                    full_detail_ids=full_ids,
                )
                if active_row:
                    active_id = int(active_row["id"])
                    for sb in history:
                        if int(sb.get("id") or 0) == active_id:
                            active_booking = sb
                            break
        else:
            u = User.objects.filter(id=uid).values().first()
            if u:
                user_data = sanitize_user(u)

    return {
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
    }


@require_GET
@rate_limit_api("api_get", 240, 60)
def me_view(request):
    return json_response(_build_me_dict(request))


@require_POST
def logout_view(request):
    clear_session(request)
    resp = json_response({"redirect": "/login"})
    resp.delete_cookie("gc_csrf", path="/", samesite="Strict")
    return resp


@require_POST
@rate_limit_api("auth", 25, 300)
def register_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    name, name_err = validate_person_name(data.get("name", ""))
    if name_err:
        return json_response({"error": name_err}, HTTPStatus.BAD_REQUEST)
    norm_phone, ph_err = validate_bd_phone(data.get("phone", ""))
    if ph_err:
        return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
    email, em_err = validate_email_addr(data.get("email", ""))
    if em_err:
        return json_response({"error": em_err}, HTTPStatus.BAD_REQUEST)

    raw_username = str(data.get("username", "")).strip().lower()
    password, pw_err = validate_password_policy(data.get("password", ""), "Password")
    if pw_err:
        return json_response({"error": pw_err}, HTTPStatus.BAD_REQUEST)

    def_zone = normalize_area_value(data.get("default_zone", ""), default="bashundhara")
    def_addr = str(data.get("default_address", "")).strip()[:250]

    if orm_is_phone_blocked(norm_phone):
        return json_response({"error": "This mobile number has been restricted from MECH registration."}, HTTPStatus.FORBIDDEN)
    if email and User.objects.filter(email__iexact=email).exclude(email="").exists():
        return json_response({"error": "An account with this email / Gmail already exists. Please sign in."}, HTTPStatus.CONFLICT)

    cands = phone_candidates(norm_phone)
    for ex_u in User.objects.filter(role="customer", phone__in=cands).values("id", "phone", "username", "email"):
        is_legacy_wa_guest = str(ex_u["username"] or "").startswith("wa_") and not (ex_u["email"] or "").strip()
        if not is_legacy_wa_guest and normalize_phone(ex_u["phone"]) == norm_phone:
            return json_response({"error": "An account with this mobile number already exists. Please sign in."}, HTTPStatus.CONFLICT)

    raw_otp = re.sub(r"\s+", "", str(data.get("otp_code", "")).strip())
    require_otp = bool(data.get("require_otp")) or bool(raw_otp) or (IS_EPHEMERAL_ENV and get_email_provider_status()["configured"])
    otp_verified = 0
    if require_otp:
        if not email:
            return json_response({"error": "A valid email address is required to verify your registration OTP."}, HTTPStatus.BAD_REQUEST)
        rl = check_rate_limit(request, "otp_verify_acct", 10, 300, key=f"reg:{email}")
        if rl is not None:
            return rl
        if not re.match(r"^\d{6}$", raw_otp):
            return json_response({"error": "Please enter the 6-digit registration OTP sent to your email."}, HTTPStatus.BAD_REQUEST)
        ok_otp, otp_err = orm_verify_and_consume_email_otp(email, raw_otp, ("register", "verify"))
        if not ok_otp:
            return json_response(
                {"error": otp_err or "Invalid or expired 6-digit registration OTP. Please click Send OTP again."},
                HTTPStatus.BAD_REQUEST,
            )
        otp_verified = 1

    with transaction.atomic():
        if raw_username:
            if not re.match(r"^[a-z0-9_.-]{3,32}$", raw_username):
                return json_response({"error": "Username must be 3-32 letters, numbers, dots, or underscores."}, HTTPStatus.BAD_REQUEST)
            if raw_username == ADMIN_USER.lower() or User.objects.filter(username__iexact=raw_username).exists():
                return json_response({"error": "Username is already taken."}, HTTPStatus.CONFLICT)
            username = raw_username
        else:
            username = orm_derive_unique_username(email or name)

        t = now_iso()
        u_obj = User.objects.create(
            name=name,
            phone=norm_phone,
            email=email,
            email_verified=otp_verified,
            phone_verified=0,
            default_zone=def_zone,
            default_address=def_addr,
            username=username,
            password_hash=hash_password(password),
            role="customer",
            shop_id=None,
            membership_plan="free",
            membership_since=t,
            created_at=t,
        )
        user_dict = sanitize_user(User.objects.filter(id=u_obj.id).values().first())

    token, csrf = create_session("customer", user_id=u_obj.id, username=username, request=request)
    return json_with_cookie(
        request,
        {"user": user_dict, "role": "customer", "csrf_token": csrf, "redirect": "/"},
        token,
        csrf,
        HTTPStatus.CREATED,
    )


@require_POST
@rate_limit_api("auth", 25, 300)
def login_view(request):
    from core.http import client_ip

    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    identifier = str(data.get("username", "")).strip()
    ident_low = identifier.lower()
    password, pw_err = validate_password_policy(data.get("password", ""), "Password")
    if pw_err:
        return json_response({"error": pw_err}, HTTPStatus.BAD_REQUEST)

    if ident_low:
        rl = check_rate_limit(request, "login_acct", 12, 300, key=f"acct:{ident_low}")
        if rl is not None:
            return rl

    ip_key = f"{client_ip(request)}:{ident_low}"
    acct_key = f"acct:{ident_low}"
    cur_now = now_iso()

    att_ip = LoginAttempt.objects.filter(ip_key=ip_key).values().first()
    att_acct = LoginAttempt.objects.filter(ip_key=acct_key).values().first() if ident_low else None
    if (att_ip and att_ip["locked_until"] and att_ip["locked_until"] > cur_now) or (
        att_acct and att_acct["locked_until"] and att_acct["locked_until"] > cur_now
    ):
        return json_response({"error": "Too many failed login attempts. Try again in 5 minutes."}, HTTPStatus.TOO_MANY_REQUESTS)

    dj_auth_user = authenticate(request, username=identifier, password=password)
    if dj_auth_user is not None:
        LoginAttempt.objects.filter(ip_key__in=[ip_key, acct_key]).delete()
        m_role = getattr(dj_auth_user, "_mech_role", "customer")
        m_uid = getattr(dj_auth_user, "_mech_user_id", None)
        m_shop = getattr(dj_auth_user, "_mech_shop_id", None)
        m_uname = getattr(dj_auth_user, "_mech_username", identifier)
        redirect = {"admin": ADMIN_PATH, "workshop": "/workshop"}.get(m_role, "/")
        if m_uid is not None:
            u_fresh = User.objects.filter(id=m_uid).values().first()
            payload = {"role": m_role, "user": sanitize_user(u_fresh), "redirect": redirect}
        else:
            payload = {"role": "admin", "redirect": ADMIN_PATH}

        token, csrf = create_session(
            m_role,
            user_id=m_uid,
            shop_id=m_shop,
            username=m_uname,
            request=request,
        )
        payload["csrf_token"] = csrf
        return json_with_cookie(request, payload, token, csrf)

    for l_key, att_row, max_fail in ((ip_key, att_ip, 5), (acct_key, att_acct, 10)):
        if not l_key or l_key == "acct:":
            continue
        prev_cnt = att_row["attempts"] if att_row else 0
        new_cnt = prev_cnt + 1
        locked = (dhaka_now() + timedelta(minutes=5)).isoformat(timespec="seconds") if new_cnt >= max_fail else ""
        LoginAttempt.objects.update_or_create(
            ip_key=l_key,
            defaults={"attempts": new_cnt, "locked_until": locked, "updated_at": cur_now},
        )

    return json_response(
        {"error": "Invalid email, mobile number, username, or password."},
        HTTPStatus.UNAUTHORIZED,
    )


@require_POST
@rate_limit_api("auth", 25, 300)
def google_auth_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    cred = str(data.get("credential", "")).strip()
    if not cred:
        return json_response({"error": "Google credential token required."}, HTTPStatus.BAD_REQUEST)

    g_cid = orm_get_google_client_id()
    if not g_cid:
        return json_response(
            {"error": "Google OAuth Client ID is not configured yet. Sign in with your email & password, or set GOOGLE_CLIENT_ID in Admin Settings."},
            HTTPStatus.BAD_REQUEST,
        )

    try:
        verify_url = "https://oauth2.googleapis.com/tokeninfo?id_token=" + urllib.parse.quote(cred)
        with urllib.request.urlopen(verify_url, timeout=8) as g_resp:
            g_info = json.loads(g_resp.read().decode("utf-8"))
    except Exception:
        return json_response({"error": "Invalid or expired Google credential."}, HTTPStatus.UNAUTHORIZED)

    if (
        g_info.get("aud") != g_cid
        or g_info.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
        or str(g_info.get("email_verified", "")).lower() != "true"
        or int(g_info.get("exp") or 0) < int(time.time())
    ):
        return json_response({"error": "Google credential verification failed."}, HTTPStatus.UNAUTHORIZED)

    g_sub = str(g_info.get("sub", "")).strip()
    g_email = str(g_info.get("email", "")).strip().lower()
    g_name = str(g_info.get("name") or g_email.split("@")[0] or "Customer").strip()
    g_pic = str(g_info.get("picture", "")).strip()

    with transaction.atomic():
        u = User.objects.filter(google_sub=g_sub).exclude(google_sub="").values().first() if g_sub else None
        if not u and g_email:
            u_by_email = User.objects.filter(email__iexact=g_email).exclude(email="").values().first()
            if u_by_email:
                if not u_by_email["email_verified"]:
                    return json_response(
                        {"error": "An unverified account exists with this email. Verify your email via OTP before linking Google Sign-In."},
                        HTTPStatus.CONFLICT,
                    )
                u = u_by_email

        if u:
            if u["is_suspended"] or u["role"] not in VALID_ROLES:
                return json_response({"error": "Account is suspended."}, HTTPStatus.FORBIDDEN)
            upd = {"google_sub": g_sub, "email": g_email, "email_verified": 1}
            if g_pic:
                upd["avatar_url"] = g_pic
            User.objects.filter(id=u["id"]).update(**upd)
            u = User.objects.filter(id=u["id"]).values().first()
        else:
            uname = orm_derive_unique_username(g_email)
            t = now_iso()
            new_u = User.objects.create(
                name=g_name,
                phone="",
                email=g_email,
                email_verified=1,
                google_sub=g_sub,
                avatar_url=g_pic,
                default_zone="bashundhara",
                username=uname,
                password_hash=hash_password(secrets.token_hex(16)),
                role="customer",
                membership_plan="free",
                membership_since=t,
                created_at=t,
            )
            u = User.objects.filter(id=new_u.id).values().first()

        g_role = u["role"]
        g_uid = u["id"]
        g_shop_id = u["shop_id"]
        g_uname = u["username"]
        g_user_san = sanitize_user(u)

    redirect = {"admin": ADMIN_PATH, "workshop": "/workshop"}.get(g_role, "/")
    token, csrf = create_session(g_role, user_id=g_uid, shop_id=g_shop_id, username=g_uname, request=request)
    return json_with_cookie(
        request,
        {"role": g_role, "user": g_user_san, "csrf_token": csrf, "redirect": redirect},
        token,
        csrf,
    )


@require_POST
@rate_limit_api("email_otp_send", 8, 300)
def email_otp_send_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    email_addr, em_err = validate_email_addr(data.get("email", ""))
    if em_err or not email_addr:
        return json_response({"error": em_err or "Please enter a valid email address."}, HTTPStatus.BAD_REQUEST)

    rl = check_rate_limit(request, "email_otp_send_acct", 5, 300, key=f"otp_send:{email_addr}")
    if rl is not None:
        return rl

    purpose = str(data.get("purpose", "verify")).strip().lower()
    if purpose not in ("verify", "reset", "register", "email_change", "claim"):
        purpose = "verify"
    email_cfg = get_email_provider_status()["configured"]
    sess = get_session(request)

    u = User.objects.filter(email__iexact=email_addr).values("id", "name", "email").first()
    if purpose == "register" and u:
        return json_response({"error": "An account with this email already exists. Please sign in instead."}, HTTPStatus.CONFLICT)
    if purpose == "email_change" and u and (not sess or u["id"] != sess.get("user_id")):
        return json_response({"error": "Email is already linked to another account."}, HTTPStatus.CONFLICT)
    if purpose == "reset" and not u:
        return json_response({"ok": True, "message": "If an account exists for this email, a 6-digit code has been sent."})

    code_6 = f"{secrets.randbelow(900000) + 100000}"
    t = now_iso()
    exp = (dhaka_now() + timedelta(minutes=10)).isoformat(timespec="seconds")

    with transaction.atomic():
        EmailOtpCode.objects.filter(email__iexact=email_addr, purpose=purpose, used=0).update(used=1)
        EmailOtpCode.objects.create(
            email=email_addr,
            purpose=purpose,
            code_hash=hash_password(code_6),
            expires_at=exp,
            used=0,
            attempts=0,
            created_at=t,
        )

    subj = (
        "MECH Registration OTP" if purpose == "register"
        else ("MECH Password Reset Code" if purpose == "reset"
              else ("MECH Booking Claim Code" if purpose == "claim" else "MECH Email Verification Code"))
    )
    txt = f"Your MECH 6-digit code is: {code_6}\nValid for 10 minutes. Do not share this code with anyone."
    html = (
        f"<div style='font-family:Arial,sans-serif;padding:20px;'><h2 style='color:#181e24;margin:0 0 8px;'>{subj}</h2>"
        f"<p>Use this 6-digit code within 10 minutes:</p>"
        f"<div style='font-size:28px;font-weight:700;letter-spacing:6px;color:#b84a1e;padding:12px 16px;background:#fdf3ee;border-radius:8px;display:inline-block;'>{code_6}</div>"
        "<p style='color:#64748b;font-size:12px;margin-top:14px;'>If you did not request this, you can safely ignore this email.</p></div>"
    )
    if email_cfg:
        send_mech_email_async(email_addr, subj, txt, html)
        return json_response({"ok": True, "message": "A 6-digit code has been sent to your email (valid for 10 minutes)."})
    if is_production_env():
        return json_response(
            {"error": "Email OTP service is temporarily unavailable. Please use Continue with Google or contact support."},
            HTTPStatus.SERVICE_UNAVAILABLE,
        )
    return json_response({
        "ok": True,
        "message": f"Local preview mode (no SMTP configured): your 6-digit OTP is {code_6}.",
        "dev_otp": code_6,
        "delivery": "local_preview",
    })


@require_POST
@rate_limit_api("email_otp_verify", 10, 300)
def email_otp_verify_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    email_addr, em_err = validate_email_addr(data.get("email", ""))
    otp_code = re.sub(r"\s+", "", str(data.get("otp_code", "")).strip())
    if em_err or not email_addr or not re.match(r"^\d{6}$", otp_code):
        return json_response({"error": "Valid email and 6-digit OTP code are required."}, HTTPStatus.BAD_REQUEST)

    rl = check_rate_limit(request, "email_otp_verify_acct", 10, 300, key=f"otp_ver:{email_addr}")
    if rl is not None:
        return rl

    ok_otp, otp_err = orm_verify_and_consume_email_otp(email_addr, otp_code, ("verify",))
    if not ok_otp:
        return json_response({"error": otp_err}, HTTPStatus.BAD_REQUEST)

    User.objects.filter(email__iexact=email_addr).update(email_verified=1)
    _hot_cache_clear()
    return json_response({"ok": True, "email_verified": True})


@require_POST
@rate_limit_api("auth_reset", 10, 300)
def reset_password_view(request):
    data, err_resp = parse_json_object_body(request)
    if err_resp is not None:
        return err_resp

    phone_raw = str(data.get("phone", "")).strip()
    email_raw = str(data.get("email", "")).strip()
    reset_code = re.sub(r"\s+", "", str(data.get("reset_code", "")).strip())
    new_password, pw_err = validate_password_policy(data.get("new_password", ""), "Password")
    if not re.match(r"^\d{6}$", reset_code):
        return json_response({"error": "Enter the valid 6-digit reset code."}, HTTPStatus.BAD_REQUEST)
    if pw_err:
        return json_response({"error": pw_err}, HTTPStatus.BAD_REQUEST)

    acct_rl_id = email_raw.lower() if (email_raw and "@" in email_raw) else normalize_phone(phone_raw)
    if acct_rl_id:
        rl = check_rate_limit(request, "auth_reset_acct", 8, 300, key=f"rst:{acct_rl_id}")
        if rl is not None:
            return rl

    reset_uid = None
    reset_msg = ""
    t = now_iso()

    if email_raw and "@" in email_raw:
        email_addr, em_err = validate_email_addr(email_raw)
        if em_err or not email_addr:
            return json_response({"error": em_err or "Invalid email address."}, HTTPStatus.BAD_REQUEST)
        ok_otp, otp_err = orm_verify_and_consume_email_otp(email_addr, reset_code, ("reset",))
        if not ok_otp:
            return json_response({"error": otp_err}, HTTPStatus.BAD_REQUEST)
        u = User.objects.filter(email__iexact=email_addr).values("id").first()
        if not u:
            return json_response({"error": "Account not found."}, HTTPStatus.NOT_FOUND)
        reset_uid = u["id"]
        User.objects.filter(id=reset_uid).update(password_hash=hash_password(new_password), email_verified=1)
        orm_log_audit(reset_uid, "customer", email_addr, "PASSWORD_RESET_VIA_EMAIL_OTP", "user", reset_uid, "Self-service email OTP password reset")
        reset_msg = "Password updated successfully! You can now sign in with your new password."
    else:
        norm_phone, ph_err = validate_bd_phone(phone_raw)
        if ph_err:
            return json_response({"error": ph_err}, HTTPStatus.BAD_REQUEST)
        codes = list(PasswordResetCode.objects.filter(phone=norm_phone, used=0).order_by("-id")[:5])
        matched = None
        for row in codes:
            att = int(row.attempts or 0)
            if att >= 5:
                PasswordResetCode.objects.filter(id=row.id).update(used=1)
                continue
            if row.expires_at >= t and verify_password(reset_code, row.code_hash):
                matched = row
                break
        if not matched:
            if codes:
                latest_r = codes[0]
                n_att = int(latest_r.attempts or 0) + 1
                burn_r = 1 if n_att >= 5 else 0
                PasswordResetCode.objects.filter(id=latest_r.id).update(attempts=n_att, used=burn_r)
                if burn_r:
                    return json_response(
                        {"error": "Too many wrong reset attempts. Request a fresh code from MECH support."},
                        HTTPStatus.TOO_MANY_REQUESTS,
                    )
            return json_response(
                {"error": "Invalid or expired reset code. Request a fresh code from MECH support."},
                HTTPStatus.BAD_REQUEST,
            )
        reset_uid = matched.user_id
        with transaction.atomic():
            User.objects.filter(id=reset_uid).update(password_hash=hash_password(new_password))
            PasswordResetCode.objects.filter(id=matched.id).update(used=1)
            orm_log_audit(reset_uid, "customer", norm_phone, "PASSWORD_RESET_COMPLETED", "user", reset_uid, "Password reset via one-time code")
        reset_msg = "Password updated successfully. You can now sign in with your new password."

    if reset_uid is not None:
        invalidate_user_sessions(reset_uid)
    return json_response({"ok": True, "message": reset_msg})
