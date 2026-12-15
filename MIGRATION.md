# MECH Django 5.1 Migration Tracker

- Branch: `django-migration` (no production DB changes, deploys, or merges without approval)
- Phase 0 (Security fixes + tests): done (`python manage.py check` + 7/7 tests OK in `marketplace/tests.py`)
  1. Masked `/api/bookings/track` for non-owner signed-in customers (`core/services.py`, `marketplace/django_handler.py`)
  2. Removed unverified-phone booking takeover (`phone_verified`, `PATCH /api/customer/profile`, `core/services.py`)
  3. Trusted right-most XFF (`core/http.py`), per-account limits & 5-attempt OTP/reset caps (`core/db.py`, `core/services.py`)
  4. OTP required for email change; Google rejects linking unverified local email (`409`)
  5. Guest bookings leave `user_id=NULL`; `POST /api/bookings/claim` claims via `tracking_secret` + email OTP
  6. Shared password policy (`8-128`, no control chars) across register, login, reset (`public/login.js` aligned) & workshop password
  7. `enforce_production_database_config()` blocks silent SQLite fallback without PostgreSQL `DATABASE_URL`
- Phase 1 (Models: `inspectdb` -> Django-managed + `--fake-initial` copy test): done (`python manage.py check` + 10/10 tests OK)
  - Mapped all 33 SQLite/PostgreSQL tables to Django-managed models with 24 indexes (`core/models.py`, `core/migrations/0001_initial.py`)
  - Verified zero migration drift, clean fresh `migrate`, and `migrate --fake-initial` on DB copy (`core/tests.py`)
- Phase 2 (Auth: Django users, sessions, CSRF, custom `scrypt$` hasher): done (`python manage.py check` + 13/13 tests OK)
  - Custom `MechScryptPasswordHasher` (`core/hashers.py`) + `PBKDF2PasswordHasher` primary (`mech_project/settings.py`)
  - Django `AUTH_PASSWORD_VALIDATORS` (`MinimumLengthValidator` + `core/validators.py`), `MechAuthBackend` + `django.contrib.auth` sync (`core/auth.py`)
  - Django DB sessions (`gc_session`) & `CsrfViewMiddleware` (`gc_csrf` / `X-CSRF-Token`) wired through `core/http.py` & `marketplace/django_handler.py`
- Phase 3 (APIs -> ORM + role decorators: public, customer, bookings, workshop, admin): done
  - `public`: converted 8 endpoints to plain Django ORM views without `csrf_exempt` (`marketplace/views_public.py`)
  - `customer` & `auth`: converted 16 endpoints to ORM + `@role_required`, removed `csrf_exempt`, aligned `public/login.js` CSRF (`marketplace/views_customer.py`, `marketplace/views_auth.py`)
  - `bookings`: converted all 23 booking endpoints & batch serializer/billing to ORM without `csrf_exempt` (`marketplace/views_bookings.py`)
  - `workshop`: converted all 21 workshop endpoints to ORM + `@role_required("workshop")`, removed `csrf_exempt` (`marketplace/views_workshop.py`)
  - `admin`: converted all admin endpoints (`/api/shops`, `/api/ads*`, `/api/admin/*`) to ORM + `@role_required("admin", hide_as_not_found=True)` (`marketplace/views_admin.py`)
- Phase 4 (Cleanup: delete old handler/unused code, WhiteNoise static, GitHub Actions tests): done (`26/26` tests OK)
  - Removed `marketplace/django_handler.py`, `marketplace/views_api.py`, and duplicate ORM block in `core/billing.py`
  - Configured WhiteNoise `CompressedStaticFilesStorage` (`mech_project/settings.py`, `render.yaml`, `staticfiles/.gitkeep`) and added `.github/workflows/tests.yml`
