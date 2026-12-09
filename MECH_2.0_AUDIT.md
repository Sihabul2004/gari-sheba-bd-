# MECH 2.0 — Full Codebase Audit & Marketplace Transformation Plan

**Project:** MECH — Vehicle Repair & Workshop Marketplace (`gari-sheba-bd`)  
**Founder:** Sihabul Islam Amit  
**Live Deployment:** https://gari-sheba-bd.onrender.com  
**Target Market:** Dhaka, Bangladesh (Bashundhara R/A, 300 Feet Corridor, 100 Feet Corridor, Dhanmondi — 8:00 AM to 11:00 PM)  
**Budget Constraint:** Strictly \$0 (Render Free Tier, Neon Serverless PostgreSQL Free Tier, SQLite local dev, Leaflet/OSM or address fallback, zero paid SMS/maps/payment gateways)

---

## 1. Current Architecture

### Tech Stack
- **Backend:** Pure Python 3 standard-library HTTP server (`server.py`, ~5,331 lines, `ThreadingHTTPServer`), zero external web framework dependencies.
- **Database Layer:** Dual-engine adapter (`db.py`, ~1,583 lines) supporting **Neon Serverless PostgreSQL** (`psycopg` v3, thread-safe LIFO connection pool max 8 sockets) in production and **SQLite WAL** (`data.db`) for local development. Includes DB-backed `media_files` persistence for Render's ephemeral disk.
- **Financial Engine:** `billing.py` (~731 lines) handling integer-BDT calculations, visit/diagnosis fee lookup, voucher & membership discounts, structured line-item validation, and immutable versioned quotations (`quotation_versions` + `quotation_items`).
- **Frontend:** Vanilla HTML5/CSS3/ES6+ across strictly **3 portals** (no technician portal):
  - Customer & Public Marketplace: `public/index.html`, `public/app.js` (~3,374 lines), `public/styles.css` (~2,916 lines), `public/login.html` / `public/login.js`
  - Workshop Portal: `public/workshop.html`, `public/workshop.js` (~1,477 lines)
  - Admin Portal: `public/admin.html`, `public/admin.js` (~1,960 lines)
  - Localization: `public/i18n.js` (~496 lines) providing pure English (`EN`) and Bengali (`বাংলা`) toggle.
- **Performance & Caching:** Gzip compression, MD5 `ETag`/`304`, 30s hot-data cache (`/api/catalog`, `/api/ads`, `/api/workshops/discover`), 30s session cache, single-call `/api/admin/bootstrap`, shimmer skeletons, debounced search, lazy image loading, `Server-Timing` telemetry.

### Existing Database Tables (29 Tables)
`platform_settings`, `users`, `sessions`, `login_attempts`, `vehicle_profiles`, `partner_shops`, `service_catalog`, `bookings`, `booking_issues`, `diagnosis_reports`, `additional_visit_requests`, `booking_status_history`, `quotation_versions`, `quotation_items`, `work_photos`, `payments`, `refunds`, `workshop_settlements`, `workshop_commission_payments`, `complaints`, `warranty_claims`, `ads`, `vouchers`, `voucher_redemptions`, `membership_subscriptions`, `audit_logs`, `media_files`, `password_reset_codes`, `email_otp_codes`.

---

## 2. Existing Features to Preserve
1. **Strictly 3-Portal Architecture:** Customer, Workshop, Admin (legacy `/technician` & `/api/technician/*` routes already return 404).
2. **Multi-Problem Selection & Unknown Diagnosis:** Zero preselected problems, multi-select problem catalogue (`booking_issues`), plus structured unknown-diagnosis symptom checklist (`diagnosis_reports`).
3. **Immutable Versioned Quotations & Consent Gate (`billing.py`):** V1→Vn quotation history; workshop revisions stay `PENDING_CUSTOMER` until explicit customer approval (`POST /api/bookings/<code>/quote-response`).
4. **Diagnosis & Second-Visit Workflow:** Structured inspection report, parts list, additional visit/transport fee disclosure (`additional_visit_requests`), customer consent before return visit.
5. **Before/After Photo Evidence & Auth-Gated `/uploads/`:** DB-persisted media in `media_files` with ownership/role checks in `_can_view_upload`.
6. **4-Digit OTP Completion Verification & Direct Payment Recording:** Customer-only OTP visibility, bKash/Nagad/Cash/Bank manual payment recording, audit logs, and workshop settlement tracking.
7. **Authentication & Security Baseline:** `scrypt` password hashing, HttpOnly SameSite cookies, CSRF tokens on state-changing routes, Google Sign-In, async zero-cost Email OTP, rate limiting, security headers, and strict BD phone/integer-BDT validation.
8. **Pure EN / বাংলা Switcher:** Explicit dictionary toggle (`public/i18n.js`).

---

## 3. Gaps, Broken Features & Technical Debt Identified

| # | Area | Current Gap / Issue | MECH 2.0 Requirement |
|---|---|---|---|
| 1 | **Workshop Discovery & Matching** | `GET /api/workshops/discover` lacks sorting (`recommended`, `nearest`, `highest_rated`, `most_reviewed`, `lowest_price`), `available_now` filter, coordinate-based straight-line approx distance, multi-problem full vs. partial match labeling, and workshop capacity (`max_active_jobs` / `at_capacity`). | Foodpanda-style discovery with filters, sorting, real DB metrics ("No reviews yet" / "New workshop" when 0), explicit partial-match disclosure, and overbooking guard. |
| 2 | **Dedicated Workshop Public Profile** | No dedicated `GET /api/workshops/<id>` endpoint; workshop cards lack logo, cover photo, gallery, operating hours, holidays, estimated inspection prices, and workshop replies to reviews. | Full public profile view + Workshop Portal self-management (`PATCH /api/workshop/profile`, gallery uploads, internal mechanics list). |
| 3 | **Distinct 3-Mode Booking Workflows** | SOS, In-Home, and In-Workshop share nearly identical post-request paths. Missing: SOS configurable response window (`sos_response_deadline`) + reject-with-reason + customer switch-workshop fallback; In-Home/In-Workshop appointment counter-proposal (`APPOINTMENT_PROPOSED`) + customer accept/decline; In-Workshop overbooking guard + **Vehicle Handover & Return Record**. | Implement dedicated SOS instant-request + timeout/switch flow, In-Home request-confirm-propose flow, and In-Workshop request-confirm-propose + capacity check + vehicle handover/return record. |
| 4 | **Hardcoded Commission & Blocking Bug** | `partner_shops.commission_rate_pct` defaults to `10` and `commission-ledger` falls back to `10%` of gross total; `commission_paused` blocks workshops. | Admin-configurable commission (`default_rate_pct`, `calculation_base`: `labor_only` / `parts_only` / `labor_and_parts` / `gross_total`, `settlement_cycle: weekly`), **snapshotted per booking** so future rule changes never alter historical financials. Never block a workshop from completing active customer repairs due to unpaid commission! |
| 5 | **Workshop Review Responses & In-App Notifications** | No way for workshops to reply to customer reviews; no `notifications` table or notification center for customers/workshops/admins. | Add `workshop_reply` on reviews + real `notifications` table & APIs triggered on every booking/quote/appointment/handover/payment event. |
| 6 | **Public Tracking & Upload Privacy** | Public `GET /api/bookings/track?code=...` without `secret` still returns detailed diagnosis/quote/status history; workshop public assets (`logo_path`, `cover_path`, `gallery`) need public read allowance while keeping job photos strictly private. | Keep job photos strictly owner/workshop/admin-only; require `tracking_secret` (or owner session) for full booking tracking details while exposing only minimal masked status without secret; never expose customer phone/address publicly. |
| 7 | **UI/UX Craft & i18n Fidelity** | Excessive 3D mouse-tilt / cursor glare (`[data-tilt-3d]`, `.tilt-glare`) on functional portal cards distracts from usability; user-authored notes/diagnosis could be accidentally matched by DOM text replacement in `i18n.js`; missing SOS emergency 999 safety note; Admin dashboard lacks breakdown by service category (`SOS` / `Home` / `In-Workshop`) and system health stats. | Remove distracting 3D tilt/glare from functional portals; keep crisp brand colors (`#232B32`, `#B84218`, `#536B82`, `#F8F7F4`, `#DC2626` SOS, `#22C55E` Emerald); add `data-i18n-skip="1"` on user-authored text; add Admin category metrics & Workshop "Attention Required" panel. |
| 8 | **Production Seeding Hygiene** | `db.py` seeds demo `shop1..shop4` and `customer1` with weak `mech123` password even if `RENDER` is set on a blank DB. | Guard demo seeding with `not is_prod` (unless `SEED_DEMO=1`), never ship weak default passwords to fresh production databases. |

---

## 4. Database Changes Required (Additive, Zero-Data-Loss)

All migrations use `CREATE TABLE IF NOT EXISTS` and `ensure_columns()` — 100% compatible with both **SQLite** and **Neon PostgreSQL**:

1. **`partner_shops` new columns:**
   - `logo_path TEXT DEFAULT ''`
   - `cover_path TEXT DEFAULT ''`
   - `gallery_json TEXT DEFAULT '[]'`
   - `operating_hours TEXT DEFAULT '8:00 AM - 11:00 PM'`
   - `holidays_json TEXT DEFAULT '[]'`
   - `max_active_jobs INTEGER NOT NULL DEFAULT 5`
   - `mechanics_json TEXT DEFAULT '[]'` (internal mechanics managed by workshop owner — no technician login!)
   - `service_areas_json TEXT DEFAULT '[]'`
   - `custom_pricing_json TEXT DEFAULT '{}'`
   - `response_window_mins INTEGER NOT NULL DEFAULT 10`
2. **`bookings` new columns:**
   - `sos_response_deadline TEXT DEFAULT ''`
   - `rejected_shop_ids_json TEXT DEFAULT '[]'`
   - `rejection_reason TEXT DEFAULT ''`
   - `proposed_date TEXT DEFAULT ''`
   - `proposed_slot TEXT DEFAULT ''`
   - `proposal_note TEXT DEFAULT ''`
   - `appointment_status TEXT DEFAULT ''` (`''`, `'CONFIRMED'`, `'PROPOSED'`, `'DECLINED'`)
   - `commission_rate_snapshot REAL` (nullable; snapshotted at booking/settlement time)
   - `commission_base_snapshot TEXT DEFAULT ''` (`labor_only` | `parts_only` | `labor_and_parts` | `gross_total`)
   - `workshop_reply TEXT DEFAULT ''`
   - `workshop_replied_at TEXT DEFAULT ''`
   - `payment_receiver TEXT NOT NULL DEFAULT 'WORKSHOP'` (`WORKSHOP` | `MECH`)
3. **New table `vehicle_handovers`:**
   - `id`, `booking_id UNIQUE`, `shop_id`, `odometer_km`, `fuel_level`, `existing_damage`, `visible_condition`, `accessories_keys`, `test_drive_authorized`, `customer_acknowledged`, `customer_acknowledged_at`, `handover_photo_paths_json`, `return_odometer_km`, `return_condition`, `returned_at`, `created_at`, `updated_at`.
4. **New table `notifications`:**
   - `id`, `user_id`, `role`, `shop_id`, `booking_code`, `category`, `title`, `message`, `is_read`, `created_at` + indexes on `(user_id, is_read)` and `(shop_id, is_read)`.
5. **New `platform_settings` key `commission_config`:**
   - `{"default_rate_pct": 0, "calculation_base": "labor_and_parts", "settlement_cycle": "weekly", "configured": false}` (zero hardcoded assumption; Admin sets the exact policy!).

---

## 5. API Changes Required

### New Endpoints
- `GET /api/workshops/<id>` — Full public workshop profile (logo, cover, gallery, bio, hours, holidays, supported vehicles/modes/capabilities, estimated pricing, capacity, real average rating & review count, reviews with workshop replies).
- `PATCH /api/workshop/profile` — Workshop self-management (logo, cover, gallery, bio, address, service areas, hours, holidays, max active jobs, supported vehicles/modes/capabilities, internal mechanics, custom pricing, response window).
- `POST /api/bookings/<code>/switch-workshop` — Customer switches to another eligible workshop when an SOS/marketplace request is rejected or times out past `sos_response_deadline`.
- `POST /api/workshop/bookings/<code>/propose-time` — Workshop proposes an alternative date/slot (`APPOINTMENT_PROPOSED`) for In-Home or In-Workshop requests.
- `POST /api/bookings/<code>/respond-appointment` — Customer accepts (`CONFIRMED`) or declines a proposed appointment time.
- `POST /api/workshop/bookings/<code>/handover` — Workshop records In-Workshop vehicle intake handover and return condition.
- `POST /api/bookings/<code>/ack-handover` — Customer acknowledges vehicle handover condition & test-drive authorization.
- `POST /api/workshop/reviews/<code>/reply` — Workshop replies to a verified customer review on its own completed booking.
- `GET /api/notifications` & `POST /api/notifications/read` — Role-scoped in-app notifications for Customer, Workshop, and Admin.
- `GET /api/admin/settings/commission` & `PATCH /api/admin/settings/commission` — Configurable commission rate %, calculation base, and weekly settlement cycle.

### Enhanced Endpoints
- `GET /api/workshops/discover` — Add `sort` (`recommended`, `nearest`, `highest_rated`, `most_reviewed`, `lowest_price`), `available_now=1`, `capabilities` (comma-separated multi-problem full vs. partial match), `lat`/`lng` approx straight-line distance, `at_capacity` flag, `logo_path`, `cover_path`, `operating_hours`, `est_inspection_price`.
- `POST /api/bookings` & `POST /api/bookings/quick` — Snapshot `commission_rate_snapshot` & `commission_base_snapshot`, set `sos_response_deadline` for `roadside`, enforce workshop `max_active_jobs` capacity check for scheduled/in-workshop bookings, support `payment_receiver`, emit notifications.
- `POST /api/workshop/bookings/<code>/accept` & `/reject` — Enforce capacity (`max_active_jobs`), record `rejected_shop_ids_json` + `rejection_reason` on reject, mark `appointment_status = 'CONFIRMED'` for scheduled services, notify customer. Never block workshop from completing an *already accepted* active repair even if `commission_paused=1`.
- `GET /api/bookings/track` — Enforce privacy: without owner session or exact `tracking_secret`, return minimal masked status summary only (no customer PII, no phone/address, no private photos, no OTP).
- `GET /api/admin/analytics` & `GET /api/admin/bootstrap` — Add service-category breakdown (`sos_bookings`, `home_bookings`, `in_workshop_bookings`), verified/pending workshop counts, total customers, storage/media counts, and commission config.

---

## 6. UI/UX Changes Required
1. **Visual Restraint & Brand Integrity:** Remove `[data-tilt-3d]` mouse-tilt and `.tilt-glare` from functional portals/cards; keep brand palette (`#232B32` Charcoal, `#B84218` Burnt Copper, `#536B82` Steel, `#F8F7F4` Alabaster, `#DC2626` SOS Crimson, `#22C55E` Emerald).
2. **Customer Portal & Marketplace (`index.html`, `app.js`, `styles.css`):**
   - Foodpanda-style Workshop Discovery with Sort dropdown, `Available Now` toggle, multi-problem Full/Partial Match badges, approx distance indicator (clearly labeled straight-line/approx), real ratings or `"New workshop / No reviews yet"`.
   - Rich Workshop Detail Profile view/modal (cover, logo, gallery, operating hours, service modes, estimated pricing, capabilities, reviews + workshop replies, direct Book button).
   - Distinct 3-Mode flows: **SOS** (crimson styling, 999 emergency danger disclaimer, response window countdown, instant "Choose Another Workshop" button if rejected/timed out), **In-Home** (copper styling, date/time + workshop appointment counter-proposal Accept/Decline banner), **In-Workshop** (steel styling, drop-off slot + capacity awareness + Vehicle Handover acknowledgement card).
   - In-App Notification Center (unread badge + list + Mark all read) and enriched Work History (final approved quotation, all quote versions, diagnosis, handover record, before/after photos, warranty, reviews).
3. **Workshop Portal (`workshop.html`, `workshop.js`):**
   - Prominent **"Attention Required"** banner summarizing pending requests, quotations awaiting customer approval, jobs waiting for parts/completion, and complaints/warranty items.
   - New **Workshop Profile** tab: edit bio, logo, cover, gallery photos, operating hours, holidays, max active jobs, supported vehicles/modes/capabilities, and **Internal Mechanics** list (zero technician login!).
   - Reject with reason + Propose Alternative Time modal on booking requests; Vehicle Handover & Return form on In-Workshop jobs; Reply box on customer reviews.
4. **Admin Portal (`admin.html`, `admin.js`):**
   - Dashboard KPIs broken down by service category (`SOS`, `In-Home`, `In-Workshop`), customers, verified/pending workshops, complaints, warranty claims, and system/storage health.
   - Configurable **Commission Settings** card (default rate %, calculation base selector, weekly settlement cycle) + per-workshop rate override + non-blocking settlement ledger.
   - Service-category filter on Bookings + Workshop Profile/Verification moderation.
5. **Localization (`i18n.js`):** Add `data-i18n-skip="1"` support in `walkAndApply()` so customer problem notes, workshop diagnosis text, and reviews are NEVER auto-translated, while adding all new MECH 2.0 labels in English and formal Bengali.

---

## 7. Security Risks & Mitigations
- **IDOR / Cross-Role Isolation:** Every booking/handover/review/notification endpoint validates `user_id` (customer) or `assigned_shop_id`/`preferred_shop_id` (workshop) server-side.
- **Self-Approval Prevention:** Workshops cannot call `/quote-response`, `/second-visit-response`, `/respond-appointment`, or `/ack-handover` — strictly customer-only (`_require_role({"customer"})` + owner check).
- **Public Tracking Privacy:** Unauthenticated `/api/bookings/track` without valid `tracking_secret` strips all private details (notes, phone, address, quotes, photos).
- **Upload Access Control:** Job photos remain strictly restricted to customer owner, assigned workshop, or admin; only explicitly registered workshop public profile images (`ws_logo_`, `ws_cover_`, `ws_gal_`) and catalog images (`svc_`) are publicly viewable.
- **Financial Integrity:** All totals, commission snapshots, and payment amounts computed strictly server-side using integer BDT validation (`parse_bdt_amount`), rejecting negative/NaN/string garbage.
- **No Weak Production Defaults:** Demo accounts (`shop1..4`, `customer1`, local `admin`) only seed in local dev (`not is_prod`), never in fresh production deploys.

---

## 8. Migration Plan (Zero-Data-Loss)
1. Apply additive `CREATE TABLE IF NOT EXISTS` and `ensure_columns()` in `db.py` (`init_db()`).
2. Test `init_db()` on: (a) a fresh SQLite database, (b) a copy of an existing legacy SQLite database, and (c) live Neon PostgreSQL schema inspection (non-destructive verification).
3. Backfill `commission_config` in `platform_settings` only if absent; preserve all existing `bookings`, `payments`, `partner_shops`, `users`, and `workshop_settlements`.
4. Update `build_backup_zip_bytes()` to include `vehicle_handovers` and `notifications`.

---

## 9. Sequential Execution Plan
- **Phase 1 (Done):** Full Codebase Audit & `MECH_2.0_AUDIT.md`.
- **Phase 2:** Database Migrations (`db.py`) + Commission Helpers (`billing.py`) + Marketplace Discovery & Workshop Profile APIs (`server.py`).
- **Phase 3:** Distinct 3-Mode Booking Workflows (SOS timeout/switch, In-Home/In-Workshop appointment proposal, In-Workshop capacity + Vehicle Handover), Review Replies, In-App Notifications, Configurable Commission Snapshotting (`server.py`, `billing.py`).
- **Phase 4:** Customer, Workshop & Admin Portal Redesign + Visual Polish + i18n Safety (`public/*`).
- **Phase 5:** Security & Financial Hardening (RBAC, public tracking privacy, upload isolation, demo seed guard).
- **Phase 6:** Full 25-Scenario E2E Automated Test Suite + SQLite & PostgreSQL Migration Verification + Desktop & Mobile Playwright Verification + Commit & Push to `main`.
