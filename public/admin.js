/* MECH Admin Operations Portal (admin.js) — 16 Sections */
(function () {
  "use strict";

  const ADMIN_SECTIONS = [
    { id: "overview", label: "Overview", icon: "grid", group: "Operations" },
    { id: "customers", label: "Customers", icon: "users", group: "Operations" },
    { id: "workshops", label: "Workshops", icon: "building", group: "Operations" },
    { id: "verification", label: "Verification queue", icon: "shield-check", group: "Operations" },
    { id: "bookings", label: "All bookings", icon: "clipboard", group: "Bookings & Dispatch" },
    { id: "bookings_sos", label: "SOS bookings", icon: "zap", group: "Bookings & Dispatch" },
    { id: "bookings_home", label: "Home services", icon: "home", group: "Bookings & Dispatch" },
    { id: "bookings_shop", label: "In-workshop bays", icon: "wrench", group: "Bookings & Dispatch" },
    { id: "dispatch", label: "Live dispatch", icon: "compass", group: "Bookings & Dispatch" },
    { id: "quotations", label: "Quotations & billing", icon: "file-text", group: "Finance & Trust" },
    { id: "payments", label: "Payments", icon: "credit-card", group: "Finance & Trust" },
    { id: "settlements", label: "Settlements", icon: "dollar", group: "Finance & Trust" },
    { id: "complaints", label: "Disputes & warranty", icon: "message-square", group: "Finance & Trust" },
    { id: "catalog", label: "Services & issues", icon: "layers", group: "Catalogue & System" },
    { id: "diagnosis_pricing", label: "Diagnosis pricing", icon: "sliders", group: "Catalogue & System" },
    { id: "memberships", label: "Memberships", icon: "award", group: "Catalogue & System" },
    { id: "vouchers", label: "Vouchers", icon: "tag", group: "Catalogue & System" },
    { id: "homepage", label: "Homepage & reviews", icon: "star", group: "Catalogue & System" },
    { id: "reports", label: "Reports", icon: "bar-chart", group: "Catalogue & System" },
    { id: "settings", label: "System settings", icon: "settings", group: "Catalogue & System" },
  ];

  const ZONE_LABELS = {
    bashundhara: "Bashundhara R/A",
    "300ft": "300 Feet Corridor",
    "100ft": "100 Feet Corridor",
    dhanmondi: "Dhanmondi",
  };

  const state = {
    csrfToken: "",
    activeTab: "overview",
    analytics: {},
    bookings: [],
    shops: [],
    allCapabilities: [],
    users: [],
    catalog: [],
    visitFees: {},
    diagnosisConfig: {},
    membershipPlans: {},
    payments: [],
    refunds: [],
    membershipSubs: [],
    settlements: [],
    complaints: [],
    warrantyClaims: [],
    vouchers: [],
    ads: [],
    blockedPhones: [],
    sosWatchdog: [],
    workshopScorecards: [],
    quoteSpikeBookings: [],
    googleClientId: "",
  };

  function recomputeAdminStats() {
    const a = state.analytics || {};
    const shops = state.shops || [];
    const books = state.bookings || [];
    const pays = state.payments || [];
    const comps = state.complaints || [];
    const wcs = state.warrantyClaims || [];
    const sets = state.settlements || [];
    a.total_customers = (state.users || []).filter((u) => u.role === "customer").length;
    a.total_workshops = shops.length;
    a.verified_workshops = shops.filter((s) => s.verification_status === "VERIFIED").length;
    a.pending_workshops = shops.filter((s) => s.verification_status !== "VERIFIED").length;
    a.total_bookings = books.length;
    a.sos_bookings = books.filter((b) => b.service_mode === "roadside").length;
    a.home_bookings = books.filter((b) => b.service_mode === "home").length;
    a.in_workshop_bookings = books.filter((b) => b.service_mode === "in_workshop").length;
    a.completed = books.filter((b) => b.status === "COMPLETED").length;
    a.cancelled = books.filter((b) => ["CANCELLED", "REJECTED"].includes(b.status)).length;
    a.active_open = books.filter((b) => !["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED"].includes(b.status)).length;
    a.open_complaints = comps.filter((c) => ["OPEN", "INVESTIGATING"].includes(c.status)).length;
    a.open_warranty_claims = wcs.filter((w) => ["SUBMITTED", "IN_REVIEW"].includes(w.status)).length;
    a.pending_payments = pays.filter((p) => p.status === "PAYMENT_VERIFICATION_PENDING").length;
    a.verified_revenue = pays.filter((p) => p.status === "PAID").reduce((s, p) => s + Number(p.amount || 0), 0);
    a.pending_settlements = sets.filter((st) => st.status === "PENDING").reduce((s, st) => s + Number(st.net_shop_payout || 0), 0);
    state.analytics = a;
  }

  function upsertInArray(arr, item, key = "id") {
    if (!item) return arr;
    const list = arr || [];
    const idx = list.findIndex((x) => x[key] === item[key]);
    if (idx >= 0) list[idx] = Object.assign({}, list[idx], item);
    else list.unshift(item);
    return list;
  }

  let _bgSyncPending = false;
  function syncAdminQuietly() {
    if (_bgSyncPending) return;
    _bgSyncPending = true;
    loadAllAdminData()
      .then(() => { renderSidebar(); })
      .catch(() => {})
      .finally(() => { _bgSyncPending = false; });
  }

  function esc(v) {
    return String(v ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function bdt(n) {
    return "৳" + Math.max(0, Math.round(Number(n) || 0)).toLocaleString("en-IN");
  }

  function getCsrf() {
    if (state.csrfToken) return state.csrfToken;
    const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  async function api(url, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    const csrf = getCsrf();
    if (csrf && opts.method && opts.method !== "GET") {
      headers["X-CSRF-Token"] = csrf;
    }
    const res = await fetch(url, Object.assign({}, opts, { headers, credentials: "same-origin" }));
    if (res.status === 401) {
      try { sessionStorage.removeItem("mech_adm_boot_v1"); } catch (_) {}
      window.location.href = "/login";
      throw new Error("Admin login required.");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Error (${res.status})`);
    return data;
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = document.getElementById("toastBox");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 4200);
  }

  function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      if (!file) return resolve("");
      if (!/^image\/(png|jpeg|jpg|webp)$/i.test(file.type)) {
        return reject(new Error("Only PNG, JPG, or WEBP images allowed."));
      }
      if (file.size > 4 * 1024 * 1024) return reject(new Error("Image must be under 4 MB."));
      const r = new FileReader();
      r.onload = () => resolve(String(r.result || ""));
      r.onerror = () => reject(new Error("Could not read file."));
      r.readAsDataURL(file);
    });
  }

  function statusBadge(s) {
    const k = String(s || "");
    const map = {
      COMPLETED: "badge-green",
      PAID: "badge-green",
      VERIFIED: "badge-green",
      SETTLED: "badge-green",
      APPROVED: "badge-green",
      RESOLVED: "badge-green",
      REPAIR_COMPLETED: "badge-steel",
      AWAITING_CUSTOMER_APPROVAL: "badge-copper",
      PENDING_CUSTOMER: "badge-copper",
      PAYMENT_VERIFICATION_PENDING: "badge-amber",
      PENDING_VERIFICATION: "badge-amber",
      PAYMENT_PENDING: "badge-amber",
      OPEN: "badge-red",
      DISPUTED: "badge-red",
      REJECTED: "badge-red",
      CANCELLED: "badge-red",
    };
    return `<span class="badge ${map[k] || ""}">${esc(k.replace(/_/g, " "))}</span>`;
  }

  function closeSidebar() {
    document.getElementById("admSidebar")?.classList.remove("open");
    document.getElementById("admBackdrop")?.classList.remove("open");
  }

  function renderSidebar() {
    const nav = document.getElementById("admSidebarNav");
    if (!nav) return;
    const openDispatchCnt = state.bookings.filter((b) => ["REQUESTED", "SEARCHING_WORKSHOP", "DISPUTED"].includes(b.status)).length;
    const pendPayCnt = state.payments.filter((p) => p.status === "PAYMENT_VERIFICATION_PENDING").length;
    const openCompCnt = state.complaints.filter((c) => c.status !== "RESOLVED").length;
    const pendMemCnt = state.membershipSubs.filter((m) => m.status === "PENDING_VERIFICATION").length;
    const pendWsCnt = state.shops.filter((sh) => sh.verification_status !== "VERIFIED").length;
    const sosCnt = state.bookings.filter((b) => b.service_mode === "roadside").length;
    const homeCnt = state.bookings.filter((b) => b.service_mode === "home").length;
    const shopCnt = state.bookings.filter((b) => b.service_mode === "in_workshop").length;
    const badges = {
      dispatch: openDispatchCnt || "",
      bookings: state.bookings.length || "",
      bookings_sos: sosCnt || "",
      bookings_home: homeCnt || "",
      bookings_shop: shopCnt || "",
      workshops: state.shops.length || "",
      verification: pendWsCnt || "",
      catalog: state.catalog.length || "",
      payments: pendPayCnt || "",
      complaints: openCompCnt || "",
      memberships: pendMemCnt || "",
    };
    const ico = (name) => (window.MECH_UI ? window.MECH_UI.icon(name, 16) : "");
    let lastGroup = "";
    nav.innerHTML = ADMIN_SECTIONS.map((sec) => {
      const grpHdr = sec.group && sec.group !== lastGroup ? `<div class="sidebar-group-label">${esc(sec.group)}</div>` : "";
      lastGroup = sec.group || lastGroup;
      return `${grpHdr}
      <button type="button" class="sidebar-link ${state.activeTab === sec.id ? "active" : ""}" data-tab="${sec.id}">
        <span class="sidebar-link-left"><span class="mech-sidebar-icon-box">${ico(sec.icon || "grid")}</span><span>${esc(sec.label)}</span></span>
        ${badges[sec.id] ? `<span class="sidebar-count">${badges[sec.id]}</span>` : ""}
      </button>`;
    }).join("");

    nav.querySelectorAll(".sidebar-link").forEach((btn) => {
      btn.onclick = () => {
        state.activeTab = btn.dataset.tab;
        closeSidebar();
        renderSidebar();
        renderMain();
      };
    });
  }

  function renderMain() {
    const main = document.getElementById("admMain");
    if (!main) return;
    switch (state.activeTab) {
      case "overview":
        return renderOverview(main);
      case "dispatch":
        return renderLiveDispatch(main);
      case "bookings":
        return renderBookings(main, "all");
      case "bookings_sos":
        return renderBookings(main, "roadside");
      case "bookings_home":
        return renderBookings(main, "home");
      case "bookings_shop":
        return renderBookings(main, "in_workshop");
      case "workshops":
        return renderWorkshops(main);
      case "verification":
        return renderWorkshopVerification(main);
      case "customers":
        return renderCustomers(main);
      case "catalog":
        return renderCatalog(main);
      case "diagnosis_pricing":
        return renderDiagnosisPricing(main);
      case "quotations":
        return renderQuotations(main);
      case "payments":
        return renderPayments(main);
      case "settlements":
        return renderSettlements(main);
      case "complaints":
        return renderComplaints(main);
      case "memberships":
        return renderMemberships(main);
      case "vouchers":
        return renderVouchers(main);
      case "homepage":
        return renderHomepageContent(main);
      case "reports":
        return renderReports(main);
      case "settings":
        return renderSettings(main);
      default:
        return renderOverview(main);
    }
  }

  // ── 1. Overview ──────────────────────────────────────────────────────────
  function renderOverview(main) {
    const a = state.analytics || {};
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Operations overview</h1>
          <p class="portal-page-sub">Real-time MECH dispatch, billing synchronization, and payment verification metrics.</p>
        </div>
      </div>

      ${a.ephemeral_storage ? `<div class="alert alert-amber">Running on Render free ephemeral filesystem — download periodic ZIP backups from the top bar.</div>` : ""}

      ${(state.sosWatchdog || []).length > 0 ? `
        <div class="alert alert-red">
          <strong>SOS Watchdog Alert (${state.sosWatchdog.length} Emergency Request(s) Open &gt; 5 Mins):</strong>
          ${state.sosWatchdog.map((s) => `<span class="mono" style="margin-right:8px;">${esc(s.booking_code)} (${esc(s.zone)})</span>`).join("")}
        </div>
      ` : ""}

      ${(state.quoteSpikeBookings || []).length > 0 ? `
        <div class="alert alert-amber">
          <strong>Quote-Spike Review (&gt;3× Initial Estimate):</strong>
          ${state.quoteSpikeBookings.map((q) => `<span class="mono" style="margin-right:8px;">${esc(q.booking_code)}: ${bdt(q.proposed_total || q.approved_total)}</span>`).join("")}
        </div>
      ` : ""}

      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px;">
        <a href="/api/admin/export/csv?type=bookings" class="btn btn-secondary btn-sm">Export Bookings CSV</a>
        <a href="/api/admin/export/csv?type=payments" class="btn btn-secondary btn-sm">Export Payments CSV</a>
        <a href="/api/admin/export/csv?type=settlements" class="btn btn-secondary btn-sm">Export Settlements CSV</a>
      </div>

      <div class="saas-kpi-grid cols-4">
        <div class="stat-card"><div class="stat-label">Total customers</div><div class="stat-value">${a.total_customers || 0}</div><div class="stat-meta">Registered accounts</div></div>
        <div class="stat-card"><div class="stat-label">Workshops</div><div class="stat-value">${a.verified_workshops || 0} / ${a.total_workshops || 0}</div><div class="stat-meta">${a.pending_workshops || 0} pending verification</div></div>
        <div class="stat-card"><div class="stat-label">Active bookings</div><div class="stat-value">${a.active_open || 0}</div><div class="stat-meta">Of ${a.total_bookings || 0} total bookings</div></div>
        <div class="stat-card"><div class="stat-label">Completed / cancelled</div><div class="stat-value">${a.completed || 0} / ${a.cancelled || 0}</div><div class="stat-meta">Verified outcomes</div></div>
        <div class="stat-card"><div class="stat-label">Verified transactions</div><div class="stat-value">${bdt(a.verified_revenue || 0)}</div><div class="stat-meta">${a.pending_payments || 0} pending payment(s)</div></div>
        <div class="stat-card"><div class="stat-label">MECH commission</div><div class="stat-value">${bdt(a.total_commission_owed || 0)}</div><div class="stat-meta">Pending settlements: ${bdt(a.pending_settlements || 0)}</div></div>
        <div class="stat-card"><div class="stat-label">Open complaints</div><div class="stat-value">${a.open_complaints || 0}</div><div class="stat-meta">${a.open_warranty_claims || 0} open warranty claim(s)</div></div>
        <div class="stat-card"><div class="stat-label">System health</div><div class="stat-value" style="font-size:18px;">${esc((a.db_engine || "sqlite").toUpperCase())}</div><div class="stat-meta">${a.media_files_count || 0} persisted media files</div></div>
      </div>

      <div class="adm-overview-split">
        <div>
          ${window.MECH_UI ? window.MECH_UI.realDataBarChart("Bookings by service category", "Live marketplace distribution across SOS, In-Home, and In-Workshop", [
            { label: "In-Home Service", value: a.home_bookings || 0, color: "#B84218" },
            { label: "SOS Roadside", value: a.sos_bookings || 0, color: "#DC2626" },
            { label: "In-Workshop Bay", value: a.in_workshop_bookings || 0, color: "#536B82" },
          ]) : ""}
        </div>

        <div class="card" style="padding:16px 20px;">
          <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:12px;">
            <h3 class="card-title" style="margin:0;">Workshop scorecard</h3>
            <span class="mono" style="font-size:12px;color:var(--muted);">${(state.workshopScorecards || []).length} total</span>
          </div>
          <div class="table-wrap" style="border:none;">
            <table class="data-table">
              <thead>
                <tr><th>Workshop</th><th class="num-col">Done</th><th class="num-col">Rate</th><th>Rating</th></tr>
              </thead>
              <tbody>
                ${(state.workshopScorecards || []).length === 0 ? `<tr><td colspan="4" style="text-align:center;color:var(--muted);">No workshops listed yet</td></tr>` : (state.workshopScorecards || []).slice(0, 6).map((sc) => `
                  <tr>
                    <td><strong>${esc(sc.shop_name)}</strong></td>
                    <td class="num-col">${sc.completed_count}/${sc.assigned_count}</td>
                    <td class="num-col">${sc.completion_rate_pct}%</td>
                    <td class="mono">${sc.review_count > 0 ? `${sc.avg_rating} (${sc.review_count})` : "New"}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="card" style="margin-bottom:20px;">
        <h3 class="card-title" style="margin-bottom:8px;">Anti-Prank &amp; Non-Payment Phone Blacklist (${(state.blockedPhones || []).length})</h3>
        <form id="admBlockPhoneForm" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
          <input type="tel" name="phone" placeholder="017XXXXXXXX" required style="width:160px;" />
          <input type="text" name="reason" placeholder="Reason (e.g. Repeated no-show / prank booking)" style="flex:1;min-width:200px;" />
          <button type="submit" class="btn btn-danger btn-sm">Block Phone</button>
        </form>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          ${(state.blockedPhones || []).map((bp) => `
            <span class="badge badge-red">${esc(bp.phone)} · ${esc(bp.reason)} <button type="button" class="adm-unblock-phone" data-phone="${esc(bp.phone)}" style="border:none;background:transparent;color:inherit;cursor:pointer;font-weight:600;margin-left:4px;">×</button></span>
          `).join("") || `<span style="font-size:12px;color:var(--muted);">No blocked phone numbers.</span>`}
        </div>
      </div>

      <div style="margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;">
        <h3 class="card-title">Recent system audit trail</h3>
        <span style="font-size:12px;color:var(--muted);">Latest 15 security &amp; operational events</span>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Details</th></tr>
          </thead>
          <tbody>
            ${(a.audit_logs || []).length === 0
              ? `<tr><td colspan="5" style="color:var(--muted);text-align:center;padding:24px;">No audit events recorded yet.</td></tr>`
              : (a.audit_logs || []).slice(0, 15).map((l) => `
              <tr>
                <td class="mono" style="font-size:12px;">${esc((l.created_at || "").replace("T", " "))}</td>
                <td>${esc(l.actor_name)} (${esc(l.actor_role)})</td>
                <td class="mono">${esc(l.action)}</td>
                <td class="mono">${esc(l.target_id)}</td>
                <td>${esc(l.details)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById("admBlockPhoneForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await api("/api/admin/blocked-phones", { method: "POST", body: JSON.stringify({ phone: fd.get("phone"), reason: fd.get("reason") }) });
        if (Array.isArray(res.blocked_phones)) state.blockedPhones = res.blocked_phones;
        showToast("Phone blocked.");
        renderOverview(main);
      } catch (err) { showToast(err.message); }
    });
    main.querySelectorAll(".adm-unblock-phone").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/admin/blocked-phones/${encodeURIComponent(btn.dataset.phone)}`, { method: "DELETE" });
          state.blockedPhones = (state.blockedPhones || []).filter((x) => x.phone !== btn.dataset.phone);
          showToast("Phone unblocked.");
          renderOverview(main);
        } catch (err) { showToast(err.message); }
      };
    });
  }

  // ── 2. Live Dispatch ─────────────────────────────────────────────────────
  function renderLiveDispatch(main) {
    const live = state.bookings.filter((b) => !["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"].includes(b.status) || b.payment_status !== "PAID");
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Live dispatch (${live.length})</h1>
          <p class="portal-page-sub">Assign or reassign partner workshops, set platform commission, or unlock a locked completion OTP.</p>
        </div>
      </div>
      ${live.length === 0 ? `<div class="card"><p class="card-sub">No active open dispatches right now.</p></div>` : `
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${live.map((b) => `
            <div class="card">
              <div class="card-header">
                <div>
                  <strong class="mono" style="font-size:16px;">${esc(b.booking_code)}</strong>
                  ${statusBadge(b.status)} ${statusBadge(b.repair_status)} ${statusBadge(b.payment_status)}
                  <div style="margin-top:4px;font-weight:500;">${esc(b.customer_name)} (<span class="mono">${esc(b.customer_phone)}</span>) · ${esc(b.vehicle_model || b.vehicle_type)} — ${esc(b.issue_category)}</div>
                  <div style="font-size:12.5px;color:var(--muted);">${esc(b.zone_label || b.zone)} · ${esc(b.address_text)} · Approved: <strong class="mono">${bdt(b.approved_total)}</strong> ${b.pending_quotation ? `(Pending V${b.pending_quotation.version_num}: ${bdt(b.pending_quotation.new_total)})` : ""}</div>
                </div>
                ${b.otp_attempts >= 5 && !b.otp_verified ? `<button type="button" class="btn btn-danger btn-sm adm-reset-otp" data-code="${esc(b.booking_code)}">Reset locked OTP</button>` : ""}
              </div>
              <form class="adm-dispatch-form" data-code="${esc(b.booking_code)}" style="display:grid;grid-template-columns:2fr 1fr 140px auto;gap:10px;align-items:end;">
                <div>
                  <label class="field-label">Assigned partner workshop</label>
                  <select name="assigned_shop_id">
                    <option value="">-- Unassigned (Broadcast) --</option>
                    ${state.shops.map((sh) => `<option value="${sh.id}" ${b.assigned_shop_id === sh.id ? "selected" : ""}>${esc(sh.shop_name)} (${esc(sh.zone)})</option>`).join("")}
                  </select>
                </div>
                <div>
                  <label class="field-label">Overall status</label>
                  <select name="status">
                    ${["SEARCHING_WORKSHOP", "ACCEPTED", "IN_PROGRESS", "AWAITING_CUSTOMER_APPROVAL", "REPAIR_COMPLETED", "DISPUTED", "CANCELLED"].map((st) => `<option value="${st}" ${b.status === st ? "selected" : ""}>${st}</option>`).join("")}
                  </select>
                </div>
                <div>
                  <label class="field-label">Commission ৳</label>
                  <input type="number" name="platform_commission" min="0" value="${Number(b.platform_commission || 0)}" />
                </div>
                <button type="submit" class="btn btn-primary">Save</button>
              </form>
            </div>
          `).join("")}
        </div>
      `}
    `;

    main.querySelectorAll(".adm-dispatch-form").forEach((f) => {
      f.onsubmit = async (e) => {
        e.preventDefault();
        try {
          const res = await api(`/api/bookings/${f.dataset.code}`, {
            method: "PATCH",
            body: JSON.stringify({
              assigned_shop_id: f.elements.assigned_shop_id.value ? Number(f.elements.assigned_shop_id.value) : null,
              status: f.elements.status.value,
              platform_commission: Number(f.elements.platform_commission.value || 0),
            }),
          });
          if (res.booking) upsertInArray(state.bookings, res.booking, "booking_code");
          recomputeAdminStats();
          showToast(`Updated dispatch for ${f.dataset.code}.`);
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".adm-reset-otp").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/admin/bookings/${btn.dataset.code}/reset-otp`, { method: "POST", body: "{}" });
          const b = state.bookings.find((x) => x.booking_code === btn.dataset.code);
          if (b) b.otp_attempts = 0;
          showToast("Issued fresh 4-digit OTP to customer.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  function buildWaHref(phone, msg) {
    const digits = String(phone || "").replace(/\D/g, "");
    if (!digits) return "";
    const waNum = digits.startsWith("01") && digits.length === 11 ? "88" + digits : digits;
    return `https://wa.me/${waNum}?text=${encodeURIComponent(msg || "")}`;
  }

  // ── 3. All Bookings ──────────────────────────────────────────────────────
  function renderBookings(main, modeFilter = "all") {
    const activeShops = (state.shops || []).filter((sh) => !sh.is_suspended && !sh.commission_paused);
    const filteredBookings = modeFilter === "all" ? state.bookings : state.bookings.filter((b) => b.service_mode === modeFilter);
    const modeHeading = {
      all: `All bookings (${filteredBookings.length})`,
      roadside: `SOS Roadside bookings (${filteredBookings.length})`,
      home: `In-Home service bookings (${filteredBookings.length})`,
      in_workshop: `In-Workshop service bookings (${filteredBookings.length})`,
    }[modeFilter] || `All bookings (${filteredBookings.length})`;
    const searchQ = (state.bookingSearch || "").trim().toLowerCase();
    const statusFilt = state.bookingStatusFilter || "ALL";
    const visibleBookings = filteredBookings.filter((b) => {
      if (statusFilt !== "ALL" && b.status !== statusFilt) return false;
      if (!searchQ) return true;
      return (
        String(b.booking_code || "").toLowerCase().includes(searchQ) ||
        String(b.customer_name || "").toLowerCase().includes(searchQ) ||
        String(b.customer_phone || "").includes(searchQ) ||
        String(b.vehicle_model || "").toLowerCase().includes(searchQ)
      );
    });
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">${modeHeading}</h1>
          <p class="portal-page-sub">Synchronized view of web &amp; WhatsApp bookings, repair status, quotation status, and payment status.</p>
        </div>
        <button type="button" class="btn btn-whatsapp btn-sm" id="admToggleWaBtn">+ Log WhatsApp / Phone Booking</button>
      </div>

      <form id="admWaIntakeForm" class="card" style="display:${state.showWaIntake ? "block" : "none"};margin-bottom:20px;border-left:4px solid #15803d;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px;">
          <div>
            <span class="badge badge-whatsapp" style="margin-bottom:4px;">WhatsApp / phone intake</span>
            <h3 class="card-title" style="margin:0;">Log Direct WhatsApp Booking into Customer History</h3>
          </div>
        </div>
        <div class="form-grid-3">
          <div class="field"><label>Customer Name</label><input id="admWaName" type="text" placeholder="Full name" required /></div>
          <div class="field"><label>Customer Mobile (01XXXXXXXXX)</label><input id="admWaPhone" type="tel" placeholder="017XXXXXXXX" required /></div>
          <div class="field"><label>Service Area</label>
            <input id="admWaZone" type="text" placeholder="e.g. Mirpur, Uttara, Bashundhara" />
          </div>
        </div>
        <div class="form-grid-3">
          <div class="field"><label>Vehicle Type</label>
            <select id="admWaVehType"><option value="car">Car</option><option value="bike">Motorcycle</option></select>
          </div>
          <div class="field"><label>Vehicle Model</label><input id="admWaModel" type="text" placeholder="e.g. Toyota Corolla / FZ-S" /></div>
          <div class="field"><label>Service Mode</label>
            <select id="admWaMode"><option value="home">In-Home</option><option value="roadside">Roadside SOS</option><option value="in_workshop">In-Workshop</option></select>
          </div>
        </div>
        <div class="form-grid-3">
          <div class="field"><label>Address</label><input id="admWaAddr" type="text" placeholder="House, Road, Block" required /></div>
          <div class="field"><label>Problem / Issue</label><input id="admWaIssue" type="text" placeholder="e.g. Dead battery, brake check" required /></div>
          <div class="field"><label>Assign Workshop (optional)</label>
            <select id="admWaShop">
              <option value="">Leave Open for Workshops</option>
              ${activeShops.map((sh) => `<option value="${sh.id}">${esc(sh.shop_name)} (${esc(sh.zone)})</option>`).join("")}
            </select>
          </div>
        </div>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          <button type="submit" class="btn btn-whatsapp btn-sm">Save WhatsApp Booking to DB</button>
          <span id="admWaIntakeResult" style="font-size:13px;"></span>
        </div>
      </form>

      <div class="card" style="padding:12px 14px;margin-bottom:14px;display:flex;gap:10px;flex-wrap:wrap;align-items:center;">
        <input id="admBookSearch" type="search" placeholder="Search booking code, customer, phone, vehicle..." value="${esc(state.bookingSearch || "")}" style="flex:1;min-width:220px;" />
        <select id="admBookStatus" style="min-width:170px;">
          <option value="ALL" ${statusFilt === "ALL" ? "selected" : ""}>All Statuses</option>
          ${["SEARCHING_WORKSHOP", "ACCEPTED", "AWAITING_CUSTOMER_APPROVAL", "REPAIR_IN_PROGRESS", "REPAIR_COMPLETED", "COMPLETED", "DISPUTED", "CANCELLED"].map((st) => `<option value="${st}" ${statusFilt === st ? "selected" : ""}>${st}</option>`).join("")}
        </select>
        <span style="font-size:12.5px;color:var(--muted);">Showing ${visibleBookings.length} of ${filteredBookings.length}</span>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Code &amp; Source</th>
              <th>Customer</th>
              <th>Vehicle &amp; Issues</th>
              <th>Workshop</th>
              <th>Statuses</th>
              <th class="num-col">Approved / Notify</th>
            </tr>
          </thead>
          <tbody>
            ${visibleBookings.length === 0 ? `<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:24px;">No bookings match this filter.</td></tr>` : visibleBookings.map((b) => {
              const waHref = buildWaHref(
                b.customer_phone,
                `Assalamu Alaikum ${b.customer_name}! MECH update for Booking ${b.booking_code}: Status is ${b.status} (${b.repair_status}). Approved total: ৳${b.approved_total || 0}.`
              );
              const isWa = b.booking_source === "WHATSAPP" || b.booking_source === "WHATSAPP_ADMIN";
              return `
              <tr>
                <td class="mono">
                  <strong>${esc(b.booking_code)}</strong>
                  ${isWa ? `<div style="margin-top:3px;"><span class="badge badge-whatsapp" style="font-size:10.5px;">WhatsApp</span></div>` : ""}
                  <div style="font-size:11.5px;color:var(--muted);">${esc((b.created_at || "").slice(0, 10))}</div>
                </td>
                <td>${esc(b.customer_name)}<div class="mono" style="font-size:12px;color:var(--muted);">${esc(b.customer_phone)}</div></td>
                <td>
                  <strong>${esc(b.vehicle_model || b.vehicle_type.toUpperCase())}</strong> (${esc(b.booking_type)})
                  <div style="font-size:12px;color:var(--ink-secondary);">${(b.issues || []).map((i) => esc(i.problem_name_snapshot)).join(", ")}</div>
                </td>
                <td>${b.assigned_shop ? esc(b.assigned_shop.shop_name) : `<span style="color:var(--muted);">Unassigned</span>`}</td>
                <td>
                  <div style="display:flex;flex-direction:column;gap:4px;align-items:flex-start;">
                    ${statusBadge(b.status)}
                    ${statusBadge(b.repair_status)}
                    ${statusBadge(b.payment_status)}
                  </div>
                </td>
                <td class="num-col">
                  <strong>${bdt(b.approved_total)}</strong>
                  ${b.pending_quotation ? `<div style="font-size:11.5px;color:var(--mech-copper);">Pending V${b.pending_quotation.version_num}: ${bdt(b.pending_quotation.new_total)}</div>` : ""}
                  ${waHref ? `<div style="margin-top:6px;"><a href="${esc(waHref)}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-sm" style="padding:3px 8px;font-size:11.5px;">WhatsApp</a></div>` : ""}
                </td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById("admToggleWaBtn")?.addEventListener("click", () => {
      state.showWaIntake = !state.showWaIntake;
      const form = document.getElementById("admWaIntakeForm");
      if (form) form.style.display = state.showWaIntake ? "block" : "none";
    });

    document.getElementById("admBookSearch")?.addEventListener("input", (e) => {
      const pos = e.target.selectionStart || 0;
      state.bookingSearch = e.target.value;
      renderBookings(main, modeFilter);
      const inp = document.getElementById("admBookSearch");
      if (inp) {
        inp.focus();
        try { inp.setSelectionRange(pos, pos); } catch {}
      }
    });

    document.getElementById("admBookStatus")?.addEventListener("change", (e) => {
      state.bookingStatusFilter = e.target.value;
      renderBookings(main, modeFilter);
    });

    document.getElementById("admWaIntakeForm").onsubmit = async (e) => {
      e.preventDefault();
      const resSpan = document.getElementById("admWaIntakeResult");
      try {
        const res = await api("/api/admin/bookings/whatsapp", {
          method: "POST",
          body: JSON.stringify({
            customer_name: document.getElementById("admWaName").value.trim(),
            customer_phone: document.getElementById("admWaPhone").value.trim(),
            zone: document.getElementById("admWaZone").value,
            vehicle_type: document.getElementById("admWaVehType").value,
            vehicle_model: document.getElementById("admWaModel").value.trim(),
            service_mode: document.getElementById("admWaMode").value,
            address_text: document.getElementById("admWaAddr").value.trim(),
            issue_category: document.getElementById("admWaIssue").value.trim(),
            assigned_shop_id: document.getElementById("admWaShop").value || null,
          }),
        });
        if (res.booking) upsertInArray(state.bookings, res.booking, "booking_code");
        recomputeAdminStats();
        showToast(`WhatsApp booking ${res.booking.booking_code} saved to database!`);
        renderSidebar();
        renderMain();
        if (res.whatsapp_reply_url) {
          window.open(res.whatsapp_reply_url, "_blank", "noopener,noreferrer");
        }
      } catch (err) {
        if (resSpan) resSpan.innerHTML = `<span style="color:var(--danger);">${esc(err.message)}</span>`;
        showToast(err.message);
      }
    };
  }

  function renderWorkshopVerification(main) {
    const pending = (state.shops || []).filter((sh) => sh.verification_status !== "VERIFIED");
    const verified = (state.shops || []).filter((sh) => sh.verification_status === "VERIFIED");
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Workshop Verification Queue</h1>
          <p class="portal-page-sub">${pending.length} workshop(s) awaiting verification · ${verified.length} verified active partner(s).</p>
        </div>
      </div>
      <div class="card" style="margin-bottom:18px;">
        <h3 class="card-title" style="margin-bottom:10px;">Pending / Unverified Workshops (${pending.length})</h3>
        ${pending.length === 0
          ? `<p class="card-sub">All registered workshops are currently verified.</p>`
          : pending.map((sh) => `
              <div class="card-muted" style="padding:12px 14px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
                <div>
                  <strong>${esc(sh.shop_name)}</strong> · ${esc(sh.owner_name)} (<span class="mono">${esc(sh.phone)}</span>)
                  <div style="font-size:12.5px;color:var(--mech-steel);">${esc(ZONE_LABELS[sh.zone] || sh.zone)} — ${esc(sh.address)}</div>
                </div>
                <div style="display:flex;gap:8px;">
                  <button type="button" class="btn btn-success btn-sm adm-qv-btn" data-sid="${sh.id}" data-st="VERIFIED">Approve &amp; Verify</button>
                  <button type="button" class="btn btn-danger btn-sm adm-qv-btn" data-sid="${sh.id}" data-st="REJECTED">Reject</button>
                </div>
              </div>
            `).join("")
        }
      </div>
      <div class="card">
        <h3 class="card-title" style="margin-bottom:10px;">Verified Partner Workshops (${verified.length})</h3>
        <div class="grid-2">
          ${verified.map((sh) => `
            <div class="card-muted" style="padding:12px 14px;">
              <div style="display:flex;justify-content:space-between;align-items:center;"><strong>${esc(sh.shop_name)}</strong><span class="badge badge-green">VERIFIED</span></div>
              <div style="font-size:12.5px;color:var(--mech-steel);margin-top:4px;">${esc(ZONE_LABELS[sh.zone] || sh.zone)} · Hours: ${esc(sh.operating_hours || "8 AM–11 PM")} · Max jobs: ${sh.max_active_jobs || 5}</div>
            </div>
          `).join("")}
        </div>
      </div>
    `;
    main.querySelectorAll(".adm-qv-btn").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        try {
          const res = await api(`/api/admin/shops/${btn.dataset.sid}/verify`, { method: "PATCH", body: JSON.stringify({ verification_status: btn.dataset.st }) });
          if (res.shop) upsertInArray(state.shops, res.shop, "id");
          recomputeAdminStats();
          showToast(`Workshop verification updated to ${btn.dataset.st}.`);
          renderSidebar();
          renderWorkshopVerification(main);
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        }
      };
    });
  }

  // ── 4. Partner Workshops & Capabilities ──────────────────────────────────
  function renderWorkshops(main) {
    const caps = state.allCapabilities || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Partner workshops (${state.shops.length})</h1>
          <p class="portal-page-sub">Onboard workshops, verify trade documents, and control declared repair capabilities.</p>
        </div>
      </div>

      <div class="card" style="margin-bottom:20px;">
        <h3 class="card-title" style="margin-bottom:12px;">Register new partner workshop</h3>
        <form id="admAddShopForm">
          <div class="form-grid-3">
            <div class="field"><label>Workshop name</label><input type="text" name="shop_name" required placeholder="e.g. Uttara Auto Bay" /></div>
            <div class="field"><label>Owner / manager name</label><input type="text" name="owner_name" required placeholder="Owner full name" /></div>
            <div class="field"><label>Bangladesh mobile</label><input type="tel" name="phone" required placeholder="017XXXXXXXX" /></div>
          </div>
          <div class="form-grid-3">
            <div class="field">
              <label>Service area</label>
              <input type="text" name="zone" required placeholder="e.g. Mirpur, Uttara, Bashundhara" />
            </div>
            <div class="field"><label>Login username</label><input type="text" name="username" placeholder="e.g. shop5" /></div>
            <div class="field"><label>Initial password (min 8 chars)</label><input type="password" name="password" minlength="8" required placeholder="Strong password (8+ chars)" /></div>
          </div>
          <div class="field"><label>Full workshop address</label><input type="text" name="address" required placeholder="Street, block & road" /></div>
          <div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:14px;padding:10px 12px;background:var(--surface-muted);border-radius:8px;">
            <strong style="font-size:12.5px;color:var(--ink-secondary);">Service Categories Offered:</strong>
            <label style="display:inline-flex;gap:6px;align-items:center;font-size:13px;"><input type="checkbox" name="supports_sos" checked /> SOS Roadside</label>
            <label style="display:inline-flex;gap:6px;align-items:center;font-size:13px;"><input type="checkbox" name="supports_home" checked /> In-Home Service</label>
            <label style="display:inline-flex;gap:6px;align-items:center;font-size:13px;"><input type="checkbox" name="supports_in_workshop" checked /> In-Workshop Bay</label>
          </div>
          <button type="submit" class="btn btn-primary">Create workshop account</button>
        </form>
      </div>

      <div style="display:flex;flex-direction:column;gap:14px;">
        ${state.shops.map((sh) => {
          const shCaps = sh.capabilities || [];
          return `
            <form class="card adm-shop-update-form" data-id="${sh.id}">
              <div class="card-header">
                <div>
                  <h3 class="card-title">${esc(sh.shop_name)} <span class="mono" style="font-size:13px;color:var(--muted);">(#${sh.id} · ${esc(sh.username || "")})</span></h3>
                  <div class="card-sub">${esc(sh.owner_name)} · <span class="mono">${esc(sh.phone)}</span> · ${esc(sh.address)}</div>
                </div>
                <div style="display:flex;gap:6px;align-items:center;">
                  <span class="badge ${sh.is_online ? "badge-green" : ""}">${sh.is_online ? "Online" : "Offline"}</span>
                  ${statusBadge(sh.verification_status)}
                </div>
              </div>

              <div class="form-grid-3">
                <div class="field">
                  <label>Verification status</label>
                  <select name="verification_status">
                    ${["UNVERIFIED", "PENDING_REVIEW", "VERIFIED", "REJECTED"].map((vs) => `<option value="${vs}" ${sh.verification_status === vs ? "selected" : ""}>${vs}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label>Service area</label>
                  <input type="text" name="zone" value="${esc(ZONE_LABELS[sh.zone] || sh.zone || "")}" placeholder="e.g. Mirpur, Uttara" />
                </div>
                <div class="field" style="display:flex;gap:14px;align-items:center;padding-top:24px;">
                  <label style="display:inline-flex;gap:6px;align-items:center;"><input type="checkbox" name="supports_car" ${sh.supports_car ? "checked" : ""}/> Cars</label>
                  <label style="display:inline-flex;gap:6px;align-items:center;"><input type="checkbox" name="supports_bike" ${sh.supports_bike ? "checked" : ""}/> Bikes</label>
                  <label style="display:inline-flex;gap:6px;align-items:center;color:var(--sos);"><input type="checkbox" name="is_suspended" ${sh.is_suspended ? "checked" : ""}/> Suspend</label>
                </div>
              </div>

              <div style="margin-bottom:12px;">
                <div class="field-label">Service Categories Offered (Foodpanda Marketplace Filter):</div>
                <div style="display:flex;flex-wrap:wrap;gap:12px;margin-bottom:10px;">
                  <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;background:var(--sos-soft);color:var(--sos);padding:5px 10px;border-radius:6px;font-weight:600;">
                    <input type="checkbox" name="supports_sos" ${sh.supports_sos !== 0 && sh.supports_sos !== false ? "checked" : ""} /> SOS Roadside
                  </label>
                  <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;background:var(--mech-copper-soft);color:var(--mech-copper);padding:5px 10px;border-radius:6px;font-weight:600;">
                    <input type="checkbox" name="supports_home" ${sh.supports_home !== 0 && sh.supports_home !== false ? "checked" : ""} /> In-Home Service
                  </label>
                  <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;background:var(--teal-soft);color:var(--teal);padding:5px 10px;border-radius:6px;font-weight:600;">
                    <input type="checkbox" name="supports_in_workshop" ${sh.supports_in_workshop !== 0 && sh.supports_in_workshop !== false ? "checked" : ""} /> In-Workshop Bay
                  </label>
                </div>
                <div class="field-label">Declared repair capabilities (used for problem search &amp; filtering):</div>
                <div style="display:flex;flex-wrap:wrap;gap:10px;">
                  ${caps.map((c) => `
                    <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;background:var(--surface-muted);padding:4px 10px;border-radius:6px;">
                      <input type="checkbox" class="shop-cap-chk" value="${esc(c)}" ${shCaps.includes(c) ? "checked" : ""} />
                      <span>${esc(c.replace(/_/g, " "))}</span>
                    </label>
                  `).join("")}
                </div>
              </div>

              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px;">
                <button type="submit" class="btn btn-secondary btn-sm">Save workshop permissions &amp; capabilities</button>
                <button type="button" class="btn ${sh.allow_custom_pricing ? "btn-primary" : "btn-outline"} btn-sm adm-toggle-cp-btn" data-id="${sh.id}" data-cur="${sh.allow_custom_pricing ? "1" : "0"}">
                  ${sh.allow_custom_pricing ? `${window.MECH_UI.icon("check", 13)} Custom Problem Pricing: Allowed (Click to Lock)` : "Allow Custom Problem Pricing"}
                </button>
                ${sh.license_photo_path ? `<a href="${esc(sh.license_photo_path)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">View License / NID</a>` : ""}
              </div>
            </form>
          `;
        }).join("")}
      </div>
    `;

    document.getElementById("admAddShopForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      const subBtn = f.querySelector("button[type='submit']");
      if (subBtn) subBtn.disabled = true;
      try {
        const res = await api("/api/shops", {
          method: "POST",
          body: JSON.stringify({
            shop_name: f.elements.shop_name.value.trim(),
            owner_name: f.elements.owner_name.value.trim(),
            phone: f.elements.phone.value.trim(),
            zone: f.elements.zone.value,
            username: f.elements.username.value.trim(),
            password: f.elements.password.value.trim(),
            address: f.elements.address.value.trim(),
            supports_sos: f.elements.supports_sos.checked,
            supports_home: f.elements.supports_home.checked,
            supports_in_workshop: f.elements.supports_in_workshop.checked,
          }),
        });
        if (res.shop) state.shops.push(res.shop);
        recomputeAdminStats();
        showToast("Partner workshop created.");
        renderSidebar();
        renderMain();
        syncAdminQuietly();
      } catch (err) {
        showToast(err.message);
        if (subBtn) subBtn.disabled = false;
      }
    };

    main.querySelectorAll(".adm-shop-update-form").forEach((f) => {
      f.onsubmit = async (e) => {
        e.preventDefault();
        const chosenCaps = Array.from(f.querySelectorAll(".shop-cap-chk:checked")).map((c) => c.value);
        try {
          const res = await api(`/api/admin/shops/${f.dataset.id}/verify`, {
            method: "PATCH",
            body: JSON.stringify({
              verification_status: f.elements.verification_status.value,
              zone: f.elements.zone.value,
              supports_car: f.elements.supports_car.checked,
              supports_bike: f.elements.supports_bike.checked,
              supports_sos: f.elements.supports_sos.checked,
              supports_home: f.elements.supports_home.checked,
              supports_in_workshop: f.elements.supports_in_workshop.checked,
              is_suspended: f.elements.is_suspended.checked,
              capabilities: chosenCaps,
            }),
          });
          if (res.shop) upsertInArray(state.shops, res.shop, "id");
          recomputeAdminStats();
          showToast("Workshop permissions & capabilities updated.");
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".adm-toggle-cp-btn").forEach((btn) => {
      btn.onclick = async () => {
        const nextVal = btn.dataset.cur !== "1";
        try {
          const res = await api(`/api/admin/shops/${btn.dataset.id}/pricing-permission`, {
            method: "PATCH",
            body: JSON.stringify({ allow_custom_pricing: nextVal }),
          });
          if (res.shop) upsertInArray(state.shops, res.shop, "id");
          showToast(nextVal ? "Custom Problem Pricing granted to workshop." : "Custom Problem Pricing locked.");
          renderWorkshops(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 5. Customers & Users (Strictly 3 Roles: customer, workshop, admin) ───
  function renderCustomers(main) {
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Accounts &amp; customers (${state.users.length})</h1>
          <p class="portal-page-sub">Manage Customer, Workshop, and Admin accounts (no separate technician role).</p>
        </div>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>ID &amp; Username</th><th>Name &amp; Contact</th><th>Role</th><th>Membership</th><th>Actions</th></tr>
          </thead>
          <tbody>
            ${state.users.map((u) => `
              <tr>
                <td class="mono">#${u.id} · ${esc(u.username)}</td>
                <td>${esc(u.name)}<div class="mono" style="font-size:12px;color:var(--muted);">${esc(u.phone)} ${u.email ? "· " + esc(u.email) : ""}</div></td>
                <td>
                  <select class="adm-u-role" data-uid="${u.id}">
                    ${["customer", "workshop", "admin"].map((r) => `<option value="${r}" ${u.role === r ? "selected" : ""}>${r}</option>`).join("")}
                  </select>
                </td>
                <td>
                  <select class="adm-u-plan" data-uid="${u.id}">
                    ${["free", "silver", "gold"].map((p) => `<option value="${p}" ${(u.membership_plan || "free") === p ? "selected" : ""}>${p}</option>`).join("")}
                  </select>
                </td>
                <td style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-secondary btn-sm adm-save-user" data-uid="${u.id}" data-susp="${u.is_suspended ? "1" : "0"}">Save</button>
                  ${u.phone ? `<button type="button" class="btn btn-whatsapp btn-sm adm-reset-code-btn" data-uid="${u.id}">1-Time Reset Code</button>` : ""}
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    main.querySelectorAll(".adm-save-user").forEach((btn) => {
      btn.onclick = async () => {
        const uid = btn.dataset.uid;
        const role = main.querySelector(`.adm-u-role[data-uid="${uid}"]`).value;
        const plan = main.querySelector(`.adm-u-plan[data-uid="${uid}"]`).value;
        try {
          const res = await api(`/api/admin/users/${uid}/role`, {
            method: "PATCH",
            body: JSON.stringify({ role, membership_plan: plan }),
          });
          if (res.user) upsertInArray(state.users, res.user, "id");
          recomputeAdminStats();
          showToast("User account updated.");
          renderSidebar();
          renderMain();
          if (role === "workshop") syncAdminQuietly();
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 6. Dynamic Services & Problems Catalogue (With Image Upload!) ────────
  function renderCatalog(main) {
    const caps = state.allCapabilities || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Services &amp; vehicle problems (${state.catalog.length})</h1>
          <p class="portal-page-sub">Add or edit Car and Motorcycle problems, Bangla titles, estimated prices, images, display order, and active status.</p>
        </div>
      </div>

      <div class="card" style="margin-bottom:14px;background:#fcfbf9;">
        <h3 class="card-title" style="margin-bottom:8px;">Quick Add Issue + Base Cost (e.g. Wiring — ৳500)</h3>
        <form id="admQuickIssueForm" style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;">
          <div class="field" style="margin:0;"><label>Vehicle</label><select name="vehicle"><option value="car">Car</option><option value="bike">Bike</option></select></div>
          <div class="field" style="margin:0;flex:1;min-width:180px;"><label>Problem / Issue Name</label><input type="text" name="title" placeholder="e.g. Wiring" required /></div>
          <div class="field" style="margin:0;width:130px;"><label>Base Cost (৳)</label><input type="number" name="price" min="0" value="500" required /></div>
          <button type="submit" class="btn btn-primary btn-sm">Quick Add Issue</button>
        </form>
      </div>

      <div class="card" style="margin-bottom:20px;">
        <h3 class="card-title" style="margin-bottom:12px;">Add / upsert vehicle problem</h3>
        <form id="admAddCatalogForm">
          <div class="form-grid-3">
            <div class="field">
              <label>Vehicle type</label>
              <select name="vehicle">
                <option value="car">Car</option>
                <option value="bike">Motorcycle</option>
              </select>
            </div>
            <div class="field"><label>Problem title (English)</label><input type="text" name="title" required placeholder="e.g. Alternator Belt Replacement" /></div>
            <div class="field"><label>Problem title (Bangla)</label><input type="text" name="title_bn" placeholder="বাংলা নাম" /></div>
          </div>
          <div class="form-grid-3">
            <div class="field"><label>Estimated price (BDT)</label><input type="number" name="price" min="0" value="500" required /></div>
            <div class="field">
              <label>Required workshop capability</label>
              <select name="required_capability">
                ${caps.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}
              </select>
            </div>
            <div class="field"><label>Display order</label><input type="number" name="display_order" min="0" value="100" /></div>
          </div>
          <div class="form-grid-2">
            <div class="field"><label>Description (English)</label><input type="text" name="description" required placeholder="Included inspection & repair scope" /></div>
            <div class="field"><label>Service image (optional PNG/JPG/WEBP)</label><input type="file" name="image_file" accept="image/png,image/jpeg,image/webp" /></div>
          </div>
          <button type="submit" class="btn btn-primary">Save catalog item</button>
        </form>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Order</th>
              <th>Vehicle</th>
              <th>Problem (EN / BN)</th>
              <th>Capability</th>
              <th class="num-col">Est. Price ৳</th>
              <th>Active</th>
              <th>Image &amp; Save</th>
            </tr>
          </thead>
          <tbody>
            ${state.catalog.map((s) => `
              <tr data-cid="${esc(s.id)}">
                <td><input type="number" class="cat-ord" value="${Number(s.display_order || 100)}" style="width:74px;" /></td>
                <td><span class="badge ${s.vehicle === "car" ? "badge-steel" : "badge-copper"}">${esc(s.vehicle)}</span></td>
                <td>
                  <input type="text" class="cat-title" value="${esc(s.title)}" style="margin-bottom:4px;" />
                  <div class="bn-text" style="font-size:12px;color:var(--muted);">${esc(s.title_bn)}</div>
                </td>
                <td>
                  <select class="cat-cap">
                    ${caps.map((c) => `<option value="${esc(c)}" ${s.required_capability === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
                  </select>
                </td>
                <td class="num-col"><input type="number" class="cat-price" min="0" value="${Number(s.price)}" style="width:100px;text-align:right;" /></td>
                <td><input type="checkbox" class="cat-active" ${s.is_active ? "checked" : ""} /></td>
                <td>
                  <div style="display:flex;gap:6px;align-items:center;">
                    <input type="file" class="cat-img" accept="image/png,image/jpeg,image/webp" style="max-width:140px;font-size:11px;padding:4px;" />
                    <button type="button" class="btn btn-secondary btn-sm adm-save-cat-row" data-cid="${esc(s.id)}">Update</button>
                  </div>
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById("admQuickIssueForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await api("/api/admin/catalog", {
          method: "POST",
          body: JSON.stringify({ vehicle: fd.get("vehicle"), title: fd.get("title").trim(), price: Number(fd.get("price") || 0), description: `${fd.get("title").trim()} service`, is_active: true }),
        });
        if (res.service) upsertInArray(state.catalog, res.service, "id");
        showToast("Quick issue added to catalogue!");
        renderSidebar();
        renderCatalog(main);
      } catch (err) { showToast(err.message); }
    });

    document.getElementById("admAddCatalogForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      let imageData = "";
      if (f.elements.image_file.files[0]) {
        try {
          imageData = await readFileAsDataUrl(f.elements.image_file.files[0]);
        } catch (err) {
          return showToast(err.message);
        }
      }
      try {
        const res = await api("/api/admin/catalog", {
          method: "POST",
          body: JSON.stringify({
            vehicle: f.elements.vehicle.value,
            title: f.elements.title.value.trim(),
            title_bn: f.elements.title_bn.value.trim(),
            price: Number(f.elements.price.value || 0),
            required_capability: f.elements.required_capability.value,
            display_order: Number(f.elements.display_order.value || 100),
            description: f.elements.description.value.trim(),
            image_data: imageData,
          }),
        });
        if (res.service) upsertInArray(state.catalog, res.service, "id");
        showToast("Catalog problem saved.");
        renderSidebar();
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    };

    main.querySelectorAll(".adm-save-cat-row").forEach((btn) => {
      btn.onclick = async () => {
        const cid = btn.dataset.cid;
        const tr = main.querySelector(`tr[data-cid="${cid}"]`);
        let imgData = "";
        const fileInp = tr.querySelector(".cat-img");
        if (fileInp && fileInp.files[0]) {
          try {
            imgData = await readFileAsDataUrl(fileInp.files[0]);
          } catch (err) {
            return showToast(err.message);
          }
        }
        try {
          const res = await api(`/api/admin/catalog/${encodeURIComponent(cid)}`, {
            method: "PATCH",
            body: JSON.stringify({
              display_order: Number(tr.querySelector(".cat-ord").value || 100),
              title: tr.querySelector(".cat-title").value.trim(),
              required_capability: tr.querySelector(".cat-cap").value,
              price: Number(tr.querySelector(".cat-price").value || 0),
              is_active: tr.querySelector(".cat-active").checked,
              image_data: imgData,
            }),
          });
          if (res.service) upsertInArray(state.catalog, res.service, "id");
          showToast(`Updated ${cid}.`);
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 7. Diagnosis Pricing Configuration ───────────────────────────────────
  function renderDiagnosisPricing(main) {
    const cfg = state.diagnosisConfig || {};
    const zAdj = cfg.zone_adjustments || {};

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Preliminary diagnosis pricing &amp; scope</h1>
          <p class="portal-page-sub">Configure Visit Fee, Preliminary Inspection Fee, Included Minutes, and Inspection Scope by vehicle, mode, and zone.</p>
        </div>
      </div>

      <form id="admDiagPricingForm">
        ${["car", "bike"].map((veh) => `
          <div class="card" style="margin-bottom:20px;">
            <h3 class="card-title" style="margin-bottom:14px;">${veh === "car" ? "Car / SUV" : "Motorcycle / Scooter"} diagnosis rates</h3>
            <div class="grid-3">
              ${["roadside", "home", "in_workshop"].map((mode) => {
                const blk = ((cfg[veh] || {})[mode]) || {};
                return `
                  <div class="card-muted">
                    <strong style="display:block;margin-bottom:10px;">${esc(mode.toUpperCase())}</strong>
                    <div class="field">
                      <label>Visit fee ৳ ${mode === "in_workshop" ? "(Fixed 0)" : ""}</label>
                      <input type="number" min="0" data-dp="${veh}.${mode}.visit_fee" value="${mode === "in_workshop" ? 0 : Number(blk.visit_fee || 0)}" ${mode === "in_workshop" ? "disabled" : ""} />
                    </div>
                    <div class="field">
                      <label>Preliminary diagnosis fee ৳</label>
                      <input type="number" min="0" data-dp="${veh}.${mode}.diagnosis_fee" value="${Number(blk.diagnosis_fee || 0)}" />
                    </div>
                    <div class="field">
                      <label>Included inspection minutes</label>
                      <input type="number" min="10" max="240" data-dp="${veh}.${mode}.included_minutes" value="${Number(blk.included_minutes || 30)}" />
                    </div>
                    <div class="field" style="margin-bottom:0;">
                      <label>Inspection scope</label>
                      <textarea data-dp="${veh}.${mode}.inspection_scope" style="min-height:68px;">${esc(blk.inspection_scope || "")}</textarea>
                    </div>
                  </div>
                `;
              }).join("")}
            </div>
          </div>
        `).join("")}

        <div class="card" style="margin-bottom:20px;">
          <h3 class="card-title" style="margin-bottom:12px;">Zone visit adjustments (BDT)</h3>
          <div class="grid-4">
            ${Object.entries(ZONE_LABELS).map(([zk, zlbl]) => `
              <div class="field" style="margin-bottom:0;">
                <label>${esc(zlbl)}</label>
                <input type="number" min="0" data-zadj="${zk}" value="${Number(zAdj[zk] || 0)}" />
              </div>
            `).join("")}
          </div>
        </div>

        <button type="submit" class="btn btn-primary btn-lg">Save diagnosis pricing configuration</button>
      </form>
    `;

    document.getElementById("admDiagPricingForm").onsubmit = async (e) => {
      e.preventDefault();
      const payload = { car: { roadside: {}, home: {}, in_workshop: {} }, bike: { roadside: {}, home: {}, in_workshop: {} }, zone_adjustments: {} };
      main.querySelectorAll("[data-dp]").forEach((el) => {
        const [v, m, k] = el.dataset.dp.split(".");
        payload[v][m][k] = k === "inspection_scope" ? el.value.trim() : Number(el.value || 0);
      });
      main.querySelectorAll("[data-zadj]").forEach((el) => {
        payload.zone_adjustments[el.dataset.zadj] = Number(el.value || 0);
      });
      try {
        const res = await api("/api/admin/settings/diagnosis-pricing", { method: "PATCH", body: JSON.stringify(payload) });
        if (res.diagnosis_config) state.diagnosisConfig = res.diagnosis_config;
        showToast("Diagnosis pricing & scopes saved.");
        renderDiagnosisPricing(main);
      } catch (err) {
        showToast(err.message);
      }
    };
  }

  // ── 8. Quotations & Audited Billing Correction ───────────────────────────
  function renderQuotations(main) {
    const allQuotes = [];
    state.bookings.forEach((b) => {
      (b.quotation_versions || []).forEach((qv) => allQuotes.push({ b, qv }));
    });
    allQuotes.sort((x, y) => (y.qv.id || 0) - (x.qv.id || 0));

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Quotations &amp; billing audit</h1>
          <p class="portal-page-sub">Inspect every versioned workshop proposal and apply audited Admin billing corrections when resolving disputes.</p>
        </div>
      </div>

      <div class="card" style="margin-bottom:20px;">
        <h3 class="card-title" style="margin-bottom:12px;">Audited Admin bill correction</h3>
        <form id="admBillCorrForm">
          <div class="form-grid-3">
            <div class="field">
              <label>Booking code</label>
              <select name="code" required>
                ${state.bookings.length === 0 ? `<option value="">No bookings available</option>` : state.bookings.map((b) => `<option value="${esc(b.booking_code)}">${esc(b.booking_code)} (Approved: ${bdt(b.approved_total)})</option>`).join("")}
              </select>
            </div>
            <div class="field"><label>Parts cost ৳</label><input type="number" name="parts_cost" min="0" value="0" required /></div>
            <div class="field"><label>Labour cost ৳</label><input type="number" name="labor_cost" min="0" value="0" required /></div>
          </div>
          <div class="form-grid-3">
            <div class="field"><label>Additional visit fee ৳</label><input type="number" name="additional_visit_fee" min="0" value="0" /></div>
            <div class="field"><label>Platform commission ৳</label><input type="number" name="platform_commission" min="0" value="0" /></div>
            <div class="field"><label>Mandatory audit reason</label><input type="text" name="reason" placeholder="Reason for Admin adjustment" required /></div>
          </div>
          <button type="submit" class="btn btn-primary">Apply audited correction</button>
        </form>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Booking &amp; Version</th><th>Created By</th><th>Line Items &amp; Reason</th><th>Status</th><th class="num-col">Proposed Total</th></tr>
          </thead>
          <tbody>
            ${allQuotes.map(({ b, qv }) => `
              <tr>
                <td class="mono"><strong>${esc(b.booking_code)}</strong> · V${qv.version_num}</td>
                <td>${esc(qv.created_by_name)} (${esc(qv.created_by_role)})</td>
                <td>
                  <div>${esc(qv.reason)}</div>
                  <div style="font-size:12px;color:var(--muted);">${(qv.items || []).map((i) => `${esc(i.description)}: ${bdt(i.amount)}`).join(" | ")}</div>
                </td>
                <td>${statusBadge(qv.status)}</td>
                <td class="num-col">${bdt(qv.new_total)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    const corrForm = document.getElementById("admBillCorrForm");
    if (corrForm) {
      corrForm.onsubmit = async (e) => {
        e.preventDefault();
        const code = corrForm.elements.code.value.trim();
        if (!code) return showToast("No booking selected for billing correction.");
        try {
          const res = await api(`/api/admin/bookings/${encodeURIComponent(code)}/bill-correction`, {
            method: "POST",
            body: JSON.stringify({
              parts_cost: Number(corrForm.elements.parts_cost.value || 0),
              labor_cost: Number(corrForm.elements.labor_cost.value || 0),
              additional_visit_fee: Number(corrForm.elements.additional_visit_fee.value || 0),
              platform_commission: Number(corrForm.elements.platform_commission.value || 0),
              reason: corrForm.elements.reason.value.trim(),
            }),
          });
          if (res.booking) upsertInArray(state.bookings, res.booking, "booking_code");
          recomputeAdminStats();
          showToast("Audited billing correction applied.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    }
  }

  // ── 9. Payments & Refunds ────────────────────────────────────────────────
  function renderPayments(main) {
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Payments &amp; verification (${state.payments.length})</h1>
          <p class="portal-page-sub">Verify bKash, Nagad, and Cash payments to transition Repair Completed bookings to Completed.</p>
        </div>
      </div>

      <div class="table-wrap" style="margin-bottom:24px;">
        <table class="data-table">
          <thead>
            <tr><th>ID &amp; Invoice</th><th>Booking &amp; Customer</th><th>Method &amp; TX Ref</th><th class="num-col">Amount</th><th>Status</th><th>Action</th></tr>
          </thead>
          <tbody>
            ${state.payments.length === 0 ? `<tr><td colspan="6">No payment submissions yet.</td></tr>` : state.payments.map((p) => `
              <tr>
                <td class="mono">#${p.id} · ${esc(p.invoice_number)}</td>
                <td><strong class="mono">${esc(p.booking_code)}</strong> · ${esc(p.customer_name)}</td>
                <td>${esc(p.payment_method)} · <span class="mono">${esc(p.transaction_ref)}</span></td>
                <td class="num-col"><strong>${bdt(p.amount)}</strong></td>
                <td>${statusBadge(p.status)}</td>
                <td>
                  ${p.status === "PAYMENT_VERIFICATION_PENDING" ? `
                    <div style="display:flex;gap:6px;">
                      <button type="button" class="btn btn-success btn-sm adm-pay-act" data-id="${p.id}" data-st="PAID">Verify PAID</button>
                      <button type="button" class="btn btn-danger btn-sm adm-pay-act" data-id="${p.id}" data-st="REJECTED">Reject</button>
                    </div>
                  ` : `<span style="font-size:12px;color:var(--muted);">${esc((p.verified_at || "").slice(0, 10))}</span>`}
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    main.querySelectorAll(".adm-pay-act").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        try {
          const res = await api(`/api/admin/payments/${btn.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ status: btn.dataset.st, verification_note: `Marked ${btn.dataset.st} by Admin` }),
          });
          if (res.payment) upsertInArray(state.payments, res.payment, "id");
          recomputeAdminStats();
          showToast(`Payment #${btn.dataset.id} marked ${btn.dataset.st}.`);
          renderSidebar();
          renderMain();
          syncAdminQuietly();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        }
      };
    });
  }

  // ── 10. Workshop Settlements ─────────────────────────────────────────────
  function renderSettlements(main) {
    const ledger = state.commissionLedger || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Workshop commission policy &amp; settlements</h1>
          <p class="portal-page-sub">Configure MECH commission rate &amp; calculation base (snapshotted per booking so historical agreements never change). Active customer repairs are never blocked by commission balances.</p>
        </div>
      </div>

      ${(() => {
        const cfg = state.commissionConfig || { default_rate_pct: 0, calculation_base: "labor_and_parts", settlement_cycle: "weekly", configured: false };
        return `
          <form id="admCommPolicyForm" class="card" style="margin-bottom:20px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
              <h3 class="card-title" style="margin:0;">Platform Commission Configuration</h3>
              <span class="badge ${cfg.configured ? "badge-green" : "badge-amber"}">${cfg.configured ? "Configured" : "Not Yet Finalised (0% Default)"}</span>
            </div>
            <div class="form-grid-3">
              <div class="field">
                <label>Default Commission Rate (%)</label>
                <input type="number" step="0.5" min="0" max="50" name="default_rate_pct" value="${cfg.default_rate_pct ?? 0}" required />
              </div>
              <div class="field">
                <label>Calculation Base</label>
                <select name="calculation_base">
                  <option value="labor_only" ${cfg.calculation_base === "labor_only" ? "selected" : ""}>Labour Only</option>
                  <option value="parts_only" ${cfg.calculation_base === "parts_only" ? "selected" : ""}>Parts Only</option>
                  <option value="labor_and_parts" ${cfg.calculation_base === "labor_and_parts" ? "selected" : ""}>Labour + Parts</option>
                  <option value="gross_total" ${cfg.calculation_base === "gross_total" ? "selected" : ""}>Gross Total</option>
                </select>
              </div>
              <div class="field">
                <label>Settlement Cycle</label>
                <select name="settlement_cycle">
                  <option value="weekly" ${cfg.settlement_cycle === "weekly" ? "selected" : ""}>Weekly</option>
                  <option value="biweekly" ${cfg.settlement_cycle === "biweekly" ? "selected" : ""}>Bi-Weekly</option>
                  <option value="monthly" ${cfg.settlement_cycle === "monthly" ? "selected" : ""}>Monthly</option>
                </select>
              </div>
            </div>
            <button type="submit" class="btn btn-primary btn-sm">Save Commission Policy</button>
          </form>
        `;
      })()}

      <h3 class="card-title" style="margin-bottom:10px;">Workshop Commission Ledger (${ledger.length} Workshops)</h3>
      <div class="table-wrap" style="margin-bottom:24px;">
        <table class="data-table">
          <thead>
            <tr>
              <th>Workshop &amp; Area</th>
              <th class="num-col">Paid Jobs</th>
              <th class="num-col">Gross Paid</th>
              <th class="num-col">Rate %</th>
              <th class="num-col">Comm. Owed</th>
              <th class="num-col">Paid to MECH</th>
              <th class="num-col">Balance Due</th>
              <th>Controls</th>
            </tr>
          </thead>
          <tbody>
            ${ledger.map((l) => {
              const waRem = buildWaHref(
                l.phone,
                `Assalamu Alaikum ${l.owner_name} (${l.shop_name})! MECH Commission Reminder: Total paid jobs: ${l.paid_jobs_count}, Commission Balance Due: ৳${l.balance_due}. Please settle via bKash/Bank to keep receiving priority bookings.`
              );
              return `
              <tr>
                <td>
                  <strong>${esc(l.shop_name)}</strong>
                  ${l.commission_paused ? `<span class="badge badge-red" style="margin-left:6px;">PAUSED</span>` : `<span class="badge badge-green" style="margin-left:6px;">ACTIVE</span>`}
                  <div class="mono" style="font-size:12px;color:var(--muted);">${esc(l.phone)} · ${esc(l.zone)}</div>
                </td>
                <td class="num-col mono">${l.paid_jobs_count}</td>
                <td class="num-col mono">${bdt(l.gross_paid)}</td>
                <td class="num-col mono">${l.commission_rate_pct}% <div style="font-size:11px;color:var(--muted);">${esc((l.commission_base || "labor_and_parts").replace(/_/g, " "))}</div></td>
                <td class="num-col mono">${bdt(l.commission_owed)}</td>
                <td class="num-col mono">${bdt(l.commission_paid)}</td>
                <td class="num-col mono" style="font-weight:600;color:${l.balance_due > 0 ? "var(--danger)" : "var(--ink)"};">${bdt(l.balance_due)}</td>
                <td style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-primary btn-sm adm-rec-comm-btn" data-sid="${l.shop_id}" data-due="${l.balance_due}">Record Payment</button>
                  <button type="button" class="btn btn-outline btn-sm adm-set-rate-btn" data-sid="${l.shop_id}" data-rate="${l.commission_rate_override ?? ""}">Override %</button>
                  <button type="button" class="btn btn-secondary btn-sm adm-toggle-pause-btn" data-sid="${l.shop_id}" data-paused="${l.commission_paused ? "1" : "0"}">${l.commission_paused ? "Resume New" : "Pause New"}</button>
                  ${waRem ? `<a href="${esc(waRem)}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-sm">Remind</a>` : ""}
                </td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>

      <h3 class="card-title" style="margin-bottom:10px;">Per-Booking Settlement Records (${state.settlements.length})</h3>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Booking</th><th>Workshop &amp; Payout Account</th><th class="num-col">Gross</th><th class="num-col">Commission</th><th class="num-col">Net Payout</th><th>Status &amp; Action</th></tr>
          </thead>
          <tbody>
            ${state.settlements.length === 0 ? `<tr><td colspan="6">Verified payments automatically generate settlement rows here.</td></tr>` : state.settlements.map((s) => `
              <tr>
                <td class="mono">${esc(s.booking_code)}</td>
                <td>${esc(s.shop_name)}<div style="font-size:12px;color:var(--muted);">${esc(s.payout_account)}</div></td>
                <td class="num-col">${bdt(s.gross_amount)}</td>
                <td class="num-col">${bdt(s.platform_commission)}</td>
                <td class="num-col"><strong>${bdt(s.net_shop_payout)}</strong></td>
                <td>
                  ${s.status === "PENDING" ? `
                    <button type="button" class="btn btn-primary btn-sm adm-settle-btn" data-id="${s.id}">Mark Settled</button>
                  ` : `${statusBadge(s.status)} <span class="mono" style="font-size:11.5px;">${esc(s.payout_reference || "")}</span>`}
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById("admCommPolicyForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await api("/api/admin/settings/commission", {
          method: "PATCH",
          body: JSON.stringify({
            default_rate_pct: Number(fd.get("default_rate_pct")),
            calculation_base: fd.get("calculation_base"),
            settlement_cycle: fd.get("settlement_cycle"),
          }),
        });
        if (res.commission_config) state.commissionConfig = res.commission_config;
        showToast("Commission policy saved for new bookings.");
        renderMain();
        syncAdminQuietly();
      } catch (err) {
        showToast(err.message);
      }
    });

    main.querySelectorAll(".adm-set-rate-btn").forEach((btn) => {
      btn.onclick = async () => {
        const val = window.prompt("Custom commission % for this workshop (0-50, leave blank to inherit platform default):", btn.dataset.rate || "");
        if (val === null) return;
        try {
          const res = await api(`/api/admin/workshops/${btn.dataset.sid}/commission`, {
            method: "PATCH",
            body: JSON.stringify({ commission_rate_override: val.trim() === "" ? null : Number(val.trim()) }),
          });
          const row = (state.commissionLedger || []).find((x) => String(x.shop_id) === String(btn.dataset.sid));
          if (row && res.shop) {
            row.commission_rate_override = res.shop.commission_rate_override;
            row.commission_rate_pct = res.shop.commission_rate_override != null ? res.shop.commission_rate_override : (state.commissionConfig?.default_rate_pct || 0);
          }
          showToast("Workshop commission rate updated.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".adm-rec-comm-btn").forEach((btn) => {
      btn.onclick = async () => {
        const amtStr = window.prompt("Enter commission amount received from workshop (BDT):", btn.dataset.due || "500");
        if (!amtStr) return;
        const ref = window.prompt("Enter bKash / Cash / Bank reference:", "COMM-" + Date.now().toString().slice(-5)) || "";
        try {
          const res = await api(`/api/admin/workshops/${btn.dataset.sid}/commission-payment`, {
            method: "POST",
            body: JSON.stringify({ amount: Number(amtStr), payment_method: "bKash", reference: ref }),
          });
          const row = (state.commissionLedger || []).find((x) => String(x.shop_id) === String(btn.dataset.sid));
          if (row && res.payment) {
            row.commission_paid = Number(row.commission_paid || 0) + Number(res.payment.amount || 0);
            row.balance_due = Math.max(0, Number(row.commission_owed || 0) - row.commission_paid);
          }
          showToast("Workshop commission payment recorded.");
          renderMain();
          syncAdminQuietly();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".adm-toggle-pause-btn").forEach((btn) => {
      btn.onclick = async () => {
        const nextPaused = btn.dataset.paused !== "1";
        try {
          await api(`/api/admin/workshops/${btn.dataset.sid}/commission`, {
            method: "PATCH",
            body: JSON.stringify({ commission_paused: nextPaused }),
          });
          const row = (state.commissionLedger || []).find((x) => String(x.shop_id) === String(btn.dataset.sid));
          if (row) row.commission_paused = nextPaused;
          showToast(nextPaused ? "Workshop paused from accepting new jobs." : "Workshop resumed for new jobs.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".adm-settle-btn").forEach((btn) => {
      btn.onclick = async () => {
        const ref = window.prompt("Enter bKash / Bank payout reference:", "PAYOUT-" + Date.now().toString().slice(-5));
        if (ref === null) return;
        try {
          const res = await api(`/api/admin/settlements/${btn.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ status: "SETTLED", payout_reference: ref }),
          });
          if (res.settlement) upsertInArray(state.settlements, res.settlement, "id");
          recomputeAdminStats();
          showToast("Workshop settlement marked SETTLED.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 11. Complaints & Warranty Claims ─────────────────────────────────────
  function renderComplaints(main) {
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Complaints, disputes &amp; warranty claims</h1>
          <p class="portal-page-sub">Resolve customer tickets and review workmanship warranty claims.</p>
        </div>
      </div>

      <h3 class="card-title" style="margin-bottom:12px;">Customer complaints (${state.complaints.length})</h3>
      <div style="display:flex;flex-direction:column;gap:12px;margin-bottom:28px;">
        ${state.complaints.length === 0 ? `<div class="card"><p class="card-sub">No complaints filed.</p></div>` : state.complaints.map((c) => `
          <div class="card">
            <div class="card-header">
              <div>
                <strong class="mono">${esc(c.booking_code)}</strong> · ${esc(c.category)} · ${esc(c.customer_name)} (${esc(c.customer_phone)})
                <p style="margin:6px 0 0;">${esc(c.description)}</p>
              </div>
              ${statusBadge(c.status)}
            </div>
            <form class="adm-comp-resolve" data-id="${c.id}" style="display:flex;gap:8px;flex-wrap:wrap;">
              <input type="text" name="res" value="${esc(c.admin_resolution || "")}" placeholder="Enter Admin resolution note..." style="flex:1;" required />
              <button type="submit" class="btn btn-primary btn-sm">Mark Resolved</button>
            </form>
          </div>
        `).join("")}
      </div>

      <h3 class="card-title" style="margin-bottom:12px;">Warranty claims (${state.warrantyClaims.length})</h3>
      <div style="display:flex;flex-direction:column;gap:12px;">
        ${state.warrantyClaims.length === 0 ? `<div class="card"><p class="card-sub">No warranty claims filed.</p></div>` : state.warrantyClaims.map((w) => `
          <div class="card">
            <div class="card-header">
              <div>
                <strong class="mono">${esc(w.booking_code)}</strong> · Expires: ${esc(w.warranty_expires_at)}
                <p style="margin:6px 0 0;">${esc(w.issue_description)}</p>
              </div>
              ${statusBadge(w.status)}
            </div>
            <form class="adm-wc-resolve" data-id="${w.id}" style="display:flex;gap:8px;flex-wrap:wrap;">
              <select name="status"><option value="APPROVED">Approve Re-Inspection</option><option value="REJECTED">Reject</option></select>
              <input type="text" name="note" value="${esc(w.admin_note || "")}" placeholder="Admin note" style="flex:1;" />
              <button type="submit" class="btn btn-secondary btn-sm">Update claim</button>
            </form>
          </div>
        `).join("")}
      </div>
    `;

    main.querySelectorAll(".adm-comp-resolve").forEach((f) => {
      f.onsubmit = async (e) => {
        e.preventDefault();
        try {
          const res = await api(`/api/admin/complaints/${f.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ status: "RESOLVED", admin_resolution: f.elements.res.value.trim() }),
          });
          if (res.complaint) upsertInArray(state.complaints, res.complaint, "id");
          recomputeAdminStats();
          showToast("Complaint resolved.");
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".adm-wc-resolve").forEach((f) => {
      f.onsubmit = async (e) => {
        e.preventDefault();
        try {
          const res = await api(`/api/admin/warranty-claims/${f.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ status: f.elements.status.value, admin_note: f.elements.note.value.trim() }),
          });
          if (res.claim) upsertInArray(state.warrantyClaims, res.claim, "id");
          recomputeAdminStats();
          showToast("Warranty claim updated.");
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 12. Memberships ──────────────────────────────────────────────────────
  function renderMemberships(main) {
    const subs = state.membershipSubs || [];
    const plans = state.membershipPlans || {};
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Membership subscriptions &amp; plan rules</h1>
          <p class="portal-page-sub">Verify Silver &amp; Gold membership TX IDs and adjust monthly perks.</p>
        </div>
      </div>

      <div class="table-wrap" style="margin-bottom:24px;">
        <table class="data-table">
          <thead>
            <tr><th>Customer</th><th>Plan &amp; Amount</th><th>Method &amp; TX</th><th>Status</th><th>Action</th></tr>
          </thead>
          <tbody>
            ${subs.length === 0 ? `<tr><td colspan="5">No subscription requests yet.</td></tr>` : subs.map((ms) => `
              <tr>
                <td>${esc(ms.customer_name)}<div class="mono" style="font-size:12px;color:var(--muted);">${esc(ms.customer_phone)}</div></td>
                <td><strong>${esc(ms.plan_id.toUpperCase())}</strong> · ${bdt(ms.amount)}</td>
                <td>${esc(ms.payment_method)} · <span class="mono">${esc(ms.transaction_ref)}</span></td>
                <td>${statusBadge(ms.status)}</td>
                <td>
                  ${ms.status === "PENDING_VERIFICATION" ? `
                    <button type="button" class="btn btn-success btn-sm adm-mem-act" data-id="${ms.id}" data-st="VERIFIED">Verify</button>
                    <button type="button" class="btn btn-danger btn-sm adm-mem-act" data-id="${ms.id}" data-st="REJECTED">Reject</button>
                  ` : esc(ms.reviewed_at || "")}
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>

      <form id="admMemPlansForm" class="card">
        <h3 class="card-title" style="margin-bottom:14px;">Configure membership plan pricing &amp; benefits</h3>
        <div class="grid-4" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;">
          ${["free", "silver", "gold", "platinum"].map((pid) => {
            const p = plans[pid] || {};
            return `
              <div class="card-muted">
                <strong style="display:block;margin-bottom:8px;">${esc(p.name || pid.toUpperCase())}</strong>
                <div class="field"><label>Monthly price ৳</label><input type="number" min="0" data-mp="${pid}.price" value="${Number(p.price || 0)}" /></div>
                <div class="field"><label>Labour discount %</label><input type="number" min="0" max="100" data-mp="${pid}.discount_pct" value="${Number(p.discount_pct || 0)}" /></div>
                <div class="field"><label>Free visits / month</label><input type="number" min="0" data-mp="${pid}.free_visits" value="${Number(p.free_visits || 0)}" /></div>
                <div class="field" style="margin-bottom:0;"><label>Warranty days</label><input type="number" min="0" data-mp="${pid}.warranty_days" value="${Number(p.warranty_days || 3)}" /></div>
              </div>
            `;
          }).join("")}
        </div>
        <button type="submit" class="btn btn-primary" style="margin-top:16px;">Save membership plans</button>
      </form>
    `;

    main.querySelectorAll(".adm-mem-act").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        try {
          const res = await api(`/api/admin/membership-subscriptions/${btn.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ status: btn.dataset.st }),
          });
          if (res.subscription) upsertInArray(state.membershipSubs, res.subscription, "id");
          showToast(`Subscription ${btn.dataset.st}.`);
          renderSidebar();
          renderMain();
          syncAdminQuietly();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        }
      };
    });

    document.getElementById("admMemPlansForm").onsubmit = async (e) => {
      e.preventDefault();
      const payload = { free: {}, silver: {}, gold: {}, platinum: {} };
      main.querySelectorAll("[data-mp]").forEach((el) => {
        const [p, k] = el.dataset.mp.split(".");
        payload[p][k] = Number(el.value || 0);
      });
      try {
        const res = await api("/api/admin/settings/membership", { method: "PATCH", body: JSON.stringify(payload) });
        if (res.membership_plans) state.membershipPlans = res.membership_plans;
        showToast("Membership plans saved.");
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    };
  }

  // ── 13. Vouchers ─────────────────────────────────────────────────────────
  function renderVouchers(main) {
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Promo vouchers (${state.vouchers.length})</h1>
          <p class="portal-page-sub">Create flat or percentage promo codes with minimum bill and per-user caps.</p>
        </div>
      </div>

      <form id="admNewVoucherForm" class="card" style="margin-bottom:20px;">
        <div class="form-grid-3">
          <div class="field"><label>Code</label><input type="text" name="code" placeholder="SAVE100" required /></div>
          <div class="field"><label>Type</label><select name="discount_type"><option value="flat">Flat BDT</option><option value="percent">Percent %</option></select></div>
          <div class="field"><label>Discount value</label><input type="number" name="discount_value" min="1" value="50" required /></div>
        </div>
        <div class="form-grid-3">
          <div class="field"><label>Minimum bill ৳</label><input type="number" name="min_bill" min="0" value="200" /></div>
          <div class="field"><label>Max discount ৳ (for %)</label><input type="number" name="max_discount" min="0" value="200" /></div>
          <div class="field"><label>Description</label><input type="text" name="description" placeholder="Promo description" /></div>
        </div>
        <button type="submit" class="btn btn-primary">Create voucher</button>
      </form>

      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Code</th><th>Discount</th><th>Min Bill</th><th>Used</th><th>Action</th></tr></thead>
          <tbody>
            ${state.vouchers.map((v) => `
              <tr>
                <td class="mono"><strong>${esc(v.code)}</strong></td>
                <td>${v.discount_type === "percent" ? `${v.discount_value}% (max ${bdt(v.max_discount)})` : bdt(v.discount_value)}</td>
                <td class="num-col">${bdt(v.min_bill)}</td>
                <td class="mono">${v.used_count}</td>
                <td><button type="button" class="btn btn-danger btn-sm adm-del-voucher" data-id="${v.id}">Delete</button></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById("admNewVoucherForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        const res = await api("/api/admin/vouchers", {
          method: "POST",
          body: JSON.stringify({
            code: f.elements.code.value.trim(),
            discount_type: f.elements.discount_type.value,
            discount_value: Number(f.elements.discount_value.value || 0),
            min_bill: Number(f.elements.min_bill.value || 0),
            max_discount: Number(f.elements.max_discount.value || 0),
            description: f.elements.description.value.trim(),
          }),
        });
        if (res.voucher) upsertInArray(state.vouchers, res.voucher, "id");
        showToast("Voucher created.");
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    };

    main.querySelectorAll(".adm-del-voucher").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/admin/vouchers/${btn.dataset.id}`, { method: "DELETE" });
          state.vouchers = (state.vouchers || []).filter((v) => String(v.id) !== String(btn.dataset.id));
          showToast("Voucher deleted.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 14. Homepage Content & Reviews Moderation ────────────────────────────
  function renderHomepageContent(main) {
    const rated = state.bookings.filter((b) => b.rating_score != null);
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Homepage announcements &amp; review moderation</h1>
          <p class="portal-page-sub">Manage top operations banners and public review visibility.</p>
        </div>
      </div>

      <form id="admNewAdForm" class="card" style="margin-bottom:20px;">
        <h3 class="card-title" style="margin-bottom:12px;">Add announcement strip</h3>
        <div class="form-grid-3">
          <div class="field"><label>Badge</label><input type="text" name="badge" value="DHAKA OPS" required /></div>
          <div class="field"><label>Headline</label><input type="text" name="title" required placeholder="Announcement text" /></div>
          <div class="field"><label>Subtitle</label><input type="text" name="subtitle" required placeholder="Details" /></div>
        </div>
        <button type="submit" class="btn btn-primary btn-sm">Publish announcement</button>
      </form>

      <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:24px;">
        ${state.ads.map((a) => `
          <div class="card-muted" style="display:flex;justify-content:space-between;align-items:center;">
            <div><strong>${esc(a.badge)}:</strong> ${esc(a.title)}</div>
            <button type="button" class="btn btn-danger btn-sm adm-del-ad" data-id="${a.id}">Delete</button>
          </div>
        `).join("")}
      </div>

      <h3 class="card-title" style="margin-bottom:12px;">Customer reviews (${rated.length})</h3>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Booking</th><th>Customer</th><th>Rating &amp; Comment</th><th>Visibility</th></tr></thead>
          <tbody>
            ${rated.length === 0 ? `<tr><td colspan="4">No rated bookings yet.</td></tr>` : rated.map((b) => `
              <tr>
                <td class="mono">${esc(b.booking_code)}</td>
                <td>${esc(b.customer_name)}</td>
                <td><strong>${b.rating_score}/5</strong> — ${esc(b.rating_comment || "")}</td>
                <td>
                  <button type="button" class="btn btn-secondary btn-sm adm-toggle-rev" data-code="${esc(b.booking_code)}" data-pub="${b.is_review_public ? "1" : "0"}">
                    ${b.is_review_public ? "Public (Hide)" : "Hidden (Show)"}
                  </button>
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById("admNewAdForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        const res = await api("/api/ads", {
          method: "POST",
          body: JSON.stringify({
            badge: f.elements.badge.value.trim(),
            title: f.elements.title.value.trim(),
            subtitle: f.elements.subtitle.value.trim(),
          }),
        });
        if (res.ad) upsertInArray(state.ads, res.ad, "id");
        showToast("Announcement published.");
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    };

    main.querySelectorAll(".adm-del-ad").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/ads/${btn.dataset.id}`, { method: "DELETE" });
          state.ads = (state.ads || []).filter((a) => String(a.id) !== String(btn.dataset.id));
          showToast("Announcement removed.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".adm-toggle-rev").forEach((btn) => {
      btn.onclick = async () => {
        const nextPub = btn.dataset.pub !== "1";
        try {
          await api(`/api/admin/reviews/${btn.dataset.code}`, {
            method: "PATCH",
            body: JSON.stringify({ is_review_public: nextPub }),
          });
          const b = state.bookings.find((x) => x.booking_code === btn.dataset.code);
          if (b) b.is_review_public = nextPub ? 1 : 0;
          showToast("Review visibility updated.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 15. Operational Reports ──────────────────────────────────────────────
  function renderReports(main) {
    const byZone = {};
    const byMode = {};
    let diagCnt = 0;
    let specCnt = 0;
    state.bookings.forEach((b) => {
      byZone[b.zone] = (byZone[b.zone] || 0) + 1;
      byMode[b.service_mode] = (byMode[b.service_mode] || 0) + 1;
      if (b.booking_type === "diagnosis") diagCnt++;
      else specCnt++;
    });

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Operational reports</h1>
          <p class="portal-page-sub">Demand breakdown across Dhaka zones, service modes, and diagnosis vs direct repair.</p>
        </div>
      </div>

      <div class="grid-3">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:12px;">Bookings by Dhaka zone</h3>
          ${Object.entries(ZONE_LABELS).map(([zk, zlbl]) => `
            <div class="ledger-row"><span>${esc(zlbl)}</span><span class="num">${byZone[zk] || 0}</span></div>
          `).join("")}
        </div>
        <div class="card">
          <h3 class="card-title" style="margin-bottom:12px;">Bookings by service mode</h3>
          <div class="ledger-row"><span>SOS / Roadside</span><span class="num">${byMode.roadside || 0}</span></div>
          <div class="ledger-row"><span>In-Home Service</span><span class="num">${byMode.home || 0}</span></div>
          <div class="ledger-row"><span>In-Workshop Bay</span><span class="num">${byMode.in_workshop || 0}</span></div>
        </div>
        <div class="card">
          <h3 class="card-title" style="margin-bottom:12px;">Booking type split</h3>
          <div class="ledger-row"><span>Specific Multi-Issue Bookings</span><span class="num">${specCnt}</span></div>
          <div class="ledger-row"><span>Preliminary Diagnosis Bookings</span><span class="num">${diagCnt}</span></div>
        </div>
      </div>
    `;
  }

  // ── 16. Platform Settings ────────────────────────────────────────────────
  function renderSettings(main) {
    const vf = state.visitFees || {};
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Platform settings &amp; visit fees</h1>
          <p class="portal-page-sub">Standard single-charge visit fees, Google OAuth configuration, and full SQLite + Uploads backup.</p>
        </div>
      </div>

      <div class="grid-2">
        <form id="admVisitFeesForm" class="card">
          <h3 class="card-title" style="margin-bottom:12px;">Standard initial visit fees (charged once per booking)</h3>
          <div class="form-grid-2">
            <div class="field"><label>Home — Car ৳</label><input type="number" min="0" data-vf="home.car" value="${Number((vf.home || {}).car || 400)}" /></div>
            <div class="field"><label>Home — Motorcycle ৳</label><input type="number" min="0" data-vf="home.bike" value="${Number((vf.home || {}).bike || 250)}" /></div>
            <div class="field"><label>SOS Roadside — Car ৳</label><input type="number" min="0" data-vf="roadside.car" value="${Number((vf.roadside || {}).car || 600)}" /></div>
            <div class="field"><label>SOS Roadside — Motorcycle ৳</label><input type="number" min="0" data-vf="roadside.bike" value="${Number((vf.roadside || {}).bike || 350)}" /></div>
          </div>
          <button type="submit" class="btn btn-primary">Save visit fees</button>
        </form>

        <div class="card">
          <h3 class="card-title" style="margin-bottom:12px;">Google Sign-In &amp; WhatsApp Business Number</h3>
          <form id="admGoogleForm">
            <div class="field">
              <label>OAuth 2.0 Web Client ID</label>
              <input type="text" id="admGcidInput" value="${esc(state.googleClientId || "")}" placeholder="xxxx.apps.googleusercontent.com" />
            </div>
            <button type="submit" class="btn btn-secondary btn-sm">Save Google Auth setting</button>
          </form>

          <form id="admWaPhoneForm" style="margin-top:18px;padding-top:14px;border-top:1px solid var(--border);">
            <div class="field">
              <label>MECH Official WhatsApp Business Number (01XXXXXXXXX)</label>
              <input type="tel" id="admWaPhoneInput" value="${esc(state.whatsappBusinessPhone || "01700000000")}" placeholder="017XXXXXXXX" />
            </div>
            <button type="submit" id="admSaveWaPhoneBtn" class="btn btn-whatsapp btn-sm">Save WhatsApp Number</button>
          </form>

          <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border);">
            <h4 class="card-title" style="font-size:14px;margin-bottom:6px;">Free Automated Email Receipts &amp; Email OTP</h4>
            <div style="font-size:12.5px;color:var(--ink-secondary);margin-bottom:10px;">
              Status: <strong>${esc((state.analytics && state.analytics.email_status && state.analytics.email_status.provider) || "Not configured")}</strong>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <input type="email" id="admTestEmailInput" placeholder="your@gmail.com" style="max-width:220px;" />
              <button type="button" id="admSendTestEmailBtn" class="btn btn-secondary btn-sm">Send Test Email</button>
            </div>
          </div>

          <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border);">
            <h4 class="card-title" style="font-size:14px;margin-bottom:6px;">Database Storage &amp; Backup</h4>
            <div style="font-size:12.5px;color:var(--ink-secondary);margin-bottom:10px;">
              Engine: <strong class="mono">${esc((state.analytics && state.analytics.db_engine) || "sqlite")}</strong>
              ${state.analytics && state.analytics.ephemeral_storage ? ` · <span style="color:var(--danger);font-weight:600;">Ephemeral disk! Set free Neon/Supabase DATABASE_URL in Render Env Vars.</span>` : ` · <span style="color:#15803d;font-weight:600;">Persistent storage active</span>`}
            </div>
            <a href="/api/admin/backup" class="btn btn-charcoal btn-sm">Download full ZIP backup</a>
          </div>
        </div>
      </div>
    `;

    document.getElementById("admVisitFeesForm").onsubmit = async (e) => {
      e.preventDefault();
      const payload = { home: {}, roadside: {}, in_workshop: { car: 0, bike: 0 } };
      main.querySelectorAll("[data-vf]").forEach((el) => {
        const [m, v] = el.dataset.vf.split(".");
        payload[m][v] = Number(el.value || 0);
      });
      try {
        const res = await api("/api/admin/settings/visit-fees", { method: "PATCH", body: JSON.stringify(payload) });
        if (res.visit_fees) state.visitFees = res.visit_fees;
        showToast("Visit fees updated.");
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById("admGoogleForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/admin/settings/google-auth", {
          method: "PATCH",
          body: JSON.stringify({ google_client_id: document.getElementById("admGcidInput").value.trim() }),
        });
        state.googleClientId = res.google_client_id || "";
        showToast("Google OAuth Client ID updated.");
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById("admWaPhoneForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/admin/settings/whatsapp", {
          method: "PATCH",
          body: JSON.stringify({ whatsapp_business_phone: document.getElementById("admWaPhoneInput").value.trim() }),
        });
        if (res.whatsapp_business_phone) state.whatsappBusinessPhone = res.whatsapp_business_phone;
        showToast("MECH WhatsApp Business number updated.");
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById("admSendTestEmailBtn").onclick = async () => {
      const email = document.getElementById("admTestEmailInput").value.trim();
      if (!email) return showToast("Enter a recipient email address first.");
      const btn = document.getElementById("admSendTestEmailBtn");
      btn.disabled = true;
      btn.textContent = "Sending...";
      try {
        const res = await api("/api/admin/settings/test-email", {
          method: "POST",
          body: JSON.stringify({ email }),
        });
        showToast(res.message || "Test email sent!");
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Send Test Email";
      }
    };
  }

  document.addEventListener("click", async (e) => {
    const resetBtn = e.target.closest(".adm-reset-code-btn");
    if (resetBtn) {
      try {
        const res = await api(`/api/admin/users/${resetBtn.dataset.uid}/reset-code`, { method: "POST", body: "{}" });
        const sendWa = window.confirm(
          `6-Digit Reset Code for ${res.phone}: ${res.reset_code}\n(Valid 15 minutes)\n\nClick OK to send this code to the user on WhatsApp now.`
        );
        if (sendWa && res.whatsapp_url) {
          window.open(res.whatsapp_url, "_blank", "noopener,noreferrer");
        }
        showToast(`Reset code ${res.reset_code} issued for ${res.phone}.`);
      } catch (err) {
        showToast(err.message);
      }
    }
  });

  const ADM_BOOT_CACHE_KEY = "mech_adm_boot_v1";

  function applyAdminBootstrap(data) {
    state.csrfToken = data.csrf_token || state.csrfToken;
    state.membershipPlans = data.membership_plans || {};
    state.commissionConfig = data.commission_config || { default_rate_pct: 0, calculation_base: "labor_and_parts", settlement_cycle: "weekly", configured: false };
    state.analytics = data.analytics || {};
    state.bookings = data.bookings || [];
    state.shops = data.shops || [];
    state.allCapabilities = data.all_capabilities || [];
    state.users = data.users || [];
    state.catalog = data.services || [];
    state.visitFees = data.visit_fees || {};
    state.diagnosisConfig = data.diagnosis_config || {};
    state.payments = data.payments || [];
    state.refunds = data.refunds || [];
    state.membershipSubs = data.membership_subscriptions || [];
    state.googleClientId = data.google_client_id || "";
    state.whatsappBusinessPhone = data.whatsapp_business_phone || "01700000000";
    state.settlements = data.settlements || [];
    state.commissionLedger = data.commission_ledger || [];
    state.commissionPayments = data.commission_payments || [];
    state.complaints = data.complaints || [];
    state.warrantyClaims = data.warranty_claims || [];
    state.vouchers = data.vouchers || [];
    state.ads = data.ads || [];
    state.blockedPhones = data.blocked_phones || [];
    state.sosWatchdog = data.sos_watchdog || [];
    state.workshopScorecards = data.workshop_scorecards || [];
    state.quoteSpikeBookings = data.quote_spike_bookings || [];
  }

  function hydrateAdminBootCache() {
    try {
      const raw = sessionStorage.getItem(ADM_BOOT_CACHE_KEY);
      if (!raw) return false;
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.ts || Date.now() - parsed.ts > 300000 || !parsed.data) return false;
      applyAdminBootstrap(parsed.data);
      return true;
    } catch {
      return false;
    }
  }

  // ── Load All Admin Data (Single Pooled Bootstrap Call — 13x Fewer Round-Trips) ──
  async function loadAllAdminData() {
    const data = await api("/api/admin/bootstrap");
    applyAdminBootstrap(data);
    try {
      sessionStorage.setItem(ADM_BOOT_CACHE_KEY, JSON.stringify({ ts: Date.now(), data }));
    } catch (_) {}
  }

  async function init() {
    document.getElementById("admBrandLink")?.addEventListener("click", (e) => {
      e.preventDefault();
      state.activeTab = "overview";
      closeSidebar();
      renderSidebar();
      renderMain();
    });
    document.getElementById("admMenuBtn")?.addEventListener("click", () => {
      document.getElementById("admSidebar")?.classList.toggle("open");
      document.getElementById("admBackdrop")?.classList.toggle("open");
    });
    document.getElementById("admBackdrop")?.addEventListener("click", closeSidebar);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeSidebar();
    });
    document.querySelectorAll("[data-admtab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.getAttribute("data-admtab") || "overview";
        state.activeTab = tab;
        document.querySelectorAll("[data-admtab]").forEach((b) => b.classList.toggle("active", b.getAttribute("data-admtab") === tab));
        closeSidebar();
        renderSidebar();
        renderMain();
      });
    });

    document.getElementById("admRefreshBtn")?.addEventListener("click", async () => {
      await loadAllAdminData();
      renderSidebar();
      renderMain();
      showToast("Admin data refreshed.");
    });

    document.getElementById("admLogoutBtn")?.addEventListener("click", async () => {
      try { sessionStorage.removeItem(ADM_BOOT_CACHE_KEY); } catch (_) {}
      try {
        await api("/api/logout", { method: "POST", body: "{}" });
      } catch (_) {}
      window.location.href = "/login";
    });

    try {
      if (hydrateAdminBootCache()) {
        renderSidebar();
        renderMain();
        loadAllAdminData().then(() => { renderSidebar(); renderMain(); }).catch(() => {});
      } else {
        await loadAllAdminData();
        renderSidebar();
        renderMain();
      }
    } catch (err) {
      document.getElementById("admMain").innerHTML = `<div class="alert alert-red">${esc(err.message)}</div>`;
    }
  }

  init();
})();
