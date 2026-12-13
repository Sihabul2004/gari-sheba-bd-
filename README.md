# MECH (v3) — Vehicle Repair & Workshop Marketplace (Dhaka)

Customer-selected Car & Motorcycle repair marketplace built with **Django 5.1**, **Neon PostgreSQL** (production) / **SQLite** (local dev), and a unified bilingual (**English & বাংলা**) PWA frontend across three portals.

Operating Hours: **8:00 AM – 11:00 PM** · Pilot Areas: **Bashundhara R/A, 300 Feet Corridor, 100 Feet Corridor & Dhanmondi**

---

## Portals & Entrypoints

- **Customer Marketplace (`/`)**: SOS Emergency Rescue, In-Home Service, and In-Workshop Bay bookings via the 4-step discovery wizard (`20 km` GPS radius matching, vehicle model spec autocomplete, versioned quotation approval, 4-digit OTP completion verification, digital garage, WhatsApp sync, and family share link).
- **Authentication (`/login`)**: Email + 6-digit OTP registration verification, password login, and 1-tap Google Sign-In.
- **Workshop Portal (`/workshop`)**: Booking acceptance/counter-proposals, inspection & diagnosis reports, itemized quotation updates, before/after photo uploads, handover tracking, custom problem pricing (when permitted), snooze mode, and internal mechanics management.
- **Admin Portal (`/<ADMIN_PATH>`)**: Marketplace moderation, partner verification, dynamic issue pricing, commission & settlement configuration, complaints/warranty disputes, vouchers, promotions, and CSV exports.

---

## Repository Structure

```text
├── manage.py                  # Django CLI entrypoint
├── server.py                  # Multi-threaded local WSGI runner (Windows/Linux dev)
├── Procfile                   # Render Gunicorn process definition
├── render.yaml                # Render Blueprint specification
├── requirements.txt           # Python dependencies (Django, Gunicorn, WhiteNoise, psycopg)
├── mech_project/              # Django settings, root URLs, WSGI & ASGI apps
├── core/                      # Database adapter (Postgres/SQLite), billing, auth/email & vehicle specs
├── marketplace/               # Django page views, REST APIs, URL routing & upload access control
└── public/                    # Frontend SPA assets (index.html, app.js, workshop.*, admin.*, login.*, styles.css, i18n.js, PWA)
```

---

## Run Locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py check
python server.py
```

Open `http://127.0.0.1:8080` in your browser.

---

## Deploy on Render (Zero-Budget Free Tier)

1. Push to GitHub `main`.
2. Connect the repository as a Python Web Service on Render (`buildCommand: pip install -r requirements.txt`, `startCommand: gunicorn mech_project.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60`).
3. Configure environment variables (`DATABASE_URL` for Neon PostgreSQL, `ADMIN_USER`, `ADMIN_PASS`, `ADMIN_PATH`, `GOOGLE_CLIENT_ID`, and `BREVO_API_KEY` + `BREVO_SENDER_EMAIL` or `EMAIL_WEBHOOK_URL` for HTTPS OTP email delivery).
