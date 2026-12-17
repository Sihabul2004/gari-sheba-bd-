/* MECH Partner Workshop Portal (workshop.js) — Simple, Bangla-Friendly, 6 Sections */
(function () {
  "use strict";

  const WS_SECTIONS = [
    { id: "dashboard", label: "Dashboard", icon: "grid", group: "Live Operations" },
    { id: "requests", label: "Booking requests", icon: "bell", group: "Live Operations" },
    { id: "active", label: "Active jobs", icon: "wrench", group: "Live Operations" },
    { id: "quotations", label: "Quotations", icon: "file-text", group: "Live Operations" },
    { id: "profile", label: "Workshop profile", icon: "building", group: "Garage Setup" },
    { id: "services", label: "Services & pricing", icon: "sliders", group: "Garage Setup" },
    { id: "mechanics", label: "Mechanics", icon: "users", group: "Garage Setup" },
    { id: "earnings", label: "Earnings & payouts", icon: "credit-card", group: "Finance & Records" },
    { id: "reviews", label: "Reviews", icon: "star", group: "Finance & Records" },
    { id: "history", label: "Work history", icon: "clock", group: "Finance & Records" },
  ];

  const ALL_CAPS = [
    "general_repair",
    "battery_electrical",
    "tire_puncture",
    "brake_clutch",
    "ac_cooling",
    "obd_diagnostics",
    "engine_overhaul",
    "towing_recovery",
  ];

  const state = {
    csrfToken: "",
    shop: null,
    simpleMode: localStorage.getItem("mech_ws_mode") !== "advanced",
    counts: { new_requests: 0, accepted_jobs: 0, active_repairs: 0, pending_quotations: 0, completed_jobs: 0 },
    nearbyRequests: [],
    allAssignedJobs: [],
    settlements: [],
    reviews: [],
    notifications: [],
    financialSummary: null,
    activeTab: "dashboard",
    selectedJobCode: "",
    openPanelByJob: {}, // { [code]: 'diag' | 'quote' | 'second_visit' | 'handover' | 'complete' | '' }
    quoteDrafts: {}, // { [code]: { parts: [{part_name, quantity, unit_price}], labors: [{description, charge}], transport: 0, inspection: 0, reason: '' } }
    lastDigest: "",
    lastNewReqCount: 0,
    catalog: [],
    isMutating: false,
  };

  function recomputeLocalCounts() {
    const activeJobs = state.allAssignedJobs || [];
    const activeRepairs = activeJobs.filter(
      (j) => !["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED", "REJECTED"].includes(j.status)
    ).length;
    const maxJobs = (state.shop && state.shop.max_active_jobs) || state.counts.max_active_jobs || 5;
    state.counts = Object.assign({}, state.counts, {
      new_requests: (state.nearbyRequests || []).length,
      pending_appointments: activeJobs.filter((j) => j.status === "APPOINTMENT_PROPOSED").length,
      accepted_jobs: activeJobs.filter((j) => j.status === "ACCEPTED").length,
      active_repairs: activeRepairs,
      pending_quotations: activeJobs.filter((j) => ["PENDING_CUSTOMER", "CLARIFICATION_REQUESTED"].includes(j.quote_status)).length,
      waiting_for_parts: activeJobs.filter((j) => j.repair_status === "WAITING_FOR_PARTS").length,
      awaiting_completion: activeJobs.filter((j) => j.repair_status === "REPAIR_IN_PROGRESS").length,
      payment_issues: activeJobs.filter((j) => ["PAYMENT_VERIFICATION_PENDING", "REJECTED"].includes(j.payment_status)).length,
      completed_jobs: activeJobs.filter((j) => j.status === "COMPLETED").length,
      cancelled_jobs: activeJobs.filter((j) => ["CANCELLED", "REJECTED"].includes(j.status)).length,
      max_active_jobs: maxJobs,
      at_capacity: activeRepairs >= maxJobs,
    });
    state.lastNewReqCount = Number(state.counts.new_requests || 0);
  }

  function applyShopPatch(shopObj) {
    if (!shopObj) return;
    state.shop = shopObj;
    recomputeLocalCounts();
    renderHeader();
    renderSidebar();
    renderMain();
  }

  function applyBookingPatch(bookingObj) {
    if (!bookingObj) return;
    const code = bookingObj.booking_code;
    state.nearbyRequests = (state.nearbyRequests || []).filter((x) => x.booking_code !== code);
    const idx = (state.allAssignedJobs || []).findIndex((x) => x.booking_code === code);
    if (bookingObj.assigned_shop_id && state.shop && Number(bookingObj.assigned_shop_id) === Number(state.shop.id)) {
      if (idx >= 0) state.allAssignedJobs[idx] = bookingObj;
      else state.allAssignedJobs.unshift(bookingObj);
    } else if (idx >= 0) {
      state.allAssignedJobs.splice(idx, 1);
    }
    recomputeLocalCounts();
    renderHeader();
    renderSidebar();
    renderMain();
  }

  function playIncomingChime() {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      [523.25, 659.25].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.08, ctx.currentTime + i * 0.14);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.14 + 0.25);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ctx.currentTime + i * 0.14);
        osc.stop(ctx.currentTime + i * 0.14 + 0.26);
      });
    } catch (_) {}
  }

  function bi(en, bn) {
    return (window.MECH_I18N && window.MECH_I18N.getLang() === "bn") ? bn : en;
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
    if (res.status === 401 || res.status === 403) {
      const d = await res.json().catch(() => ({}));
      if (res.status === 401) {
        try { sessionStorage.removeItem("mech_ws_boot_v1"); } catch (_) {}
        window.location.href = "/login";
        throw new Error("Please sign in.");
      }
      throw new Error(d.error || "Forbidden");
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

  function normalizeOtpClient(raw) {
    const bnMap = { "০": "0", "১": "1", "২": "2", "৩": "3", "৪": "4", "৫": "5", "৬": "6", "৭": "7", "৮": "8", "৯": "9" };
    return String(raw || "").trim().replace(/[০-৯]/g, (d) => bnMap[d]).replace(/\s+/g, "");
  }

  function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      if (!file) return resolve("");
      if (!/^image\/(png|jpeg|jpg|webp)$/i.test(file.type)) {
        return reject(new Error("Only PNG, JPG, or WEBP photos are allowed."));
      }
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Failed to read photo."));
      reader.onload = () => {
        const rawUrl = String(reader.result || "");
        if (file.size <= 3.2 * 1024 * 1024) {
          return resolve(rawUrl);
        }
        // Auto-compress large mobile camera photos (>3.2 MB) so OTP completion never fails on phone cameras
        const img = new Image();
        img.onerror = () => reject(new Error("Photo exceeds 4 MB and could not be compressed."));
        img.onload = () => {
          const maxDim = 1600;
          let w = img.width;
          let h = img.height;
          if (w > maxDim || h > maxDim) {
            if (w >= h) { h = Math.round((h * maxDim) / w); w = maxDim; }
            else { w = Math.round((w * maxDim) / h); h = maxDim; }
          }
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d");
          ctx.drawImage(img, 0, 0, w, h);
          resolve(canvas.toDataURL("image/jpeg", 0.82));
        };
        img.src = rawUrl;
      };
      reader.readAsDataURL(file);
    });
  }

  function statusBadge(s) {
    const k = String(s || "");
    const map = {
      COMPLETED: ["badge-green", "Completed"],
      PAID: ["badge-green", "Paid"],
      APPROVED: ["badge-green", "Approved"],
      QUOTE_APPROVED: ["badge-green", "Quote Approved"],
      REPAIR_COMPLETED: ["badge-steel", "Repair Completed"],
      AWAITING_CUSTOMER_APPROVAL: ["badge-copper", "Awaiting Customer Approval"],
      PENDING_CUSTOMER: ["badge-copper", "Pending Customer Consent"],
      CLARIFICATION_REQUESTED: ["badge-amber", "Clarification Requested"],
      QUOTE_PENDING: ["badge-copper", "Quote Pending"],
      SECOND_VISIT_APPROVAL_PENDING: ["badge-copper", "2nd Visit Pending Approval"],
      SECOND_VISIT_SCHEDULED: ["badge-steel", "2nd Visit Scheduled"],
      PAYMENT_PENDING: ["badge-amber", "Payment Pending"],
      PAYMENT_VERIFICATION_PENDING: ["badge-amber", "Verifying Payment"],
      REPAIR_IN_PROGRESS: ["badge-steel", "Repair In Progress"],
      INSPECTION_IN_PROGRESS: ["badge-steel", "Inspection"],
      WAITING_FOR_PARTS: ["badge-amber", "Waiting for Parts"],
      ARRIVED: ["badge-steel", "Arrived"],
      ACCEPTED: ["badge-steel", "Accepted"],
      CLOSED_WITHOUT_REPAIR: ["badge", "Closed Without Repair"],
      REJECTED: ["badge-red", "Rejected"],
      CANCELLED: ["badge-red", "Cancelled"],
    };
    const [cls, lbl] = map[k] || ["badge", k.replace(/_/g, " ")];
    return `<span class="badge ${cls}">${esc(lbl)}</span>`;
  }

  function getActiveJobs() {
    return state.allAssignedJobs.filter(
      (j) => !["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"].includes(j.status) || !["PAID", "REFUNDED"].includes(j.payment_status)
    );
  }

  function getHistoryJobs() {
    return state.allAssignedJobs.filter(
      (j) => ["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"].includes(j.status) && ["PAID", "REFUNDED", "PAYMENT_PENDING"].includes(j.payment_status)
    );
  }

  function ensureQuoteDraft(b) {
    if (!state.quoteDrafts[b.booking_code]) {
      state.quoteDrafts[b.booking_code] = {
        parts: [{ part_name: "", quantity: 1, unit_price: "" }],
        labors: [{ description: b.issue_category || "Repair labour", charge: b.labor_cost || "" }],
        transport: b.additional_visit_fee || 0,
        inspection: b.inspection_charge || 0,
        reason: "",
      };
    }
    return state.quoteDrafts[b.booking_code];
  }

  function closeSidebar() {
    document.getElementById("wsSidebar")?.classList.remove("open");
    document.getElementById("wsBackdrop")?.classList.remove("open");
  }

  function renderHeader() {
    if (!state.shop) return;
    document.getElementById("wsHeaderShopName").textContent = `${state.shop.shop_name} (${(state.shop.zone || "").toUpperCase()})`;
    const btn = document.getElementById("wsOnlineToggleBtn");
    const online = Boolean(state.shop.is_online);
    btn.className = online ? "btn btn-success btn-sm" : "btn btn-secondary btn-sm";
    btn.innerHTML = `<span class="live-dot ${online ? "" : "offline"}"></span><span>${online ? "Shop Open" : "Shop Closed"}</span>`;
    const modeBtn = document.getElementById("wsModeToggleBtn");
    if (modeBtn) {
      modeBtn.textContent = state.simpleMode ? "Full Details" : "Simple 3-Button Mode";
      modeBtn.onclick = () => {
        state.simpleMode = !state.simpleMode;
        localStorage.setItem("mech_ws_mode", state.simpleMode ? "simple" : "advanced");
        if (state.simpleMode) state.activeTab = "dashboard";
        renderHeader();
        renderSidebar();
        renderMain();
      };
    }
  }

  function renderSidebar() {
    const nav = document.getElementById("wsSidebarNav");
    if (!nav) return;
    const c = state.counts || {};
    const badgeMap = {
      requests: c.new_requests || "",
      active: getActiveJobs().length || "",
      quotations: c.pending_quotations || "",
      reviews: (state.reviews || []).length || "",
      history: c.completed_jobs || "",
      mechanics: (state.shop?.mechanics || []).length || "",
    };
    const ico = (name) => (window.MECH_UI ? window.MECH_UI.icon(name, 16) : "");
    let lastGroup = "";
    nav.innerHTML = WS_SECTIONS.map((s) => {
      const grpHdr = s.group && s.group !== lastGroup ? `<div class="sidebar-group-label">${esc(s.group)}</div>` : "";
      lastGroup = s.group || lastGroup;
      return `${grpHdr}
      <button type="button" class="sidebar-link ${state.activeTab === s.id ? "active" : ""}" data-tab="${s.id}">
        <span class="sidebar-link-left bn-text"><span class="mech-sidebar-icon-box">${ico(s.icon)}</span><span>${esc(s.label)}</span></span>
        ${badgeMap[s.id] ? `<span class="sidebar-count">${badgeMap[s.id]}</span>` : ""}
      </button>`;
    }).join("");

    document.querySelectorAll("#wsMobileBottomNav .mbn-item").forEach((mbtn) => {
      mbtn.classList.toggle("active", mbtn.dataset.wstab === state.activeTab);
      mbtn.onclick = () => {
        state.activeTab = mbtn.dataset.wstab || "dashboard";
        renderHeader();
        renderSidebar();
        renderMain();
      };
    });

    nav.querySelectorAll(".sidebar-link").forEach((btn) => {
      btn.onclick = () => {
        state.activeTab = btn.dataset.tab;
        closeSidebar();
        renderSidebar();
        renderMain();
      };
    });
  }

  function renderSimpleMode(main) {
    const sh = state.shop;
    const incoming = state.nearbyRequests || [];
    const active = getActiveJobs();
    const isBn = window.MECH_I18N && window.MECH_I18N.getLang() === "bn";

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <span class="badge badge-copper" style="margin-bottom:8px;">${isBn ? "সহজ ৩-বাটন ওয়ার্কশপ মোড" : "Simple 3-button workshop mode"}</span>
          <h1 class="portal-page-title">${esc(sh.shop_name)}</h1>
          <p class="portal-page-sub">${isBn ? "নতুন কাজ গ্রহণ করুন, মোট বিল পাঠান, এবং ওটিপি দিয়ে কাজ শেষ করুন — মাত্র ৩টি বাটনে।" : "Accept jobs, send one final bill amount, and verify 4-digit OTP to finish & confirm paid."}</p>
        </div>
      </div>

      ${!sh.is_online ? `
        <div class="alert alert-amber" style="margin-bottom:18px;">
          ${isBn ? "আপনার দোকান বর্তমানে বন্ধ আছে। নতুন কাজ পেতে উপরের সবুজ বাটনে ক্লিক করে দোকান চালু করুন।" : "Your shop is currently Offline. Click Shop Closed at the top to start receiving customer bookings."}
        </div>
      ` : ""}

      <h2 style="font-size:18px;margin:0 0 12px;">${isBn ? `১. নতুন কাজের অনুরোধ (${incoming.length})` : `1. New Incoming Requests (${incoming.length})`}</h2>
      ${incoming.length === 0
        ? `<div class="card" style="margin-bottom:24px;"><p class="card-sub">${isBn ? "এই মুহূর্তে কোনো নতুন কাজের অনুরোধ নেই।" : "No pending requests right now. New customer requests will appear here automatically."}</p></div>`
        : incoming.map((r) => `
          <div class="ws-simple-card ${r.direct_request ? "direct-req" : ""}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
              <div>
                <strong class="mono" style="font-size:18px;">${esc(r.booking_code)}</strong>
                ${r.direct_request ? `<span class="badge badge-copper" style="margin-left:8px;">${isBn ? "গ্রাহক আপনার ওয়ার্কশপ বেছে নিয়েছেন" : "Customer Chose Your Workshop"}</span>` : ""}
              </div>
              <span class="mono" style="font-weight:600;color:var(--mech-copper);">${bdt(r.approved_total)}</span>
            </div>
            <div style="font-size:15px;font-weight:600;margin-bottom:4px;">${esc(r.vehicle_type.toUpperCase())} ${esc(r.vehicle_model || "")} — ${esc(r.issue_category)}</div>
            <div style="font-size:13.5px;color:var(--ink-secondary);margin-bottom:16px;">${esc(r.zone_label || r.zone)} · ${esc(r.address_text)}</div>
            <div style="display:grid;grid-template-columns:1fr auto;gap:10px;">
              <button type="button" class="btn btn-whatsapp ws-giant-btn ws-simple-accept" data-code="${esc(r.booking_code)}">${isBn ? "কাজ গ্রহণ করুন" : "Accept Job"}</button>
              <button type="button" class="btn btn-secondary ws-giant-btn ws-simple-decline" data-code="${esc(r.booking_code)}" style="padding:0 18px;">${isBn ? "ব্যস্ত আছি" : "Decline"}</button>
            </div>
          </div>
        `).join("")
      }

      <h2 style="font-size:18px;margin:24px 0 12px;">${isBn ? `২. আপনার চলমান কাজ (${active.length})` : `2. Your Active Jobs (${active.length})`}</h2>
      ${active.length === 0
        ? `<div class="card"><p class="card-sub">${isBn ? "কোনো চলমান কাজ নেই।" : "No active jobs right now."}</p></div>`
        : active.map((b) => {
          const digits = String(b.customer_phone || "").replace(/\D/g, "");
          const waNum = digits.startsWith("01") && digits.length === 11 ? "88" + digits : digits;
          const waHref = waNum ? `https://wa.me/${waNum}?text=${encodeURIComponent(`Assalamu Alaikum ${b.customer_name}! ${sh.shop_name} regarding MECH booking ${b.booking_code}.`)}` : "";
          return `
            <div class="ws-simple-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
                <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                  <strong class="mono" style="font-size:18px;">${esc(b.booking_code)}</strong>
                  ${statusBadge(b.status)}
                </div>
                <strong class="mono" style="font-size:18px;color:var(--mech-copper);">${bdt(b.approved_total)}</strong>
              </div>
              <div style="font-size:15px;font-weight:600;">${esc(b.customer_name)} · ${esc(b.vehicle_model || b.vehicle_type.toUpperCase())}</div>
              <div style="font-size:13.5px;color:var(--ink-secondary);margin:4px 0 12px;">${esc(b.issue_category)} · ${esc(b.address_text)}</div>

              <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px;">
                <a href="tel:${esc(b.customer_phone)}" class="btn btn-charcoal btn-sm">${isBn ? "কল করুন" : "Call"}: ${esc(b.customer_phone)}</a>
                ${waHref ? `<a href="${esc(waHref)}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-sm">${isBn ? "হোয়াটসঅ্যাপ" : "WhatsApp Customer"}</a>` : ""}
              </div>

              <!-- Button 2: Send Final Bill (1 Number Box!) -->
              <div class="ws-simple-step-box">
                <div style="font-weight:600;font-size:14px;margin-bottom:8px;">${isBn ? "ধাপ ২: কাজের মোট বিল পাঠান (৳)" : "Step 2: Send Final Bill Amount (৳)"}</div>
                <div class="ws-simple-row-bill">
                  <input type="number" min="50" class="ws-qbill-amt mono" data-code="${esc(b.booking_code)}" placeholder="৳ Total" value="${b.approved_total || ""}" />
                  <input type="text" class="ws-qbill-note" data-code="${esc(b.booking_code)}" placeholder="${isBn ? "সংক্ষিপ্ত বিবরণ (ঐচ্ছিক)" : "Short work note (optional)"}" />
                  <button type="button" class="btn btn-primary ws-qbill-btn" data-code="${esc(b.booking_code)}">${isBn ? "বিল পাঠান" : "Send Bill"}</button>
                </div>
              </div>

              <!-- Button 3: Finish & Confirm Paid in 1 Step (4-Digit OTP + Cash/bKash) -->
              <div class="ws-simple-step-box" style="background:var(--teal-soft);border-color:rgba(22,163,74,0.28);">
                <div style="font-weight:600;font-size:14px;color:var(--teal);margin-bottom:8px;">${isBn ? "ধাপ ৩: গ্রাহকের ৪ সংখ্যার ওটিপি দিয়ে কাজ ও পেমেন্ট সম্পন্ন করুন" : "Step 3: Enter Customer's 4-Digit OTP to Finish & Confirm Paid"}</div>
                <div class="ws-simple-row-otp">
                  <input type="text" maxlength="4" class="ws-qfin-otp mono" data-code="${esc(b.booking_code)}" placeholder="4-Digit OTP" />
                  <select class="ws-qfin-pm" data-code="${esc(b.booking_code)}">
                    <option value="Cash">Cash</option>
                    <option value="bKash_Manual">bKash</option>
                    <option value="Nagad_Manual">Nagad</option>
                  </select>
                  <button type="button" class="btn btn-whatsapp ws-giant-btn ws-qfin-btn" data-code="${esc(b.booking_code)}">${isBn ? "কাজ শেষ ও পেমেন্ট নিশ্চিত করুন" : "Finish & Confirm Paid"}</button>
                </div>
              </div>
            </div>
          `;
        }).join("")
      }
    `;

    main.querySelectorAll(".ws-simple-accept").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        const origTxt = btn.textContent;
        btn.textContent = "Accepting...";
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${encodeURIComponent(btn.dataset.code)}/accept`, { method: "POST", body: JSON.stringify({}) });
          showToast(`Accepted ${btn.dataset.code}!`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderSidebar(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
          btn.textContent = origTxt;
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-simple-decline").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        state.isMutating = true;
        try {
          await api(`/api/workshop/bookings/${encodeURIComponent(btn.dataset.code)}/decline`, { method: "POST", body: "{}" });
          state.nearbyRequests = (state.nearbyRequests || []).filter((x) => x.booking_code !== btn.dataset.code);
          recomputeLocalCounts();
          showToast(`Declined ${btn.dataset.code}.`);
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-qbill-btn").forEach((btn) => {
      btn.onclick = async () => {
        const code = btn.dataset.code;
        const amt = Number(main.querySelector(`.ws-qbill-amt[data-code="${code}"]`)?.value || 0);
        const note = main.querySelector(`.ws-qbill-note[data-code="${code}"]`)?.value.trim() || "";
        if (!amt || amt <= 0) return showToast("Enter a valid total bill amount in BDT.");
        btn.disabled = true;
        const origTxt = btn.textContent;
        btn.textContent = "Sending...";
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${encodeURIComponent(code)}/quick-bill`, {
            method: "POST",
            body: JSON.stringify({ total_amount: amt, note }),
          });
          showToast(`Bill ৳${amt} sent to customer for approval!`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderSidebar(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
          btn.textContent = origTxt;
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-qfin-btn").forEach((btn) => {
      btn.onclick = async () => {
        const code = btn.dataset.code;
        const otp = normalizeOtpClient(main.querySelector(`.ws-qfin-otp[data-code="${code}"]`)?.value || "");
        const pm = main.querySelector(`.ws-qfin-pm[data-code="${code}"]`)?.value || "Cash";
        if (!/^\d{4}$/.test(otp)) return showToast("Ask the customer for their 4-digit OTP first.");
        btn.disabled = true;
        const origTxt = btn.textContent;
        btn.textContent = "Completing...";
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${encodeURIComponent(code)}/quick-finish`, {
            method: "POST",
            body: JSON.stringify({ otp_code: otp, payment_method: pm }),
          });
          showToast(`Job ${code} completed & marked PAID!`);
          if (res.booking) applyBookingPatch(res.booking);
          refreshWorkshopFeed().then(() => { renderSidebar(); renderMain(); }).catch(() => {});
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
          btn.textContent = origTxt;
        } finally {
          state.isMutating = false;
        }
      };
    });
  }

  function renderMain() {
    const main = document.getElementById("wsMain");
    if (!main || !state.shop) return;
    if (state.simpleMode && state.activeTab === "dashboard") {
      return renderSimpleMode(main);
    }

    switch (state.activeTab) {
      case "dashboard":
        return renderWsDashboard(main);
      case "requests":
        return renderWsRequests(main);
      case "active":
        return renderWsActiveJobs(main);
      case "quotations":
        return renderWsQuotations(main);
      case "history":
        return renderWsHistory(main);
      case "earnings":
        return renderWsEarnings(main);
      case "reviews":
        return renderWsReviews(main);
      case "profile":
        return renderWsProfile(main);
      case "services":
        return renderWsServices(main);
      case "mechanics":
        return renderWsMechanics(main);
      default:
        return renderWsDashboard(main);
    }
  }

  // ── 1. Dashboard ─────────────────────────────────────────────────────────
  function renderWsDashboard(main) {
    const sh = state.shop;
    const c = state.counts;
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">${esc(sh.shop_name)}</h1>
          <p class="portal-page-sub bn-text">মালিক/ম্যানেজার: ${esc(sh.owner_name)} · মোবাইল: <span class="mono">${esc(sh.phone)}</span> · স্ট্যাটাস: ${esc(sh.verification_status)}</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary btn-sm ws-snooze-btn" data-mins="${sh.is_snoozed ? 0 : 60}">${sh.is_snoozed ? "Resume Active (Paused)" : "Busy 1 Hr (Pause SOS/Requests)"}</button>
          <button type="button" class="btn btn-secondary btn-sm ws-snooze-btn" data-mins="90">Jummah / Lunch Break (90m)</button>
          <button type="button" class="btn btn-secondary btn-sm" id="wsSyncGpsBtn">Update Workshop GPS</button>
          <button type="button" class="btn btn-primary btn-sm" id="wsGoRequestsBtn">View new requests (${c.new_requests || 0})</button>
        </div>
      </div>

      ${sh.is_snoozed ? `<div class="alert alert-amber">Workshop requests temporarily paused until <strong class="mono">${esc(sh.snooze_until)}</strong>. Click <strong>Resume Active</strong> above anytime.</div>` : ""}

      <div class="card-muted" style="margin-bottom:14px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
        <div><strong>Today's Cash &amp; Digital Collection Box</strong><div style="font-size:12px;color:var(--muted);">Settled directly by customers today</div></div>
        <div class="mono" style="font-size:15px;font-weight:600;">
          ${(() => {
            const today = new Date().toISOString().slice(0, 10);
            const todayPaid = (state.allAssignedJobs || []).filter((j) => j.payment_status === "PAID" && String(j.updated_at || "").startsWith(today));
            const cashSum = todayPaid.filter((j) => j.payment_method === "Cash").reduce((s, j) => s + Number(j.approved_total || 0), 0);
            const digSum = todayPaid.filter((j) => j.payment_method !== "Cash").reduce((s, j) => s + Number(j.approved_total || 0), 0);
            return `Cash: ${bdt(cashSum)} · bKash/Nagad/Bank: ${bdt(digSum)} (${todayPaid.length} jobs)`;
          })()}
        </div>
      </div>

      ${!sh.is_online ? `
        <div class="alert alert-amber bn-text">
          আপনার ওয়ার্কশপ বর্তমানে <strong>অফলাইন (Offline)</strong> আছে। ২৫ কি.মি. এর মধ্যে নতুন কাজের রিকোয়েস্ট পেতে উপরের <strong>Online</strong> বাটনে চাপুন।
        </div>
      ` : ""}

      <!-- MECH 2.0 Attention Required Section -->
      ${(() => {
        const alerts = [];
        if (c.new_requests > 0) alerts.push({ lbl: `${c.new_requests} new booking request(s) awaiting response`, danger: true, tab: "requests" });
        if (c.pending_appointments > 0) alerts.push({ lbl: `${c.pending_appointments} appointment proposal(s) awaiting customer`, danger: false, tab: "active" });
        if (c.pending_quotations > 0) alerts.push({ lbl: `${c.pending_quotations} quotation(s) awaiting customer approval`, danger: false, tab: "quotations" });
        if (c.waiting_for_parts > 0) alerts.push({ lbl: `${c.waiting_for_parts} job(s) waiting for parts`, danger: false, tab: "active" });
        if (c.awaiting_completion > 0) alerts.push({ lbl: `${c.awaiting_completion} active repair(s) awaiting completion`, danger: false, tab: "active" });
        if (c.payment_issues > 0) alerts.push({ lbl: `${c.payment_issues} payment(s) pending confirmation`, danger: true, tab: "active" });
        if (c.open_complaints > 0) alerts.push({ lbl: `${c.open_complaints} open customer complaint(s)`, danger: true, tab: "active" });
        if (c.open_warranty > 0) alerts.push({ lbl: `${c.open_warranty} warranty claim(s)`, danger: true, tab: "history" });
        if (!alerts.length) return "";
        return `
          <div class="attention-banner">
            <strong style="font-size:14px;color:#9A3412;">${bi("Attention Required", "জরুরি পদক্ষেপ প্রয়োজন")}</strong>
            <div class="attention-chips">
              ${alerts.map((a) => `<button type="button" class="attention-chip ${a.danger ? "danger" : ""} ws-att-jump" data-tab="${a.tab}" style="cursor:pointer;">${esc(a.lbl)}</button>`).join("")}
            </div>
          </div>
        `;
      })()}

      <div class="saas-kpi-grid">
        <div class="stat-card">
          <div class="stat-label bn-text">${bi("New requests", "নতুন কাজ")}</div>
          <div class="stat-value">${c.new_requests || 0}</div>
          <div class="stat-meta">Awaiting acceptance</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">Accepted bookings</div>
          <div class="stat-value">${c.accepted_jobs || 0}</div>
          <div class="stat-meta">Ready for arrival</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">${bi("Active repairs", "চলমান কাজ")}</div>
          <div class="stat-value">${c.active_repairs || 0} / ${c.max_active_jobs || 5}</div>
          <div class="stat-meta">Capacity usage</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">${bi("Pending quotes", "পেন্ডিং বিল")}</div>
          <div class="stat-value">${c.pending_quotations || 0}</div>
          <div class="stat-meta">Awaiting customer consent</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">Completed jobs</div>
          <div class="stat-value">${c.completed_jobs || 0}</div>
          <div class="stat-meta">OTP &amp; payment verified</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">Net earnings</div>
          <div class="stat-value">${bdt((state.financialSummary && state.financialSummary.workshop_net) || 0)}</div>
          <div class="stat-meta">After MECH commission</div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3 class="card-title">Declared workshop capabilities</h3>
          <p class="card-sub" style="margin-bottom:12px;">Requests are matched only when your workshop supports the vehicle type and required repair capabilities.</p>
          <div style="display:flex;flex-wrap:wrap;gap:6px;">
            ${sh.supports_car ? `<span class="badge badge-steel">Car Supported</span>` : ""}
            ${sh.supports_bike ? `<span class="badge badge-copper">Motorcycle Supported</span>` : ""}
            ${(sh.capabilities || []).map((cap) => `<span class="badge">${esc(cap.replace(/_/g, " "))}</span>`).join("")}
          </div>
        </div>

        <div class="card">
          <h3 class="card-title bn-text">কাজের নিয়মাবলী (Key Workshop Rules)</h3>
          <ul style="padding-left:18px;margin:8px 0 0;font-size:13px;color:var(--ink-secondary);line-height:1.7;" class="bn-text">
            <li>গাড়ি পরীক্ষার পর অতিরিক্ত পার্টস বা মজুরি লাগলে আগে <strong>Itemized Quotation</strong> পাঠান। কাস্টমার অনুমোদন না দেওয়া পর্যন্ত অতিরিক্ত কাজ শুরু করবেন না।</li>
            <li>কাজ শেষে অবশ্যই <strong>After-Service ছবি</strong> আপলোড করুন এবং কাস্টমারের ৪-সংখ্যার <strong>OTP</strong> দিয়ে কাজ সম্পন্ন করুন।</li>
          </ul>
        </div>
      </div>
    `;

    document.getElementById("wsGoRequestsBtn").onclick = () => {
      state.activeTab = "requests";
      renderSidebar();
      renderMain();
    };
    main.querySelectorAll(".ws-att-jump").forEach((btn) => {
      btn.onclick = () => {
        state.activeTab = btn.dataset.tab || "active";
        renderSidebar();
        renderMain();
      };
    });
    document.getElementById("wsSyncGpsBtn").onclick = () => {
      if (!navigator.geolocation) return showToast("GPS not available in this browser.");
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          try {
            const res = await api("/api/workshop/status", {
              method: "PATCH",
              body: JSON.stringify({ is_online: state.shop.is_online, lat: pos.coords.latitude, lng: pos.coords.longitude }),
            });
            showToast("Workshop GPS coordinates updated.");
            if (res.shop) applyShopPatch(res.shop);
          } catch (err) {
            showToast(err.message);
          }
        },
        () => showToast("GPS permission declined.")
      );
    };
  }

  // ── 2. New Nearby Requests ───────────────────────────────────────────────
  function renderWsRequests(main) {
    const list = state.nearbyRequests || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title bn-text">${bi("New service requests", "নতুন কাজের রিকোয়েস্ট")} (${list.length})</h1>
          <p class="portal-page-sub">Open requests within 25 km matching your workshop capabilities.</p>
        </div>
      </div>

      ${!state.shop.is_online ? `<div class="alert alert-amber bn-text">নতুন রিকোয়েস্ট দেখতে উপরের <strong>Online</strong> বাটনটি চালু করুন।</div>` : ""}

      ${list.length === 0
        ? `<div class="card"><p class="card-sub bn-text">এই মুহূর্তে নতুন কোনো ওপেন রিকোয়েস্ট নেই।</p></div>`
        : `<div style="display:flex;flex-direction:column;gap:16px;">
            ${list.map((r) => `
              <div class="card">
                <div class="card-header">
                  <div>
                    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                      <strong class="mono" style="font-size:17px;">${esc(r.booking_code)}</strong>
                      <span class="badge ${r.booking_type === "diagnosis" ? "badge-copper" : "badge-steel"}">${r.booking_type === "diagnosis" ? "Preliminary Diagnosis" : "Specific Repair"}</span>
                      <span class="badge">${esc(r.service_mode.toUpperCase())}</span>
                      ${r.distance_km != null ? `<span class="mono badge">${r.distance_km} km away</span>` : ""}
                    </div>
                    <h3 class="card-title" style="margin-top:8px;">${esc(r.vehicle_type === "car" ? "Car" : "Motorcycle")} · ${esc(r.vehicle_model || "")} ${r.vehicle_plate ? "(" + esc(r.vehicle_plate) + ")" : ""}</h3>
                    <div style="font-size:13.5px;color:var(--ink-secondary);margin-top:4px;">
                      Customer: <strong>${esc(r.customer_name)}</strong> (<span class="mono">${esc(r.customer_phone)}</span>) · ${esc(r.zone_label || r.zone)} — ${esc(r.address_text)}
                    </div>
                  </div>
                  <div class="mono" style="font-size:18px;font-weight:600;">Est. ${bdt(r.approved_total)}</div>
                </div>

                <div style="margin-bottom:12px;">
                  <div style="font-size:12.5px;font-weight:500;color:var(--muted);margin-bottom:6px;">Selected issues (${(r.issues || []).length}):</div>
                  <div style="display:flex;flex-direction:column;gap:6px;">
                    ${(r.issues || []).map((iss) => `
                      <div class="card-muted" style="padding:8px 12px;font-size:13px;">
                        <strong>${esc(iss.problem_name_snapshot)}</strong>
                        ${iss.customer_description ? ` — ${esc(iss.customer_description)}` : ""}
                      </div>
                    `).join("")}
                  </div>
                </div>

                <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
                  <input type="text" class="accept-mech-input" data-code="${esc(r.booking_code)}" placeholder="Assigned mechanic name (internal note, optional)" style="max-width:260px;" />
                  <button type="button" class="btn btn-primary btn-lg ws-accept-btn" data-code="${esc(r.booking_code)}">${bi("Accept job", "কাজ গ্রহণ করুন")}</button>
                  ${r.service_mode !== "roadside" ? `<button type="button" class="btn btn-secondary ws-propose-btn" data-code="${esc(r.booking_code)}">Propose another time</button>` : ""}
                  <button type="button" class="btn btn-danger ws-decline-btn" data-code="${esc(r.booking_code)}">Reject with reason</button>
                  ${r.maps_url ? `<a href="${esc(r.maps_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">Open Map</a>` : ""}
                </div>
              </div>
            `).join("")}
          </div>`
      }
    `;

    main.querySelectorAll(".ws-accept-btn").forEach((btn) => {
      btn.onclick = async () => {
        const code = btn.dataset.code;
        const mechInp = main.querySelector(`.accept-mech-input[data-code="${code}"]`);
        btn.disabled = true;
        const origTxt = btn.textContent;
        btn.textContent = "Accepting...";
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${code}/accept`, {
            method: "POST",
            body: JSON.stringify({ assigned_mechanic_name: mechInp ? mechInp.value.trim() : "" }),
          });
          state.selectedJobCode = code;
          state.activeTab = "active";
          showToast(`Accepted ${code}!`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderSidebar(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
          btn.textContent = origTxt;
          await refreshWorkshopFeed().catch(() => {});
          renderSidebar();
          renderMain();
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-propose-btn").forEach((btn) => {
      btn.onclick = async () => {
        const pDate = window.prompt("Enter proposed date (YYYY-MM-DD, e.g. 2026-12-10):", new Date().toISOString().slice(0, 10));
        if (!pDate) return;
        const pSlot = window.prompt("Enter proposed time slot (e.g. 2:00 PM - 3:30 PM):", "2:00 PM - 3:30 PM");
        if (!pSlot) return;
        const pNote = window.prompt("Optional note for customer:", "Bay/mechanic available at this slot") || "";
        btn.disabled = true;
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${btn.dataset.code}/propose-time`, {
            method: "POST",
            body: JSON.stringify({ proposed_date: pDate.trim(), proposed_slot: pSlot.trim(), proposal_note: pNote.trim() }),
          });
          showToast(`Proposed alternative appointment for ${btn.dataset.code}.`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderSidebar(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-decline-btn").forEach((btn) => {
      btn.onclick = async () => {
        const reason = window.prompt("Reason for rejecting this request:", "Workshop bays are currently full");
        if (reason === null) return;
        btn.disabled = true;
        state.isMutating = true;
        try {
          await api(`/api/workshop/bookings/${btn.dataset.code}/reject`, {
            method: "POST",
            body: JSON.stringify({ reason: reason.trim() || "Workshop unavailable" }),
          });
          state.nearbyRequests = state.nearbyRequests.filter((x) => x.booking_code !== btn.dataset.code);
          recomputeLocalCounts();
          showToast(`Rejected ${btn.dataset.code}. Customer has been notified.`);
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });
  }

  // ── 3. Active Jobs Operational Console ───────────────────────────────────
  function renderWsActiveJobs(main) {
    const jobs = getActiveJobs();
    if (!jobs.length) {
      main.innerHTML = `
        <div class="portal-page-head">
          <div>
            <h1 class="portal-page-title bn-text">${bi("Active jobs", "চলমান কাজ (0)")}</h1>
            <p class="portal-page-sub">Accepted jobs in progress or awaiting payment settlement appear here.</p>
          </div>
        </div>
        <div class="card"><p class="card-sub">No active jobs right now. Check New Requests to accept a job.</p></div>
      `;
      return;
    }

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title bn-text">${bi("Active jobs", "চলমান কাজ")} (${jobs.length})</h1>
          <p class="portal-page-sub">Follow the step-by-step buttons on each job card.</p>
        </div>
      </div>

      <div style="display:flex;flex-direction:column;gap:24px;">
        ${jobs.map((b) => renderSingleActiveJobCard(b)).join("")}
      </div>
    `;

    bindActiveJobCardEvents(main, jobs);
  }

  function renderSingleActiveJobCard(b) {
    const code = b.booking_code;
    const openPanel = state.openPanelByJob[code] || "";
    const pq = b.pending_quotation;
    const draft = ensureQuoteDraft(b);
    const isLockedForQuote = ["PENDING_CUSTOMER", "CLARIFICATION_REQUESTED", "REJECTED"].includes(b.quote_status) || b.repair_status === "SECOND_VISIT_APPROVAL_PENDING";
    const isRepairDone = b.repair_status === "REPAIR_COMPLETED" || b.repair_status === "CLOSED_WITHOUT_REPAIR";

    return `
      <section class="card" data-job-card="${esc(code)}" style="border-width:1.5px;border-color:var(--border-strong);">
        <!-- Top Info Bar -->
        <div class="card-header">
          <div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <strong class="mono" style="font-size:18px;">${esc(code)}</strong>
              ${statusBadge(b.status)}
              ${statusBadge(b.repair_status)}
              ${statusBadge(b.payment_status)}
            </div>
            <h3 class="card-title" style="margin-top:8px;">
              ${b.vehicle_type === "car" ? "Car" : "Motorcycle"} · ${esc(b.vehicle_model || "")} ${b.vehicle_plate ? "(" + esc(b.vehicle_plate) + ")" : ""}
            </h3>
            <div style="font-size:13.5px;color:var(--ink-secondary);margin-top:4px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span>Customer: <strong>${esc(b.customer_name)}</strong> · Phone: <a href="tel:${esc(b.customer_phone)}" class="mono" style="text-decoration:underline;">${esc(b.customer_phone)}</a> · ${esc(b.zone_label || b.zone)} — ${esc(b.address_text)}</span>
              ${(() => {
                const digits = String(b.customer_phone || "").replace(/\D/g, "");
                const waNum = digits.startsWith("01") && digits.length === 11 ? "88" + digits : digits;
                const waText = encodeURIComponent(
                  `Assalamu Alaikum ${b.customer_name}! MECH Partner Workshop update for Booking ${code} (${b.vehicle_model || b.vehicle_type}). Current status: ${b.repair_status}. Approved bill: ৳${b.approved_total || 0}.`
                );
                return waNum ? `<a href="https://wa.me/${waNum}?text=${waText}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-sm" style="padding:3px 10px;font-size:12px;">WhatsApp Customer</a>` : "";
              })()}
            </div>
          </div>

          <div style="text-align:right;">
            <div style="font-size:12px;color:var(--muted);">Current Approved Bill</div>
            <div class="mono" style="font-size:20px;font-weight:600;color:var(--ink);">${bdt(b.approved_total)}</div>
            ${pq ? `<div class="mono" style="font-size:13px;color:var(--mech-copper);margin-top:2px;">Proposed V${pq.version_num}: ${bdt(pq.new_total)} (Pending)</div>` : ""}
          </div>
        </div>

        <!-- Customer Issues, Vehicle Specs & Notices -->
        <div style="margin-bottom:14px;display:flex;flex-wrap:wrap;gap:6px;">
          ${(b.issues || []).map((iss) => `<span class="badge">${esc(iss.problem_name_snapshot)}${iss.customer_description ? ": " + esc(iss.customer_description) : ""}</span>`).join("")}
          ${b.parts_supplied_by === "customer" ? `<span class="badge badge-amber">Customer Supplied Parts — Labour Only</span>` : ""}
          ${b.transferred_to_workshop ? `<span class="badge badge-steel">Transferred to Workshop Bay</span>` : ""}
        </div>

        ${b.vehicle_profile_details ? `
          <div class="card-muted" style="margin-bottom:14px;display:flex;gap:12px;align-items:center;flex-wrap:wrap;">
            ${b.vehicle_profile_details.photo_path ? `<img src="${esc(b.vehicle_profile_details.photo_path)}" alt="Vehicle" style="width:68px;height:52px;object-fit:cover;border-radius:8px;" />` : ""}
            <div style="font-size:12.5px;">
              <strong>Vehicle Specs: ${esc(b.vehicle_profile_details.brand_model || b.vehicle_model || "")}</strong>
              <div style="color:var(--muted);">
                ${b.vehicle_profile_details.engine_cc ? esc(b.vehicle_profile_details.engine_cc) + " · " : ""}
                ${b.vehicle_profile_details.fuel_type ? esc(b.vehicle_profile_details.fuel_type) + " · " : ""}
                ${b.vehicle_profile_details.transmission || ""}
              </div>
            </div>
          </div>
        ` : ""}

        ${pq && pq.status === "CLARIFICATION_REQUESTED" && pq.customer_note ? `
          <div class="alert alert-amber">
            <strong>Customer requested clarification on V${pq.version_num}:</strong> "${esc(pq.customer_note)}" — Please revise the quotation below with clear details.
          </div>
        ` : ""}

        ${b.repair_status === "SECOND_VISIT_APPROVAL_PENDING" ? `
          <div class="alert alert-copper bn-text">
            <strong>দ্বিতীয় ভিজিট কাস্টমারের অনুমোদনের অপেক্ষায় আছে।</strong> কাস্টমার অনুমোদন না দেওয়া পর্যন্ত পুনরায় ডিসপ্যাচ বা মেরামত শুরু করা যাবে না।
          </div>
        ` : ""}

        <!-- Step Action Buttons (Large, Bangla-Friendly) -->
        ${!isRepairDone ? `
          <div class="card-muted" style="margin-bottom:16px;">
            <div style="font-size:12.5px;font-weight:600;color:var(--ink-secondary);margin-bottom:10px;" class="bn-text">1. কাজের অগ্রগতি আপডেট করুন (Progress Controls)</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-secondary ws-prog-btn" data-code="${esc(code)}" data-st="ARRIVED">${bi("1. Confirm Arrival", "পৌঁছেছি")}</button>
              <button type="button" class="btn btn-secondary ws-prog-btn" data-code="${esc(code)}" data-st="INSPECTION_IN_PROGRESS">${bi("2. Start Inspection", "পরীক্ষা শুরু")}</button>
              ${b.quote_status === "ESTIMATE" && b.booking_type !== "diagnosis" ? `
                <button type="button" class="btn btn-steel ws-confirm-est-btn" data-code="${esc(code)}">Bill is Fine — Start Work (${bdt(b.approved_total)})</button>
              ` : ""}
              <button type="button" class="btn btn-secondary ws-prog-btn" data-code="${esc(code)}" data-st="WAITING_FOR_PARTS" ${isLockedForQuote ? "disabled" : ""}>Waiting for Parts</button>
              <button type="button" class="btn btn-charcoal ws-prog-btn" data-code="${esc(code)}" data-st="REPAIR_IN_PROGRESS" ${isLockedForQuote ? "disabled" : ""}>${bi("Start / Resume Repair", "মেরামত চলছে")}</button>
              ${b.service_mode !== "in_workshop" && !b.transferred_to_workshop ? `
                <button type="button" class="btn btn-outline ws-transfer-bay-btn" data-code="${esc(code)}">Transfer to Workshop Bay</button>
              ` : ""}
              <button type="button" class="btn btn-danger btn-sm ws-report-cust-btn" data-code="${esc(code)}">Flag No-Show / Issue</button>
            </div>
          </div>

          <!-- Photos Upload Strip -->
          <div class="card-muted" style="margin-bottom:16px;">
            <div style="font-size:12.5px;font-weight:600;color:var(--ink-secondary);margin-bottom:10px;" class="bn-text">2. কাজের ছবি আপলোড করুন (Before &amp; After Photos)</div>
            <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;">
              <label class="btn btn-secondary btn-sm" style="cursor:pointer;">
                <span>${b.before_photo_path ? `${window.MECH_UI.icon("check", 13)} Re-upload Before Photo` : bi("Upload Before Photo", "কাজের আগের ছবি")}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" class="ws-photo-input" data-code="${esc(code)}" data-ptype="BEFORE_SERVICE" style="display:none;" />
              </label>
              <label class="btn btn-secondary btn-sm" style="cursor:pointer;">
                <span>${b.after_photo_path ? `${window.MECH_UI.icon("check", 13)} Re-upload After Photo` : bi("Upload After Photo", "কাজের পরের ছবি")}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" class="ws-photo-input" data-code="${esc(code)}" data-ptype="AFTER_SERVICE" style="display:none;" />
              </label>
              <span style="font-size:12px;color:var(--muted);">Uploaded photos: ${(b.work_photos || []).length}</span>
            </div>
          </div>

          <!-- Action Drawer Toggles: Diagnosis | Line-Item Quote | Second Visit | Complete w/ OTP -->
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
            <button type="button" class="btn ${openPanel === "diag" ? "btn-charcoal" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="diag">
              ${bi("Submit Diagnosis", "রোগ নির্ণয় রিপোর্ট")}
            </button>
            <button type="button" class="btn ${openPanel === "quote" ? "btn-primary" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="quote">
              ${pq ? bi("Revise Quotation", "বিল সংশোধন") : bi("Send Quotation", "নতুন বিল/কোটেশন")}
            </button>
            <button type="button" class="btn ${openPanel === "second_visit" ? "btn-charcoal" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="second_visit">
              ${bi("Request 2nd Visit", "দ্বিতীয় ভিজিট")}
            </button>
            ${b.service_mode === "in_workshop" ? `
              <button type="button" class="btn ${openPanel === "handover" ? "btn-charcoal" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="handover">
                ${bi("Vehicle Handover", "গাড়ি গ্রহণ/ফেরত")}
              </button>
            ` : ""}
            <button type="button" class="btn ${openPanel === "complete" ? "btn-success" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="complete" ${isLockedForQuote ? "disabled" : ""}>
              Verify OTP &amp; ${bi("Complete", "কাজ সম্পন্ন (OTP)")}
            </button>
          </div>
        ` : `
          <!-- Repair Completed -> Instant Workshop Payment Confirmation Box -->
          <div class="alert alert-green bn-text">
            <strong>মেরামত সম্পন্ন হয়েছে</strong> — বর্তমান বিল: <strong class="mono">${bdt(b.approved_total)}</strong> (${esc(b.payment_status)})।
            ${(() => {
              const pendPay = (b.payments || []).find((p) => p.status === "PAYMENT_VERIFICATION_PENDING");
              if (pendPay) {
                return `<div style="margin-top:6px;">কাস্টমার পেমেন্ট তথ্য দিয়েছেন: <strong>${esc(pendPay.payment_method)}</strong> · TX: <span class="mono">${esc(pendPay.transaction_ref)}</span>। নিচের বাটনে চাপলেই পেমেন্ট সাথে সাথে <strong>PAID</strong> হয়ে যাবে (Admin অপেক্ষা করতে হবে না)।</div>`;
              }
              return b.payment_status !== "PAID" ? `কাস্টমার নগদ, bKash বা Nagad-এ টাকা পরিশোধ করলে নিচের বাটনে চাপুন — সাথে সাথে <strong>PAID &amp; COMPLETED</strong> হয়ে যাবে।` : "";
            })()}
          </div>
          ${b.payment_status !== "PAID" ? `
            <button type="button" class="btn btn-success btn-lg ws-record-cash-btn" data-code="${esc(code)}">
              Confirm Payment Received (${bdt(b.approved_total)}) · পেমেন্ট বুঝে পেয়েছি
            </button>
          ` : ""}
        `}

        <!-- PANEL A0: In-Workshop Vehicle Handover & Return Record -->
        ${openPanel === "handover" && b.service_mode === "in_workshop" ? `
          <form class="card ws-handover-form" data-code="${esc(code)}" style="margin-top:12px;background:#f8fafc;">
            <h4 class="card-title" style="margin-bottom:10px;">In-Workshop Vehicle Handover &amp; Return Condition</h4>
            <div class="form-grid-2">
              <div class="field"><label>Odometer (km)</label><input type="number" name="odometer_km" min="0" value="${b.vehicle_handover?.odometer_km ?? b.odometer_km ?? ""}" placeholder="e.g. 42500" /></div>
              <div class="field"><label>Fuel Level</label><input type="text" name="fuel_level" value="${esc(b.vehicle_handover?.fuel_level || "")}" placeholder="e.g. Half / 50%" /></div>
            </div>
            <div class="form-grid-2">
              <div class="field"><label>Visible Condition</label><input type="text" name="visible_condition" value="${esc(b.vehicle_handover?.visible_condition || "")}" placeholder="e.g. Clean exterior, dusty bumper" /></div>
              <div class="field"><label>Existing Scratches / Damage</label><input type="text" name="existing_damage" value="${esc(b.vehicle_handover?.existing_damage || "")}" placeholder="e.g. Minor scratch on left fender" /></div>
            </div>
            <div class="form-grid-2">
              <div class="field"><label>Accessories / Keys Received</label><input type="text" name="accessories_keys" value="${esc(b.vehicle_handover?.accessories_keys || "")}" placeholder="e.g. 1 remote key, spare wheel" /></div>
              <div class="field"><label>Return Condition (when handing back)</label><input type="text" name="return_condition" value="${esc(b.vehicle_handover?.return_condition || "")}" placeholder="Optional — fill at vehicle return" /></div>
            </div>
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;margin-bottom:10px;">
              <input type="checkbox" name="test_drive_authorized" ${b.vehicle_handover?.test_drive_authorized ? "checked" : ""} />
              <span>Customer verbally consented to short test-drive (customer can also confirm in portal)</span>
            </label>
            <button type="submit" class="btn btn-primary btn-sm">Save Vehicle Handover Record</button>
          </form>
        ` : ""}

        <!-- PANEL A: Structured Diagnosis Report -->
        ${openPanel === "diag" && !isRepairDone ? `
          <form class="card ws-diag-form" data-code="${esc(code)}" style="margin-top:12px;background:#fcfbf9;">
            <h4 class="card-title" style="margin-bottom:12px;">${bi("Structured Diagnosis Report", "গাড়ি পরীক্ষার রিপোর্ট")}</h4>
            <div class="form-grid-2">
              <div class="field">
                <label>Diagnosis outcome</label>
                <select name="outcome_type" class="diag-outcome-sel" required>
                  <option value="IMMEDIATE_REPAIR_POSSIBLE">1. Immediate repair possible on spot</option>
                  <option value="PARTS_REQUIRED">2. Spare parts procurement required</option>
                  <option value="SPECIALIST_TOOLS_REQUIRED">3. Specialist tools / scanner required</option>
                  <option value="WORKSHOP_TRANSFER_REQUIRED">4. Workshop bay transfer / towing required</option>
                  <option value="ROOT_CAUSE_NOT_IDENTIFIED">5. Root cause NOT identified yet (further test needed)</option>
                </select>
              </div>
              <div class="field">
                <label>Estimated repair labour/parts cost (BDT)</label>
                <input type="number" name="estimated_repair_cost" min="0" value="0" required />
              </div>
            </div>
            <div class="form-grid-2">
              <div class="field">
                <label>Inspection findings (কী সমস্যা পাওয়া গেছে)</label>
                <textarea name="findings" placeholder="Document exact mechanical/electrical findings..." required></textarea>
              </div>
              <div class="field">
                <label>Checks performed (কী কী পরীক্ষা করা হয়েছে)</label>
                <textarea name="checks_performed" placeholder="e.g. Multimeter voltage check, compression test, OBD scan..." required></textarea>
              </div>
            </div>
            <div class="form-grid-2">
              <div class="field">
                <label>Recommended work</label>
                <input type="text" name="recommended_work" placeholder="Recommended repair action" required />
              </div>
              <div class="field">
                <label>Required parts / specialist equipment (optional)</label>
                <input type="text" name="required_parts" placeholder="e.g. Fuel pump relay, NGK spark plug" />
              </div>
            </div>
            <div class="field">
              <label>Next diagnostic step (Mandatory if root cause NOT identified)</label>
              <input type="text" name="next_diagnostic_step" placeholder="Required if outcome #5 selected" />
            </div>
            <button type="submit" class="btn btn-primary">Save diagnosis report</button>
          </form>
        ` : ""}

        <!-- PANEL B: Structured Line-Item Quotation Builder -->
        ${openPanel === "quote" && !isRepairDone ? `
          <div class="card ws-quote-builder" data-code="${esc(code)}" style="margin-top:12px;background:#fcfbf9;">
            <div class="card-header">
              <div>
                <h4 class="card-title bn-text">${bi("Itemized Quotation", "বিস্তারিত বিল তৈরি করুন")}</h4>
                <p class="card-sub">Visit fee (${bdt(b.visit_fee)}) and Diagnosis fee (${bdt(b.diagnosis_fee)}) are preserved automatically. Totals are calculated on the server.</p>
              </div>
              <span class="badge badge-steel">Approved so far: ${bdt(b.approved_total)}</span>
            </div>

            <div style="font-weight:600;font-size:13px;margin-bottom:8px;">${bi("Spare Parts", "পার্টসের তালিকা (Part Name | Qty | Unit Price BDT)")}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
              <button type="button" class="btn btn-secondary btn-xs ws-quote-preset" data-code="${esc(code)}" data-pname="Engine Oil + Filter Pack (Standard)" data-pprice="1200" data-lprice="300">+ Oil &amp; Filter Preset</button>
              <button type="button" class="btn btn-secondary btn-xs ws-quote-preset" data-code="${esc(code)}" data-pname="Front Brake Pad Set (OEM)" data-pprice="850" data-lprice="250">+ Brake Pad Preset</button>
              <button type="button" class="btn btn-secondary btn-xs ws-quote-preset" data-code="${esc(code)}" data-pname="Spark Plug / Battery Check (Genuine)" data-pprice="400" data-lprice="200">+ Ignition Preset</button>
            </div>
            <div class="quote-parts-rows" data-code="${esc(code)}">
              ${draft.parts.map((p, idx) => `
                <div style="display:grid;grid-template-columns:2fr 90px 130px 40px;gap:8px;margin-bottom:8px;">
                  <input type="text" class="qp-name" data-idx="${idx}" value="${esc(p.part_name)}" placeholder="Part name (e.g. Brake pad set)" />
                  <input type="number" class="qp-qty" data-idx="${idx}" min="1" max="500" value="${esc(p.quantity)}" placeholder="Qty" />
                  <input type="number" class="qp-price" data-idx="${idx}" min="0" value="${esc(p.unit_price)}" placeholder="Unit ৳" />
                  <button type="button" class="btn btn-danger btn-sm qp-del" data-idx="${idx}">×</button>
                </div>
              `).join("")}
            </div>
            <button type="button" class="btn btn-secondary btn-sm ws-add-part-row" data-code="${esc(code)}" style="margin-bottom:16px;">+ Add spare part row</button>

            <div style="font-weight:600;font-size:13px;margin-bottom:8px;">${bi("Repair Labour", "মজুরির বিবরণ (Description | Charge BDT)")}</div>
            <div class="quote-labor-rows" data-code="${esc(code)}">
              ${draft.labors.map((l, idx) => `
                <div style="display:grid;grid-template-columns:1fr 150px 40px;gap:8px;margin-bottom:8px;">
                  <input type="text" class="ql-desc" data-idx="${idx}" value="${esc(l.description)}" placeholder="Labour work description" />
                  <input type="number" class="ql-charge" data-idx="${idx}" min="0" value="${esc(l.charge)}" placeholder="Charge ৳" />
                  <button type="button" class="btn btn-danger btn-sm ql-del" data-idx="${idx}">×</button>
                </div>
              `).join("")}
            </div>
            <button type="button" class="btn btn-secondary btn-sm ws-add-labor-row" data-code="${esc(code)}" style="margin-bottom:16px;">+ Add labour row</button>

            <div class="form-grid-2">
              <div class="field">
                <label>Additional visit / transport charge (BDT)</label>
                <input type="number" class="q-transport" min="0" value="${esc(draft.transport)}" />
              </div>
              <div class="field">
                <label>Specialist inspection charge (BDT)</label>
                <input type="number" class="q-inspection" min="0" value="${esc(draft.inspection)}" />
              </div>
            </div>

            <div class="field">
              <label>Clear explanation for customer (কেন এই খরচ প্রয়োজন — বাধ্যতামূলক)</label>
              <input type="text" class="q-reason" value="${esc(draft.reason)}" placeholder="Explain parts brand, warranty, and why this work is needed..." />
            </div>

            <button type="button" class="btn btn-primary ws-submit-quote-btn" data-code="${esc(code)}">Send quotation for customer consent</button>
          </div>
        ` : ""}

        <!-- PANEL C: Second Visit & Additional Transportation -->
        ${openPanel === "second_visit" && !isRepairDone ? `
          <form class="card ws-sv-form" data-code="${esc(code)}" style="margin-top:12px;background:#fcfbf9;">
            <h4 class="card-title bn-text" style="margin-bottom:8px;">${bi("Request Second Visit", "দ্বিতীয় ভিজিট ও যাতায়াত অনুমোদন")}</h4>
            <p class="card-sub" style="margin-bottom:14px;">Note: Duplicate diagnosis fees are never charged. If the workshop forgot standard tools or accepted outside capability, additional transport is automatically forced to ৳0.</p>
            <div class="form-grid-2">
              <div class="field">
                <label>Reason for second visit</label>
                <select name="reason_category">
                  <option value="UNAVAILABLE_PARTS">Unavailable rare spare parts</option>
                  <option value="SPECIALIST_EQUIPMENT_NEEDED">Heavy / specialist equipment required</option>
                  <option value="WORKSHOP_BAY_TRANSFER">Transfer to workshop lift / bay</option>
                  <option value="CUSTOMER_RESCHEDULED">Customer requested later time</option>
                  <option value="WORKSHOP_FORGOT_STANDARD_TOOLS">Workshop forgot standard tools (৳0 transport)</option>
                  <option value="OUTSIDE_DECLARED_CAPABILITY">Outside workshop capability (৳0 transport)</option>
                </select>
              </div>
              <div class="field">
                <label>Responsibility classification</label>
                <select name="fault_party">
                  <option value="GENUINE_PARTS_OR_EQUIPMENT">Genuine parts / specialist gear needed</option>
                  <option value="CUSTOMER_REQUESTED">Customer requested reschedule</option>
                  <option value="WORKSHOP_FORGOT_TOOLS">Workshop oversight / forgot tools (৳0 transport)</option>
                  <option value="OUTSIDE_DECLARED_CAPABILITY">Outside declared capability (৳0 transport)</option>
                </select>
              </div>
            </div>
            <div class="form-grid-3">
              <div class="field">
                <label>Expected return time / ETA</label>
                <input type="text" name="expected_return_slot" placeholder="e.g. Today 5:30 PM" required />
              </div>
              <div class="field">
                <label>Additional transport fee (BDT)</label>
                <input type="number" name="additional_transport_fee" min="0" value="200" />
              </div>
              <div class="field">
                <label>Updated repair labour total (BDT)</label>
                <input type="number" name="additional_labor" min="0" value="${Number(b.labor_cost || 0)}" />
              </div>
            </div>
            <div class="field">
              <label>Detailed explanation for customer</label>
              <textarea name="explanation" placeholder="Explain what part/tool is needed and when you will return..." required></textarea>
            </div>
            <button type="submit" class="btn btn-primary">Send second-visit request to customer</button>
          </form>
        ` : ""}

        <!-- PANEL D: Complete Repair with Customer 4-Digit OTP -->
        ${openPanel === "complete" && !isRepairDone ? `
          <form class="card ws-complete-form" data-code="${esc(code)}" style="margin-top:12px;background:var(--teal-soft);border-color:rgba(22,101,52,0.3);" novalidate>
            <h4 class="card-title bn-text" style="margin-bottom:8px;">${bi("Complete Repair with Customer OTP", "কাজ সম্পন্ন করুন")}</h4>
            <p class="card-sub" style="margin-bottom:14px;">Both an After-Service photo and completion notes are mandatory. Once OTP is verified, status immediately changes to Repair Completed + Payment Pending.</p>
            <div class="alert alert-red ws-complete-err" style="display:none;"></div>
            ${!b.after_photo_path ? `
              <div class="field">
                <label>${bi("Upload After-Service Photo (mandatory", "কাজের পরের ছবি)")}</label>
                <input type="file" name="after_file" accept="image/png,image/jpeg,image/webp" required />
              </div>
            ` : `<div class="badge badge-green" style="margin-bottom:12px;">${window.MECH_UI.icon("check", 13)} After-service photo already uploaded</div>`}
            <div class="form-grid-2">
              <div class="field">
                <label>Customer's 4-digit completion OTP (কাস্টমারের ৪-সংখ্যার OTP)</label>
                <input type="text" name="otp" inputmode="numeric" maxlength="4" placeholder="e.g. 4819" class="mono" style="font-size:18px;letter-spacing:4px;" required />
              </div>
              <div class="field">
                <label>Repair completion notes (কী কাজ সম্পন্ন হয়েছে)</label>
                <input type="text" name="completion_notes" value="${esc(b.completion_notes || "")}" placeholder="Summary of parts installed & tests passed" required />
              </div>
            </div>
            <button type="submit" class="btn btn-success btn-lg ws-complete-submit-btn">Verify OTP &amp; mark repair completed</button>
          </form>
        ` : ""}

        <div class="card-muted" style="margin-top:12px;">
          <div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">Customer &harr; Workshop Chat (${(b.messages || []).length})</div>
          <div style="max-height:130px;overflow-y:auto;display:flex;flex-direction:column;gap:4px;margin-bottom:8px;">
            ${(b.messages || []).map((m) => `<div style="font-size:12px;"><strong>${esc(m.sender_name)} (${esc(m.sender_role)}):</strong> ${esc(m.message)}</div>`).join("") || `<div style="font-size:12px;color:var(--muted);">No messages yet.</div>`}
          </div>
          <form class="ws-chat-form" data-code="${esc(code)}" style="display:flex;gap:6px;">
            <input type="text" name="msg" placeholder="Reply to customer (ETA, gate, parts)..." style="flex:1;" />
            <button type="submit" class="btn btn-secondary btn-sm">Send</button>
          </form>
        </div>
      </section>
    `;
  }

  function syncDraftFromDom(cardEl, code) {
    const draft = state.quoteDrafts[code];
    if (!draft || !cardEl) return;
    const builder = cardEl.querySelector(".ws-quote-builder");
    if (!builder) return;
    draft.parts = Array.from(builder.querySelectorAll(".qp-name")).map((el, idx) => ({
      part_name: el.value,
      quantity: builder.querySelector(`.qp-qty[data-idx="${idx}"]`)?.value || 1,
      unit_price: builder.querySelector(`.qp-price[data-idx="${idx}"]`)?.value || "",
    }));
    draft.labors = Array.from(builder.querySelectorAll(".ql-desc")).map((el, idx) => ({
      description: el.value,
      charge: builder.querySelector(`.ql-charge[data-idx="${idx}"]`)?.value || "",
    }));
    draft.transport = builder.querySelector(".q-transport")?.value || 0;
    draft.inspection = builder.querySelector(".q-inspection")?.value || 0;
    draft.reason = builder.querySelector(".q-reason")?.value || "";
  }

  function bindActiveJobCardEvents(main) {
    main.querySelectorAll(".ws-prog-btn").forEach((btn) => {
      btn.onclick = async () => {
        const code = btn.dataset.code;
        const st = btn.dataset.st;
        btn.disabled = true;
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${code}/status`, {
            method: "PATCH",
            body: JSON.stringify({ repair_status: st }),
          });
          showToast(`Updated ${code} -> ${st.replace(/_/g, " ")}`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-confirm-est-btn").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${btn.dataset.code}/confirm-estimate`, { method: "POST", body: "{}" });
          showToast("Initial estimate confirmed.");
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-handover-form").forEach((form) => {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const code = form.dataset.code;
        const fd = new FormData(form);
        const payload = {
          odometer_km: fd.get("odometer_km") ? Number(fd.get("odometer_km")) : null,
          fuel_level: fd.get("fuel_level"),
          visible_condition: fd.get("visible_condition"),
          existing_damage: fd.get("existing_damage"),
          accessories_keys: fd.get("accessories_keys"),
          return_condition: fd.get("return_condition"),
          test_drive_authorized: !!form.querySelector("input[name='test_drive_authorized']")?.checked,
        };
        const subBtn = form.querySelector("button[type='submit']");
        if (subBtn) subBtn.disabled = true;
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${code}/handover`, { method: "POST", body: JSON.stringify(payload) });
          state.openPanelByJob[code] = "";
          showToast(`Vehicle handover saved for ${code}. Customer notified.`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          if (subBtn) subBtn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-photo-input").forEach((inp) => {
      inp.onchange = async (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;
        const code = inp.dataset.code;
        const ptype = inp.dataset.ptype;
        state.isMutating = true;
        try {
          const dataUrl = await readFileAsDataUrl(file);
          const res = await api(`/api/bookings/${code}/photos`, {
            method: "POST",
            body: JSON.stringify({ photo_type: ptype, photo_data: dataUrl, caption: `${ptype} uploaded by workshop` }),
          });
          showToast(`${ptype.replace(/_/g, " ")} uploaded.`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderMain(); }
        } catch (err) {
          showToast(err.message);
        } finally {
          state.isMutating = false;
        }
      };
    });

    main.querySelectorAll(".ws-panel-toggle").forEach((btn) => {
      btn.onclick = () => {
        const code = btn.dataset.code;
        const cardEl = main.querySelector(`[data-job-card="${code}"]`);
        syncDraftFromDom(cardEl, code);
        state.openPanelByJob[code] = state.openPanelByJob[code] === btn.dataset.panel ? "" : btn.dataset.panel;
        renderMain();
      };
    });

    // Diagnosis form
    main.querySelectorAll(".ws-diag-form").forEach((form) => {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const code = form.dataset.code;
        const subBtn = form.querySelector("button[type='submit']");
        if (subBtn) subBtn.disabled = true;
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${code}/diagnosis`, {
            method: "POST",
            body: JSON.stringify({
              outcome_type: form.elements.outcome_type.value,
              estimated_repair_cost: Number(form.elements.estimated_repair_cost.value || 0),
              findings: form.elements.findings.value.trim(),
              checks_performed: form.elements.checks_performed.value.trim(),
              recommended_work: form.elements.recommended_work.value.trim(),
              required_parts: form.elements.required_parts.value.trim(),
              next_diagnostic_step: form.elements.next_diagnostic_step.value.trim(),
            }),
          });
          state.openPanelByJob[code] = "";
          showToast("Structured diagnosis report saved and shared with customer.");
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          if (subBtn) subBtn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });

    // Dynamic Quotation Builder rows
    main.querySelectorAll(".ws-add-part-row").forEach((btn) => {
      btn.onclick = () => {
        const code = btn.dataset.code;
        syncDraftFromDom(main.querySelector(`[data-job-card="${code}"]`), code);
        state.quoteDrafts[code].parts.push({ part_name: "", quantity: 1, unit_price: "" });
        renderMain();
      };
    });

    main.querySelectorAll(".ws-add-labor-row").forEach((btn) => {
      btn.onclick = () => {
        const code = btn.dataset.code;
        syncDraftFromDom(main.querySelector(`[data-job-card="${code}"]`), code);
        state.quoteDrafts[code].labors.push({ description: "", charge: "" });
        renderMain();
      };
    });

    main.querySelectorAll(".ws-quote-builder").forEach((builder) => {
      const code = builder.dataset.code;
      const cardEl = main.querySelector(`[data-job-card="${code}"]`);
      builder.querySelectorAll(".qp-del").forEach((delBtn) => {
        delBtn.onclick = () => {
          syncDraftFromDom(cardEl, code);
          state.quoteDrafts[code].parts.splice(Number(delBtn.dataset.idx), 1);
          renderMain();
        };
      });
      builder.querySelectorAll(".ql-del").forEach((delBtn) => {
        delBtn.onclick = () => {
          syncDraftFromDom(cardEl, code);
          state.quoteDrafts[code].labors.splice(Number(delBtn.dataset.idx), 1);
          renderMain();
        };
      });
    });

    main.querySelectorAll(".ws-submit-quote-btn").forEach((btn) => {
      btn.onclick = async () => {
        const code = btn.dataset.code;
        const cardEl = main.querySelector(`[data-job-card="${code}"]`);
        syncDraftFromDom(cardEl, code);
        const d = state.quoteDrafts[code];

        const partItems = d.parts
          .filter((p) => String(p.part_name || "").trim() !== "")
          .map((p) => ({
            part_name: String(p.part_name).trim(),
            quantity: Number(p.quantity || 1),
            unit_price: Number(p.unit_price || 0),
          }));

        const laborItems = d.labors
          .filter((l) => String(l.description || "").trim() !== "")
          .map((l) => ({
            description: String(l.description).trim(),
            charge: Number(l.charge || 0),
          }));

        btn.disabled = true;
        const origTxt = btn.textContent;
        btn.textContent = "Sending quotation...";
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${code}/quotations`, {
            method: "POST",
            body: JSON.stringify({
              part_items: partItems,
              labor_items: laborItems,
              additional_visit_fee: Number(d.transport || 0),
              inspection_charge: Number(d.inspection || 0),
              reason: String(d.reason || "").trim(),
            }),
          });
          state.openPanelByJob[code] = "";
          delete state.quoteDrafts[code];
          showToast("Itemized quotation sent to customer & synced with Admin!");
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderSidebar(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
          btn.textContent = origTxt;
        } finally {
          state.isMutating = false;
        }
      };
    });

    // Second Visit submit
    main.querySelectorAll(".ws-sv-form").forEach((form) => {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const code = form.dataset.code;
        const subBtn = form.querySelector("button[type='submit']");
        if (subBtn) subBtn.disabled = true;
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${code}/second-visit`, {
            method: "POST",
            body: JSON.stringify({
              reason_category: form.elements.reason_category.value,
              fault_party: form.elements.fault_party.value,
              expected_return_slot: form.elements.expected_return_slot.value.trim(),
              additional_transport_fee: Number(form.elements.additional_transport_fee.value || 0),
              additional_labor: Number(form.elements.additional_labor.value || 0),
              explanation: form.elements.explanation.value.trim(),
            }),
          });
          state.openPanelByJob[code] = "";
          showToast("Second-visit request sent for customer approval.");
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderSidebar(); renderMain(); }
        } catch (err) {
          showToast(err.message);
          if (subBtn) subBtn.disabled = false;
        } finally {
          state.isMutating = false;
        }
      };
    });

    // Complete w/ OTP submit
    main.querySelectorAll(".ws-complete-form").forEach((form) => {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const code = form.dataset.code;
        const errBox = form.querySelector(".ws-complete-err");
        const submitBtn = form.querySelector(".ws-complete-submit-btn");
        const showFormErr = (m) => {
          if (errBox) { errBox.textContent = m; errBox.style.display = "block"; }
          showToast(m);
        };
        if (errBox) errBox.style.display = "none";

        const otpVal = normalizeOtpClient(form.elements.otp.value);
        const notesVal = form.elements.completion_notes.value.trim();
        if (!/^\d{4}$/.test(otpVal)) {
          return showFormErr("Please enter the customer's exact 4-digit numeric OTP.");
        }
        if (!notesVal) {
          return showFormErr("Please enter repair completion notes before submitting.");
        }

        let afterData = "";
        if (form.elements.after_file) {
          if (!form.elements.after_file.files || !form.elements.after_file.files[0]) {
            return showFormErr("Please attach an After-Service photo before verifying OTP.");
          }
          try {
            afterData = await readFileAsDataUrl(form.elements.after_file.files[0]);
          } catch (err) {
            return showFormErr(err.message);
          }
        }

        if (submitBtn) { submitBtn.disabled = true; submitBtn.textContent = "Verifying OTP..."; }
        state.isMutating = true;
        try {
          const res = await api(`/api/bookings/${code}/submit-completion`, {
            method: "POST",
            body: JSON.stringify({
              otp: otpVal,
              completion_notes: notesVal,
              after_photo_data: afterData,
            }),
          });
          state.openPanelByJob[code] = "";
          showToast(`OTP verified! ${code} is now marked Repair Completed + Payment Pending.`);
          if (res.booking) applyBookingPatch(res.booking);
          else { await refreshWorkshopFeed(); renderSidebar(); renderMain(); }
        } catch (err) {
          showFormErr(err.message);
          if (submitBtn) { submitBtn.disabled = false; submitBtn.textContent = "Verify OTP & mark repair completed"; }
        } finally {
          state.isMutating = false;
        }
      };
    });

    // Confirm Payment Received (Immediate PAID + COMPLETED)
    main.querySelectorAll(".ws-record-cash-btn").forEach((btn) => {
      btn.onclick = async () => {
        const origTxt = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Confirming payment...";
        state.isMutating = true;
        try {
          const res = await api(`/api/workshop/bookings/${btn.dataset.code}/confirm-payment`, { method: "POST", body: JSON.stringify({ old_parts_returned: true }) });
          showToast("Payment confirmed! Order PAID & Disbursed across all 3 portals.");
          if (res.booking) applyBookingPatch(res.booking);
          refreshWorkshopFeed().then(() => { renderSidebar(); renderMain(); }).catch(() => {});
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
          btn.textContent = origTxt;
        } finally {
          state.isMutating = false;
        }
      };
    });
  }

  // ── 4. Quotations Tab ────────────────────────────────────────────────────
  function renderWsQuotations(main) {
    const allQ = [];
    state.allAssignedJobs.forEach((b) => {
      (b.quotation_versions || []).forEach((qv) => {
        allQ.push({ booking: b, qv });
      });
    });
    allQ.sort((a, b) => (b.qv.id || 0) - (a.qv.id || 0));

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title bn-text">${bi("Quotations", "সকল কোটেশন তালিকা")} (${allQ.length})</h1>
          <p class="portal-page-sub">Every version (V1, V2, V3...) preserved with customer approval status.</p>
        </div>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Booking &amp; Version</th>
              <th>Customer &amp; Vehicle</th>
              <th>Reason &amp; Customer Note</th>
              <th>Status</th>
              <th class="num-col">Proposed Total</th>
            </tr>
          </thead>
          <tbody>
            ${allQ.length === 0 ? `<tr><td colspan="5">No quotations recorded yet.</td></tr>` : allQ.map(({ booking, qv }) => `
              <tr>
                <td class="mono"><strong>${esc(booking.booking_code)}</strong> · V${qv.version_num}</td>
                <td>${esc(booking.customer_name)}<div style="font-size:12px;color:var(--muted);">${esc(booking.vehicle_model || booking.vehicle_type)}</div></td>
                <td>
                  <div>${esc(qv.reason)}</div>
                  ${qv.customer_note ? `<div style="font-size:12px;color:var(--mech-copper);margin-top:2px;">Customer note: ${esc(qv.customer_note)}</div>` : ""}
                </td>
                <td>${statusBadge(qv.status)}</td>
                <td class="num-col">${bdt(qv.new_total)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  // ── 5. Work History Tab ──────────────────────────────────────────────────
  function renderWsHistory(main) {
    const list = getHistoryJobs();
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title bn-text">${bi("Work history", "সম্পন্ন কাজের তালিকা")} (${list.length})</h1>
          <p class="portal-page-sub">Completed and closed bookings with approved bill, photos, and customer ratings.</p>
        </div>
      </div>
      ${list.length === 0
        ? `<div class="card"><p class="card-sub">No completed jobs yet.</p></div>`
        : `<div style="display:flex;flex-direction:column;gap:14px;">
            ${list.map((b) => `
              <div class="card">
                <div class="card-header">
                  <div>
                    <strong class="mono">${esc(b.booking_code)}</strong> · ${statusBadge(b.status)} ${statusBadge(b.payment_status)}
                    <div style="font-weight:500;margin-top:4px;">${esc(b.vehicle_model || b.vehicle_type)} — ${esc(b.issue_category)}</div>
                    <div style="font-size:12.5px;color:var(--muted);margin-top:2px;">Customer: ${esc(b.customer_name)} · Completed notes: ${esc(b.completion_notes || "N/A")}</div>
                  </div>
                  <div class="mono" style="font-size:18px;font-weight:600;">${bdt(b.approved_total)}</div>
                </div>
                ${b.rating_score ? `<div style="font-size:13px;color:var(--teal);">Customer rating: <strong>${b.rating_score}/5</strong> — "${esc(b.rating_comment || "")}"</div>` : ""}
              </div>
            `).join("")}
          </div>`
      }
    `;
  }

  // ── 6. Earnings & Settlements Tab ────────────────────────────────────────
  function renderWsEarnings(main) {
    const sets = state.settlements || [];
    const fs = state.financialSummary || {};
    const totalGross = fs.gross_completed ?? sets.reduce((acc, s) => acc + Number(s.gross_amount || 0), 0);
    const totalComm = fs.commission_owed ?? sets.reduce((acc, s) => acc + Number(s.platform_commission || 0), 0);
    const totalNet = fs.workshop_net ?? sets.reduce((acc, s) => acc + Number(s.net_shop_payout || 0), 0);
    const commPaid = fs.commission_paid ?? 0;
    const commOut = fs.commission_outstanding ?? Math.max(0, totalComm - commPaid);
    const cfg = fs.commission_config || {};

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title bn-text">Earnings &amp; ${bi("settlements", "আয় ও হিসাব")}</h1>
          <p class="portal-page-sub">Payout account: <strong>${esc(state.shop.payout_account || "bKash / Bank")}</strong> · Settlement cycle: <strong>${esc(cfg.settlement_cycle || "weekly")}</strong></p>
        </div>
      </div>

      <div class="stat-row-5">
        <div class="stat-card"><div class="stat-label">Gross completed revenue</div><div class="stat-value">${bdt(totalGross)}</div></div>
        <div class="stat-card"><div class="stat-label">MECH commission</div><div class="stat-value">${bdt(totalComm)}</div></div>
        <div class="stat-card"><div class="stat-label">Workshop net amount</div><div class="stat-value">${bdt(totalNet)}</div></div>
        <div class="stat-card"><div class="stat-label">Commission paid</div><div class="stat-value">${bdt(commPaid)}</div></div>
        <div class="stat-card"><div class="stat-label">Outstanding commission</div><div class="stat-value">${bdt(commOut)}</div></div>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Booking</th>
              <th class="num-col">Gross Bill</th>
              <th class="num-col">Commission</th>
              <th class="num-col">Net Payout</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            ${sets.length === 0 ? `<tr><td colspan="5">Completed &amp; paid bookings appear here for settlement.</td></tr>` : sets.map((s) => `
              <tr>
                <td class="mono">${esc(s.booking_code)}</td>
                <td class="num-col">${bdt(s.gross_amount)}</td>
                <td class="num-col">${bdt(s.platform_commission)}</td>
                <td class="num-col"><strong>${bdt(s.net_shop_payout)}</strong></td>
                <td>${statusBadge(s.status)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  // ── 7. Customer Reviews & Workshop Replies ───────────────────────────────
  function renderWsReviews(main) {
    const revs = state.reviews || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Customer Reviews (${revs.length})</h1>
          <p class="portal-page-sub">Respond professionally to verified customer reviews from completed jobs.</p>
        </div>
      </div>
      ${revs.length === 0
        ? `<div class="card"><p class="card-sub">No customer reviews yet. Complete jobs to earn verified ratings.</p></div>`
        : revs.map((rv) => `
          <div class="card" style="margin-bottom:12px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <div><strong class="mono">${esc(rv.booking_code)}</strong> · ${esc(rv.customer_name)} <span class="badge">${esc(rv.service_mode)}</span></div>
              <strong class="mono" style="color:var(--mech-copper);" style="display:inline-flex;align-items:center;gap:4px;">${window.MECH_UI.icon("star", 12)} ${rv.rating_score}/5</strong>
            </div>
            <p style="margin:8px 0;font-size:13.5px;" data-i18n-skip="1">${esc(rv.rating_comment || "No written comment.")}</p>
            ${rv.workshop_reply ? `<div class="alert alert-green" style="font-size:12.5px;margin-bottom:8px;" data-i18n-skip="1"><strong>Your reply:</strong> ${esc(rv.workshop_reply)}</div>` : ""}
            <form class="ws-review-reply-form" data-code="${esc(rv.booking_code)}" style="display:flex;gap:8px;flex-wrap:wrap;">
              <input type="text" name="reply" value="${esc(rv.workshop_reply || "")}" placeholder="Write a polite response to this review..." style="flex:1;min-width:220px;" required />
              <button type="submit" class="btn btn-primary btn-sm">${rv.workshop_reply ? "Update Reply" : "Post Reply"}</button>
            </form>
          </div>
        `).join("")
      }
    `;
    main.querySelectorAll(".ws-review-reply-form").forEach((form) => {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const reply = form.querySelector("input[name='reply']").value.trim();
        const code = form.dataset.code;
        try {
          await api(`/api/workshop/reviews/${code}/reply`, {
            method: "POST",
            body: JSON.stringify({ reply }),
          });
          const rvItem = (state.reviews || []).find((x) => x.booking_code === code);
          if (rvItem) rvItem.workshop_reply = reply;
          showToast("Review reply saved!");
          renderWsReviews(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 8. Workshop Profile, Gallery & Internal Mechanics (No Technician Portal!) ──
  function renderWsProfile(main) {
    const sh = state.shop;
    const mechs = sh.mechanics || [];
    const gal = sh.gallery || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Workshop Profile &amp; Operations</h1>
          <p class="portal-page-sub">Manage your public marketplace storefront, capacity, hours, gallery, and internal mechanics.</p>
        </div>
      </div>

      <form id="wsProfileForm" class="card" style="margin-bottom:18px;">
        <h3 class="card-title" style="margin-bottom:12px;">Public Profile &amp; Capacity</h3>
        <div class="form-grid-2">
          <div class="field"><label>Workshop Name</label><input type="text" name="shop_name" value="${esc(sh.shop_name)}" required /></div>
          <div class="field"><label>Operating Hours</label><input type="text" name="operating_hours" value="${esc(sh.operating_hours || "8:00 AM - 11:00 PM")}" /></div>
        </div>
        <div class="form-grid-2">
          <div class="field"><label>Workshop Address</label><input type="text" name="address" value="${esc(sh.address)}" required /></div>
          <div class="field"><label>Payout Account (Bank / Primary)</label><input type="text" name="payout_account" value="${esc(sh.payout_account || "")}" /></div>
        </div>
        <div class="form-grid-2">
          <div class="field"><label>Workshop bKash Number (Shown to Customers)</label><input type="tel" name="bkash_number" value="${esc(sh.bkash_number || "")}" placeholder="017XXXXXXXX" /></div>
          <div class="field"><label>Workshop Nagad Number (Shown to Customers)</label><input type="tel" name="nagad_number" value="${esc(sh.nagad_number || "")}" placeholder="017XXXXXXXX" /></div>
        </div>
        <div class="form-grid-3">
          <div class="field"><label>Max Active Jobs (Capacity)</label><input type="number" name="max_active_jobs" min="1" max="50" value="${sh.max_active_jobs || 5}" /></div>
          <div class="field"><label>SOS Response Window (mins)</label><input type="number" name="response_window_mins" min="3" max="60" value="${sh.response_window_mins || 10}" /></div>
          <div class="field"><label>Estimated Arrival ETA (mins)</label><input type="number" name="avg_eta_mins" min="10" max="180" value="${sh.avg_eta_mins || 35}" /></div>
        </div>
        <div class="field"><label>Workshop Description / Bio</label><textarea name="bio" rows="3" data-i18n-skip="1">${esc(sh.bio || "")}</textarea></div>

        <div style="margin:12px 0;">
          <div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">Supported Vehicles &amp; Service Modes</div>
          <div style="display:flex;gap:14px;flex-wrap:wrap;font-size:13px;">
            <label><input type="checkbox" name="supports_car" ${sh.supports_car ? "checked" : ""} /> Cars</label>
            <label><input type="checkbox" name="supports_bike" ${sh.supports_bike ? "checked" : ""} /> Motorcycles</label>
            <label><input type="checkbox" name="supports_sos" ${sh.supports_sos ? "checked" : ""} /> SOS Roadside</label>
            <label><input type="checkbox" name="supports_home" ${sh.supports_home ? "checked" : ""} /> In-Home</label>
            <label><input type="checkbox" name="supports_in_workshop" ${sh.supports_in_workshop ? "checked" : ""} /> In-Workshop</label>
          </div>
        </div>

        <div style="margin:12px 0;">
          <div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">Repair Capabilities</div>
          <div style="display:flex;gap:10px;flex-wrap:wrap;font-size:12.5px;">
            ${ALL_CAPS.map((cap) => `<label style="padding:4px 8px;border:1px solid var(--border);border-radius:8px;"><input type="checkbox" name="cap" value="${cap}" ${(sh.capabilities || []).includes(cap) ? "checked" : ""} /> ${esc(cap.replace(/_/g, " "))}</label>`).join("")}
          </div>
        </div>

        <div class="form-grid-3" style="margin-top:12px;">
          <div class="field"><label>Upload Logo (optional)</label><input type="file" id="wsLogoFile" accept="image/png,image/jpeg,image/webp" /></div>
          <div class="field"><label>Upload Cover Photo (optional)</label><input type="file" id="wsCoverFile" accept="image/png,image/jpeg,image/webp" /></div>
          <div class="field"><label>Trade License / NID Photo</label><input type="file" id="wsLicenseFile" accept="image/png,image/jpeg,image/webp" /></div>
        </div>

        <button type="submit" class="btn btn-primary">Save Workshop Profile</button>
      </form>

      <form id="wsPasswordForm" class="card" style="margin-bottom:18px;">
        <h3 class="card-title" style="margin-bottom:10px;">Change Workshop Password</h3>
        <div class="form-grid-3" style="align-items:end;">
          <div class="field"><label>Current Password</label><input type="password" name="current_password" required /></div>
          <div class="field"><label>New Password (8+ chars)</label><input type="password" name="new_password" minlength="8" required /></div>
          <div class="field"><button type="submit" class="btn btn-secondary">Update Password</button></div>
        </div>
      </form>

      <div class="grid-2">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:8px;">Workshop Gallery (${gal.length}/8)</h3>
          <div class="ws-gallery-grid" style="margin-bottom:10px;">
            ${gal.map((g) => `<div style="position:relative;"><img src="${esc(g)}" alt="Gallery" /><button type="button" class="btn btn-danger btn-sm ws-del-gal-btn" data-path="${esc(g)}" style="position:absolute;top:4px;right:4px;padding:2px 6px;font-size:11px;">×</button></div>`).join("") || `<p class="card-sub">No gallery photos uploaded yet.</p>`}
          </div>
          <label class="btn btn-secondary btn-sm" style="cursor:pointer;">+ Add Gallery Photo<input type="file" id="wsGalFile" accept="image/png,image/jpeg,image/webp" style="display:none;" /></label>
        </div>

        <div class="card">
          <h3 class="card-title" style="margin-bottom:8px;">Internal Mechanics Roster (${mechs.length})</h3>
          <p class="card-sub" style="margin-bottom:10px;">Manage your workshop's own mechanics internally (no separate mechanic login needed).</p>
          <div style="display:flex;flex-direction:column;gap:6px;margin-bottom:10px;">
            ${mechs.map((m, idx) => `<div class="card-muted" style="padding:8px 10px;display:flex;justify-content:space-between;align-items:center;"><div><strong>${esc(m.name)}</strong> · ${esc(m.specialty || "General")} ${m.phone ? "(" + esc(m.phone) + ")" : ""}</div><button type="button" class="btn btn-danger btn-sm ws-rem-mech-btn" data-idx="${idx}">Remove</button></div>`).join("") || `<p class="card-sub">No internal mechanics listed yet.</p>`}
          </div>
          <form id="wsAddMechForm" style="display:flex;gap:6px;flex-wrap:wrap;">
            <input type="text" name="m_name" placeholder="Mechanic name" required style="flex:1;min-width:120px;" />
            <input type="text" name="m_spec" placeholder="Specialty (e.g. Electrical)" style="flex:1;min-width:120px;" />
            <button type="submit" class="btn btn-secondary btn-sm">+ Add</button>
          </form>
        </div>
      </div>
    `;

    document.getElementById("wsProfileForm").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const caps = Array.from(e.target.querySelectorAll("input[name='cap']:checked")).map((c) => c.value);
      const payload = {
        shop_name: fd.get("shop_name"),
        operating_hours: fd.get("operating_hours"),
        address: fd.get("address"),
        payout_account: fd.get("payout_account"),
        bkash_number: fd.get("bkash_number"),
        nagad_number: fd.get("nagad_number"),
        max_active_jobs: Number(fd.get("max_active_jobs") || 5),
        response_window_mins: Number(fd.get("response_window_mins") || 10),
        avg_eta_mins: Number(fd.get("avg_eta_mins") || 35),
        bio: fd.get("bio"),
        supports_car: !!e.target.querySelector("input[name='supports_car']").checked,
        supports_bike: !!e.target.querySelector("input[name='supports_bike']").checked,
        supports_sos: !!e.target.querySelector("input[name='supports_sos']").checked,
        supports_home: !!e.target.querySelector("input[name='supports_home']").checked,
        supports_in_workshop: !!e.target.querySelector("input[name='supports_in_workshop']").checked,
        capabilities: caps,
      };
      const subBtn = e.target.querySelector("button[type='submit']");
      if (subBtn) subBtn.disabled = true;
      try {
        const logoF = document.getElementById("wsLogoFile")?.files?.[0];
        const coverF = document.getElementById("wsCoverFile")?.files?.[0];
        const licF = document.getElementById("wsLicenseFile")?.files?.[0];
        if (logoF) payload.logo_data = await readFileAsDataUrl(logoF);
        if (coverF) payload.cover_data = await readFileAsDataUrl(coverF);
        if (licF) payload.license_photo_data = await readFileAsDataUrl(licF);
        const res = await api("/api/workshop/profile", { method: "PATCH", body: JSON.stringify(payload) });
        showToast("Workshop profile updated!");
        if (res.shop) applyShopPatch(res.shop);
        else { await refreshWorkshopFeed(); renderWsProfile(main); }
      } catch (err) {
        showToast(err.message);
        if (subBtn) subBtn.disabled = false;
      }
    };

    document.getElementById("wsGalFile")?.addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      try {
        const b64 = await readFileAsDataUrl(f);
        const res = await api("/api/workshop/profile", { method: "PATCH", body: JSON.stringify({ add_gallery_data: b64 }) });
        showToast("Gallery photo added!");
        if (res.shop) applyShopPatch(res.shop);
        else { await refreshWorkshopFeed(); renderWsProfile(main); }
      } catch (err) {
        showToast(err.message);
      }
    });

    main.querySelectorAll(".ws-del-gal-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const res = await api("/api/workshop/profile", { method: "PATCH", body: JSON.stringify({ remove_gallery_path: btn.dataset.path }) });
          if (res.shop) applyShopPatch(res.shop);
          else { await refreshWorkshopFeed(); renderWsProfile(main); }
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    document.getElementById("wsAddMechForm").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const updated = [...(state.shop.mechanics || []), { name: fd.get("m_name").trim(), specialty: fd.get("m_spec").trim() || "General", active: true }];
      try {
        const res = await api("/api/workshop/profile", { method: "PATCH", body: JSON.stringify({ mechanics: updated }) });
        showToast("Internal mechanic added.");
        if (res.shop) applyShopPatch(res.shop);
        else { await refreshWorkshopFeed(); renderSidebar(); renderWsProfile(main); }
      } catch (err) {
        showToast(err.message);
      }
    };

    main.querySelectorAll(".ws-rem-mech-btn").forEach((btn) => {
      btn.onclick = async () => {
        const idx = Number(btn.dataset.idx);
        const updated = (state.shop.mechanics || []).filter((_, i) => i !== idx);
        try {
          const res = await api("/api/workshop/profile", { method: "PATCH", body: JSON.stringify({ mechanics: updated }) });
          if (res.shop) applyShopPatch(res.shop);
          else { await refreshWorkshopFeed(); renderSidebar(); renderWsProfile(main); }
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 9. Dedicated Services & Pricing Tab ──────────────────────────────────
  function renderWsServices(main) {
    const sh = state.shop;
    const cp = sh.custom_pricing || {};
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Services, Modes &amp; Approximate Pricing</h1>
          <p class="portal-page-sub">Configure which vehicles, service modes, and repair specialties customers see on your marketplace storefront.</p>
        </div>
      </div>
      <form id="wsServicesForm" class="card">
        <h3 class="card-title" style="margin-bottom:12px;">Supported Vehicles &amp; Service Modes</h3>
        <div style="display:flex;gap:16px;flex-wrap:wrap;font-size:13.5px;margin-bottom:16px;">
          <label><input type="checkbox" name="supports_car" ${sh.supports_car ? "checked" : ""} /> Cars</label>
          <label><input type="checkbox" name="supports_bike" ${sh.supports_bike ? "checked" : ""} /> Motorcycles</label>
          <label><input type="checkbox" name="supports_sos" ${sh.supports_sos ? "checked" : ""} /> SOS Emergency Roadside</label>
          <label><input type="checkbox" name="supports_home" ${sh.supports_home ? "checked" : ""} /> In-Home Service</label>
          <label><input type="checkbox" name="supports_in_workshop" ${sh.supports_in_workshop ? "checked" : ""} /> In-Workshop Bay</label>
        </div>
        <h3 class="card-title" style="margin-bottom:10px;">Repair Capabilities</h3>
        <div style="display:flex;gap:10px;flex-wrap:wrap;font-size:13px;margin-bottom:16px;">
          ${ALL_CAPS.map((cap) => `<label style="padding:6px 10px;border:1px solid var(--border);border-radius:8px;background:#fff;"><input type="checkbox" name="cap" value="${cap}" ${(sh.capabilities || []).includes(cap) ? "checked" : ""} /> ${esc(cap.replace(/_/g, " "))}</label>`).join("")}
        </div>
        <div class="form-grid-2">
          <div class="field"><label>Approximate Inspection Fee (BDT)</label><input type="number" min="0" name="inspection_fee" value="${cp.inspection_fee ?? ""}" placeholder="e.g. 200" /></div>
          <div class="field"><label>Max Active Jobs Capacity</label><input type="number" min="1" max="50" name="max_active_jobs" value="${sh.max_active_jobs || 5}" /></div>
        </div>
        <button type="submit" class="btn btn-primary">Save Service Capabilities</button>
      </form>

      <div class="card" style="margin-top:18px;">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
          <div>
            <h3 class="card-title">Custom Per-Problem Pricing</h3>
            <p class="card-sub">${sh.allow_custom_pricing ? "Admin enabled Custom Problem Pricing for your workshop. Set your own BDT rates per vehicle issue below." : "Managed by MECH Admin standard rates. Ask Admin to enable Custom Problem Pricing if needed."}</p>
          </div>
          <span class="badge ${sh.allow_custom_pricing ? "badge-green" : ""}">${sh.allow_custom_pricing ? "Unlocked by Admin" : "Admin-Locked"}</span>
        </div>
        ${sh.allow_custom_pricing ? `
          <form id="wsCustomProblemPriceForm">
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px;margin-bottom:14px;">
              ${(state.catalog || []).map((svc) => `
                <div class="card-muted" style="padding:10px;">
                  <div style="font-size:12.5px;font-weight:600;">${esc(svc.title)} (${esc(svc.vehicle.toUpperCase())})</div>
                  <div style="font-size:11.5px;color:var(--muted);margin-bottom:4px;">Default: ${bdt(svc.price)}</div>
                  <input type="number" min="0" class="ws-pp-input" data-pid="${esc(svc.id)}" value="${sh.problem_prices && sh.problem_prices[svc.id] != null ? sh.problem_prices[svc.id] : ""}" placeholder="Custom ৳ (blank = default)" />
                </div>
              `).join("")}
            </div>
            <button type="submit" class="btn btn-primary btn-sm">Save Custom Problem Prices</button>
          </form>
        ` : ""}
      </div>
    `;

    document.getElementById("wsCustomProblemPriceForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const problem_prices = {};
      e.target.querySelectorAll(".ws-pp-input").forEach((inp) => {
        if (inp.value !== "") problem_prices[inp.dataset.pid] = Number(inp.value);
      });
      try {
        const res = await api("/api/workshop/problem-prices", { method: "POST", body: JSON.stringify({ problem_prices }) });
        showToast("Custom per-problem pricing saved!");
        if (res.shop) applyShopPatch(res.shop);
        else { await refreshWorkshopFeed(); renderWsServices(main); }
      } catch (err) {
        showToast(err.message);
      }
    });
    document.getElementById("wsServicesForm").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const caps = Array.from(e.target.querySelectorAll("input[name='cap']:checked")).map((c) => c.value);
      const insp = fd.get("inspection_fee");
      const customPricing = { ...(sh.custom_pricing || {}) };
      if (insp !== "" && insp !== null) customPricing.inspection_fee = Number(insp);
      try {
        const res = await api("/api/workshop/profile", {
          method: "PATCH",
          body: JSON.stringify({
            supports_car: !!e.target.querySelector("input[name='supports_car']").checked,
            supports_bike: !!e.target.querySelector("input[name='supports_bike']").checked,
            supports_sos: !!e.target.querySelector("input[name='supports_sos']").checked,
            supports_home: !!e.target.querySelector("input[name='supports_home']").checked,
            supports_in_workshop: !!e.target.querySelector("input[name='supports_in_workshop']").checked,
            capabilities: caps,
            max_active_jobs: Number(fd.get("max_active_jobs") || 5),
            custom_pricing: customPricing,
          }),
        });
        showToast("Workshop services & pricing updated.");
        if (res.shop) applyShopPatch(res.shop);
        else { await refreshWorkshopFeed(); renderWsServices(main); }
      } catch (err) {
        showToast(err.message);
      }
    };
  }

  // ── 10. Dedicated Internal Mechanics Tab (No Technician Login) ───────────
  function renderWsMechanics(main) {
    const mechs = state.shop.mechanics || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Internal Mechanics Roster (${mechs.length})</h1>
          <p class="portal-page-sub">Manage your workshop's own technicians internally for job assignment notes. There is no separate mechanic login.</p>
        </div>
      </div>
      <div class="card" style="margin-bottom:16px;">
        <h3 class="card-title" style="margin-bottom:10px;">Add Mechanic to Roster</h3>
        <form id="wsDedicatedAddMechForm" class="form-grid-3" style="align-items:end;">
          <div class="field" style="margin:0;"><label>Mechanic Name</label><input type="text" name="m_name" placeholder="Full name" required /></div>
          <div class="field" style="margin:0;"><label>Specialty</label><input type="text" name="m_spec" placeholder="e.g. Car AC & Electrical" /></div>
          <div class="field" style="margin:0;"><label>Internal Phone (optional)</label><input type="text" name="m_phone" placeholder="01XXXXXXXXX" /></div>
          <div style="grid-column:1 / -1;"><button type="submit" class="btn btn-primary btn-sm">Add Internal Mechanic</button></div>
        </form>
      </div>
      <div class="grid-2">
        ${mechs.length === 0
          ? `<div class="card"><p class="card-sub">No internal mechanics added yet.</p></div>`
          : mechs.map((m, idx) => `
              <div class="card" style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
                <div>
                  <strong>${esc(m.name)}</strong>
                  <div style="font-size:13px;color:var(--mech-steel);margin-top:2px;">${esc(m.specialty || "General Mechanic")}${m.phone ? " · " + esc(m.phone) : ""}</div>
                </div>
                <button type="button" class="btn btn-danger btn-sm ws-ded-rem-mech" data-idx="${idx}">Remove</button>
              </div>
            `).join("")
        }
      </div>
    `;
    document.getElementById("wsDedicatedAddMechForm").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const updated = [...mechs, { name: fd.get("m_name").trim(), specialty: fd.get("m_spec").trim() || "General Mechanic", phone: fd.get("m_phone").trim(), active: true }];
      try {
        const res = await api("/api/workshop/profile", { method: "PATCH", body: JSON.stringify({ mechanics: updated }) });
        showToast("Mechanic added to workshop roster.");
        if (res.shop) applyShopPatch(res.shop);
        else { await refreshWorkshopFeed(); renderSidebar(); renderWsMechanics(main); }
      } catch (err) {
        showToast(err.message);
      }
    };
    main.querySelectorAll(".ws-ded-rem-mech").forEach((btn) => {
      btn.onclick = async () => {
        const idx = Number(btn.dataset.idx);
        const updated = mechs.filter((_, i) => i !== idx);
        try {
          const res = await api("/api/workshop/profile", { method: "PATCH", body: JSON.stringify({ mechanics: updated }) });
          showToast("Mechanic removed.");
          if (res.shop) applyShopPatch(res.shop);
          else { await refreshWorkshopFeed(); renderSidebar(); renderWsMechanics(main); }
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── Data Loading & Safe Polling ──────────────────────────────────────────
  function applyFeedPayload(wsRes) {
    if (wsRes.csrf_token) state.csrfToken = wsRes.csrf_token;
    state.shop = wsRes.shop;
    state.counts = wsRes.counts || state.counts;
    state.nearbyRequests = wsRes.nearby_requests || [];
    state.allAssignedJobs = wsRes.active_jobs || [];
    state.settlements = wsRes.settlements || [];
    state.reviews = wsRes.reviews || [];
    state.notifications = wsRes.notifications || [];
    state.financialSummary = wsRes.financial_summary || null;
    state.lastNewReqCount = Number(state.counts.new_requests || 0);
    state.lastDigest = JSON.stringify({
      online: state.shop?.is_online,
      snooze: state.shop?.snooze_until,
      counts: state.counts,
      nearby: state.nearbyRequests.map((r) => r.booking_code),
      jobs: state.allAssignedJobs.map((j) => [j.booking_code, j.status, j.repair_status, j.quote_status, j.payment_status, j.current_quote_version, j.approved_total]),
    });
  }

  const WS_BOOT_CACHE_KEY = "mech_ws_boot_v1";

  function saveWsBootCache(wsRes) {
    try {
      sessionStorage.setItem(
        WS_BOOT_CACHE_KEY,
        JSON.stringify({ ts: Date.now(), wsRes, catalog: state.catalog })
      );
    } catch (_) {}
  }

  function hydrateWsBootCache() {
    try {
      const raw = sessionStorage.getItem(WS_BOOT_CACHE_KEY);
      if (!raw) return false;
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.ts || Date.now() - parsed.ts > 300000 || !parsed.wsRes?.shop) return false;
      if (Array.isArray(parsed.catalog) && parsed.catalog.length) state.catalog = parsed.catalog;
      applyFeedPayload(parsed.wsRes);
      return true;
    } catch {
      return false;
    }
  }

  async function refreshWorkshopFeed() {
    const wsRes = await api("/api/workshop/requests");
    applyFeedPayload(wsRes);
    saveWsBootCache(wsRes);
    renderHeader();
  }

  async function loadWorkshopData() {
    const reqs = [api("/api/workshop/requests")];
    if (!state.catalog.length) {
      reqs.push(api("/api/catalog").catch(() => ({ services: [] })));
    }
    const [wsRes, catRes] = await Promise.all(reqs);
    if (catRes && catRes.services) state.catalog = catRes.services;
    applyFeedPayload(wsRes);
    saveWsBootCache(wsRes);
    renderHeader();
  }

  async function pollWorkshop() {
    if (document.hidden || state.isMutating) return;
    const focused = document.activeElement;
    if (focused && ["INPUT", "TEXTAREA", "SELECT"].includes(focused.tagName)) return;
    if (state.activeTab === "active" && Object.values(state.openPanelByJob).some(Boolean)) return;

    try {
      const wsRes = await api("/api/workshop/requests");
      const nextCount = Number((wsRes.counts && wsRes.counts.new_requests) || 0);
      if (nextCount > state.lastNewReqCount) {
        playIncomingChime();
        showToast(`New incoming request! (${nextCount} waiting)`);
      }
      const newDigest = JSON.stringify({
        online: wsRes.shop?.is_online,
        snooze: wsRes.shop?.snooze_until,
        counts: wsRes.counts,
        nearby: (wsRes.nearby_requests || []).map((r) => r.booking_code),
        jobs: (wsRes.active_jobs || []).map((j) => [j.booking_code, j.status, j.repair_status, j.quote_status, j.payment_status, j.current_quote_version, j.approved_total]),
      });
      if (newDigest !== state.lastDigest) {
        applyFeedPayload(wsRes);
        renderHeader();
        renderSidebar();
        renderMain();
      } else {
        state.lastNewReqCount = nextCount;
      }
    } catch (_) {}
  }

  document.addEventListener("click", async (e) => {
    const snoozeBtn = e.target.closest(".ws-snooze-btn");
    if (snoozeBtn) {
      try {
        const res = await api("/api/workshop/snooze", { method: "POST", body: JSON.stringify({ minutes: Number(snoozeBtn.dataset.mins || 0) }) });
        if (res.shop) applyShopPatch(res.shop);
        else { await refreshWorkshopFeed(); renderMain(); }
      } catch (err) { showToast(err.message); }
    }
    const presetBtn = e.target.closest(".ws-quote-preset");
    if (presetBtn) {
      const code = presetBtn.dataset.code;
      const b = state.allAssignedJobs.find((x) => x.booking_code === code);
      if (b) {
        const d = ensureQuoteDraft(b);
        d.parts.push({ part_name: presetBtn.dataset.pname, quantity: 1, unit_price: Number(presetBtn.dataset.pprice) });
        d.labors.push({ description: presetBtn.dataset.pname + " installation", charge: Number(presetBtn.dataset.lprice) });
        renderMain();
      }
    }
    const bayBtn = e.target.closest(".ws-transfer-bay-btn");
    if (bayBtn) {
      try {
        const res = await api(`/api/workshop/bookings/${bayBtn.dataset.code}/transfer-to-bay`, { method: "POST", body: JSON.stringify({ reason: "Heavy garage bay / hydraulic lift required" }) });
        showToast("Transferred to Workshop Bay.");
        if (res.booking) applyBookingPatch(res.booking);
        else { await refreshWorkshopFeed(); renderMain(); }
      } catch (err) { showToast(err.message); }
    }
    const repBtn = e.target.closest(".ws-report-cust-btn");
    if (repBtn) {
      const note = window.prompt("Report customer issue (No-Show / Refused Payment):", "Customer unreachable on arrival");
      if (note) {
        try {
          await api(`/api/workshop/bookings/${repBtn.dataset.code}/report-customer`, { method: "POST", body: JSON.stringify({ issue_type: "NO_SHOW", note }) });
          showToast("Customer flagged for MECH Admin review.");
        } catch (err) { showToast(err.message); }
      }
    }
  });

  document.addEventListener("submit", async (e) => {
    if (e.target && e.target.classList && e.target.classList.contains("ws-chat-form")) {
      e.preventDefault();
      const code = e.target.dataset.code;
      const msg = e.target.elements.msg.value.trim();
      if (!msg) return;
      try {
        const res = await api(`/api/bookings/${code}/messages`, { method: "POST", body: JSON.stringify({ message: msg }) });
        const job = (state.allAssignedJobs || []).find((x) => x.booking_code === code);
        if (job && res.message) {
          job.messages = [...(job.messages || []), res.message];
          renderMain();
        } else {
          await refreshWorkshopFeed();
          renderMain();
        }
      } catch (err) { showToast(err.message); }
    }
    if (e.target && e.target.id === "wsPasswordForm") {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api("/api/workshop/password", {
          method: "POST",
          body: JSON.stringify({ current_password: fd.get("current_password"), new_password: fd.get("new_password") }),
        });
        e.target.reset();
        showToast("Workshop password updated cleanly!");
      } catch (err) { showToast(err.message); }
    }
  });

  async function init() {
    document.getElementById("wsMenuBtn")?.addEventListener("click", () => {
      document.getElementById("wsSidebar")?.classList.toggle("open");
      document.getElementById("wsBackdrop")?.classList.toggle("open");
    });
    document.getElementById("wsBackdrop")?.addEventListener("click", closeSidebar);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeSidebar();
    });
    window.addEventListener("mech:langchange", () => {
      renderHeader();
      renderSidebar();
      renderMain();
    });

    document.getElementById("wsOnlineToggleBtn")?.addEventListener("click", async () => {
      if (!state.shop) return;
      try {
        const nextOnline = !state.shop.is_online;
        const res = await api("/api/workshop/status", { method: "PATCH", body: JSON.stringify({ is_online: nextOnline, is_available: nextOnline }) });
        showToast(nextOnline ? "Workshop is now ONLINE (25 km feed active)." : "Workshop set to OFFLINE.");
        if (res.shop) {
          applyShopPatch(res.shop);
          if (nextOnline) refreshWorkshopFeed().then(() => { renderSidebar(); renderMain(); }).catch(() => {});
        } else {
          await refreshWorkshopFeed();
          renderSidebar();
          renderMain();
        }
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("wsRefreshBtn")?.addEventListener("click", async () => {
      await refreshWorkshopFeed();
      renderSidebar();
      renderMain();
      showToast("Refreshed.");
    });

    document.getElementById("wsLogoutBtn")?.addEventListener("click", async () => {
      try { sessionStorage.removeItem(WS_BOOT_CACHE_KEY); } catch (_) {}
      try {
        await api("/api/logout", { method: "POST", body: "{}" });
      } catch (_) {}
      window.location.href = "/login";
    });

    try {
      if (hydrateWsBootCache()) {
        renderHeader();
        renderSidebar();
        renderMain();
        loadWorkshopData().then(() => { renderSidebar(); renderMain(); }).catch(() => {});
      } else {
        await loadWorkshopData();
        renderSidebar();
        renderMain();
      }
      setInterval(pollWorkshop, 8000);
    } catch (err) {
      document.getElementById("wsMain").innerHTML = `<div class="alert alert-red">${esc(err.message)}</div>`;
    }
  }

  init();
})();
