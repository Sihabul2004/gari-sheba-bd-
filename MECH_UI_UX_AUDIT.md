# MECH 2.0 — UI/UX Design Audit & Redesign Blueprint

**Project:** MECH — Vehicle Repair Marketplace (`gari-sheba-bd`)  
**Live URL:** https://gari-sheba-bd.onrender.com  
**Design Direction:** Dual-Identity System — **Foodpanda/Airbnb-inspired Customer Marketplace** + **Modern Dark-Sidebar Professional SaaS Dashboards** (Workshop & Admin)  
**Target Breakpoints:** Mobile (`320–767px`), Tablet (`768–1023px`), Laptop (`1024–1439px`), Large Desktop (`1440px+`)  
**Budget:** \$0 (zero paid UI kits, zero paid map/SMS/chart subscriptions; uses existing Python + Vanilla JS + CSS + self-contained Lucide SVG icon system)

---

## 1. Design Direction (Product-Derived Craft)
- **Product:** A Dhaka vehicle repair marketplace where car and motorcycle owners compare verified independent workshops, book SOS/In-Home/In-Workshop service, approve written quotations, and pay transparently.
- **Character:** Grounded, exact, trustworthy, operationally clear.
- **World:** Precision automotive service bay + clean Dhaka dispatch ledger — warm alabaster paper surfaces (`#F8F7F4`), machined charcoal frames (`#232B32`), burnt copper primary controls (`#B84218`), steel blue secondary metadata (`#536B82`).
- **Moments:**
  1. **Customer Marketplace:** Hero search & emergency command bar + crisp workshop cards with 16:9 garage visuals, verification badges, and honest ratings (`"New Workshop"` when unreviewed).
  2. **Booking & Quotations:** Step-by-step progress timeline and visual Quotation Diff (Previous vs. Proposed total with delta highlight).
  3. **Workshop & Admin SaaS:** Dark Charcoal vertical sidebar paired with crisp Alabaster KPI cards, Attention Required rail, and real-data category bar breakdowns.
- **Signature Detail:** Thin semantic service-mode rails (`#DC2626` SOS Crimson, `#B84218` In-Home Copper, `#536B82` In-Workshop Steel) and tabular monospace booking codes (`MECH-1001`) + BDT figures (`৳1,420`).

---

## 2. Current Frontend Audit — Problems Identified

### A. Visual & Typography Problems
1. **Slop / Over-Decorated Chrome:** `.hero-ambient-glow` radial blobs, `.badge-copper-glow` glowing pills, `.btn-3d` beveled gradient buttons, `.btn-glass` glassmorphism, `.live-dot-pulse` looping animations, and uppercase wide-tracked labels (`LIVE IN DHAKA · ...`) make the interface feel noisy rather than commercial.
2. **Font Pairing Mismatch:** Currently loads 4 families (`Plus Jakarta Sans`, `Space Grotesk`, `Hind Siliguri`, `JetBrains Mono`) instead of the clean, fast commercial pairing **Inter** (English) + **Hind Siliguri** (Bangla) + `tabular-nums`.
3. **Inconsistent Iconography:** Mix of inline ad-hoc SVGs, text arrows, and Unicode symbols instead of a unified 18px `1.5px`-stroke Lucide icon library.

### B. Customer Marketplace & Portal Problems
4. **Hero Lacks Instant Marketplace Utility:** The hero currently uses 3 stacked buttons + an ads card instead of the signature `"Your Vehicle. Our Care."` marketplace search bar (Repair Problem + Dhaka Area + Search + prominent Crimson SOS Emergency CTA).
5. **Service Modes Buried Below Discovery:** The 3 core modes (**SOS Emergency**, **In-Home Service**, **In-Workshop Service**) sit below workshop cards rather than directly beneath the hero as immediate entry points.
6. **Discovery Lacks Desktop Left-Sidebar Filter Panel & Map Toggle:** Filters are currently crammed into a horizontal bar without a structured left filter sidebar on Laptop/Desktop, without a Rating filter, without a Save/Bookmark workshop option, and without a List/Map view toggle.
7. **Missing Mobile Bottom Navigation & Sticky Profile CTA:** On Mobile (`320–767px`), customers lack a native bottom nav (`Home`, `Explore`, `Bookings`, `Profile`) and Workshop Profile modals lack a sticky bottom Book button.
8. **Quotation Revision Diff Needs Visual Highlight:** Revised quotations currently show a plain list rather than visually contrasting `Previous Total → New Proposed Total` with a clear delta badge.
9. **Saved Workshops Missing:** Customers have no way to bookmark trusted workshops in their dashboard.

### C. Workshop Portal Problems
10. **White Sidebar Feels Generic:** `workshop.html` uses a light sidebar identical to the customer portal rather than a distinct **Dark Charcoal (`#232B32`) SaaS Sidebar** with Lucide icons and clear section grouping.
11. **Missing Dedicated Mechanics & Services Views:** Internal mechanics and custom service pricing are buried at the bottom of the Profile tab rather than accessible via crisp dedicated sidebar entries (`Services & Pricing`, `Mechanics`) matching Section 5.1.
12. **Mobile Navigation:** Lacks compact mobile quick-nav for Workshop managers on phones.

### D. Admin Portal Problems
13. **White Sidebar & Flat Booking List:** `admin.html` also uses a white sidebar instead of a data-oriented **Dark Charcoal SaaS Sidebar**.
14. **Missing Quick Service-Category Views & Verification Queue:** Admins have to manually hunt through All Bookings instead of clicking dedicated `SOS Bookings`, `Home Services`, `In-Workshop Services`, and `Workshop Verification` sidebar items.
15. **Missing Real-Data Visual Distribution:** Overview has 5 KPI cards but lacks a clean real-data service-mode / booking-status bar breakdown (rendered only when real bookings exist).

---

## 3. Redesign Architecture & 7-Phase Plan
1. **Phase 1 (Done):** Codebase inspection & `MECH_UI_UX_AUDIT.md`.
2. **Phase 2 — Design System (`public/ui-components.js` + `public/styles.css`):**
   - Exact CSS custom properties for MECH brand tokens (`#232B32`, `#B84218`, `#536B82`, `#F8F7F4`, `#DC2626`, `#22C55E`) on a 4px spacing scale.
   - Switch Google Fonts to **Inter** (`400, 500, 600, 700`) + **Hind Siliguri** (`400, 500, 600, 700`).
   - Create reusable `public/ui-components.js` containing 35+ crisp Lucide-compatible inline SVG icons (`18px`, `1.5px` stroke), Workshop Card template, Quotation Comparison Diff component, Booking Timeline, Empty State, and SaaS Dark Sidebar utilities.
   - Strip glows, blobs, glassmorphism, and beveled 3D button gradients in favor of crisp architectural borders, quiet shadows, and tactile micro-interactions.
3. **Phase 3 — Customer Marketplace & Portal (`public/index.html`, `public/app.js`):**
   - Clean commercial Header + `"Your Vehicle. Our Care."` Hero with Search + Area selector + Crimson SOS Emergency CTA.
   - 3 prominent Service Category cards immediately below hero.
   - Desktop Left Filter Sidebar + Workshop Cards Grid + List/Map View toggle + Saved Workshops heart toggle.
   - Rich Workshop Profile modal with sticky mobile bottom Book button.
   - Customer Portal with Saved Workshops tab, Quotation Diff highlight, Unknown Diagnosis exact prompt text (`"I don't know what's wrong with my vehicle. I need a mechanic to inspect it."`), and Mobile Bottom Navigation (`Home`, `Explore`, `Bookings`, `Profile`).
4. **Phase 4 — Workshop SaaS Dashboard (`public/workshop.html`, `public/workshop.js`):**
   - Dark Charcoal `#232B32` vertical sidebar with Lucide icons & active Copper indicator, light Alabaster workspace, Attention Required banner, 6 KPI cards, dedicated `Services` & `Mechanics` tabs, clean Accept/Reject/Propose Time actions, and mobile bottom bar.
5. **Phase 5 — Admin SaaS Management Dashboard (`public/admin.html`, `public/admin.js`):**
   - Dark Charcoal `#232B32` vertical sidebar with grouped sections (`Overview`, `Customers`, `Workshops`, `Workshop Verification`, `All Bookings`, `SOS Bookings`, `Home Services`, `In-Workshop Services`, `Payments`, `Commissions & Settlements`, `Reviews`, `Complaints`, `Warranty Claims`, `Reports`, `System Settings`), 10-metric KPI grid, and real-data bar visualization.
6. **Phase 6 — Responsive Visual Inspection:** Playwright verification & real screenshot inspection across **Mobile (`390×844`)**, **Tablet (`768×1024`)**, **Laptop (`1280×800`)**, and **Large Desktop (`1440×900`)**.
7. **Phase 7 — Functional & 25-Scenario E2E Testing + Deployment:** Verify zero backend regressions and push cleanly to `main`.
