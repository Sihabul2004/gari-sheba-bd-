"""Django User, Authentication Backend & Session integration for MECH portals."""
import hmac
import logging

from django.contrib.auth import get_user_model, login
from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.hashers import check_password
from django.contrib.sessions.models import Session as DjangoSession
from django.middleware.csrf import get_token, rotate_token
from django.utils import timezone

from core.db import get_conn, normalize_phone, validate_bd_phone
from core.services import ADMIN_PASS, ADMIN_USER, VALID_ROLES, _cache_session_del

log = logging.getLogger("mech.auth")


def _dj_username_for_mech(role, user_id=None):
    if user_id is None and role == "admin":
        return "__mech_admin__"
    return f"mech_{int(user_id)}"


def sync_django_user(
    *,
    role,
    user_id=None,
    shop_id=None,
    username="",
    email="",
    name="",
    password_hash="",
    is_suspended=0,
):
    """Create or sync a corresponding Django auth_user record for a MECH user/admin."""
    UserModel = get_user_model()
    dj_username = _dj_username_for_mech(role, user_id=user_id)
    is_admin = role == "admin"
    is_active = not bool(is_suspended)
    clean_email = (email or "")[:254]
    clean_name = (name or username or dj_username)[:150]

    dj_user, created = UserModel.objects.get_or_create(
        username=dj_username,
        defaults={
            "email": clean_email,
            "first_name": clean_name,
            "is_staff": is_admin,
            "is_superuser": is_admin,
            "is_active": is_active,
        },
    )
    dirty_fields = []
    if dj_user.email != clean_email:
        dj_user.email = clean_email
        dirty_fields.append("email")
    if dj_user.first_name != clean_name:
        dj_user.first_name = clean_name
        dirty_fields.append("first_name")
    if dj_user.is_staff != is_admin:
        dj_user.is_staff = is_admin
        dirty_fields.append("is_staff")
    if dj_user.is_superuser != is_admin:
        dj_user.is_superuser = is_admin
        dirty_fields.append("is_superuser")
    if dj_user.is_active != is_active:
        dj_user.is_active = is_active
        dirty_fields.append("is_active")
    if password_hash and dj_user.password != password_hash:
        dj_user.password = password_hash
        dirty_fields.append("password")
    elif created and not password_hash:
        dj_user.set_unusable_password()
        dirty_fields.append("password")

    if dirty_fields:
        dj_user.save(update_fields=dirty_fields)

    dj_user._mech_role = role
    dj_user._mech_user_id = user_id
    dj_user._mech_shop_id = shop_id
    dj_user._mech_username = username or dj_username
    return dj_user


def _find_mech_user_row(conn, identifier):
    ident = str(identifier or "").strip()
    ident_low = ident.lower()
    if not ident:
        return None
    u = conn.execute(
        "SELECT * FROM users WHERE LOWER(username) = ? OR (email != '' AND LOWER(email) = ?) LIMIT 1",
        (ident_low, ident_low),
    ).fetchone()
    if u:
        return u
    norm_ph, ph_err = validate_bd_phone(ident)
    if not ph_err and norm_ph:
        u = conn.execute(
            "SELECT * FROM users WHERE phone IN (?, ?, ?) LIMIT 1",
            (norm_ph, f"+88{norm_ph}", f"88{norm_ph}"),
        ).fetchone()
        if u:
            return u
        for cand_u in conn.execute("SELECT * FROM users WHERE phone != '' ORDER BY id ASC").fetchall():
            if normalize_phone(cand_u["phone"]) == norm_ph:
                return cand_u
    return None


class MechAuthBackend(BaseBackend):
    """Authenticate MECH customers, workshops, and env/DB admins using Django auth + scrypt migration."""

    def authenticate(self, request, username=None, password=None, conn=None, **kwargs):
        identifier = str(username or "").strip()
        raw_password = str(password or "")
        if not identifier or not raw_password:
            return None

        if ADMIN_PASS and identifier == ADMIN_USER and hmac.compare_digest(raw_password, ADMIN_PASS):
            return sync_django_user(
                role="admin",
                user_id=None,
                shop_id=None,
                username=identifier,
                name="MECH Admin",
            )

        def _check_with_conn(active_conn):
            u = _find_mech_user_row(active_conn, identifier)
            if not u or u["is_suspended"] or u["role"] not in VALID_ROLES:
                return None

            upgraded_hash = None

            def _upgrade_hash(plain_pw):
                nonlocal upgraded_hash
                from django.contrib.auth.hashers import make_password
                upgraded_hash = make_password(plain_pw)
                active_conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (upgraded_hash, u["id"]))

            if not check_password(raw_password, u["password_hash"] or "", setter=_upgrade_hash):
                return None

            return {
                "role": u["role"],
                "user_id": u["id"],
                "shop_id": u["shop_id"],
                "username": u["username"],
                "email": u["email"] or "",
                "name": u["name"] or u["username"],
                "password_hash": upgraded_hash or u["password_hash"] or "",
                "is_suspended": u["is_suspended"],
            }

        if conn is not None:
            matched = _check_with_conn(conn)
        else:
            with get_conn() as active_conn:
                matched = _check_with_conn(active_conn)

        if not matched:
            return None
        return sync_django_user(**matched)

    def get_user(self, user_id):
        UserModel = get_user_model()
        try:
            return UserModel.objects.get(pk=user_id)
        except UserModel.DoesNotExist:
            return None


def login_mech_session(request, *, role, user_id=None, shop_id=None, username="", conn=None):
    """Log the user into Django's auth/session framework and rotate CSRF token."""
    email = ""
    name = username or ""
    password_hash = ""
    is_suspended = 0
    if user_id is not None:
        def _load(active_conn):
            return active_conn.execute(
                "SELECT id, role, shop_id, username, email, name, password_hash, is_suspended FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()

        row = _load(conn) if conn is not None else None
        if row is None:
            with get_conn(readonly=True) as ro_conn:
                row = _load(ro_conn)
        if row:
            role = row["role"]
            shop_id = row["shop_id"]
            username = row["username"]
            email = row["email"] or ""
            name = row["name"] or username
            password_hash = row["password_hash"] or ""
            is_suspended = row["is_suspended"]

    dj_user = sync_django_user(
        role=role,
        user_id=user_id,
        shop_id=shop_id,
        username=username,
        email=email,
        name=name,
        password_hash=password_hash,
        is_suspended=is_suspended,
    )
    login(request, dj_user, backend="core.auth.MechAuthBackend")
    request.session["mech_role"] = role
    request.session["mech_user_id"] = user_id
    request.session["mech_shop_id"] = shop_id
    request.session["mech_username"] = username or dj_user.username
    request.session.set_expiry(7 * 24 * 60 * 60)
    request.session.save()

    rotate_token(request)
    csrf_token = get_token(request)
    return request.session.session_key or "", csrf_token


def invalidate_user_sessions(user_id, except_session_key=None, conn=None):
    """Invalidate all Django sessions & legacy SQL sessions belonging to user_id."""
    if user_id is None:
        return
    _cache_session_del(user_id=user_id)
    if conn is not None:
        if except_session_key:
            conn.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?", (user_id, except_session_key))
        else:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    else:
        with get_conn() as active_conn:
            if except_session_key:
                active_conn.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?", (user_id, except_session_key))
            else:
                active_conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    try:
        now_dt = timezone.now()
        to_delete = []
        for s_obj in DjangoSession.objects.filter(expire_date__gte=now_dt).iterator():
            if except_session_key and s_obj.session_key == except_session_key:
                continue
            try:
                data = s_obj.get_decoded()
            except Exception:
                continue
            if data.get("mech_user_id") == user_id:
                to_delete.append(s_obj.session_key)
        if to_delete:
            from importlib import import_module
            from django.conf import settings

            SessionStore = import_module(settings.SESSION_ENGINE).SessionStore
            for sk in to_delete:
                SessionStore(sk).delete()
            DjangoSession.objects.filter(session_key__in=to_delete).delete()
    except Exception as exc:
        log.warning("Failed pruning django_session for user %s: %s", user_id, exc)
