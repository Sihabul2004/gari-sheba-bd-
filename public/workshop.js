/* MECH Partner Workshop Portal (workshop.js) — Simple, Bangla-Friendly, 6 Sections */
(function () {
  "use strict";

  const WS_SECTIONS = [
    { id: "dashboard", label: "Dashboard" },
    { id: "requests", label: "New requests" },
    { id: "active", label: "Active jobs" },
    { id: "quotations", label: "Quotations" },
    { id: "history", label: "Work history" },
    { id: "earnings", label: "Earnings" },
  ];

  const state = {
    csrfToken: "",
    shop: null,
    simpleMode: localStorage.getItem("mech_ws_mode") !== "advanced",
    counts: { new_requests: 0, accepted_jobs: 0, active_repairs: 0, pending_quotations: 0, completed_jobs: 0 },
    nearbyRequests: [],
    allAssignedJobs: [],
    settlements: [],
    activeTab: "dashboard",
    selectedJobCode: "",
    openPanelByJob: {}, // { [code]: 'diag' | 'quote' | 'second_visit' | 'complete' | '' }
    quoteDrafts: {}, // { [code]: { parts: [{part_name, quantity, unit_price}], labors: [{description, charge}], transport: 0, inspection: 0, reason: '' } }
    lastDigest: "",
  };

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
    document.getElementById("wsHeaderShopName").textContent = `${state.shop.shop_name} (${state.shop.zone.toUpperCase()})`;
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
        renderHeader();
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
      history: c.completed_jobs || "",
    };
    nav.innerHTML = WS_SECTIONS.map(
      (s) => `
      <button type="button" class="sidebar-link ${state.activeTab === s.id ? "active" : ""}" data-tab="${s.id}">
        <span class="sidebar-link-left bn-text">${esc(s.label)}</span>
        ${badgeMap[s.id] ? `<span class="sidebar-count">${badgeMap[s.id]}</span>` : ""}
      </button>
    `
    ).join("");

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
          <span class="badge badge-copper" style="margin-bottom:6px;">${isBn ? "সহজ ৩-বাটন ওয়ার্কশপ মোড" : "SIMPLE 3-BUTTON WORKSHOP MODE"}</span>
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
              <span class="mono" style="font-weight:700;color:var(--mech-copper);">${bdt(r.approved_total)}</span>
            </div>
            <div style="font-size:15px;font-weight:600;margin-bottom:4px;">${esc(r.vehicle_type.toUpperCase())} ${esc(r.vehicle_model || "")} — ${esc(r.issue_category)}</div>
            <div style="font-size:13.5px;color:var(--ink-secondary);margin-bottom:16px;">${esc(r.zone_label || r.zone)} · ${esc(r.address_text)}</div>
            <div style="display:grid;grid-template-columns:1fr auto;gap:10px;">
              <button type="button" class="btn btn-whatsapp btn-3d ws-giant-btn ws-simple-accept" data-code="${esc(r.booking_code)}">${isBn ? "কাজ গ্রহণ করুন" : "Accept Job"}</button>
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
                <div style="font-weight:700;font-size:14px;margin-bottom:8px;">${isBn ? "ধাপ ২: কাজের মোট বিল পাঠান (৳)" : "Step 2: Send Final Bill Amount (৳)"}</div>
                <div style="display:grid;grid-template-columns:140px 1fr auto;gap:8px;align-items:center;">
                  <input type="number" min="50" class="ws-qbill-amt mono" data-code="${esc(b.booking_code)}" placeholder="৳ Total" value="${b.approved_total || ""}" />
                  <input type="text" class="ws-qbill-note" data-code="${esc(b.booking_code)}" placeholder="${isBn ? "সংক্ষিপ্ত বিবরণ (ঐচ্ছিক)" : "Short work note (optional)"}" />
                  <button type="button" class="btn btn-primary btn-3d ws-qbill-btn" data-code="${esc(b.booking_code)}">${isBn ? "বিল পাঠান" : "Send Bill"}</button>
                </div>
              </div>

              <!-- Button 3: Finish & Confirm Paid in 1 Step (4-Digit OTP + Cash/bKash) -->
              <div class="ws-simple-step-box" style="background:var(--teal-soft);border-color:rgba(22,163,74,0.28);">
                <div style="font-weight:700;font-size:14px;color:var(--teal);margin-bottom:8px;">${isBn ? "ধাপ ৩: গ্রাহকের ৪ সংখ্যার ওটিপি দিয়ে কাজ ও পেমেন্ট সম্পন্ন করুন" : "Step 3: Enter Customer's 4-Digit OTP to Finish & Confirm Paid"}</div>
                <div style="display:grid;grid-template-columns:130px 150px 1fr;gap:8px;align-items:center;">
                  <input type="text" maxlength="4" class="ws-qfin-otp mono" data-code="${esc(b.booking_code)}" placeholder="4-Digit OTP" />
                  <select class="ws-qfin-pm" data-code="${esc(b.booking_code)}">
                    <option value="Cash">Cash</option>
                    <option value="bKash_Manual">bKash</option>
                    <option value="Nagad_Manual">Nagad</option>
                  </select>
                  <button type="button" class="btn btn-whatsapp btn-3d ws-giant-btn ws-qfin-btn" data-code="${esc(b.booking_code)}">${isBn ? "কাজ শেষ ও পেমেন্ট নিশ্চিত করুন" : "Finish & Confirm Paid"}</button>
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
        try {
          await api(`/api/workshop/bookings/${encodeURIComponent(btn.dataset.code)}/accept`, { method: "POST", body: JSON.stringify({}) });
          showToast(`Accepted ${btn.dataset.code}!`);
          await loadWorkshopData();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        }
      };
    });

    main.querySelectorAll(".ws-simple-decline").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        try {
          await api(`/api/workshop/bookings/${encodeURIComponent(btn.dataset.code)}/decline`, { method: "POST", body: "{}" });
          showToast(`Declined ${btn.dataset.code}.`);
          await loadWorkshopData();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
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
        try {
          await api(`/api/workshop/bookings/${encodeURIComponent(code)}/quick-bill`, {
            method: "POST",
            body: JSON.stringify({ total_amount: amt, note }),
          });
          showToast(`Bill ৳${amt} sent to customer for approval!`);
          await loadWorkshopData();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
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
        try {
          await api(`/api/workshop/bookings/${encodeURIComponent(code)}/quick-finish`, {
            method: "POST",
            body: JSON.stringify({ otp_code: otp, payment_method: pm }),
          });
          showToast(`Job ${code} completed & marked PAID!`);
          await loadWorkshopData();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
        }
      };
    });
  }

  function renderMain() {
    const main = document.getElementById("wsMain");
    if (!main || !state.shop) return;
    if (state.simpleMode) {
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
          <button type="button" class="btn btn-secondary btn-sm" id="wsSyncGpsBtn">Update Workshop GPS</button>
          <button type="button" class="btn btn-primary btn-sm" id="wsGoRequestsBtn">View new requests (${c.new_requests || 0})</button>
        </div>
      </div>

      ${!sh.is_online ? `
        <div class="alert alert-amber bn-text">
          আপনার ওয়ার্কশপ বর্তমানে <strong>অফলাইন (Offline)</strong> আছে। ২৫ কি.মি. এর মধ্যে নতুন কাজের রিকোয়েস্ট পেতে উপরের <strong>Online</strong> বাটনে চাপুন।
        </div>
      ` : ""}

      <div class="stat-row-5">
        <div class="stat-card">
          <div class="stat-label bn-text">New requests · নতুন কাজ</div>
          <div class="stat-value">${c.new_requests || 0}</div>
          <div class="stat-meta">Within 25 km radius</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">Accepted jobs · গৃহীত কাজ</div>
          <div class="stat-value">${c.accepted_jobs || 0}</div>
          <div class="stat-meta">Ready for arrival</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">Active repairs · চলমান কাজ</div>
          <div class="stat-value">${c.active_repairs || 0}</div>
          <div class="stat-meta">In progress / payment due</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">Pending quotes · পেন্ডিং বিল</div>
          <div class="stat-value">${c.pending_quotations || 0}</div>
          <div class="stat-meta">Awaiting customer consent</div>
        </div>
        <div class="stat-card">
          <div class="stat-label bn-text">Completed · সম্পন্ন কাজ</div>
          <div class="stat-value">${c.completed_jobs || 0}</div>
          <div class="stat-meta">OTP &amp; payment verified</div>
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
    document.getElementById("wsSyncGpsBtn").onclick = () => {
      if (!navigator.geolocation) return showToast("GPS not available in this browser.");
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          try {
            await api("/api/workshop/status", {
              method: "PATCH",
              body: JSON.stringify({ is_online: state.shop.is_online, lat: pos.coords.latitude, lng: pos.coords.longitude }),
            });
            await loadWorkshopData();
            showToast("Workshop GPS coordinates updated.");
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
          <h1 class="portal-page-title bn-text">New service requests · নতুন কাজের রিকোয়েস্ট (${list.length})</h1>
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
                  <input type="text" class="accept-mech-input" data-code="${esc(r.booking_code)}" placeholder="Assigned mechanic name (internal note, optional)" style="max-width:280px;" />
                  <button type="button" class="btn btn-primary btn-lg ws-accept-btn" data-code="${esc(r.booking_code)}">Accept job · কাজ গ্রহণ করুন</button>
                  <button type="button" class="btn btn-secondary ws-decline-btn" data-code="${esc(r.booking_code)}">Decline</button>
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
        btn.textContent = "Accepting...";
        try {
          await api(`/api/workshop/bookings/${code}/accept`, {
            method: "POST",
            body: JSON.stringify({ assigned_mechanic_name: mechInp ? mechInp.value.trim() : "" }),
          });
          await loadWorkshopData();
          state.selectedJobCode = code;
          state.activeTab = "active";
          showToast(`Accepted ${code}!`);
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
          await loadWorkshopData();
          renderMain();
        }
      };
    });

    main.querySelectorAll(".ws-decline-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/workshop/bookings/${btn.dataset.code}/reject`, {
            method: "POST",
            body: JSON.stringify({ reason: "Declined from nearby feed" }),
          });
          state.nearbyRequests = state.nearbyRequests.filter((x) => x.booking_code !== btn.dataset.code);
          renderMain();
        } catch (err) {
          showToast(err.message);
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
            <h1 class="portal-page-title bn-text">Active jobs · চলমান কাজ (0)</h1>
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
          <h1 class="portal-page-title bn-text">Active jobs · চলমান কাজ (${jobs.length})</h1>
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

        <!-- Customer Issues & Clarification Notices -->
        <div style="margin-bottom:14px;display:flex;flex-wrap:wrap;gap:6px;">
          ${(b.issues || []).map((iss) => `<span class="badge">${esc(iss.problem_name_snapshot)}${iss.customer_description ? ": " + esc(iss.customer_description) : ""}</span>`).join("")}
        </div>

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
              <button type="button" class="btn btn-secondary ws-prog-btn" data-code="${esc(code)}" data-st="ARRIVED">1. Confirm Arrival · পৌঁছেছি</button>
              <button type="button" class="btn btn-secondary ws-prog-btn" data-code="${esc(code)}" data-st="INSPECTION_IN_PROGRESS">2. Start Inspection · পরীক্ষা শুরু</button>
              ${b.quote_status === "ESTIMATE" && b.booking_type !== "diagnosis" ? `
                <button type="button" class="btn btn-steel ws-confirm-est-btn" data-code="${esc(code)}">Confirm Initial Estimate (${bdt(b.approved_total)})</button>
              ` : ""}
              <button type="button" class="btn btn-secondary ws-prog-btn" data-code="${esc(code)}" data-st="WAITING_FOR_PARTS" ${isLockedForQuote ? "disabled" : ""}>Waiting for Parts</button>
              <button type="button" class="btn btn-charcoal ws-prog-btn" data-code="${esc(code)}" data-st="REPAIR_IN_PROGRESS" ${isLockedForQuote ? "disabled" : ""}>Start / Resume Repair · মেরামত চলছে</button>
            </div>
          </div>

          <!-- Photos Upload Strip -->
          <div class="card-muted" style="margin-bottom:16px;">
            <div style="font-size:12.5px;font-weight:600;color:var(--ink-secondary);margin-bottom:10px;" class="bn-text">2. কাজের ছবি আপলোড করুন (Before &amp; After Photos)</div>
            <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;">
              <label class="btn btn-secondary btn-sm" style="cursor:pointer;">
                <span>${b.before_photo_path ? "✓ Re-upload Before Photo" : "Upload Before Photo · কাজের আগের ছবি"}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" class="ws-photo-input" data-code="${esc(code)}" data-ptype="BEFORE_SERVICE" style="display:none;" />
              </label>
              <label class="btn btn-secondary btn-sm" style="cursor:pointer;">
                <span>${b.after_photo_path ? "✓ Re-upload After Photo" : "Upload After Photo · কাজের পরের ছবি"}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" class="ws-photo-input" data-code="${esc(code)}" data-ptype="AFTER_SERVICE" style="display:none;" />
              </label>
              <span style="font-size:12px;color:var(--muted);">Uploaded photos: ${(b.work_photos || []).length}</span>
            </div>
          </div>

          <!-- Action Drawer Toggles: Diagnosis | Line-Item Quote | Second Visit | Complete w/ OTP -->
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
            <button type="button" class="btn ${openPanel === "diag" ? "btn-charcoal" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="diag">
              Submit Diagnosis · রোগ নির্ণয় রিপোর্ট
            </button>
            <button type="button" class="btn ${openPanel === "quote" ? "btn-primary" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="quote">
              ${pq ? "Revise Quotation · বিল সংশোধন" : "Send Quotation · নতুন বিল/কোটেশন"}
            </button>
            <button type="button" class="btn ${openPanel === "second_visit" ? "btn-charcoal" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="second_visit">
              Request 2nd Visit · দ্বিতীয় ভিজিট
            </button>
            <button type="button" class="btn ${openPanel === "complete" ? "btn-success" : "btn-outline"} ws-panel-toggle" data-code="${esc(code)}" data-panel="complete" ${isLockedForQuote ? "disabled" : ""}>
              Verify OTP &amp; Complete · কাজ সম্পন্ন (OTP)
            </button>
          </div>
        ` : `
          <!-- Repair Completed -> Instant Workshop Payment Confirmation Box -->
          <div class="alert alert-green bn-text">
            <strong>মেরামত সম্পন্ন হয়েছে (Repair Completed)!</strong> বর্তমান বিল: <strong class="mono">${bdt(b.approved_total)}</strong> (${esc(b.payment_status)})।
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

        <!-- PANEL A: Structured Diagnosis Report -->
        ${openPanel === "diag" && !isRepairDone ? `
          <form class="card ws-diag-form" data-code="${esc(code)}" style="margin-top:12px;background:#fcfbf9;">
            <h4 class="card-title" style="margin-bottom:12px;">Structured Diagnosis Report · গাড়ি পরীক্ষার রিপোর্ট</h4>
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
                <h4 class="card-title bn-text">Itemized Quotation · বিস্তারিত বিল তৈরি করুন</h4>
                <p class="card-sub">Visit fee (${bdt(b.visit_fee)}) and Diagnosis fee (${bdt(b.diagnosis_fee)}) are preserved automatically. Totals are calculated on the server.</p>
              </div>
              <span class="badge badge-steel">Approved so far: ${bdt(b.approved_total)}</span>
            </div>

            <div style="font-weight:600;font-size:13px;margin-bottom:8px;">Spare Parts · পার্টসের তালিকা (Part Name | Qty | Unit Price BDT)</div>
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

            <div style="font-weight:600;font-size:13px;margin-bottom:8px;">Repair Labour · মজুরির বিবরণ (Description | Charge BDT)</div>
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
            <h4 class="card-title bn-text" style="margin-bottom:8px;">Request Second Visit · দ্বিতীয় ভিজিট ও যাতায়াত অনুমোদন</h4>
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
            <h4 class="card-title bn-text" style="margin-bottom:8px;">Complete Repair with Customer OTP · কাজ সম্পন্ন করুন</h4>
            <p class="card-sub" style="margin-bottom:14px;">Both an After-Service photo and completion notes are mandatory. Once OTP is verified, status immediately changes to Repair Completed + Payment Pending.</p>
            <div class="alert alert-red ws-complete-err" style="display:none;"></div>
            ${!b.after_photo_path ? `
              <div class="field">
                <label>Upload After-Service Photo (mandatory · কাজের পরের ছবি)</label>
                <input type="file" name="after_file" accept="image/png,image/jpeg,image/webp" required />
              </div>
            ` : `<div class="badge badge-green" style="margin-bottom:12px;">✓ After-service photo already uploaded</div>`}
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
        try {
          await api(`/api/workshop/bookings/${code}/status`, {
            method: "PATCH",
            body: JSON.stringify({ repair_status: st }),
          });
          await loadWorkshopData();
          showToast(`Updated ${code} -> ${st.replace(/_/g, " ")}`);
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".ws-confirm-est-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/workshop/bookings/${btn.dataset.code}/confirm-estimate`, { method: "POST", body: "{}" });
          await loadWorkshopData();
          showToast("Initial estimate confirmed.");
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".ws-photo-input").forEach((inp) => {
      inp.onchange = async (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;
        const code = inp.dataset.code;
        const ptype = inp.dataset.ptype;
        try {
          const dataUrl = await readFileAsDataUrl(file);
          await api(`/api/bookings/${code}/photos`, {
            method: "POST",
            body: JSON.stringify({ photo_type: ptype, photo_data: dataUrl, caption: `${ptype} uploaded by workshop` }),
          });
          await loadWorkshopData();
          showToast(`${ptype.replace(/_/g, " ")} uploaded.`);
          renderMain();
        } catch (err) {
          showToast(err.message);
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
        try {
          await api(`/api/workshop/bookings/${code}/diagnosis`, {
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
          await loadWorkshopData();
          showToast("Structured diagnosis report saved and shared with customer.");
          renderMain();
        } catch (err) {
          showToast(err.message);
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

        try {
          await api(`/api/workshop/bookings/${code}/quotations`, {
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
          await loadWorkshopData();
          showToast("Itemized quotation sent to customer & synced with Admin!");
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    // Second Visit submit
    main.querySelectorAll(".ws-sv-form").forEach((form) => {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const code = form.dataset.code;
        try {
          await api(`/api/workshop/bookings/${code}/second-visit`, {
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
          await loadWorkshopData();
          showToast("Second-visit request sent for customer approval.");
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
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
        try {
          await api(`/api/bookings/${code}/submit-completion`, {
            method: "POST",
            body: JSON.stringify({
              otp: otpVal,
              completion_notes: notesVal,
              after_photo_data: afterData,
            }),
          });
          state.openPanelByJob[code] = "";
          await loadWorkshopData();
          showToast(`OTP verified! ${code} is now marked Repair Completed + Payment Pending.`);
          renderSidebar();
          renderMain();
        } catch (err) {
          showFormErr(err.message);
          if (submitBtn) { submitBtn.disabled = false; submitBtn.textContent = "Verify OTP & mark repair completed"; }
        }
      };
    });

    // Confirm Payment Received (Immediate PAID + COMPLETED)
    main.querySelectorAll(".ws-record-cash-btn").forEach((btn) => {
      btn.onclick = async () => {
        btn.disabled = true;
        btn.textContent = "Confirming payment...";
        try {
          await api(`/api/workshop/bookings/${btn.dataset.code}/confirm-payment`, { method: "POST", body: "{}" });
          await loadWorkshopData();
          showToast("Payment confirmed! Booking is now marked PAID and COMPLETED.");
          renderSidebar();
          renderMain();
        } catch (err) {
          showToast(err.message);
          btn.disabled = false;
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
          <h1 class="portal-page-title bn-text">Quotations · সকল কোটেশন তালিকা (${allQ.length})</h1>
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
          <h1 class="portal-page-title bn-text">Work history · সম্পন্ন কাজের তালিকা (${list.length})</h1>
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
    const totalGross = sets.reduce((acc, s) => acc + Number(s.gross_amount || 0), 0);
    const totalComm = sets.reduce((acc, s) => acc + Number(s.platform_commission || 0), 0);
    const totalNet = sets.reduce((acc, s) => acc + Number(s.net_shop_payout || 0), 0);

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title bn-text">Earnings &amp; settlements · আয় ও হিসাব</h1>
          <p class="portal-page-sub">Payout account: <strong>${esc(state.shop.payout_account || "bKash / Bank")}</strong></p>
        </div>
      </div>

      <div class="stat-row">
        <div class="stat-card">
          <div class="stat-label">Verified gross bills</div>
          <div class="stat-value">${bdt(totalGross)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Platform commission</div>
          <div class="stat-value">${bdt(totalComm)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Net workshop earnings</div>
          <div class="stat-value">${bdt(totalNet)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Settled records</div>
          <div class="stat-value">${sets.filter((x) => x.status === "SETTLED").length} / ${sets.length}</div>
        </div>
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

  // ── Data Loading & Safe Polling ──────────────────────────────────────────
  async function loadWorkshopData() {
    const [meRes, wsRes] = await Promise.all([api("/api/me"), api("/api/workshop/requests")]);
    state.csrfToken = meRes.csrf_token || state.csrfToken;
    state.shop = wsRes.shop;
    state.counts = wsRes.counts || state.counts;
    state.nearbyRequests = wsRes.nearby_requests || [];
    state.allAssignedJobs = wsRes.active_jobs || [];
    state.settlements = wsRes.settlements || [];
    state.lastDigest = JSON.stringify({
      online: state.shop?.is_online,
      counts: state.counts,
      jobs: state.allAssignedJobs.map((j) => [j.booking_code, j.status, j.repair_status, j.quote_status, j.payment_status, j.current_quote_version, j.approved_total]),
    });
    renderHeader();
  }

  async function pollWorkshop() {
    const focused = document.activeElement;
    if (focused && ["INPUT", "TEXTAREA", "SELECT"].includes(focused.tagName)) return;
    // Also pause re-render if a form drawer is actively open on Active Jobs
    if (state.activeTab === "active" && Object.values(state.openPanelByJob).some(Boolean)) return;

    try {
      const wsRes = await api("/api/workshop/requests");
      const newDigest = JSON.stringify({
        online: wsRes.shop?.is_online,
        counts: wsRes.counts,
        jobs: (wsRes.active_jobs || []).map((j) => [j.booking_code, j.status, j.repair_status, j.quote_status, j.payment_status, j.current_quote_version, j.approved_total]),
      });
      if (newDigest !== state.lastDigest) {
        state.shop = wsRes.shop;
        state.counts = wsRes.counts || state.counts;
        state.nearbyRequests = wsRes.nearby_requests || [];
        state.allAssignedJobs = wsRes.active_jobs || [];
        state.settlements = wsRes.settlements || [];
        state.lastDigest = newDigest;
        renderHeader();
        renderSidebar();
        renderMain();
      }
    } catch (_) {}
  }

  async function init() {
    document.getElementById("wsMenuBtn")?.addEventListener("click", () => {
      document.getElementById("wsSidebar")?.classList.toggle("open");
      document.getElementById("wsBackdrop")?.classList.toggle("open");
    });
    document.getElementById("wsBackdrop")?.addEventListener("click", closeSidebar);

    document.getElementById("wsOnlineToggleBtn")?.addEventListener("click", async () => {
      if (!state.shop) return;
      try {
        const nextOnline = !state.shop.is_online;
        await api("/api/workshop/status", { method: "PATCH", body: JSON.stringify({ is_online: nextOnline, is_available: nextOnline }) });
        await loadWorkshopData();
        showToast(nextOnline ? "Workshop is now ONLINE (25 km feed active)." : "Workshop set to OFFLINE.");
        renderSidebar();
        renderMain();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("wsRefreshBtn")?.addEventListener("click", async () => {
      await loadWorkshopData();
      renderSidebar();
      renderMain();
      showToast("Refreshed.");
    });

    document.getElementById("wsLogoutBtn")?.addEventListener("click", async () => {
      try {
        await api("/api/logout", { method: "POST", body: "{}" });
      } catch (_) {}
      window.location.href = "/login";
    });

    try {
      await loadWorkshopData();
      renderSidebar();
      renderMain();
      setInterval(pollWorkshop, 5000);
    } catch (err) {
      document.getElementById("wsMain").innerHTML = `<div class="alert alert-red">${esc(err.message)}</div>`;
    }
  }

  init();
})();
