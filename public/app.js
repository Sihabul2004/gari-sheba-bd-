/* MECH Customer Homepage & 11-Section Customer Portal (app.js) */
(function () {
  "use strict";

  const CUSTOMER_SECTIONS = [
    { id: "dashboard", label: "Dashboard", icon: "grid" },
    { id: "book", label: "Book a service", icon: "wrench" },
    { id: "vehicles", label: "My vehicles", icon: "car" },
    { id: "active", label: "Active bookings", icon: "clipboard" },
    { id: "history", label: "Service history", icon: "clock" },
    { id: "saved", label: "Saved workshops", icon: "heart" },
    { id: "notifications", label: "Notifications", icon: "bell" },
    { id: "invoices", label: "Invoices", icon: "file-text" },
    { id: "warranty", label: "Warranty", icon: "shield-check" },
    { id: "membership", label: "Membership", icon: "award" },
    { id: "vouchers", label: "Vouchers", icon: "tag" },
    { id: "complaints", label: "Complaints", icon: "message-square" },
    { id: "settings", label: "Settings", icon: "settings" },
  ];

  const ZONE_LABELS = {
    bashundhara: "Bashundhara R/A",
    "300ft": "300 Feet Corridor",
    "100ft": "100 Feet Corridor",
    dhanmondi: "Dhanmondi",
  };

  const MODE_LABELS = {
    roadside: "SOS / Roadside Assistance",
    home: "In-Home Service",
    in_workshop: "In-Workshop Service",
  };

  const TIMELINE_STEPS = [
    { key: "SEARCHING_WORKSHOP", label: "Requested" },
    { key: "ACCEPTED", label: "Workshop accepted" },
    { key: "ARRIVED", label: "Mechanic arrived" },
    { key: "INSPECTION_IN_PROGRESS", label: "Inspection" },
    { key: "QUOTE_PENDING", label: "Quote review" },
    { key: "QUOTE_APPROVED", label: "Quote approved" },
    { key: "REPAIR_IN_PROGRESS", label: "Repair in progress" },
    { key: "REPAIR_COMPLETED", label: "Repair completed" },
    { key: "PAYMENT_PENDING", label: "Payment" },
    { key: "COMPLETED", label: "Completed" },
  ];

  const state = {
    catalog: [],
    visitFees: { home: { car: 400, bike: 250 }, roadside: { car: 600, bike: 350 }, in_workshop: { car: 0, bike: 0 } },
    diagnosisConfig: {},
    diagnosisSymptoms: [],
    membershipPlans: {},
    ads: [],
    adIndex: 0,
    adTimer: null,
    reviewsData: { reviews: [], total_reviews: 0, average_rating: 0 },
    publicVehFilter: "all",
    discoveredWorkshops: [],
    wsFilterMode: "all",
    wsFilterZone: "all",
    wsFilterVehicle: "all",
    wsFilterCap: "all",
    wsSort: "recommended",
    wsAvailableNow: false,
    wsMinRating: 0,
    wsViewMode: "cards",
    notifications: [],
    unreadNotifs: 0,

    me: { authenticated: false, role: null, user: null, vehicles: [], history: [], active_booking: null, membership_status: null, csrf_token: "" },
    viewMode: "public", // 'public' | 'portal'
    activeTab: "dashboard",
    lastPollDigest: "",

    // 5-Step Booking Wizard State (Zero preselected problems!)
    wizard: {
      step: 1,
      vehicleType: "", // '' until customer chooses 'car' or 'bike'
      vehicleProfileId: "",
      vehicleModel: "",
      vehiclePlate: "",
      odometerKm: "",
      saveToGarage: false,

      bookingType: "specific_issues", // 'specific_issues' | 'diagnosis'
      selectedProblems: {}, // { [problemId]: { description: '', customTitle: '' } } — EMPTY by default!
      selectedSymptoms: [], // optional symptom IDs for diagnosis
      generalNotes: "",

      serviceMode: "home",
      zone: "bashundhara",
      addressText: "",
      landmark: "",
      customerName: "",
      customerPhone: "",
      lat: null,
      lng: null,
      photoData: "",
      photoName: "",

      paymentMethod: "bKash_Manual",
      voucherCode: "",
      appliedVoucher: null,
      voucherDiscount: 0,
      policyAccepted: false,
      clientRequestId: "",
    },
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function bdt(n) {
    const val = Math.max(0, Math.round(Number(n) || 0));
    return "৳" + val.toLocaleString("en-IN");
  }

  function newClientRequestId() {
    return "req_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 10);
  }

  function getCsrf() {
    if (state.me && state.me.csrf_token) return state.me.csrf_token;
    const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  const inFlightGets = new Map();

  async function api(url, opts = {}) {
    const method = (opts.method || "GET").toUpperCase();
    if (method === "GET" && inFlightGets.has(url)) {
      return inFlightGets.get(url);
    }
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    const csrf = getCsrf();
    if (csrf && method !== "GET") {
      headers["X-CSRF-Token"] = csrf;
    }
    const reqPromise = (async () => {
      const res = await fetch(url, Object.assign({}, opts, { headers, credentials: "same-origin" }));
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(data.error || `Request failed (${res.status})`);
        err.status = res.status;
        err.payload = data;
        throw err;
      }
      return data;
    })();
    if (method === "GET") {
      inFlightGets.set(url, reqPromise);
      reqPromise.finally(() => inFlightGets.delete(url));
    }
    return reqPromise;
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

  function normalizeBdPhone(raw) {
    if (!raw) return "";
    const bnMap = { "০": "0", "১": "1", "২": "2", "৩": "3", "৪": "4", "৫": "5", "৬": "6", "৭": "7", "৮": "8", "৯": "9" };
    let s = String(raw).trim().replace(/[০-৯]/g, (d) => bnMap[d]);
    if (!/^[+\d\s\-()]+$/.test(s)) return "";
    s = s.replace(/[\s\-()]/g, "");
    if (s.startsWith("+880")) s = "0" + s.slice(4);
    else if (s.startsWith("880") && s.length === 13) s = "0" + s.slice(3);
    else if (s.startsWith("+")) return "";
    return /^01[3-9]\d{8}$/.test(s) ? s : "";
  }

  function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      if (!file) return resolve("");
      if (!/^image\/(png|jpeg|jpg|webp)$/i.test(file.type)) {
        return reject(new Error("Only PNG, JPG, or WEBP images are allowed."));
      }
      if (file.size > 4 * 1024 * 1024) {
        return reject(new Error("Image must be under 4 MB."));
      }
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Could not read image file."));
      reader.readAsDataURL(file);
    });
  }

  function statusBadge(status) {
    const s = String(status || "");
    const map = {
      COMPLETED: ["badge-green", "Completed"],
      PAID: ["badge-green", "Paid"],
      VERIFIED: ["badge-green", "Verified"],
      APPROVED: ["badge-green", "Approved"],
      QUOTE_APPROVED: ["badge-green", "Quote approved"],
      REPAIR_COMPLETED: ["badge-steel", "Repair completed"],
      AWAITING_CUSTOMER_APPROVAL: ["badge-copper", "Awaiting your approval"],
      PENDING_CUSTOMER: ["badge-copper", "Pending your approval"],
      QUOTE_PENDING: ["badge-copper", "Quote pending"],
      SECOND_VISIT_APPROVAL_PENDING: ["badge-copper", "Second visit pending approval"],
      SECOND_VISIT_SCHEDULED: ["badge-steel", "Second visit scheduled"],
      PAYMENT_PENDING: ["badge-amber", "Payment pending"],
      PAYMENT_VERIFICATION_PENDING: ["badge-amber", "Verifying payment"],
      IN_PROGRESS: ["badge-steel", "In progress"],
      REPAIR_IN_PROGRESS: ["badge-steel", "Repair in progress"],
      INSPECTION_IN_PROGRESS: ["badge-steel", "Inspection in progress"],
      WAITING_FOR_PARTS: ["badge-amber", "Waiting for parts"],
      ARRIVED: ["badge-steel", "Mechanic arrived"],
      ACCEPTED: ["badge-steel", "Workshop accepted"],
      SEARCHING_WORKSHOP: ["badge-amber", "Searching workshop"],
      REQUESTED: ["badge-amber", "Requested"],
      CLOSED_WITHOUT_REPAIR: ["badge", "Closed without repair"],
      CANCELLED: ["badge-red", "Cancelled"],
      REJECTED: ["badge-red", "Rejected"],
      DISPUTED: ["badge-red", "Disputed"],
    };
    const [cls, lbl] = map[s] || ["badge", s.replace(/_/g, " ").toLowerCase()];
    return `<span class="badge ${cls}">${esc(lbl)}</span>`;
  }

  // ── Pricing Helpers for Wizard Preview ───────────────────────────────────
  function getDiagnosisPricingClient(vType, sMode, zone) {
    const vt = vType === "car" ? "car" : "bike";
    const sm = ["roadside", "home", "in_workshop"].includes(sMode) ? sMode : "home";
    const cfgVeh = (state.diagnosisConfig && state.diagnosisConfig[vt]) || {};
    const blk = cfgVeh[sm] || {};
    const zAdjMap = (state.diagnosisConfig && state.diagnosisConfig.zone_adjustments) || {};
    const zAdj = Math.max(0, Number(zAdjMap[zone] || 0));
    const rawVisit = blk.visit_fee != null ? Number(blk.visit_fee) : Number((state.visitFees[sm] || {})[vt] || 0);
    const visitFee = sm === "in_workshop" ? 0 : (rawVisit > 0 ? rawVisit + zAdj : 0);
    const diagnosisFee = Math.max(0, Number(blk.diagnosis_fee || (vt === "car" ? 300 : 150)));
    const mins = Math.max(15, Number(blk.included_minutes || 30));
    const scope = blk.inspection_scope || "Preliminary mechanical & electrical fault inspection";
    return { visitFee, diagnosisFee, includedMinutes: mins, inspectionScope: scope };
  }

  function computeWizardEstimate() {
    const w = state.wizard;
    const vt = w.vehicleType || "car";
    const sm = w.serviceMode || "home";
    let baseVisit = 0;
    let diagnosisFee = 0;
    let laborSum = 0;
    const lineRows = [];

    if (w.bookingType === "diagnosis") {
      const dp = getDiagnosisPricingClient(vt, sm, w.zone);
      baseVisit = dp.visitFee;
      diagnosisFee = dp.diagnosisFee;
      lineRows.push({ label: `Preliminary Diagnosis (${dp.includedMinutes} mins)`, amount: diagnosisFee });
    } else {
      baseVisit = Number((state.visitFees[sm] || {})[vt] || 0);
      for (const pid of Object.keys(w.selectedProblems)) {
        if (pid === "other") {
          const entry = w.selectedProblems[pid];
          lineRows.push({ label: entry.customTitle || "Other / Unlisted Issue (quoted after inspection)", amount: 0 });
        } else {
          const svc = state.catalog.find((s) => s.id === pid);
          if (svc) {
            const p = Number(svc.price || 0);
            laborSum += p;
            lineRows.push({ label: svc.title, amount: p });
          }
        }
      }
    }

    const memStatus = state.me.membership_status || {};
    let finalVisit = baseVisit;
    let freeVisitApplied = false;
    if (finalVisit > 0 && Number(memStatus.free_visits_remaining || 0) > 0) {
      finalVisit = 0;
      freeVisitApplied = true;
    }
    const discPct = Number(memStatus.discount_pct || 0);
    const memDisc = discPct > 0 ? Math.round(laborSum * (discPct / 100)) : 0;
    const subtotal = finalVisit + diagnosisFee + laborSum;
    const afterMem = Math.max(0, subtotal - memDisc);
    const vouDisc = Math.min(afterMem, Math.max(0, Number(w.voucherDiscount || 0)));
    const total = Math.max(0, subtotal - memDisc - vouDisc);

    return {
      baseVisit,
      finalVisit,
      freeVisitApplied,
      diagnosisFee,
      laborSum,
      lineRows,
      memDisc,
      vouDisc,
      subtotal,
      total,
    };
  }

  // ── Navigation & Shell Switching ─────────────────────────────────────────
  function prefillWizardFromUser() {
    const u = state.me.user;
    if (!u) return;
    if (!state.wizard.customerName) state.wizard.customerName = u.name || "";
    if (!state.wizard.customerPhone) state.wizard.customerPhone = u.phone || "";
    if (u.default_zone && ZONE_LABELS[u.default_zone]) state.wizard.zone = u.default_zone;
    if (!state.wizard.addressText && u.default_address) state.wizard.addressText = u.default_address;
    if (!state.wizard.landmark && u.default_landmark) state.wizard.landmark = u.default_landmark;
  }

  function openPortal(tabId = "dashboard") {
    state.viewMode = "portal";
    state.activeTab = tabId;
    document.getElementById("publicHomeWrap").style.display = "none";
    document.getElementById("customerPortalWrap").style.display = "block";
    document.getElementById("publicNavLinks").style.display = "none";
    document.getElementById("mobileSidebarToggle").style.display = "";
    closeMobileSidebar();
    renderNavActions();
    renderCustomerSidebar();
    renderCustomerMain();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function openPublicHome() {
    state.viewMode = "public";
    document.getElementById("customerPortalWrap").style.display = "none";
    document.getElementById("publicHomeWrap").style.display = "block";
    document.getElementById("publicNavLinks").style.display = "";
    document.getElementById("mobileSidebarToggle").style.display = "none";
    closeMobileSidebar();
    renderNavActions();
  }

  function startBookingFlow({ bookingType = "specific_issues", vehicleType = "", problemId = "", serviceMode = "" } = {}) {
    prefillWizardFromUser();
    if (!state.wizard.clientRequestId) {
      state.wizard.clientRequestId = newClientRequestId();
    }
    state.wizard.bookingType = bookingType;
    if (serviceMode && MODE_LABELS[serviceMode]) {
      state.wizard.serviceMode = serviceMode;
    }
    if (vehicleType && (vehicleType === "car" || vehicleType === "bike")) {
      if (state.wizard.vehicleType && state.wizard.vehicleType !== vehicleType) {
        state.wizard.selectedProblems = {};
        state.wizard.vehicleProfileId = "";
        state.wizard.vehicleModel = "";
        state.wizard.vehiclePlate = "";
      }
      state.wizard.vehicleType = vehicleType;
    }
    if (problemId && bookingType === "specific_issues") {
      const svc = state.catalog.find((x) => x.id === problemId);
      if (svc) {
        if (state.wizard.vehicleType !== svc.vehicle) {
          state.wizard.selectedProblems = {};
        }
        state.wizard.vehicleType = svc.vehicle;
        state.wizard.selectedProblems[problemId] = state.wizard.selectedProblems[problemId] || { description: "", customTitle: "" };
        state.wizard.step = 2;
      }
    } else if (bookingType === "diagnosis") {
      state.wizard.selectedProblems = {};
      state.wizard.step = state.wizard.vehicleType ? 2 : 1;
    }
    openPortal("book");
  }

  function closeMobileSidebar() {
    document.getElementById("customerSidebar")?.classList.remove("open");
    document.getElementById("portalBackdrop")?.classList.remove("open");
  }

  function renderNavActions() {
    const slot = document.getElementById("navActionsSlot");
    if (!slot) return;
    if (!state.me.authenticated) {
      slot.innerHTML = `
        <a href="/login" class="btn btn-secondary btn-sm">Sign in</a>
        <button type="button" class="btn btn-primary btn-sm" id="navStartBookBtn">Book a service</button>
      `;
      document.getElementById("navStartBookBtn").onclick = () => startBookingFlow({ bookingType: "specific_issues" });
      return;
    }

    if (state.me.role === "workshop" || state.me.role === "admin") {
      const dest = state.me.role === "admin" ? "/admin" : "/workshop";
      slot.innerHTML = `
        <a href="${dest}" class="btn btn-primary btn-sm">Open ${esc(state.me.role)} portal</a>
        <button type="button" class="btn btn-secondary btn-sm" id="navLogoutBtn">Sign out</button>
      `;
      document.getElementById("navLogoutBtn").onclick = doLogout;
      return;
    }

    const uName = (state.me.user && state.me.user.name) ? state.me.user.name.split(" ")[0] : state.me.username;
    slot.innerHTML = `
      ${state.viewMode === "public"
        ? `<button type="button" class="btn btn-charcoal btn-sm" id="navOpenPortalBtn">My portal (${esc(uName)})</button>`
        : ""
      }
      <button type="button" class="btn btn-secondary btn-sm" id="navLogoutBtn">Sign out</button>
    `;
    const openBtn = document.getElementById("navOpenPortalBtn");
    if (openBtn) openBtn.onclick = () => openPortal(state.me.active_booking ? "active" : "dashboard");
    document.getElementById("navLogoutBtn").onclick = doLogout;
  }

  async function doLogout() {
    try {
      await api("/api/logout", { method: "POST", body: "{}" });
    } catch (_) {}
    window.location.href = "/login";
  }

  // ── Hero Live Ads Panel ──────────────────────────────────────────────────
  function renderHeroAdsPanel() {
    const panel = document.getElementById("heroAdsPanel");
    if (!panel) return;
    const list = state.ads && state.ads.length ? state.ads : [{
      badge: "MECH DHAKA",
      title: "Car & Motorcycle Repair Across Bashundhara R/A, 300ft, 100ft & Dhanmondi",
      subtitle: "Verified partner workshops, upfront diagnosis & itemized quotation approval before any repair starts.",
      cta_text: "Book a Service",
      target_filter: "all",
      bg_style: "slate",
    }];
    if (state.adIndex >= list.length) state.adIndex = 0;
    if (state.adIndex < 0) state.adIndex = list.length - 1;
    const ad = list[state.adIndex];

    panel.className = "hero-ads-panel" + (ad.bg_style === "orange" ? " style-orange" : "");
    const badgeEl = document.getElementById("heroAdBadge");
    const counterEl = document.getElementById("heroAdCounter");
    const titleEl = document.getElementById("heroAdTitle");
    const subEl = document.getElementById("heroAdSubtitle");
    const ctaBtn = document.getElementById("heroAdCtaBtn");
    const dotsEl = document.getElementById("heroAdDots");

    if (badgeEl) badgeEl.textContent = ad.badge || "OFFER";
    if (counterEl) counterEl.textContent = `${state.adIndex + 1} / ${list.length}`;
    if (titleEl) titleEl.textContent = ad.title || "";
    if (subEl) subEl.textContent = ad.subtitle || "";
    if (ctaBtn) {
      ctaBtn.textContent = ad.cta_text || "Book Now";
      ctaBtn.onclick = () => {
        const tf = String(ad.target_filter || "all").toLowerCase();
        if (tf === "diagnosis") startBookingFlow({ bookingType: "diagnosis" });
        else if (tf === "car" || tf === "bike") startBookingFlow({ bookingType: "specific_issues", vehicleType: tf });
        else startBookingFlow({ bookingType: "specific_issues" });
      };
    }
    if (dotsEl) {
      dotsEl.innerHTML = list.map((_, i) => `<button type="button" class="ads-dot ${i === state.adIndex ? "active" : ""}" data-ad-idx="${i}" aria-label="Show slide ${i + 1}"></button>`).join("");
      dotsEl.querySelectorAll(".ads-dot").forEach((d) => {
        d.onclick = () => {
          state.adIndex = Number(d.dataset.adIdx);
          renderHeroAdsPanel();
        };
      });
    }
    const prevBtn = document.getElementById("heroAdPrevBtn");
    const nextBtn = document.getElementById("heroAdNextBtn");
    if (prevBtn) prevBtn.onclick = () => { state.adIndex = (state.adIndex - 1 + list.length) % list.length; renderHeroAdsPanel(); };
    if (nextBtn) nextBtn.onclick = () => { state.adIndex = (state.adIndex + 1) % list.length; renderHeroAdsPanel(); };
  }

  function startHeroAdsRotation() {
    if (state.adTimer) clearInterval(state.adTimer);
    if (!state.ads || state.ads.length <= 1) return;
    state.adTimer = setInterval(() => {
      if (state.viewMode !== "public") return;
      state.adIndex = (state.adIndex + 1) % state.ads.length;
      renderHeroAdsPanel();
    }, 6000);
  }

  // ── Foodpanda-Style Independent Workshop Marketplace Discovery ───────────
  const CAP_LABELS_EN = {
    general_repair: "General Tune-Up",
    battery_electrical: "Electrical & Wiring",
    tire_puncture: "Tire & Puncture",
    brake_clutch: "Brakes & Clutch",
    ac_cooling: "AC & Cooling",
    obd_diagnostics: "OBD & Inspection",
    engine_overhaul: "Engine & Overheating",
    towing_recovery: "Towing & Recovery",
  };
  const CAP_LABELS_BN = {
    general_repair: "সাধারণ সার্ভিসিং",
    battery_electrical: "ইলেকট্রিক্যাল ও ওয়্যারিং",
    tire_puncture: "চাকা ও পাংচার",
    brake_clutch: "ব্রেক ও ক্লাচ",
    ac_cooling: "এসি ও কুলিং",
    obd_diagnostics: "কম্পিউটার স্ক্যান ও পরীক্ষা",
    engine_overhaul: "ইঞ্জিন ও ওভারহিটিং",
    towing_recovery: "টোয়িং ও রিকভারি",
  };

  function capLabel(cap) {
    const isBn = window.MECH_I18N && window.MECH_I18N.getLang() === "bn";
    return (isBn ? CAP_LABELS_BN[cap] : CAP_LABELS_EN[cap]) || cap.replace(/_/g, " ");
  }

  async function loadWorkshopDiscovery() {
    const grid = document.getElementById("workshopDiscoveryGrid");
    if (!grid) return;
    const params = new URLSearchParams();
    if (state.wsFilterMode && state.wsFilterMode !== "all") params.set("service_mode", state.wsFilterMode);
    if (state.wsFilterZone && state.wsFilterZone !== "all") params.set("zone", state.wsFilterZone);
    if (state.wsFilterVehicle && state.wsFilterVehicle !== "all") params.set("vehicle", state.wsFilterVehicle);
    if (state.wsFilterCap && state.wsFilterCap !== "all") params.set("capability", state.wsFilterCap);
    if (state.wsSort) params.set("sort", state.wsSort);
    if (state.wsAvailableNow) params.set("available_now", "1");
    const q = (document.getElementById("wsProblemSearch")?.value || "").trim();
    if (q) params.set("q", q);
    try {
      const res = await api("/api/workshops/discover" + (params.toString() ? "?" + params.toString() : ""));
      state.discoveredWorkshops = res.workshops || [];
      renderWorkshopDiscovery();
    } catch (_) {
      grid.innerHTML = `<div class="card"><p class="card-sub">Unable to load workshops right now.</p></div>`;
    }
  }

  function renderWorkshopDiscovery() {
    const grid = document.getElementById("workshopDiscoveryGrid");
    const badge = document.getElementById("wsDiscoverCountBadge");
    if (!grid) return;
    const isBn = window.MECH_I18N && window.MECH_I18N.getLang() === "bn";
    const toBn = (n) => String(n).replace(/\d/g, (d) => "০১২৩৪৫৬৭৮৯"[Number(d)]);
    const minR = Number(state.wsMinRating || 0);
    const list = (state.discoveredWorkshops || []).filter((w) => minR <= 0 || (w.review_count > 0 && Number(w.avg_rating || 0) >= minR));
    const ico = (name, sz = 16) => (window.MECH_UI ? window.MECH_UI.icon(name, sz) : "");

    if (badge) {
      badge.textContent = isBn
        ? `${toBn(list.length)}টি ওয়ার্কশপ পাওয়া গেছে`
        : `${list.length} Workshop${list.length === 1 ? "" : "s"} Found`;
    }

    if (!list.length) {
      grid.className = "mp-workshop-grid";
      grid.innerHTML = `
        <div class="card" style="grid-column:1 / -1;text-align:center;padding:32px;">
          <h3 class="card-title">${isBn ? "এই ফিল্টারে কোনো ওয়ার্কশপ পাওয়া যায়নি" : "No workshops match these filters"}</h3>
          <p class="card-sub" style="margin:6px auto 16px;max-width:460px;">${isBn ? "সব ঢাকা এলাকার ওয়ার্কশপ দেখুন অথবা সরাসরি হোয়াটসঅ্যাপে বুক করুন।" : "Reset filters to view all registered Dhaka workshops or book via WhatsApp."}</p>
          <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary btn-sm" id="wsResetFiltersBtn">${isBn ? "সব ঢাকার ওয়ার্কশপ দেখুন" : "Show All Dhaka Workshops"}</button>
            <button type="button" class="btn btn-whatsapp btn-sm" id="wsEmptyWaBtn">${isBn ? "হোয়াটসঅ্যাপে বুক করুন" : "Book via WhatsApp"}</button>
          </div>
        </div>
      `;
      document.getElementById("wsResetFiltersBtn")?.addEventListener("click", () => document.getElementById("wsSidebarResetBtn")?.click());
      document.getElementById("wsEmptyWaBtn")?.addEventListener("click", () => document.getElementById("heroBookWhatsappBtn")?.click());
      return;
    }

    if (state.wsViewMode === "map") {
      grid.className = "";
      grid.innerHTML = `
        <div class="card" style="padding:18px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
            <div>
              <h3 class="card-title" style="margin:0;">Dhaka Workshop Area Map Directory</h3>
              <p class="card-sub" style="margin:2px 0 0;">Zero-fee OpenStreetMap coordinate links for every matching workshop.</p>
            </div>
            <span class="badge badge-steel">${list.length} locations</span>
          </div>
          <div class="grid-2" style="gap:12px;">
            ${list.map((w) => {
              const osmUrl = (w.lat && w.lng) ? `https://www.openstreetmap.org/?mlat=${w.lat}&mlon=${w.lng}#map=15/${w.lat}/${w.lng}` : "";
              return `
                <div class="card-muted" style="padding:14px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
                  <div>
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                      <strong>${esc(w.shop_name)}</strong>
                      <span class="badge ${w.is_online ? "badge-green" : ""}">${w.is_online ? "Open Now" : "Offline"}</span>
                    </div>
                    <div style="font-size:12.5px;color:var(--mech-steel);margin-top:4px;">${ico("map-pin", 14)} ${esc(w.zone_label)} · ${w.approx_distance_km != null ? `~${w.approx_distance_km} km approx.` : esc(w.operating_hours || "8 AM–11 PM")}</div>
                    <div style="font-size:12px;color:var(--muted);margin-top:4px;">Rating: ${w.review_count > 0 ? `${w.avg_rating}/5 (${w.review_count})` : "New Workshop"}</div>
                  </div>
                  <div style="display:flex;gap:8px;flex-wrap:wrap;">
                    ${osmUrl ? `<a href="${esc(osmUrl)}" target="_blank" rel="noopener noreferrer" class="btn btn-outline btn-sm">${ico("map", 14)} OpenStreetMap</a>` : ""}
                    <button type="button" class="btn btn-secondary btn-sm ws-view-store-btn" data-wid="${w.id}">View Workshop</button>
                    <button type="button" class="btn btn-primary btn-sm ws-quick-book-btn" data-wid="${w.id}" ${w.at_capacity ? "disabled" : ""}>Book Now</button>
                  </div>
                </div>
              `;
            }).join("")}
          </div>
        </div>
      `;
    } else {
      grid.className = "mp-workshop-grid";
      grid.innerHTML = list.map((w) => {
        const isSaved = window.MECH_UI ? window.MECH_UI.savedWorkshops.has(w.id) : false;
        const ratingHtml = w.review_count > 0
          ? `<span class="ws-rating-pill">${ico("star", 14)} ${isBn ? toBn(w.avg_rating) : w.avg_rating} <span style="font-weight:400;color:var(--mech-steel);">(${isBn ? toBn(w.review_count) : w.review_count})</span></span>`
          : `<span class="badge" style="font-size:11px;">${isBn ? "নতুন ওয়ার্কশপ" : "New Workshop"}</span>`;
        const statusHtml = w.at_capacity
          ? `<span class="badge badge-amber">${isBn ? "পূর্ণ বুকিং" : "Busy"}</span>`
          : w.is_online
          ? `<span class="badge badge-green" style="background:rgba(34,197,94,0.2);color:#DCFCE7;border-color:rgba(74,222,128,0.4);">${isBn ? "এখন খোলা" : "Available"}</span>`
          : `<span class="badge" style="background:rgba(148,163,184,0.2);color:#E2E8F0;border-color:rgba(148,163,184,0.35);">${isBn ? "বন্ধ" : "Offline"}</span>`;
        const vehBadges = [w.supports_car ? (isBn ? "গাড়ি" : "Car") : "", w.supports_bike ? (isBn ? "বাইক" : "Bike") : ""].filter(Boolean).join(" · ");
        const modeTagsHtml = [
          w.supports_sos ? `<span class="ws-mode-tag sos">${isBn ? "এসওএস" : "SOS"}</span>` : "",
          w.supports_home ? `<span class="ws-mode-tag home">${isBn ? "হোম" : "In-Home"}</span>` : "",
          w.supports_in_workshop ? `<span class="ws-mode-tag bay">${isBn ? "ওয়ার্কশপ" : "In-Workshop"}</span>` : "",
        ].filter(Boolean).join("");
        const capHtml = (w.capabilities || []).slice(0, 3).map((c) => `<span class="ws-cap-pill">${esc(capLabel(c))}</span>`).join("");
        const partialHtml = w.match_type === "partial"
          ? `<div><span class="partial-match-pill">Partial match · Missing: ${(w.missing_capabilities || []).map(capLabel).join(", ")}</span></div>`
          : "";
        const estStr = w.est_mode_price > 0 ? `Est. ${bdt(w.est_mode_price)}` : (w.est_inspection_price > 0 ? `Inspection ~${bdt(w.est_inspection_price)}` : "৳0 visit fee");

        return `
          <article class="ws-card-v2 ${w.is_online ? "" : "offline"}">
            <div class="ws-card-cover-v2">
              ${w.cover_path ? `<img src="${esc(w.cover_path)}" alt="${esc(w.shop_name)}" class="ws-cover-img" loading="lazy" />` : ""}
              <div class="ws-card-cover-scrim"></div>
              <div class="ws-card-cover-top">
                <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                  ${w.verification_status === "VERIFIED" ? `<span class="badge" style="background:rgba(34,197,94,0.2);color:#DCFCE7;border-color:rgba(74,222,128,0.4);font-size:11px;">${ico("shield-check", 12)} Verified</span>` : `<span class="badge" style="font-size:11px;">Listed</span>`}
                  ${statusHtml}
                </div>
                <button type="button" class="ws-save-btn ${isSaved ? "saved" : ""}" data-wid="${w.id}" aria-label="Save workshop" title="Save workshop">${ico("heart", 15)}</button>
              </div>
              <div class="ws-card-cover-bottom" style="display:flex;align-items:center;gap:10px;">
                ${w.logo_path ? `<img src="${esc(w.logo_path)}" alt="${esc(w.shop_name)}" class="ws-logo-avatar" loading="lazy" />` : ""}
                <div style="min-width:0;">
                  <h3 style="margin:0;font-size:16.5px;font-weight:600;color:#fff;line-height:1.25;">${esc(w.shop_name)}</h3>
                  <div style="font-size:12px;color:#CBD5E1;margin-top:2px;display:flex;align-items:center;gap:4px;">
                    ${ico("map-pin", 12)} <span>${esc(w.zone_label)}${w.approx_distance_km != null ? ` · ~${w.approx_distance_km} km` : ""}</span>
                  </div>
                </div>
              </div>
            </div>
            <div class="ws-card-content-v2">
              <div class="ws-card-meta-row">
                ${ratingHtml}
                <span class="mono" style="font-weight:600;color:var(--mech-charcoal);">${esc(estStr)}</span>
              </div>
              <div class="ws-card-meta-row" style="font-size:12px;">
                <span>${esc(vehBadges)} · ${esc(w.operating_hours || "8 AM–11 PM")}</span>
                <span class="mono">${w.completed_jobs} jobs</span>
              </div>
              <div class="ws-mode-tags" style="margin:0;">${modeTagsHtml}</div>
              ${partialHtml}
              <div class="ws-cap-pills" style="margin:0;">${capHtml}</div>
              <div class="ws-card-actions" style="margin-top:auto;padding-top:8px;">
                <button type="button" class="btn btn-secondary btn-sm ws-view-store-btn" data-wid="${w.id}">${isBn ? "বিস্তারিত" : "View Workshop"}</button>
                <button type="button" class="btn btn-primary btn-sm ws-quick-book-btn" data-wid="${w.id}" ${w.at_capacity ? "disabled" : ""}>${w.at_capacity ? (isBn ? "পূর্ণ" : "Busy") : (isBn ? "বুক করুন" : "Book Now")}</button>
              </div>
            </div>
          </article>
        `;
      }).join("");
    }

    grid.querySelectorAll(".ws-save-btn").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        if (!window.MECH_UI) return;
        const saved = window.MECH_UI.savedWorkshops.toggle(btn.dataset.wid);
        btn.classList.toggle("saved", saved);
        showToast(saved ? "Workshop saved to your favorites." : "Workshop removed from saved list.");
      };
    });

    grid.querySelectorAll(".ws-view-store-btn").forEach((btn) => {
      btn.onclick = () => {
        const w = state.discoveredWorkshops.find((x) => String(x.id) === String(btn.dataset.wid));
        if (w) openWorkshopStorefront(w);
      };
    });
    grid.querySelectorAll(".ws-quick-book-btn").forEach((btn) => {
      btn.onclick = () => {
        const w = state.discoveredWorkshops.find((x) => String(x.id) === String(btn.dataset.wid));
        if (w) openQuickBookModal(w);
      };
    });
  }

  async function openWorkshopStorefront(w) {
    const modal = document.getElementById("workshopStorefrontModal");
    if (!modal) return;
    const isBn = window.MECH_I18N && window.MECH_I18N.getLang() === "bn";
    let detail = w;
    try {
      const res = await api(`/api/workshops/${w.id}`);
      if (res && res.workshop) detail = { ...w, ...res.workshop };
    } catch (_) {}

    document.getElementById("wsStoreTitle").textContent = detail.shop_name;
    document.getElementById("wsStoreStatusBadge").textContent = detail.at_capacity
      ? (isBn ? "বর্তমানে ব্যস্ত · পূর্ণ বুকিং" : "At Full Capacity")
      : detail.is_online
      ? (isBn ? "এখন খোলা · স্বাধীন পার্টনার" : "Open Now · Verified Independent")
      : (isBn ? "বর্তমানে বন্ধ · স্বাধীন পার্টনার" : "Currently Offline · Verified Independent");
    document.getElementById("wsStoreMeta").textContent = `${detail.zone_label} · ${detail.operating_hours || "8:00 AM - 11:00 PM"} · ${detail.completed_jobs} ${isBn ? "কাজ সম্পন্ন" : "jobs completed"}`;
    const body = document.getElementById("wsStoreBody");
    const revs = detail.reviews || detail.recent_reviews || [];
    const reviewsHtml = revs.length
      ? revs.map((rv) => `
          <div class="card-muted" style="padding:10px 12px;margin-bottom:8px;">
            <div style="display:flex;justify-content:space-between;font-size:13px;"><strong>${esc(rv.customer_name)}</strong><span class="mono" style="color:var(--mech-copper);font-weight:700;">★ ${rv.rating_score}/5</span></div>
            <div style="font-size:12.5px;color:var(--ink-secondary);margin-top:4px;" data-i18n-skip="1">${esc(rv.rating_comment)}</div>
            ${rv.workshop_reply ? `<div style="font-size:12px;margin-top:6px;padding:6px 8px;border-left:3px solid var(--mech-steel);background:#fff;border-radius:6px;" data-i18n-skip="1"><strong>Workshop reply:</strong> ${esc(rv.workshop_reply)}</div>` : ""}
          </div>
        `).join("")
      : `<p class="card-sub">${isBn ? "এখনো কোনো রিভিউ নেই — যাচাইকৃত কাজ শেষে গ্রাহকেরা রিভিউ দিতে পারবেন।" : "No reviews yet — reviews unlock only after verified completed jobs."}</p>`;

    const galleryHtml = (detail.gallery || []).length
      ? `<div style="margin-bottom:14px;"><div style="font-size:12px;font-weight:600;color:var(--muted);margin-bottom:6px;">Workshop Gallery</div><div class="ws-gallery-grid">${detail.gallery.map((g) => `<img src="${esc(g)}" alt="Workshop photo" loading="lazy" />`).join("")}</div></div>`
      : "";

    body.innerHTML = `
      ${detail.cover_path ? `<img src="${esc(detail.cover_path)}" alt="${esc(detail.shop_name)}" class="ws-cover-strip" />` : ""}
      <p style="margin:0 0 12px;font-size:13.5px;color:var(--ink-secondary);" data-i18n-skip="1">${esc(detail.bio)}</p>
      <div class="grid-2" style="margin-bottom:12px;gap:8px;font-size:12.5px;">
        <div class="card-muted" style="padding:8px 10px;"><strong>Hours:</strong> ${esc(detail.operating_hours || "8:00 AM - 11:00 PM")}<br/><strong>Address:</strong> ${esc(detail.address || detail.zone_label)}</div>
        <div class="card-muted" style="padding:8px 10px;"><strong>Rating:</strong> ${detail.review_count > 0 ? `★ ${detail.avg_rating} (${detail.review_count} reviews)` : "New workshop / No reviews yet"}<br/><strong>Capacity:</strong> ${detail.active_jobs_count || 0} / ${detail.max_active_jobs || 5} active jobs</div>
      </div>
      ${detail.maps_url ? `<div style="margin-bottom:12px;"><a href="${esc(detail.maps_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">View area on OpenStreetMap</a></div>` : ""}
      ${galleryHtml}
      <div style="margin-bottom:14px;">
        <div style="font-size:12px;font-weight:600;color:var(--muted);margin-bottom:6px;">${isBn ? "দক্ষতা ও সেবাসমূহ" : "Declared Specialties"}</div>
        <div class="ws-cap-pills">${(detail.capabilities || []).map((c) => `<span class="ws-cap-pill">${esc(capLabel(c))}</span>`).join("")}</div>
      </div>
      <div style="margin-bottom:16px;">
        <div style="font-size:12px;font-weight:600;color:var(--muted);margin-bottom:6px;">${isBn ? "যাচাইকৃত গ্রাহক রিভিউ" : "Verified Customer Reviews"}</div>
        ${reviewsHtml}
      </div>
      <div class="alert alert-amber" style="font-size:12px;margin-bottom:14px;">
        ${isBn ? "নিরাপত্তার জন্য বুকিং নিশ্চিত হওয়ার পর ওয়ার্কশপের ফোন নম্বর দেখানো হবে।" : "For marketplace safety, direct workshop contact is shared once your booking is accepted."}
      </div>
      <div class="ws-store-sticky-cta">
        <button type="button" class="btn btn-primary btn-lg btn-block" id="wsStoreBookBtn" ${detail.at_capacity ? "disabled" : ""}>
          <span>${detail.at_capacity ? "Currently at Capacity" : (isBn ? "এই ওয়ার্কশপ বুক করুন" : "Book This Workshop")}</span>
        </button>
      </div>
    `;
    document.getElementById("wsStoreBookBtn").onclick = () => {
      modal.classList.remove("open");
      openQuickBookModal(detail);
    };
    modal.classList.add("open");
  }

  function updateQuickBookFee() {
    const mode = document.getElementById("qbMode")?.value || "home";
    const veh = document.getElementById("qbVehicleType")?.value || "car";
    const fees = state.visitFees || { home: { car: 400, bike: 250 }, roadside: { car: 600, bike: 350 }, in_workshop: { car: 0, bike: 0 } };
    const amt = Number((fees[mode] || {})[veh] || 0);
    const el = document.getElementById("qbVisitFeeVal");
    if (el) el.textContent = bdt(amt);
  }

  function openQuickBookModal(workshop) {
    const modal = document.getElementById("quickBookModal");
    if (!modal) return;
    const errEl = document.getElementById("qbErr");
    const resEl = document.getElementById("qbResult");
    if (errEl) errEl.style.display = "none";
    if (resEl) resEl.style.display = "none";

    document.getElementById("qbShopId").value = workshop ? String(workshop.id) : "";
    document.getElementById("qbModalTitle").textContent = workshop ? `Book ${workshop.shop_name}` : "Quick 3-Tap Booking";
    document.getElementById("qbChosenShopLine").textContent = workshop
      ? `Direct request to independent workshop in ${workshop.zone_label} (~${workshop.avg_eta_mins}m ETA).`
      : "Open marketplace request across Dhaka verified workshops.";

    if (workshop && workshop.zone) {
      document.getElementById("qbZone").value = workshop.zone;
    }
    // Restrict Service Mode dropdown strictly to categories this workshop supports!
    const modeSel = document.getElementById("qbMode");
    if (modeSel) {
      const modeDefs = [
        { val: "home", label: "In-Home / Parking", ok: !workshop || workshop.supports_home !== false },
        { val: "roadside", label: "SOS Roadside", ok: !workshop || workshop.supports_sos !== false },
        { val: "in_workshop", label: "In-Workshop Bay (৳0 visit fee)", ok: !workshop || workshop.supports_in_workshop !== false },
      ].filter((m) => m.ok);
      modeSel.innerHTML = modeDefs.map((m) => `<option value="${m.val}">${m.label}</option>`).join("");
      if (state.wsFilterMode && state.wsFilterMode !== "all" && modeDefs.some((m) => m.val === state.wsFilterMode)) {
        modeSel.value = state.wsFilterMode;
      }
    }
    if (state.wsFilterCap && state.wsFilterCap !== "all") {
      const issEl = document.getElementById("qbIssue");
      if (issEl && !issEl.value) issEl.value = capLabel(state.wsFilterCap);
    }
    if (state.me && state.me.user) {
      const u = state.me.user;
      if (u.name && !document.getElementById("qbName").value) document.getElementById("qbName").value = u.name;
      if (u.phone && !document.getElementById("qbPhone").value) document.getElementById("qbPhone").value = u.phone;
      if (u.default_address && !document.getElementById("qbAddress").value) document.getElementById("qbAddress").value = u.default_address;
    }
    updateQuickBookFee();
    modal.classList.add("open");
  }

  // ── Public Homepage Rendering ────────────────────────────────────────────
  function renderPublicCatalog() {
    const grid = document.getElementById("publicCatalogGrid");
    if (!grid) return;
    const lang = window.MECH_I18N ? window.MECH_I18N.getLang() : "en";
    const isBn = lang === "bn";
    const q = (document.getElementById("publicCatalogSearch")?.value || "").trim().toLowerCase();
    const filtered = state.catalog.filter((s) => {
      if (state.publicVehFilter !== "all" && s.vehicle !== state.publicVehFilter) return false;
      if (!q) return true;
      const hay = `${s.title || ""} ${s.title_bn || ""} ${s.description || ""} ${s.description_bn || ""} ${s.category_label || ""} ${s.tag || ""}`.toLowerCase();
      return hay.includes(q);
    });
    const countEl = document.getElementById("publicCatalogCount");
    if (countEl) {
      countEl.textContent = isBn
        ? `${String(filtered.length).replace(/\d/g, (d) => "০১২৩৪৫৬৭৮৯"[Number(d)])}`
        : `${filtered.length}`;
    }
    if (!filtered.length) {
      grid.innerHTML = `<div class="card"><p class="card-sub">${isBn ? "কোনো মিল পাওয়া যায়নি।" : "No matching services found."}</p></div>`;
      return;
    }
    grid.innerHTML = filtered
      .map((s) => {
        const displayTitle = isBn ? (s.title_bn || s.title) : s.title;
        const displayDesc = isBn ? (s.description_bn || s.description) : s.description;
        const vehLabel = isBn
          ? (s.vehicle === "car" ? "গাড়ির সেবা" : "মোটরসাইকেল")
          : (s.vehicle === "car" ? "Car Service" : "Motorcycle");
        const wDays = Number(s.warranty_days || 3);
        const wLabel = isBn
          ? `${String(wDays).replace(/\d/g, (d) => "০১২৩৪৫৬৭৮৯"[Number(d)])} দিনের ওয়ারেন্টি`
          : `${wDays}-day warranty`;
        const priceLabel = isBn ? `আনুমানিক ${bdt(s.price)}` : `Est. ${bdt(s.price)}`;
        const bookLabel = isBn ? "এখনই বুক করুন" : "Book Now";
        return `
      <article class="card catalog-card" style="display:flex;flex-direction:column;justify-content:space-between;">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px;">
            <span class="badge ${s.vehicle === "car" ? "badge-steel" : "badge-copper"}">${vehLabel}</span>
            <span class="catalog-price-pill">${priceLabel}</span>
          </div>
          ${s.image_path ? `<img src="${esc(s.image_path)}" alt="${esc(displayTitle)}" loading="lazy" decoding="async" style="width:100%;height:140px;object-fit:cover;border-radius:8px;margin-bottom:12px;border:1px solid var(--border);" />` : ""}
          <h3 class="card-title" style="font-size:16px;">${esc(displayTitle)}</h3>
          <p class="card-sub" style="margin-top:8px;">${esc(displayDesc)}</p>
        </div>
        <div style="margin-top:18px;padding-top:14px;border-top:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:10px;">
          <span class="badge badge-green" style="font-size:11.5px;">${wLabel}</span>
          <button type="button" class="btn btn-primary btn-3d btn-sm btn-with-arrow pub-select-svc" data-id="${esc(s.id)}">
            <span>${bookLabel}</span>
            <svg class="icon btn-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>
          </button>
        </div>
      </article>
    `;
      })
      .join("");

    grid.querySelectorAll(".pub-select-svc").forEach((btn) => {
      btn.onclick = () => startBookingFlow({ bookingType: "specific_issues", problemId: btn.dataset.id });
    });
  }

  function renderPublicReviews() {
    const grid = document.getElementById("publicReviewsGrid");
    const statsEl = document.getElementById("publicReviewStats");
    if (!grid) return;
    const rd = state.reviewsData || { reviews: [], total_reviews: 0, average_rating: 0 };
    if (statsEl) {
      statsEl.textContent = rd.total_reviews > 0 ? `${rd.average_rating} / 5.0 average (${rd.total_reviews} verified reviews)` : "Verified reviews appear here after completed jobs";
    }
    if (!rd.reviews || rd.reviews.length === 0) {
      grid.innerHTML = `
        <div class="card" style="grid-column: 1 / -1;">
          <div style="font-weight:500;color:var(--ink);">No public customer reviews submitted yet</div>
          <p class="card-sub">Reviews are unlocked strictly after OTP-verified repair completion and verified payment so every review is genuine.</p>
        </div>
      `;
      return;
    }
    grid.innerHTML = rd.reviews
      .slice(0, 6)
      .map(
        (r) => `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <strong style="font-size:14px;">${esc(r.customer_name)}</strong>
          <span class="mono badge badge-copper">${Number(r.rating_score)} / 5</span>
        </div>
        <div style="font-size:12.5px;color:var(--muted);margin-bottom:8px;">
          ${esc(r.vehicle_model || r.vehicle_type.toUpperCase())} · ${esc(r.issue_category)} · ${esc(r.zone_label || r.zone)}
        </div>
        <p style="margin:0;font-size:13.5px;color:var(--ink-secondary);">${esc(r.rating_comment || "Smooth, transparent service.")}</p>
        <div style="margin-top:10px;font-size:12px;color:var(--muted);">Workshop: ${esc(r.shop_name)} · ${esc(r.rated_at)}</div>
      </div>
    `
      )
      .join("");
  }

  // ── Customer Portal Sidebar & Section Router ─────────────────────────────
  function renderCustomerSidebar() {
    const nav = document.getElementById("customerSidebarNav");
    if (!nav) return;
    const hist = state.me.history || [];
    const activeCnt = hist.filter((b) => !["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"].includes(b.status) || !["PAID", "REFUNDED"].includes(b.payment_status)).length;
    const vehCnt = (state.me.vehicles || []).length;
    const savedCnt = window.MECH_UI ? window.MECH_UI.savedWorkshops.get().length : 0;
    const counts = {
      vehicles: vehCnt || "",
      active: activeCnt || "",
      history: hist.length || "",
      saved: savedCnt || "",
      notifications: state.unreadNotifs || "",
      invoices: hist.length || "",
    };

    nav.innerHTML = CUSTOMER_SECTIONS.map(
      (sec) => `
      <button type="button" class="sidebar-link ${state.activeTab === sec.id ? "active" : ""}" data-tab="${sec.id}">
        <span class="sidebar-link-left" style="display:inline-flex;align-items:center;gap:10px;">${window.MECH_UI ? window.MECH_UI.icon(sec.icon || "wrench", 16) : ""}<span>${esc(sec.label)}</span></span>
        ${counts[sec.id] !== undefined && counts[sec.id] !== "" ? `<span class="sidebar-count">${counts[sec.id]}</span>` : ""}
      </button>
    `
    ).join("");

    nav.querySelectorAll(".sidebar-link").forEach((btn) => {
      btn.onclick = () => {
        state.activeTab = btn.dataset.tab;
        closeMobileSidebar();
        renderCustomerSidebar();
        renderCustomerMain();
      };
    });
  }

  function renderCustomerMain() {
    const main = document.getElementById("customerPortalMain");
    if (!main) return;

    // Guests can use the 'book' wizard directly and are prompted to sign in right before final submit
    if (!state.me.authenticated && state.activeTab !== "book") {
      main.innerHTML = `
        <div class="card" style="max-width:520px;">
          <h2 class="card-title">Sign in required</h2>
          <p class="card-sub" style="margin-bottom:16px;">Please sign in or create a free customer account to view your vehicles, active bookings, invoices, and warranties.</p>
          <div style="display:flex;gap:10px;flex-wrap:wrap;">
            <a href="/login" class="btn btn-primary">Sign in / Create account</a>
            <button type="button" class="btn btn-secondary" id="guestGoWizardBtn">Use booking estimator</button>
          </div>
        </div>
      `;
      document.getElementById("guestGoWizardBtn").onclick = () => {
        state.activeTab = "book";
        renderCustomerSidebar();
        renderCustomerMain();
      };
      return;
    }

    switch (state.activeTab) {
      case "dashboard":
        return renderDashboardTab(main);
      case "book":
        return renderBookWizardTab(main);
      case "vehicles":
        return renderVehiclesTab(main);
      case "active":
        return renderActiveBookingsTab(main);
      case "history":
        return renderHistoryTab(main);
      case "saved":
        return renderSavedWorkshopsTab(main);
      case "notifications":
        return renderNotificationsTab(main);
      case "invoices":
        return renderInvoicesTab(main);
      case "warranty":
        return renderWarrantyTab(main);
      case "membership":
        return renderMembershipTab(main);
      case "vouchers":
        return renderVouchersTab(main);
      case "complaints":
        return renderComplaintsTab(main);
      case "settings":
        return renderSettingsTab(main);
      default:
        return renderDashboardTab(main);
    }
  }

  // ── 1. Dashboard Tab ─────────────────────────────────────────────────────
  function renderDashboardTab(main) {
    const u = state.me.user || {};
    const mem = state.me.membership_status || {};
    const ab = state.me.active_booking;
    const unrated = state.me.unrated_completed || [];

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Customer dashboard</h1>
          <p class="portal-page-sub">${esc(u.name || state.me.username)} · ${esc(u.phone || "Add phone in Settings")} · ${esc(ZONE_LABELS[u.default_zone] || "Dhaka")}</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary" id="dashBookRepairBtn">Book a repair</button>
          <button type="button" class="btn btn-secondary" id="dashBookDiagBtn">Book inspection</button>
        </div>
      </div>

      ${!u.phone ? `
        <div class="alert alert-amber" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <span>Your Google account is connected! Add your Bangladesh mobile number and default Dhaka address to complete your profile for faster booking.</span>
          <button type="button" class="btn btn-primary btn-sm" id="dashCompleteProfileBtn">Complete profile</button>
        </div>
      ` : ""}

      <div class="stat-row">
        <div class="stat-card">
          <div class="stat-label">Saved vehicles</div>
          <div class="stat-value">${(state.me.vehicles || []).length}</div>
          <div class="stat-meta">Cars &amp; motorcycles in garage</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Total bookings</div>
          <div class="stat-value">${state.me.services_taken || 0}</div>
          <div class="stat-meta">${state.me.completed_count || 0} completed</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Membership plan</div>
          <div class="stat-value" style="font-size:18px;">${esc(mem.plan_name || "Basic (Free)")}</div>
          <div class="stat-meta">${Number(mem.free_visits_remaining || 0)} free visit(s) left this month</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Active job status</div>
          <div style="margin-top:4px;">${ab ? statusBadge(ab.status) : `<span class="badge">None open</span>`}</div>
          <div class="stat-meta">${ab ? esc(ab.booking_code) : "Ready to dispatch"}</div>
        </div>
      </div>

      ${ab ? `
        <div class="card" style="margin-bottom:20px;border-color:var(--mech-copper-border);">
          <div class="card-header">
            <div>
              <div style="font-size:12px;color:var(--muted);">Current open booking</div>
              <h3 class="card-title"><span class="mono">${esc(ab.booking_code)}</span> · ${esc(ab.issue_category)}</h3>
              <p class="card-sub">${esc(ab.vehicle_model || ab.vehicle_type.toUpperCase())} · ${esc(MODE_LABELS[ab.service_mode] || ab.service_mode)} · Approved bill: <strong class="mono">${bdt(ab.approved_total)}</strong></p>
            </div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              ${statusBadge(ab.status)}
              <button type="button" class="btn btn-primary btn-sm" id="dashOpenActiveBtn">Manage booking</button>
            </div>
          </div>
          ${ab.pending_quotation ? `<div class="alert alert-copper" style="margin:0;">Workshop submitted Quotation V${ab.pending_quotation.version_num} (${bdt(ab.pending_quotation.new_total)}) — awaiting your review and consent.</div>` : ""}
        </div>
      ` : ""}

      ${unrated.length ? `
        <div class="card" style="margin-bottom:20px;">
          <div class="card-header">
            <div>
              <h3 class="card-title">Rate your completed service</h3>
              <p class="card-sub">Share honest feedback for ${esc(unrated[0].booking_code)} (${esc(unrated[0].issue_category)}).</p>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" id="dashGoHistoryRateBtn">Leave review</button>
          </div>
        </div>
      ` : ""}

      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">My garage</h3>
            <button type="button" class="btn btn-secondary btn-sm" id="dashManageVehiclesBtn">Manage vehicles</button>
          </div>
          ${(state.me.vehicles || []).length === 0
            ? `<p class="card-sub">No saved vehicles yet. Add your car or motorcycle once for 1-click booking.</p>`
            : `<div style="display:flex;flex-direction:column;gap:8px;">
                ${state.me.vehicles.slice(0, 3).map((v) => `
                  <div class="card-muted" style="padding:10px 14px;display:flex;justify-content:space-between;align-items:center;">
                    <div>
                      <strong>${esc(v.brand_model)}</strong>
                      <div style="font-size:12px;color:var(--muted);">${v.vehicle_type === "car" ? "Car" : "Motorcycle"} ${v.plate_number ? "· " + esc(v.plate_number) : ""}</div>
                    </div>
                    <button type="button" class="btn btn-secondary btn-sm dash-book-veh" data-vid="${v.id}" data-vtype="${esc(v.vehicle_type)}">Book</button>
                  </div>
                `).join("")}
              </div>`
          }
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title">Not sure what is wrong?</h3>
          </div>
          <p class="card-sub" style="margin-bottom:16px;">Book a preliminary inspection first. Receive a structured diagnosis report and itemized quote before deciding on any repair.</p>
          <button type="button" class="btn btn-charcoal btn-sm" id="dashDiagCardBtn">Book preliminary diagnosis</button>
        </div>
      </div>
    `;

    document.getElementById("dashBookRepairBtn").onclick = () => startBookingFlow({ bookingType: "specific_issues" });
    document.getElementById("dashBookDiagBtn").onclick = () => startBookingFlow({ bookingType: "diagnosis" });
    document.getElementById("dashDiagCardBtn").onclick = () => startBookingFlow({ bookingType: "diagnosis" });
    document.getElementById("dashManageVehiclesBtn").onclick = () => openPortal("vehicles");
    const compProf = document.getElementById("dashCompleteProfileBtn");
    if (compProf) compProf.onclick = () => openPortal("settings");
    const openAct = document.getElementById("dashOpenActiveBtn");
    if (openAct) openAct.onclick = () => openPortal("active");
    const rateBtn = document.getElementById("dashGoHistoryRateBtn");
    if (rateBtn) rateBtn.onclick = () => openPortal("history");

    main.querySelectorAll(".dash-book-veh").forEach((b) => {
      b.onclick = () => {
        const vp = (state.me.vehicles || []).find((x) => String(x.id) === String(b.dataset.vid));
        if (vp) {
          state.wizard.vehicleType = vp.vehicle_type;
          state.wizard.vehicleProfileId = String(vp.id);
          state.wizard.vehicleModel = vp.brand_model;
          state.wizard.vehiclePlate = vp.plate_number || "";
          state.wizard.odometerKm = vp.odometer_km ? String(vp.odometer_km) : "";
          state.wizard.selectedProblems = {};
          state.wizard.step = 2;
          openPortal("book");
        }
      };
    });
  }

  // ── 2. Five-Step Booking Wizard Tab ──────────────────────────────────────
  function renderBookWizardTab(main) {
    prefillWizardFromUser();
    if (!state.wizard.clientRequestId) state.wizard.clientRequestId = newClientRequestId();
    const w = state.wizard;
    const stepTitles = [
      "Choose vehicle",
      "Problems or diagnosis",
      "Service mode",
      "Location & contact",
      "Estimate & confirm",
    ];

    const activeWarning = state.me.active_booking
      ? `<div class="alert alert-amber">You already have an open booking (<strong>${esc(state.me.active_booking.booking_code)}</strong>). Please complete or cancel it in <button type="button" class="btn btn-secondary btn-sm" id="wizJumpActiveBtn" style="margin-left:6px;">Active bookings</button> before submitting a new one.</div>`
      : "";

    let stepBodyHtml = "";

    // STEP 1: Choose Vehicle
    if (w.step === 1) {
      const matchingSaved = (state.me.vehicles || []).filter((v) => !w.vehicleType || v.vehicle_type === w.vehicleType);
      stepBodyHtml = `
        <div class="card">
          <h3 class="card-title">Step 1 — Select vehicle type &amp; details</h3>
          <p class="card-sub" style="margin-bottom:16px;">Switching between Car and Motorcycle automatically clears problem selections so incompatible services are never mixed.</p>

          <div class="choice-grid" style="margin-bottom:20px;">
            <button type="button" class="choice-card ${w.vehicleType === "car" ? "selected" : ""}" data-vtype="car">
              <div style="font-weight:600;font-size:16px;color:var(--ink);">Car / SUV / Microbus</div>
              <div style="font-size:13px;color:var(--ink-secondary);margin-top:4px;">Sedan, hatchback, hybrid, SUV &amp; MPV</div>
            </button>
            <button type="button" class="choice-card ${w.vehicleType === "bike" ? "selected" : ""}" data-vtype="bike">
              <div style="font-weight:600;font-size:16px;color:var(--ink);">Motorcycle / Scooter</div>
              <div style="font-size:13px;color:var(--ink-secondary);margin-top:4px;">Commuter, sports bike &amp; scooter</div>
            </button>
          </div>

          ${w.vehicleType && matchingSaved.length > 0 ? `
            <div class="field">
              <label for="wizSavedVehicle">Choose from saved garage (or enter another vehicle manually)</label>
              <select id="wizSavedVehicle">
                <option value="">-- Enter vehicle details manually --</option>
                ${matchingSaved.map((v) => `<option value="${v.id}" ${String(w.vehicleProfileId) === String(v.id) ? "selected" : ""}>${esc(v.brand_model)} ${v.plate_number ? "(" + esc(v.plate_number) + ")" : ""}</option>`).join("")}
              </select>
            </div>
          ` : ""}

          <div class="form-grid-3">
            <div class="field">
              <label for="wizVehModel">Brand &amp; model</label>
              <input id="wizVehModel" type="text" value="${esc(w.vehicleModel)}" placeholder="${w.vehicleType === "bike" ? "e.g. Yamaha FZ-S V3" : "e.g. Toyota Corolla Axio"}" />
            </div>
            <div class="field">
              <label for="wizVehPlate">Registration number (optional)</label>
              <input id="wizVehPlate" type="text" value="${esc(w.vehiclePlate)}" placeholder="e.g. DM-GA-23-4512" />
            </div>
            <div class="field">
              <label for="wizVehOdo">Odometer km (optional)</label>
              <input id="wizVehOdo" type="number" min="0" max="2000000" value="${esc(w.odometerKm)}" placeholder="e.g. 48500" />
            </div>
          </div>

          ${state.me.authenticated && !w.vehicleProfileId ? `
            <label style="display:inline-flex;align-items:center;gap:8px;font-size:13.5px;cursor:pointer;margin-bottom:8px;">
              <input type="checkbox" id="wizSaveGarageChk" ${w.saveToGarage ? "checked" : ""} />
              <span>Save this vehicle to My Vehicles for future bookings</span>
            </label>
          ` : ""}

          <div style="margin-top:20px;display:flex;justify-content:flex-end;">
            <button type="button" class="btn btn-primary" id="wizStep1Next">Continue to problem selection</button>
          </div>
        </div>
      `;
    }

    // STEP 2: Multi-Problem Selection OR Preliminary Diagnosis
    else if (w.step === 2) {
      const vehServices = state.catalog.filter((s) => s.vehicle === w.vehicleType);
      const selectedIds = Object.keys(w.selectedProblems);
      const dpPreview = getDiagnosisPricingClient(w.vehicleType, w.serviceMode, w.zone);

      stepBodyHtml = `
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Step 2 — What does your ${w.vehicleType === "car" ? "Car" : "Motorcycle"} need?</h3>
              <p class="card-sub">Nothing is preselected. Pick one or multiple specific issues, or book a preliminary diagnosis.</p>
            </div>
            ${w.bookingType === "specific_issues" ? `<span class="badge ${selectedIds.length ? "badge-copper" : ""}">${selectedIds.length} problem(s) selected</span>` : `<span class="badge badge-steel">Diagnosis mode</span>`}
          </div>

          <div class="choice-grid" style="margin-bottom:20px;">
            <button type="button" class="choice-card ${w.bookingType === "specific_issues" ? "selected" : ""}" id="wizChooseSpecificBtn">
              <div style="font-weight:600;color:var(--ink);">Option 1: I know what is wrong</div>
              <div style="font-size:13px;color:var(--ink-secondary);margin-top:4px;">Select one or multiple repair problems (visit fee charged once)</div>
            </button>
            <button type="button" class="choice-card ${w.bookingType === "diagnosis" ? "selected" : ""}" id="wizChooseDiagnosisBtn">
              <div style="font-weight:600;color:var(--ink);">I don't know what's wrong with my vehicle. I need a mechanic to inspect it.</div>
              <div style="font-size:12.5px;color:var(--mech-steel);margin-top:4px;">Transparent upfront visit &amp; inspection fee. Final repair quote requires your approval.</div>
            </button>
          </div>

          ${w.bookingType === "specific_issues" ? `
            <div style="display:flex;flex-direction:column;gap:10px;" id="wizProblemList">
              ${vehServices.map((s) => {
                const isSel = Boolean(w.selectedProblems[s.id]);
                const pNote = isSel ? (w.selectedProblems[s.id].description || "") : "";
                return `
                  <div class="problem-item ${isSel ? "selected" : ""}" data-pid="${esc(s.id)}">
                    <div class="problem-head" data-toggle-pid="${esc(s.id)}">
                      <div style="display:flex;gap:12px;align-items:flex-start;">
                        <span class="problem-check">${isSel ? "✓" : ""}</span>
                        <div>
                          <div style="font-weight:600;color:var(--ink);">${esc(s.title)}</div>
                          <div class="bn-text" style="font-size:12.5px;color:var(--mech-steel);">${esc(s.title_bn || "")}</div>
                          <div style="font-size:12.5px;color:var(--ink-secondary);margin-top:2px;">${esc(s.description)}</div>
                        </div>
                      </div>
                      <div class="mono" style="font-weight:600;color:var(--ink);white-space:nowrap;">${bdt(s.price)}</div>
                    </div>
                    ${isSel ? `
                      <div class="problem-note-box">
                        <input type="text" class="prob-desc-input" data-desc-pid="${esc(s.id)}" value="${esc(pNote)}" placeholder="Optional note for '${esc(s.title)}' (e.g. front left wheel, started yesterday)" />
                      </div>
                    ` : ""}
                  </div>
                `;
              }).join("")}

              <!-- Other / Not Listed Problem -->
              <div class="problem-item ${w.selectedProblems["other"] ? "selected" : ""}">
                <div class="problem-head" data-toggle-pid="other">
                  <div style="display:flex;gap:12px;align-items:flex-start;">
                    <span class="problem-check">${w.selectedProblems["other"] ? "✓" : ""}</span>
                    <div>
                      <div style="font-weight:600;color:var(--ink);">Other / Not listed</div>
                      <div class="bn-text" style="font-size:12.5px;color:var(--mech-steel);">তালিকায় নেই এমন সমস্যা নিজে লিখুন</div>
                    </div>
                  </div>
                  <span class="badge">Quoted after inspection</span>
                </div>
                ${w.selectedProblems["other"] ? `
                  <div class="problem-note-box">
                    <div class="form-grid-2">
                      <div class="field" style="margin-bottom:8px;">
                        <label>Short problem title</label>
                        <input type="text" id="wizOtherTitle" value="${esc(w.selectedProblems["other"].customTitle || "")}" placeholder="e.g. Power window stuck / Fuel smell" />
                      </div>
                      <div class="field" style="margin-bottom:8px;">
                        <label>Describe what is happening (required)</label>
                        <input type="text" id="wizOtherDesc" value="${esc(w.selectedProblems["other"].description || "")}" placeholder="Describe symptoms so the workshop brings the right tools" />
                      </div>
                    </div>
                  </div>
                ` : ""}
              </div>
            </div>
          ` : `
            <!-- Diagnosis-First Configuration & Optional Symptoms -->
            <div class="card-muted" style="margin-bottom:16px;">
              <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
                <strong>Preliminary Inspection Scope (${dpPreview.includedMinutes} mins included)</strong>
                <span class="mono" style="font-weight:600;">Inspection Fee: ${bdt(dpPreview.diagnosisFee)} + Visit: ${bdt(dpPreview.visitFee)}</span>
              </div>
              <p style="margin:0;font-size:13px;color:var(--ink-secondary);">${esc(dpPreview.inspectionScope)}</p>
            </div>

            <div class="field">
              <label>Optional symptoms (select any you notice — none are mandatory)</label>
              <div class="choice-grid" id="wizSymptomsGrid">
                ${(state.diagnosisSymptoms || []).map((sym) => {
                  const active = w.selectedSymptoms.includes(sym.id);
                  return `
                    <button type="button" class="choice-card ${active ? "selected" : ""}" data-sym="${esc(sym.id)}" style="padding:10px 14px;">
                      <div style="font-weight:500;font-size:13.5px;">${active ? "✓ " : ""}${esc(sym.label)}</div>
                      <div class="bn-text" style="font-size:12px;color:var(--ink-secondary);">${esc(sym.label_bn)}</div>
                    </button>
                  `;
                }).join("")}
              </div>
            </div>
          `}

          <div class="field" style="margin-top:16px;">
            <label for="wizGeneralNotes">Additional notes for workshop (optional)</label>
            <textarea id="wizGeneralNotes" placeholder="When did the issue start? Any dashboard light or parking access note?">${esc(w.generalNotes)}</textarea>
          </div>

          <div style="margin-top:20px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary" id="wizStep2Back">Back</button>
            <button type="button" class="btn btn-primary" id="wizStep2Next">Continue to service mode</button>
          </div>
        </div>
      `;
    }

    // STEP 3: Service Mode
    else if (w.step === 3) {
      const vt = w.vehicleType || "car";
      const modes = [
        { id: "roadside", title: "SOS / Roadside Assistance", desc: "Immediate breakdown dispatch on Dhaka roads & corridors.", fee: (state.visitFees.roadside || {})[vt] || 0 },
        { id: "home", title: "In-Home Service", desc: "Partner workshop dispatches to your residential parking or garage.", fee: (state.visitFees.home || {})[vt] || 0 },
        { id: "in_workshop", title: "In-Workshop Service", desc: "Bring your vehicle to a verified MECH partner bay (৳0 visit fee).", fee: 0 },
      ];
      stepBodyHtml = `
        <div class="card">
          <h3 class="card-title">Step 3 — Choose service mode</h3>
          <p class="card-sub" style="margin-bottom:16px;">Visit fee is charged strictly once for your booking.</p>

          <div class="grid-3" style="margin-bottom:20px;">
            ${modes.map((m) => `
              <button type="button" class="choice-card ${w.serviceMode === m.id ? "selected" : ""}" data-smode="${m.id}">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                  <strong>${esc(m.title)}</strong>
                  <span class="mono badge ${m.fee === 0 ? "badge-green" : "badge-steel"}">${bdt(m.fee)} visit</span>
                </div>
                <div style="font-size:13px;color:var(--ink-secondary);">${esc(m.desc)}</div>
              </button>
            `).join("")}
          </div>

          <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary" id="wizStep3Back">Back</button>
            <button type="button" class="btn btn-primary" id="wizStep3Next">Continue to location &amp; contact</button>
          </div>
        </div>
      `;
    }

    // STEP 4: Location & Validated Contact
    else if (w.step === 4) {
      stepBodyHtml = `
        <div class="card">
          <h3 class="card-title">Step 4 — Service location &amp; Bangladesh contact number</h3>
          <p class="card-sub" style="margin-bottom:16px;">Operating hours: 8:00 AM – 11:00 PM across our four Dhaka zones.</p>

          <div class="form-grid-2">
            <div class="field">
              <label for="wizCustName">Full name</label>
              <input id="wizCustName" type="text" value="${esc(w.customerName)}" placeholder="Your full name" required />
            </div>
            <div class="field">
              <label for="wizCustPhone">Bangladesh mobile number</label>
              <input id="wizCustPhone" type="tel" value="${esc(w.customerPhone)}" placeholder="017XXXXXXXX or +88017..." required />
              <div class="field-hint">Accepted: 013–019 (11 digits), +8801XXXXXXXXX, or 8801XXXXXXXXX</div>
            </div>
          </div>

          <div class="form-grid-2">
            <div class="field">
              <label for="wizZone">Dhaka operating area</label>
              <select id="wizZone">
                ${Object.entries(ZONE_LABELS).map(([zk, zlbl]) => `<option value="${zk}" ${w.zone === zk ? "selected" : ""}>${esc(zlbl)}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label for="wizLandmark">Nearby landmark (optional)</label>
              <input id="wizLandmark" type="text" value="${esc(w.landmark)}" placeholder="e.g. Near Apollo Gate / Road 27 Mosque" />
            </div>
          </div>

          <div class="field">
            <label for="wizAddress">Exact street, block, house, or breakdown location</label>
            <input id="wizAddress" type="text" value="${esc(w.addressText)}" placeholder="e.g. House 14, Road 6, Block C, Bashundhara R/A" required />
          </div>

          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:16px;" class="card-muted">
            <div>
              <div style="font-weight:500;font-size:13.5px;">Browser GPS pin (optional, free)</div>
              <div style="font-size:12px;color:var(--ink-secondary);" id="wizGpsStatus">
                ${w.lat != null ? `Pinned: ${Number(w.lat).toFixed(5)}, ${Number(w.lng).toFixed(5)}` : "Share exact coordinates to help the workshop find you faster"}
              </div>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" id="wizDetectGpsBtn">Share current GPS</button>
          </div>

          <div class="field">
            <label for="wizIssuePhoto">Upload vehicle / issue photo (optional, PNG/JPG/WEBP up to 4 MB)</label>
            <input id="wizIssuePhoto" type="file" accept="image/png,image/jpeg,image/webp" />
            ${w.photoName ? `<div class="field-hint">Selected image: ${esc(w.photoName)}</div>` : ""}
          </div>

          <div id="wizStep4Err" class="alert alert-red" style="display:none;"></div>

          <div style="margin-top:20px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary" id="wizStep4Back">Back</button>
            <button type="button" class="btn btn-primary" id="wizStep4Next">Review itemized estimate</button>
          </div>
        </div>
      `;
    }

    // STEP 5: Itemized Estimate Summary & Confirm
    else {
      const est = computeWizardEstimate();
      stepBodyHtml = `
        <div class="card">
          <h3 class="card-title">Step 5 — Review itemized estimate &amp; confirm</h3>
          <p class="card-sub" style="margin-bottom:16px;">Verify your vehicle, selected issues, and transparent upfront fees before broadcasting to nearby capable workshops.</p>

          <div class="grid-2" style="margin-bottom:16px;">
            <div class="card-muted">
              <div style="font-size:12px;color:var(--muted);">Vehicle &amp; mode</div>
              <div style="font-weight:600;margin-top:2px;">${w.vehicleType === "car" ? "Car" : "Motorcycle"} · ${esc(w.vehicleModel || "Standard")} ${w.vehiclePlate ? "(" + esc(w.vehiclePlate) + ")" : ""}</div>
              <div style="font-size:13px;color:var(--ink-secondary);margin-top:4px;">${esc(MODE_LABELS[w.serviceMode])} · ${esc(ZONE_LABELS[w.zone])}</div>
            </div>
            <div class="card-muted">
              <div style="font-size:12px;color:var(--muted);">Customer &amp; location</div>
              <div style="font-weight:600;margin-top:2px;">${esc(w.customerName)} · <span class="mono">${esc(normalizeBdPhone(w.customerPhone) || w.customerPhone)}</span></div>
              <div style="font-size:13px;color:var(--ink-secondary);margin-top:4px;">${esc(w.addressText)}</div>
            </div>
          </div>

          <div class="jobsheet-ledger">
            <div class="ledger-row">
              <span>Initial Service Visit Fee (charged once per booking) ${est.freeVisitApplied ? "(Member free visit applied)" : ""}</span>
              <span class="num">${bdt(est.finalVisit)}</span>
            </div>
            ${est.lineRows.map((r) => `
              <div class="ledger-row">
                <span>${esc(r.label)}</span>
                <span class="num">${r.amount > 0 ? bdt(r.amount) : "Quoted after inspection"}</span>
              </div>
            `).join("")}
            ${est.memDisc > 0 ? `
              <div class="ledger-row" style="color:var(--teal);">
                <span>Membership Labour Discount</span>
                <span class="num">-${bdt(est.memDisc)}</span>
              </div>
            ` : ""}
            ${est.vouDisc > 0 ? `
              <div class="ledger-row" style="color:var(--teal);">
                <span>Promo Voucher (${esc(w.voucherCode)})</span>
                <span class="num">-${bdt(est.vouDisc)}</span>
              </div>
            ` : ""}
            <div class="ledger-row total">
              <span>Initial Estimated Total (V1)</span>
              <span class="num">${bdt(est.total)}</span>
            </div>
          </div>

          <div class="form-grid-2" style="margin-bottom:16px;">
            <div class="field" style="margin-bottom:0;">
              <label for="wizPayMethod">Preferred payment method (payable after repair OTP)</label>
              <select id="wizPayMethod">
                <option value="bKash_Manual" ${w.paymentMethod === "bKash_Manual" ? "selected" : ""}>bKash (Manual TX Verification)</option>
                <option value="Nagad_Manual" ${w.paymentMethod === "Nagad_Manual" ? "selected" : ""}>Nagad (Manual TX Verification)</option>
                <option value="Cash" ${w.paymentMethod === "Cash" ? "selected" : ""}>Cash to Workshop after OTP</option>
              </select>
            </div>
            <div class="field" style="margin-bottom:0;">
              <label for="wizVoucherInput">Have a voucher code?</label>
              <div style="display:flex;gap:8px;">
                <input id="wizVoucherInput" type="text" value="${esc(w.voucherCode)}" placeholder="e.g. MECH50" />
                <button type="button" class="btn btn-secondary" id="wizApplyVoucherBtn">Apply</button>
              </div>
            </div>
          </div>

          <label style="display:flex;align-items:flex-start;gap:10px;padding:12px 14px;border-radius:8px;background:var(--surface-muted);border:1px solid var(--border);cursor:pointer;margin-bottom:16px;font-size:13.5px;">
            <input type="checkbox" id="wizPolicyChk" ${w.policyAccepted ? "checked" : ""} style="margin-top:3px;" />
            <span>I understand this is an initial estimate. Any spare parts, additional repair labour, or second-visit fee discovered during inspection must be sent to me as an itemized written quotation for my approval before repair proceeds.</span>
          </label>

          ${!state.me.authenticated ? `
            <div class="alert alert-amber">
              You must be signed in to confirm and dispatch a workshop. Clicking Confirm below will save your draft and take you to Sign In.
            </div>
          ` : ""}

          <div id="wizSubmitErr" class="alert alert-red" style="display:none;"></div>

          <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary" id="wizStep5Back">Back</button>
            <button type="button" class="btn btn-primary btn-lg" id="wizConfirmSubmitBtn" ${state.me.active_booking ? "disabled" : ""}>
              ${state.me.authenticated ? "Confirm &amp; request workshop" : "Sign in to confirm booking"}
            </button>
          </div>
        </div>
      `;
    }

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Book a vehicle service</h1>
          <p class="portal-page-sub">Multi-problem repair or preliminary inspection across Dhaka.</p>
        </div>
      </div>

      ${activeWarning}

      <div class="wizard-steps">
        ${stepTitles.map((t, i) => {
          const num = i + 1;
          const cls = w.step === num ? "active" : (w.step > num ? "done" : "");
          return `<div class="wizard-step ${cls}"><span class="wizard-num">${w.step > num ? "✓" : num}</span><span>${esc(t)}</span></div>`;
        }).join("")}
      </div>

      ${stepBodyHtml}
    `;

    const jumpAct = document.getElementById("wizJumpActiveBtn");
    if (jumpAct) jumpAct.onclick = () => openPortal("active");

    bindWizardEvents(main);
  }

  function bindWizardEvents(main) {
    const w = state.wizard;

    if (w.step === 1) {
      main.querySelectorAll("[data-vtype]").forEach((btn) => {
        btn.onclick = () => {
          const chosen = btn.dataset.vtype;
          if (w.vehicleType !== chosen) {
            // Strictly clear selected problems & incompatible saved vehicle when switching Car <-> Motorcycle!
            w.vehicleType = chosen;
            w.selectedProblems = {};
            w.vehicleProfileId = "";
            w.vehicleModel = "";
            w.vehiclePlate = "";
          }
          renderCustomerMain();
        };
      });

      const savedSel = document.getElementById("wizSavedVehicle");
      if (savedSel) {
        savedSel.onchange = () => {
          w.vehicleProfileId = savedSel.value;
          const vp = (state.me.vehicles || []).find((x) => String(x.id) === String(w.vehicleProfileId));
          if (vp) {
            w.vehicleModel = vp.brand_model;
            w.vehiclePlate = vp.plate_number || "";
            w.odometerKm = vp.odometer_km ? String(vp.odometer_km) : "";
          }
          renderCustomerMain();
        };
      }

      document.getElementById("wizStep1Next").onclick = () => {
        w.vehicleModel = document.getElementById("wizVehModel").value.trim();
        w.vehiclePlate = document.getElementById("wizVehPlate").value.trim();
        w.odometerKm = document.getElementById("wizVehOdo").value.trim();
        const saveChk = document.getElementById("wizSaveGarageChk");
        if (saveChk) w.saveToGarage = saveChk.checked;
        if (!w.vehicleType) {
          showToast("Please select Car or Motorcycle first.");
          return;
        }
        if (w.vehicleModel.length < 2) {
          showToast("Please enter your vehicle brand and model (e.g. Toyota Premio or Yamaha FZ).");
          return;
        }
        w.step = 2;
        renderCustomerMain();
      };
    }

    if (w.step === 2) {
      const saveStep2TextInputs = () => {
        const gn = document.getElementById("wizGeneralNotes");
        if (gn) w.generalNotes = gn.value;
        main.querySelectorAll(".prob-desc-input").forEach((inp) => {
          const pid = inp.dataset.descPid;
          if (w.selectedProblems[pid]) w.selectedProblems[pid].description = inp.value;
        });
        const ot = document.getElementById("wizOtherTitle");
        const od = document.getElementById("wizOtherDesc");
        if (w.selectedProblems["other"]) {
          if (ot) w.selectedProblems["other"].customTitle = ot.value;
          if (od) w.selectedProblems["other"].description = od.value;
        }
      };

      document.getElementById("wizChooseSpecificBtn").onclick = () => {
        saveStep2TextInputs();
        w.bookingType = "specific_issues";
        renderCustomerMain();
      };
      document.getElementById("wizChooseDiagnosisBtn").onclick = () => {
        saveStep2TextInputs();
        w.bookingType = "diagnosis";
        renderCustomerMain();
      };

      main.querySelectorAll("[data-toggle-pid]").forEach((head) => {
        head.onclick = () => {
          saveStep2TextInputs();
          const pid = head.dataset.togglePid;
          if (w.selectedProblems[pid]) {
            delete w.selectedProblems[pid];
          } else {
            w.selectedProblems[pid] = { description: "", customTitle: "" };
          }
          renderCustomerMain();
        };
      });

      main.querySelectorAll("[data-sym]").forEach((btn) => {
        btn.onclick = () => {
          saveStep2TextInputs();
          const sym = btn.dataset.sym;
          if (w.selectedSymptoms.includes(sym)) {
            w.selectedSymptoms = w.selectedSymptoms.filter((x) => x !== sym);
          } else {
            w.selectedSymptoms.push(sym);
          }
          renderCustomerMain();
        };
      });

      document.getElementById("wizStep2Back").onclick = () => {
        saveStep2TextInputs();
        w.step = 1;
        renderCustomerMain();
      };

      document.getElementById("wizStep2Next").onclick = () => {
        saveStep2TextInputs();
        if (w.bookingType === "specific_issues") {
          const keys = Object.keys(w.selectedProblems);
          if (keys.length === 0) {
            showToast("Select at least one problem, or choose Option 2 (Diagnose my vehicle).");
            return;
          }
          if (w.selectedProblems["other"]) {
            const ot = (w.selectedProblems["other"].customTitle || "").trim();
            const od = (w.selectedProblems["other"].description || "").trim();
            if (ot.length < 3 && od.length < 3 && w.generalNotes.trim().length < 3) {
              showToast("Please describe your 'Other / Not listed' problem so the workshop can prepare.");
              return;
            }
          }
        }
        w.step = 3;
        renderCustomerMain();
      };
    }

    if (w.step === 3) {
      main.querySelectorAll("[data-smode]").forEach((btn) => {
        btn.onclick = () => {
          w.serviceMode = btn.dataset.smode;
          renderCustomerMain();
        };
      });
      document.getElementById("wizStep3Back").onclick = () => {
        w.step = 2;
        renderCustomerMain();
      };
      document.getElementById("wizStep3Next").onclick = () => {
        w.step = 4;
        renderCustomerMain();
      };
    }

    if (w.step === 4) {
      const saveStep4Inputs = () => {
        w.customerName = document.getElementById("wizCustName").value.trim();
        w.customerPhone = document.getElementById("wizCustPhone").value.trim();
        w.zone = document.getElementById("wizZone").value;
        w.landmark = document.getElementById("wizLandmark").value.trim();
        w.addressText = document.getElementById("wizAddress").value.trim();
      };

      document.getElementById("wizDetectGpsBtn").onclick = () => {
        saveStep4Inputs();
        if (!navigator.geolocation) {
          showToast("Geolocation is not supported by this browser.");
          return;
        }
        const st = document.getElementById("wizGpsStatus");
        st.textContent = "Detecting GPS coordinates...";
        navigator.geolocation.getCurrentPosition(
          (pos) => {
            w.lat = pos.coords.latitude;
            w.lng = pos.coords.longitude;
            st.textContent = `Pinned: ${w.lat.toFixed(5)}, ${w.lng.toFixed(5)}`;
          },
          () => {
            st.textContent = "GPS permission declined; zone coordinates will be used.";
          },
          { timeout: 8000 }
        );
      };

      document.getElementById("wizIssuePhoto").onchange = async (e) => {
        const f = e.target.files && e.target.files[0];
        if (!f) return;
        try {
          w.photoData = await readFileAsDataUrl(f);
          w.photoName = f.name;
          showToast("Issue photo attached.");
        } catch (err) {
          e.target.value = "";
          showToast(err.message);
        }
      };

      document.getElementById("wizStep4Back").onclick = () => {
        saveStep4Inputs();
        w.step = 3;
        renderCustomerMain();
      };

      document.getElementById("wizStep4Next").onclick = () => {
        saveStep4Inputs();
        const errEl = document.getElementById("wizStep4Err");
        const normPh = normalizeBdPhone(w.customerPhone);
        if (w.customerName.length < 2 || !/[A-Za-z\u0980-\u09FF]/.test(w.customerName)) {
          errEl.textContent = "Please enter a valid customer full name.";
          errEl.style.display = "block";
          return;
        }
        if (!normPh) {
          errEl.textContent = "Please enter a valid Bangladesh mobile number (013–019, 11 digits) / অনুগ্রহ করে সঠিক বাংলাদেশি মোবাইল নম্বর লিখুন (01XXXXXXXXX)।";
          errEl.style.display = "block";
          return;
        }
        if (w.addressText.length < 4) {
          errEl.textContent = "Please enter your pickup, parking, or roadside address (at least 4 characters).";
          errEl.style.display = "block";
          return;
        }
        w.customerPhone = normPh;
        w.step = 5;
        renderCustomerMain();
      };
    }

    if (w.step === 5) {
      document.getElementById("wizPayMethod").onchange = (e) => {
        w.paymentMethod = e.target.value;
      };
      document.getElementById("wizPolicyChk").onchange = (e) => {
        w.policyAccepted = e.target.checked;
      };
      document.getElementById("wizApplyVoucherBtn").onclick = async () => {
        const code = document.getElementById("wizVoucherInput").value.trim().toUpperCase();
        if (!code) {
          w.voucherCode = "";
          w.voucherDiscount = 0;
          renderCustomerMain();
          return;
        }
        const est = computeWizardEstimate();
        try {
          const res = await api("/api/vouchers/validate", {
            method: "POST",
            body: JSON.stringify({ code, subtotal: Math.max(0, est.subtotal - est.memDisc), phone: w.customerPhone }),
          });
          w.voucherCode = res.voucher.code;
          w.voucherDiscount = Number(res.discount || 0);
          showToast(`Voucher ${w.voucherCode} applied (-${bdt(w.voucherDiscount)})`);
          renderCustomerMain();
        } catch (err) {
          w.voucherDiscount = 0;
          showToast(err.message);
        }
      };

      document.getElementById("wizStep5Back").onclick = () => {
        w.step = 4;
        renderCustomerMain();
      };

      document.getElementById("wizConfirmSubmitBtn").onclick = async () => {
        w.policyAccepted = document.getElementById("wizPolicyChk").checked;
        const errEl = document.getElementById("wizSubmitErr");
        errEl.style.display = "none";

        if (!w.policyAccepted) {
          errEl.textContent = "Please accept the transparent inspection & billing policy checkbox before confirming.";
          errEl.style.display = "block";
          return;
        }

        if (!state.me.authenticated) {
          try {
            sessionStorage.setItem("mech_wizard_draft", JSON.stringify(Object.assign({}, w, { photoData: "" })));
          } catch (_) {}
          window.location.href = "/login?next=/?resume_booking=1";
          return;
        }

        const btn = document.getElementById("wizConfirmSubmitBtn");
        btn.disabled = true;
        btn.textContent = "Submitting booking...";

        const selectedIssuesPayload = Object.keys(w.selectedProblems).map((pid) => ({
          problem_id: pid,
          custom_title: w.selectedProblems[pid].customTitle || "",
          customer_description: w.selectedProblems[pid].description || "",
        }));

        const payload = {
          client_request_id: w.clientRequestId,
          booking_type: w.bookingType,
          vehicle_type: w.vehicleType,
          vehicle_profile_id: w.vehicleProfileId || null,
          vehicle_model: w.vehicleModel,
          vehicle_plate: w.vehiclePlate,
          odometer_km: w.odometerKm ? Number(w.odometerKm) : null,
          save_vehicle_to_garage: w.saveToGarage,
          selected_issues: selectedIssuesPayload,
          symptoms: w.selectedSymptoms,
          issue_notes: w.generalNotes,
          service_mode: w.serviceMode,
          zone: w.zone,
          address_text: w.addressText,
          landmark: w.landmark,
          customer_name: w.customerName,
          customer_phone: w.customerPhone,
          lat: w.lat,
          lng: w.lng,
          photo_data: w.photoData || "",
          payment_method: w.paymentMethod,
          voucher_code: w.voucherCode,
          bill_condition_accepted: true,
        };

        try {
          const res = await api("/api/bookings", { method: "POST", body: JSON.stringify(payload) });
          sessionStorage.removeItem("mech_wizard_draft");
          // Reset wizard cleanly with zero preselection
          state.wizard = {
            step: 1,
            vehicleType: "",
            vehicleProfileId: "",
            vehicleModel: "",
            vehiclePlate: "",
            odometerKm: "",
            saveToGarage: false,
            bookingType: "specific_issues",
            selectedProblems: {},
            selectedSymptoms: [],
            generalNotes: "",
            serviceMode: "home",
            zone: state.me.user?.default_zone || "bashundhara",
            addressText: state.me.user?.default_address || "",
            landmark: state.me.user?.default_landmark || "",
            customerName: state.me.user?.name || "",
            customerPhone: state.me.user?.phone || "",
            lat: null,
            lng: null,
            photoData: "",
            photoName: "",
            paymentMethod: "bKash_Manual",
            voucherCode: "",
            appliedVoucher: null,
            voucherDiscount: 0,
            policyAccepted: false,
            clientRequestId: newClientRequestId(),
          };
          await loadMe();
          showToast(`Booking ${res.booking.booking_code} confirmed and broadcast to workshops.`);
          openPortal("active");
        } catch (err) {
          errEl.textContent = err.message;
          errEl.style.display = "block";
          btn.disabled = false;
          btn.textContent = "Confirm & request workshop";
        }
      };
    }
  }

  // ── 3. My Vehicles Tab ───────────────────────────────────────────────────
  function renderVehiclesTab(main) {
    const list = state.me.vehicles || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">My vehicles</h1>
          <p class="portal-page-sub">Save your cars and motorcycles for fast booking and accurate parts matching.</p>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:14px;">Add a vehicle to garage</h3>
          <form id="addVehForm">
            <div class="form-grid-2">
              <div class="field">
                <label>Vehicle type</label>
                <select id="vehType">
                  <option value="car">Car / SUV</option>
                  <option value="bike">Motorcycle / Scooter</option>
                </select>
              </div>
              <div class="field">
                <label>Model year (optional)</label>
                <input id="vehYear" type="text" placeholder="e.g. 2018" />
              </div>
            </div>
            <div class="field">
              <label>Brand &amp; model</label>
              <input id="vehModel" type="text" placeholder="e.g. Honda Civic / Bajaj Pulsar" required />
            </div>
            <div class="form-grid-2">
              <div class="field">
                <label>Registration plate</label>
                <input id="vehPlate" type="text" placeholder="e.g. DM-GA-31-9910" />
              </div>
              <div class="field">
                <label>Current odometer (km)</label>
                <input id="vehOdo" type="number" min="0" placeholder="e.g. 32000" />
              </div>
            </div>
            <div class="field">
              <label>Notes (engine / colour / tyre size)</label>
              <input id="vehNotes" type="text" placeholder="Optional notes" />
            </div>
            <button type="submit" class="btn btn-primary">Save vehicle</button>
          </form>
        </div>

        <div class="card">
          <h3 class="card-title" style="margin-bottom:14px;">Saved garage (${list.length})</h3>
          ${list.length === 0
            ? `<p class="card-sub">No saved vehicles yet.</p>`
            : `<div style="display:flex;flex-direction:column;gap:10px;">
                ${list.map((v) => `
                  <div class="card-muted" style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
                    <div>
                      <div style="font-weight:600;">${esc(v.brand_model)} ${v.year ? "(" + esc(v.year) + ")" : ""}</div>
                      <div style="font-size:12.5px;color:var(--ink-secondary);">${v.vehicle_type === "car" ? "Car" : "Motorcycle"} ${v.plate_number ? "· Plate: " + esc(v.plate_number) : ""} ${v.odometer_km ? "· " + Number(v.odometer_km).toLocaleString() + " km" : ""}</div>
                    </div>
                    <div style="display:flex;gap:6px;">
                      <button type="button" class="btn btn-secondary btn-sm veh-book-now" data-id="${v.id}">Book</button>
                      <button type="button" class="btn btn-danger btn-sm veh-del-btn" data-id="${v.id}">Remove</button>
                    </div>
                  </div>
                `).join("")}
              </div>`
          }
        </div>
      </div>
    `;

    document.getElementById("addVehForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/customer/vehicles", {
          method: "POST",
          body: JSON.stringify({
            vehicle_type: document.getElementById("vehType").value,
            brand_model: document.getElementById("vehModel").value.trim(),
            plate_number: document.getElementById("vehPlate").value.trim(),
            year: document.getElementById("vehYear").value.trim(),
            odometer_km: document.getElementById("vehOdo").value.trim(),
            notes: document.getElementById("vehNotes").value.trim(),
          }),
        });
        await loadMe();
        showToast("Vehicle added to garage.");
        renderVehiclesTab(main);
      } catch (err) {
        showToast(err.message);
      }
    };

    main.querySelectorAll(".veh-del-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/customer/vehicles/${btn.dataset.id}`, { method: "DELETE" });
          await loadMe();
          showToast("Vehicle removed.");
          renderVehiclesTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    });

    main.querySelectorAll(".veh-book-now").forEach((btn) => {
      btn.onclick = () => {
        const vp = (state.me.vehicles || []).find((x) => String(x.id) === String(btn.dataset.id));
        if (vp) {
          state.wizard.vehicleType = vp.vehicle_type;
          state.wizard.vehicleProfileId = String(vp.id);
          state.wizard.vehicleModel = vp.brand_model;
          state.wizard.vehiclePlate = vp.plate_number || "";
          state.wizard.selectedProblems = {};
          state.wizard.step = 2;
          openPortal("book");
        }
      };
    });
  }

  // ── 4. Active Bookings Tab (Timeline, Quotes, Diagnosis, Second Visit, OTP & Payment) ─
  function computeTimelineIndex(b) {
    if (b.status === "COMPLETED") return 9;
    if (b.repair_status === "REPAIR_COMPLETED" || b.status === "REPAIR_COMPLETED") return 8;
    if (b.repair_status === "REPAIR_IN_PROGRESS" || b.repair_status === "SECOND_VISIT_SCHEDULED" || b.repair_status === "WAITING_FOR_PARTS") return 6;
    if (b.repair_status === "QUOTE_APPROVED") return 5;
    if (b.quote_status === "PENDING_CUSTOMER" || b.quote_status === "CLARIFICATION_REQUESTED" || b.repair_status === "QUOTE_PENDING" || b.repair_status === "SECOND_VISIT_APPROVAL_PENDING") return 4;
    if (b.repair_status === "INSPECTION_IN_PROGRESS") return 3;
    if (b.repair_status === "ARRIVED") return 2;
    if (b.status === "ACCEPTED" || b.repair_status === "ACCEPTED") return 1;
    return 0;
  }

  function renderActiveBookingsTab(main) {
    const ab = state.me.active_booking;
    if (!ab) {
      main.innerHTML = `
        <div class="portal-page-head">
          <div>
            <h1 class="portal-page-title">Active bookings</h1>
            <p class="portal-page-sub">You have no open or unpaid bookings right now.</p>
          </div>
          <button type="button" class="btn btn-primary" id="actNewBookBtn">Book a service</button>
        </div>
        <div class="card">
          <p class="card-sub">All completed and closed jobs are archived with their full quotation versions in Service History.</p>
        </div>
      `;
      document.getElementById("actNewBookBtn").onclick = () => openPortal("book");
      return;
    }

    const curIdx = computeTimelineIndex(ab);
    const pq = ab.pending_quotation;
    const pendingSv = (ab.additional_visit_requests || []).find((x) => x.status === "PENDING_CUSTOMER");
    const diagReports = ab.diagnosis_reports || [];
    const canDeclineRepair = !["REPAIR_IN_PROGRESS", "REPAIR_COMPLETED", "CLOSED_WITHOUT_REPAIR"].includes(ab.repair_status) && ["ACCEPTED", "IN_PROGRESS", "AWAITING_CUSTOMER_APPROVAL"].includes(ab.status);

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Active booking <span class="mono">${esc(ab.booking_code)}</span></h1>
          <p class="card-sub">${esc(ab.vehicle_model || ab.vehicle_type.toUpperCase())} · ${esc(MODE_LABELS[ab.service_mode] || ab.service_mode)} · ${esc(ab.zone_label || ab.zone)}</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          ${statusBadge(ab.status)}
          ${statusBadge(ab.repair_status)}
          ${statusBadge(ab.payment_status)}
        </div>
      </div>

      <!-- Live Progress Timeline -->
      <div class="card" style="margin-bottom:20px;">
        <div style="font-size:12.5px;font-weight:500;color:var(--ink-secondary);">Live booking &amp; repair timeline</div>
        <div class="timeline-track">
          ${TIMELINE_STEPS.map((st, idx) => {
            const cls = ab.status === "CLOSED_WITHOUT_REPAIR"
              ? (idx <= 3 ? "done" : "")
              : (idx < curIdx ? "done" : (idx === curIdx ? "current" : ""));
            return `<span class="timeline-pill ${cls}">${idx < curIdx ? "✓ " : ""}${esc(st.label)}</span>`;
          }).join("")}
          ${ab.status === "CLOSED_WITHOUT_REPAIR" ? `<span class="timeline-pill current">Closed without repair</span>` : ""}
        </div>

        <div class="grid-2" style="margin-top:16px;">
          <div class="card-muted">
            <div style="font-size:12px;color:var(--muted);">Assigned partner workshop</div>
            ${ab.assigned_shop
              ? `<div style="font-weight:600;margin-top:2px;">${esc(ab.assigned_shop.shop_name)}</div>
                 <div style="font-size:13px;color:var(--ink-secondary);">Phone: <span class="mono">${esc(ab.assigned_shop.phone)}</span> ${ab.assigned_mechanic_name ? "· Handler: " + esc(ab.assigned_mechanic_name) : ""}</div>`
              : `<div style="font-weight:500;margin-top:2px;">Broadcasting to verified workshops within 25 km...</div>`
            }
          </div>

          <!-- Private 4-Digit Completion OTP (Only shown while unused!) -->
          <div class="otp-stamp">
            <div>
              <div style="font-weight:600;font-size:13px;">4-digit completion OTP</div>
              <div style="font-size:12px;color:var(--ink-secondary);">
                ${ab.otp_verified || ab.otp_used
                  ? "OTP verified &amp; invalidated — repair marked completed"
                  : (ab.status === "CLOSED_WITHOUT_REPAIR" ? "Closed without repair (no OTP required)" : "Share with workshop ONLY after inspecting completed work")}
              </div>
            </div>
            ${ab.completion_code ? `
              <div class="otp-boxes">
                ${String(ab.completion_code).split("").map((d) => `<span class="otp-digit">${esc(d)}</span>`).join("")}
              </div>
            ` : `<span class="badge badge-green">${ab.status === "CLOSED_WITHOUT_REPAIR" ? "Closed" : "OTP Verified"}</span>`}
          </div>
        </div>
      </div>

      <!-- MECH 2.0: SOS Rejected / Timed Out -> Switch Eligible Workshop -->
      ${(ab.status === "REJECTED" || ab.sos_timed_out) && !ab.assigned_shop ? `
        <div class="card" style="margin-bottom:20px;border:2px solid #DC2626;background:#FEF2F2;">
          <h3 class="card-title" style="color:#991B1B;margin-bottom:6px;">
            ${ab.status === "REJECTED" ? "Selected workshop could not accept this request" : "SOS response window elapsed — no response yet"}
          </h3>
          <p class="card-sub" style="margin-bottom:12px;">
            ${ab.rejection_reason ? `Reason: <strong data-i18n-skip="1">${esc(ab.rejection_reason)}</strong>. ` : ""}
            Please choose another eligible workshop below without creating a new booking.
          </p>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <select id="switchWorkshopSel" style="flex:1;min-width:220px;">
              ${(state.discoveredWorkshops || []).filter((w) => !w.at_capacity && !(ab.rejected_shop_ids || []).includes(w.id)).map((w) => `<option value="${w.id}">${esc(w.shop_name)} (${esc(w.zone_label)} · ${w.rating_label || "New"})</option>`).join("") || `<option value="">No other workshops available right now</option>`}
            </select>
            <button type="button" class="btn btn-primary btn-sm" id="switchWorkshopBtn">Send to Selected Workshop</button>
          </div>
          ${ab.service_mode === "roadside" ? `<div style="font-size:12px;color:#991B1B;margin-top:8px;">For immediate physical danger or injuries, call National Emergency Service <strong>999</strong>.</div>` : ""}
        </div>
      ` : ""}

      <!-- MECH 2.0: Workshop Proposed Alternative Appointment (In-Home / In-Workshop) -->
      ${(ab.status === "APPOINTMENT_PROPOSED" || ab.appointment_status === "PROPOSED") ? `
        <div class="card" style="margin-bottom:20px;border:2px solid var(--mech-copper);background:#FFF7ED;">
          <span class="badge badge-copper" style="margin-bottom:6px;">Alternative Appointment Proposed</span>
          <h3 class="card-title" style="margin-bottom:6px;">${ab.assigned_shop ? esc(ab.assigned_shop.shop_name) : "Workshop"} proposed a new time</h3>
          <p style="font-size:13.5px;margin:0 0 10px;">
            <strong>Proposed slot:</strong> ${esc(ab.proposed_date || "")} ${esc(ab.proposed_slot || "")}
            ${ab.proposal_note ? `<br/><span data-i18n-skip="1">Note: ${esc(ab.proposal_note)}</span>` : ""}
          </p>
          <div style="display:flex;gap:10px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary btn-sm" id="apptAcceptBtn">Accept Proposed Time</button>
            <button type="button" class="btn btn-danger btn-sm" id="apptDeclineBtn">Decline &amp; Choose Another Workshop</button>
          </div>
        </div>
      ` : ""}

      <!-- MECH 2.0: In-Workshop Vehicle Handover & Return Condition Record -->
      ${ab.vehicle_handover ? `
        <div class="card" style="margin-bottom:20px;border-color:rgba(83,107,130,0.4);">
          <div class="card-header">
            <div>
              <span class="badge badge-steel" style="margin-bottom:6px;">In-Workshop Vehicle Handover Record</span>
              <h3 class="card-title">Intake &amp; Return Condition</h3>
            </div>
            ${ab.vehicle_handover.customer_acknowledged ? `<span class="badge badge-green">Customer Acknowledged</span>` : `<span class="badge badge-amber">Awaiting Acknowledgement</span>`}
          </div>
          <div class="grid-2" style="gap:10px;font-size:13px;margin-bottom:10px;">
            <div class="card-muted" style="padding:10px;">
              <strong>Odometer:</strong> ${ab.vehicle_handover.odometer_km != null ? esc(ab.vehicle_handover.odometer_km) + " km" : "Not recorded"}<br/>
              <strong>Fuel Level:</strong> ${esc(ab.vehicle_handover.fuel_level || "Not recorded")}<br/>
              <strong>Accessories / Keys:</strong> <span data-i18n-skip="1">${esc(ab.vehicle_handover.accessories_keys || "Standard key")}</span>
            </div>
            <div class="card-muted" style="padding:10px;">
              <strong>Visible Condition:</strong> <span data-i18n-skip="1">${esc(ab.vehicle_handover.visible_condition || "Recorded at drop-off")}</span><br/>
              <strong>Existing Damage:</strong> <span data-i18n-skip="1">${esc(ab.vehicle_handover.existing_damage || "None noted")}</span><br/>
              ${ab.vehicle_handover.return_condition ? `<strong>Return Condition:</strong> <span data-i18n-skip="1">${esc(ab.vehicle_handover.return_condition)}</span>` : ""}
            </div>
          </div>
          ${!ab.vehicle_handover.customer_acknowledged ? `
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;margin-bottom:10px;cursor:pointer;">
              <input type="checkbox" id="hoTestDriveChk" ${ab.vehicle_handover.test_drive_authorized ? "checked" : ""} />
              <span>I authorise a short workshop test-drive if required for inspection/repair verification.</span>
            </label>
            <button type="button" class="btn btn-primary btn-sm" id="ackHandoverBtn">Acknowledge Vehicle Handover Condition</button>
          ` : ""}
        </div>
      ` : ""}

      <!-- Selected Issues Snapshot -->
      <div class="card" style="margin-bottom:20px;">
        <h3 class="card-title" style="margin-bottom:10px;">Booked vehicle issues (${(ab.issues || []).length})</h3>
        <div style="display:flex;flex-direction:column;gap:8px;">
          ${(ab.issues || []).map((iss) => `
            <div class="card-muted" style="padding:10px 14px;display:flex;justify-content:space-between;align-items:flex-start;gap:12px;">
              <div>
                <strong>${esc(iss.problem_name_snapshot)}</strong>
                ${iss.customer_description ? `<div style="font-size:12.5px;color:var(--ink-secondary);margin-top:2px;" data-i18n-skip="1">Note: ${esc(iss.customer_description)}</div>` : ""}
              </div>
              <span class="mono">${iss.estimated_price_snapshot > 0 ? bdt(iss.estimated_price_snapshot) : "Inspection quote"}</span>
            </div>
          `).join("")}
        </div>
      </div>

      <!-- Structured Diagnosis Reports (if any) -->
      ${diagReports.length > 0 ? `
        <div class="card" style="margin-bottom:20px;border-color:rgba(83,107,130,0.35);">
          <h3 class="card-title" style="margin-bottom:12px;">Structured diagnosis report</h3>
          ${diagReports.map((dr) => `
            <div class="card-muted" style="margin-bottom:10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
                <span class="badge badge-steel">${esc(dr.outcome_type.replace(/_/g, " "))}</span>
                <span class="mono" style="font-size:12.5px;color:var(--muted);">${esc(dr.created_at)}</span>
              </div>
              <div style="font-size:13.5px;margin-bottom:6px;" data-i18n-skip="1"><strong>Findings:</strong> ${esc(dr.findings)}</div>
              <div style="font-size:13.5px;margin-bottom:6px;" data-i18n-skip="1"><strong>Checks performed:</strong> ${esc(dr.checks_performed)}</div>
              <div style="font-size:13.5px;margin-bottom:6px;" data-i18n-skip="1"><strong>Recommended work:</strong> ${esc(dr.recommended_work)}</div>
              ${dr.required_parts ? `<div style="font-size:13px;color:var(--ink-secondary);"><strong>Required parts:</strong> ${esc(dr.required_parts)}</div>` : ""}
              ${dr.required_equipment ? `<div style="font-size:13px;color:var(--ink-secondary);"><strong>Specialist equipment:</strong> ${esc(dr.required_equipment)}</div>` : ""}
              ${dr.next_diagnostic_step ? `<div style="font-size:13px;color:var(--amber);margin-top:4px;"><strong>Next diagnostic step:</strong> ${esc(dr.next_diagnostic_step)}</div>` : ""}
            </div>
          `).join("")}
        </div>
      ` : ""}

      <!-- Pending Second-Visit Approval Card -->
      ${pendingSv && pq ? `
        <div class="card" style="margin-bottom:20px;border:2px solid var(--mech-copper);">
          <div class="card-header">
            <div>
              <span class="badge badge-copper" style="margin-bottom:6px;">Second-visit &amp; additional transport approval required</span>
              <h3 class="card-title">Workshop requested a second visit (${esc(pendingSv.reason_category.replace(/_/g, " "))})</h3>
              <p class="card-sub">Expected return slot: <strong>${esc(pendingSv.expected_return_slot)}</strong> · Fault classification: ${esc(pendingSv.fault_party.replace(/_/g, " "))}</p>
            </div>
            <div class="mono" style="font-size:18px;font-weight:600;color:var(--mech-copper);">Proposed: ${bdt(pq.new_total)}</div>
          </div>
          <p style="font-size:13.5px;margin:0 0 12px;"><strong>Workshop explanation:</strong> ${esc(pendingSv.explanation)}</p>

          <div class="jobsheet-ledger">
            ${(pq.items || []).map((it) => `
              <div class="ledger-row">
                <span>${esc(it.description)} ${it.quantity > 1 ? `(${it.quantity} × ${bdt(it.unit_price)})` : ""}</span>
                <span class="num">${bdt(it.amount)}</span>
              </div>
            `).join("")}
            <div class="ledger-row">
              <span>Additional Transport Fee ${pendingSv.additional_transport_fee === 0 ? "(৳0 — Workshop responsibility rule)" : ""}</span>
              <span class="num">${bdt(pendingSv.additional_transport_fee)}</span>
            </div>
            <div class="ledger-row total">
              <span>Proposed Total (V${pq.version_num}) vs Currently Approved (${bdt(ab.approved_total)})</span>
              <span class="num">${bdt(pq.new_total)}</span>
            </div>
          </div>

          <label style="display:flex;align-items:center;gap:8px;margin-bottom:12px;font-size:13.5px;cursor:pointer;">
            <input type="checkbox" id="svConsentChk" />
            <span>I approve this second-visit schedule and updated itemized bill (${bdt(pq.new_total)}).</span>
          </label>
          <div class="field">
            <input type="text" id="svCustomerNote" placeholder="Optional note or preferred return time / towing question" />
          </div>
          <div style="display:flex;gap:10px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" id="svApproveBtn">Approve second visit</button>
            <button type="button" class="btn btn-secondary" id="svTowingBtn">Request workshop-transfer / towing quote</button>
            <button type="button" class="btn btn-danger" id="svDeclineBtn">Decline repair &amp; close (pay initial visit/diagnosis only)</button>
          </div>
        </div>
      ` : ""}

      <!-- Standard Pending Quotation Approval Card -->
      ${!pendingSv && pq ? `
        <div class="card" style="margin-bottom:20px;border:2px solid var(--mech-copper);">
          <div class="card-header">
            <div>
              <span class="badge badge-copper" style="margin-bottom:6px;">Customer billing consent required</span>
              <h3 class="card-title">Review Workshop Quotation V${pq.version_num}</h3>
              <p class="card-sub">Your currently approved bill remains <strong>${bdt(ab.approved_total)}</strong> until you approve this itemized proposal.</p>
            </div>
            <div class="mono" style="font-size:20px;font-weight:600;color:var(--mech-copper);">${bdt(pq.new_total)}</div>
          </div>

          ${window.MECH_UI ? window.MECH_UI.quoteDiffHtml(ab.approved_total, pq.new_total, pq.version_num, bdt) : ""}

          <p style="font-size:13.5px;margin:0 0 12px;" data-i18n-skip="1"><strong>Workshop explanation:</strong> ${esc(pq.reason)}</p>

          <div class="jobsheet-ledger">
            ${(pq.items || []).map((it) => `
              <div class="ledger-row">
                <span>[${esc(it.item_type)}] ${esc(it.description)} ${it.quantity > 1 ? `(${it.quantity} × ${bdt(it.unit_price)})` : ""}</span>
                <span class="num">${bdt(it.amount)}</span>
              </div>
            `).join("")}
            ${pq.membership_discount > 0 ? `<div class="ledger-row" style="color:var(--teal);"><span>Membership discount</span><span class="num">-${bdt(pq.membership_discount)}</span></div>` : ""}
            ${pq.voucher_discount > 0 ? `<div class="ledger-row" style="color:var(--teal);"><span>Voucher discount</span><span class="num">-${bdt(pq.voucher_discount)}</span></div>` : ""}
            <div class="ledger-row total">
              <span>Proposed Net Total (V${pq.version_num})</span>
              <span class="num">${bdt(pq.new_total)}</span>
            </div>
          </div>

          <label style="display:flex;align-items:center;gap:8px;margin-bottom:12px;font-size:13.5px;cursor:pointer;">
            <input type="checkbox" id="quoteConsentChk" />
            <span>I confirm my consent to this itemized quotation (${bdt(pq.new_total)}) so the workshop may proceed with repair.</span>
          </label>
          <div class="field">
            <input type="text" id="quoteCustomerNote" placeholder="Note or clarification question for workshop (required if asking clarification)" />
          </div>
          <div style="display:flex;gap:10px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" id="quoteApproveBtn">Approve quotation V${pq.version_num}</button>
            <button type="button" class="btn btn-secondary" id="quoteClarifyBtn">Ask clarification</button>
            <button type="button" class="btn btn-danger" id="quoteRejectBtn">Reject quotation</button>
            ${canDeclineRepair ? `<button type="button" class="btn btn-outline" id="quoteDeclineRepairBtn">Decline repair &amp; close</button>` : ""}
          </div>
        </div>
      ` : ""}

      <!-- Approved Bill & Payment Card -->
      <div class="grid-2" style="margin-bottom:20px;">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Approved bill summary</h3>
          <div class="jobsheet-ledger" style="margin-top:8px;">
            <div class="ledger-row"><span>Initial Visit Fee</span><span class="num">${bdt(ab.visit_fee)}</span></div>
            ${ab.diagnosis_fee > 0 ? `<div class="ledger-row"><span>Preliminary Diagnosis Fee</span><span class="num">${bdt(ab.diagnosis_fee)}</span></div>` : ""}
            ${ab.additional_visit_fee > 0 ? `<div class="ledger-row"><span>Approved Additional Visit / Transport</span><span class="num">${bdt(ab.additional_visit_fee)}</span></div>` : ""}
            <div class="ledger-row"><span>Approved Spare Parts</span><span class="num">${bdt(ab.parts_cost)}</span></div>
            <div class="ledger-row"><span>Approved Repair Labour</span><span class="num">${bdt(ab.labor_cost)}</span></div>
            ${ab.inspection_charge > 0 ? `<div class="ledger-row"><span>Inspection Charge</span><span class="num">${bdt(ab.inspection_charge)}</span></div>` : ""}
            ${ab.membership_discount > 0 ? `<div class="ledger-row" style="color:var(--teal);"><span>Membership Discount</span><span class="num">-${bdt(ab.membership_discount)}</span></div>` : ""}
            ${ab.voucher_discount > 0 ? `<div class="ledger-row" style="color:var(--teal);"><span>Voucher (${esc(ab.voucher_code)})</span><span class="num">-${bdt(ab.voucher_discount)}</span></div>` : ""}
            <div class="ledger-row total"><span>Approved Payable Total</span><span class="num">${bdt(ab.approved_total)}</span></div>
          </div>

          ${ab.completion_notes ? `<div class="alert alert-green" style="margin-top:12px;margin-bottom:0;"><strong>Workshop completion notes:</strong> ${esc(ab.completion_notes)}</div>` : ""}
        </div>

        <!-- Payment Submission / Status -->
        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Settlement &amp; actions</h3>
          ${(ab.repair_status === "REPAIR_COMPLETED" || ab.repair_status === "CLOSED_WITHOUT_REPAIR") && ab.payment_status === "PAYMENT_PENDING" ? `
            <div class="alert alert-green">
              ${ab.repair_status === "CLOSED_WITHOUT_REPAIR"
                ? `Closed without repair. Please settle the disclosed visit/inspection fee (${bdt(ab.approved_total)}).`
                : `Repair is completed! Please submit payment of ${bdt(ab.approved_total)} to close your booking.`}
            </div>
            <form id="submitPaymentForm">
              <div class="field">
                <label>Payment method</label>
                <select id="payMethodSel">
                  <option value="bKash_Manual">bKash (Send Money / Payment TX ID)</option>
                  <option value="Nagad_Manual">Nagad (Transaction ID)</option>
                  <option value="Bank_Transfer">Bank Transfer (Reference ID)</option>
                  <option value="Cash">Cash paid directly to workshop</option>
                </select>
              </div>
              <div class="field" id="payTxWrap">
                <label>bKash / Nagad Transaction ID</label>
                <input type="text" id="payTxInput" placeholder="e.g. BKS98231XY" />
              </div>
              <button type="submit" class="btn btn-primary btn-block">Submit payment (${bdt(ab.approved_total)})</button>
            </form>
          ` : ab.payment_status === "PAYMENT_VERIFICATION_PENDING" ? `
            <div class="alert alert-amber">
              Payment submitted — waiting for your Workshop to confirm receipt (no Admin wait required).
            </div>
          ` : `
            <p class="card-sub">Final payment unlocks automatically once the workshop completes your repair and verifies your 4-digit OTP (or if you close after inspection without repair).</p>
          `}

          <div style="margin-top:16px;display:flex;gap:8px;flex-wrap:wrap;">
            ${canDeclineRepair && !pq ? `<button type="button" class="btn btn-outline btn-sm" id="standaloneDeclineRepairBtn">Decline repair after inspection</button>` : ""}
            ${["REQUESTED", "SEARCHING_WORKSHOP", "ACCEPTED"].includes(ab.status) ? `<button type="button" class="btn btn-danger btn-sm" id="cancelActiveBookingBtn">Cancel booking</button>` : ""}
          </div>
        </div>
      </div>

      <!-- Service Photos & Version History -->
      <div class="grid-2">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Inspection &amp; repair photos (${(ab.work_photos || []).length})</h3>
          ${(ab.work_photos || []).length === 0
            ? `<p class="card-sub">Photos uploaded by you or the workshop appear here.</p>`
            : `<div class="grid-2">
                ${ab.work_photos.map((p) => `
                  <div>
                    <img src="${esc(p.file_path)}" alt="${esc(p.photo_type)}" style="width:100%;height:140px;object-fit:cover;border-radius:8px;border:1px solid var(--border);" />
                    <div style="font-size:12px;color:var(--muted);margin-top:4px;">${esc(p.photo_type.replace(/_/g, " "))} ${p.caption ? "· " + esc(p.caption) : ""}</div>
                  </div>
                `).join("")}
              </div>`
          }
        </div>

        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Quotation version log</h3>
          <div style="display:flex;flex-direction:column;gap:8px;">
            ${(ab.quotation_versions || []).map((qv) => `
              <div class="card-muted" style="padding:10px 14px;">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong class="mono">V${qv.version_num} · ${bdt(qv.new_total)}</strong>
                  ${statusBadge(qv.status)}
                </div>
                <div style="font-size:12.5px;color:var(--ink-secondary);margin-top:4px;">${esc(qv.reason)}</div>
              </div>
            `).join("")}
          </div>
        </div>
      </div>
    `;

    bindActiveBookingEvents(main, ab);
  }

  function bindActiveBookingEvents(main, ab) {
    // Switch Workshop (SOS rejection / timeout)
    const swBtn = document.getElementById("switchWorkshopBtn");
    if (swBtn) {
      swBtn.onclick = async () => {
        const sid = document.getElementById("switchWorkshopSel")?.value;
        if (!sid) return showToast("Select an eligible workshop first.");
        try {
          await api(`/api/bookings/${ab.booking_code}/switch-workshop`, {
            method: "POST",
            body: JSON.stringify({ shop_id: Number(sid) }),
          });
          await loadMe();
          showToast("Request sent to your new chosen workshop!");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }

    // Respond to Proposed Appointment
    const apptAcc = document.getElementById("apptAcceptBtn");
    if (apptAcc) {
      apptAcc.onclick = async () => {
        try {
          await api(`/api/bookings/${ab.booking_code}/respond-appointment`, {
            method: "POST",
            body: JSON.stringify({ decision: "accept" }),
          });
          await loadMe();
          showToast("Proposed appointment confirmed!");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }
    const apptDec = document.getElementById("apptDeclineBtn");
    if (apptDec) {
      apptDec.onclick = async () => {
        try {
          await api(`/api/bookings/${ab.booking_code}/respond-appointment`, {
            method: "POST",
            body: JSON.stringify({ decision: "decline" }),
          });
          await loadMe();
          showToast("Proposed slot declined. You can now pick another workshop.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }

    // Acknowledge In-Workshop Vehicle Handover
    const ackHo = document.getElementById("ackHandoverBtn");
    if (ackHo) {
      ackHo.onclick = async () => {
        const td = !!document.getElementById("hoTestDriveChk")?.checked;
        try {
          await api(`/api/bookings/${ab.booking_code}/ack-handover`, {
            method: "POST",
            body: JSON.stringify({ test_drive_authorized: td }),
          });
          await loadMe();
          showToast("Vehicle handover condition acknowledged.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }

    // Second-visit actions
    const svApprove = document.getElementById("svApproveBtn");
    if (svApprove) {
      svApprove.onclick = async () => {
        const chk = document.getElementById("svConsentChk").checked;
        const note = document.getElementById("svCustomerNote").value.trim();
        try {
          await api(`/api/bookings/${ab.booking_code}/second-visit-response`, {
            method: "POST",
            body: JSON.stringify({ choice: "APPROVE_SECOND_VISIT", updated_consent_accepted: chk, note }),
          });
          await loadMe();
          showToast("Second visit & quotation approved.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
      document.getElementById("svTowingBtn").onclick = async () => {
        const note = document.getElementById("svCustomerNote").value.trim();
        try {
          await api(`/api/bookings/${ab.booking_code}/second-visit-response`, {
            method: "POST",
            body: JSON.stringify({ choice: "REQUEST_TOWING_QUOTE", note }),
          });
          await loadMe();
          showToast("Requested workshop-transfer / towing quotation.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
      document.getElementById("svDeclineBtn").onclick = async () => {
        const note = document.getElementById("svCustomerNote").value.trim();
        try {
          await api(`/api/bookings/${ab.booking_code}/second-visit-response`, {
            method: "POST",
            body: JSON.stringify({ choice: "DECLINE_REPAIR", note }),
          });
          await loadMe();
          showToast("Closed without repair (initial visit/diagnosis fee only).");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }

    // Standard Quote actions
    const qApprove = document.getElementById("quoteApproveBtn");
    if (qApprove) {
      qApprove.onclick = async () => {
        const chk = document.getElementById("quoteConsentChk").checked;
        const note = document.getElementById("quoteCustomerNote").value.trim();
        try {
          await api(`/api/bookings/${ab.booking_code}/quote-response`, {
            method: "POST",
            body: JSON.stringify({ action: "approve", updated_consent_accepted: chk, note }),
          });
          await loadMe();
          showToast("Quotation approved! Workshop notified to proceed.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
      document.getElementById("quoteClarifyBtn").onclick = async () => {
        const note = document.getElementById("quoteCustomerNote").value.trim();
        try {
          await api(`/api/bookings/${ab.booking_code}/quote-response`, {
            method: "POST",
            body: JSON.stringify({ action: "clarify", note }),
          });
          await loadMe();
          showToast("Clarification request sent to workshop.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
      document.getElementById("quoteRejectBtn").onclick = async () => {
        const note = document.getElementById("quoteCustomerNote").value.trim();
        try {
          await api(`/api/bookings/${ab.booking_code}/quote-response`, {
            method: "POST",
            body: JSON.stringify({ action: "reject", note }),
          });
          await loadMe();
          showToast("Proposed quotation rejected; your previous approved bill remains unchanged.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
      const qDec = document.getElementById("quoteDeclineRepairBtn");
      if (qDec) {
        qDec.onclick = () => triggerDeclineRepair(ab.booking_code, main);
      }
    }

    const standaloneDec = document.getElementById("standaloneDeclineRepairBtn");
    if (standaloneDec) {
      standaloneDec.onclick = () => triggerDeclineRepair(ab.booking_code, main);
    }

    const cancelBtn = document.getElementById("cancelActiveBookingBtn");
    if (cancelBtn) {
      cancelBtn.onclick = async () => {
        if (!window.confirm(`Cancel booking ${ab.booking_code}?`)) return;
        try {
          await api(`/api/bookings/${ab.booking_code}/cancel`, { method: "POST", body: JSON.stringify({ reason: "Cancelled by customer from portal" }) });
          await loadMe();
          showToast("Booking cancelled.");
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }

    const payMethodSel = document.getElementById("payMethodSel");
    if (payMethodSel) {
      payMethodSel.onchange = () => {
        document.getElementById("payTxWrap").style.display = payMethodSel.value === "Cash" ? "none" : "block";
      };
    }

    const payForm = document.getElementById("submitPaymentForm");
    if (payForm) {
      payForm.onsubmit = async (e) => {
        e.preventDefault();
        const method = document.getElementById("payMethodSel").value;
        const tx = document.getElementById("payTxInput").value.trim();
        try {
          await api(`/api/bookings/${ab.booking_code}/submit-payment`, {
            method: "POST",
            body: JSON.stringify({ payment_method: method, transaction_ref: tx }),
          });
          await loadMe();
          showToast("Payment recorded.");
          renderCustomerSidebar();
          renderActiveBookingsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }

    const confCash = document.getElementById("confirmWorkshopCashBtn");
    if (confCash) {
      confCash.onclick = async () => {
        try {
          await api(`/api/bookings/${ab.booking_code}/submit-payment`, {
            method: "POST",
            body: JSON.stringify({ payment_method: "Cash", transaction_ref: "CUSTOMER_CONFIRMED_CASH" }),
          });
          await loadMe();
          showToast("Cash payment confirmed! Booking completed.");
          renderCustomerSidebar();
          renderCustomerMain();
        } catch (err) {
          showToast(err.message);
        }
      };
    }
  }

  async function triggerDeclineRepair(code, main) {
    if (!window.confirm("Close this booking without repair? You will only be billed the initial disclosed visit and preliminary inspection fee.")) return;
    try {
      await api(`/api/bookings/${code}/decline-repair`, {
        method: "POST",
        body: JSON.stringify({ note: "Customer chose not to proceed with repair after inspection" }),
      });
      await loadMe();
      showToast("Closed without repair.");
      renderCustomerSidebar();
      renderActiveBookingsTab(main);
    } catch (err) {
      showToast(err.message);
    }
  }

  // ── 5. Service History Tab (All Versions + Reviews) ──────────────────────
  function renderHistoryTab(main) {
    const hist = state.me.history || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Service history</h1>
          <p class="portal-page-sub">Complete record of your bookings, diagnosis findings, quotation versions, and ratings.</p>
        </div>
      </div>
      ${hist.length === 0
        ? `<div class="card"><p class="card-sub">No bookings yet.</p></div>`
        : `<div style="display:flex;flex-direction:column;gap:16px;">
            ${hist.map((b) => `
              <div class="card">
                <div class="card-header">
                  <div>
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                      <strong class="mono" style="font-size:16px;">${esc(b.booking_code)}</strong>
                      ${statusBadge(b.status)}
                      ${statusBadge(b.payment_status)}
                    </div>
                    <div style="font-weight:500;margin-top:4px;">${esc(b.issue_category)}</div>
                    <div style="font-size:12.5px;color:var(--muted);margin-top:2px;">
                      ${esc(b.vehicle_model || b.vehicle_type.toUpperCase())} · ${esc(MODE_LABELS[b.service_mode] || b.service_mode)} · ${esc((b.created_at || "").slice(0, 10))}
                      ${b.assigned_shop ? " · Workshop: " + esc(b.assigned_shop.shop_name) : ""}
                    </div>
                  </div>
                  <div class="mono" style="font-size:18px;font-weight:600;">${bdt(b.approved_total)}</div>
                </div>

                ${(b.quotation_versions || []).length > 0 ? `
                  <div style="margin-top:8px;padding-top:10px;border-top:1px solid var(--border);font-size:12.5px;color:var(--ink-secondary);">
                    <strong>Quotation versions:</strong>
                    ${b.quotation_versions.map((qv) => `<span class="mono" style="margin-left:8px;">V${qv.version_num}: ${bdt(qv.new_total)} (${esc(qv.status)})</span>`).join(" · ")}
                  </div>
                ` : ""}

                ${b.status === "COMPLETED" && !b.rating_score ? `
                  <form class="rate-booking-form card-muted" data-code="${esc(b.booking_code)}" style="margin-top:12px;">
                    <div style="font-weight:600;margin-bottom:8px;">Rate this completed service</div>
                    <div class="form-grid-2">
                      <select name="rating" required>
                        <option value="5">5 / 5 — Excellent</option>
                        <option value="4">4 / 5 — Good</option>
                        <option value="3">3 / 5 — Fair</option>
                        <option value="2">2 / 5 — Below expectations</option>
                        <option value="1">1 / 5 — Poor</option>
                      </select>
                      <input type="text" name="comment" placeholder="Share your experience with the workshop..." required />
                    </div>
                    <button type="submit" class="btn btn-primary btn-sm" style="margin-top:8px;">Submit verified review</button>
                  </form>
                ` : b.rating_score ? `
                  <div style="margin-top:10px;font-size:13px;color:var(--teal);">Your rating: <strong class="mono">${b.rating_score}/5</strong> — "${esc(b.rating_comment || "")}"</div>
                ` : ""}
              </div>
            `).join("")}
          </div>`
      }
    `;

    main.querySelectorAll(".rate-booking-form").forEach((form) => {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const code = form.dataset.code;
        const rating = Number(form.elements.rating.value);
        const comment = form.elements.comment.value.trim();
        try {
          await api(`/api/bookings/${code}/rate`, { method: "POST", body: JSON.stringify({ rating, comment }) });
          await Promise.all([loadMe(), loadPublicReviews()]);
          showToast("Thank you! Your verified review is live.");
          renderHistoryTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  function renderSavedWorkshopsTab(main) {
    const savedIds = window.MECH_UI ? window.MECH_UI.savedWorkshops.get() : [];
    const savedList = (state.discoveredWorkshops || []).filter((w) => savedIds.includes(Number(w.id)));
    main.innerHTML = `
      <div class="portal-header">
        <div>
          <h1 class="portal-title">Saved Workshops (${savedList.length})</h1>
          <p class="portal-sub">Your bookmarked Dhaka partner workshops for quick repeat booking.</p>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" id="savedExploreBtn">Explore Marketplace</button>
      </div>
      ${savedList.length === 0
        ? `<div class="card"><p class="card-sub">No saved workshops yet. Tap the heart icon on any workshop card in the marketplace to bookmark it here.</p></div>`
        : `<div class="grid-2">${savedList.map((w) => `
            <div class="card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <h3 class="card-title" style="margin:0;">${esc(w.shop_name)}</h3>
                <span class="badge ${w.is_online ? "badge-green" : ""}">${w.is_online ? "Available" : "Offline"}</span>
              </div>
              <p class="card-sub" style="margin:6px 0 12px;">${esc(w.zone_label)} · ${w.review_count > 0 ? `★ ${w.avg_rating} (${w.review_count} reviews)` : "New Workshop"}</p>
              <div style="display:flex;gap:8px;flex-wrap:wrap;">
                <button type="button" class="btn btn-secondary btn-sm sv-open-btn" data-wid="${w.id}">View Profile</button>
                <button type="button" class="btn btn-primary btn-sm sv-book-btn" data-wid="${w.id}">Book Now</button>
                <button type="button" class="btn btn-outline btn-sm sv-rem-btn" data-wid="${w.id}">Remove</button>
              </div>
            </div>
          `).join("")}</div>`
      }
    `;
    document.getElementById("savedExploreBtn")?.addEventListener("click", () => {
      openPublicHome();
      document.getElementById("workshopsSection")?.scrollIntoView({ behavior: "smooth" });
    });
    main.querySelectorAll(".sv-open-btn").forEach((b) => {
      b.onclick = () => {
        const w = state.discoveredWorkshops.find((x) => String(x.id) === String(b.dataset.wid));
        if (w) openWorkshopStorefront(w);
      };
    });
    main.querySelectorAll(".sv-book-btn").forEach((b) => {
      b.onclick = () => {
        const w = state.discoveredWorkshops.find((x) => String(x.id) === String(b.dataset.wid));
        if (w) openQuickBookModal(w);
      };
    });
    main.querySelectorAll(".sv-rem-btn").forEach((b) => {
      b.onclick = () => {
        if (window.MECH_UI) window.MECH_UI.savedWorkshops.toggle(b.dataset.wid);
        renderCustomerSidebar();
        renderSavedWorkshopsTab(main);
      };
    });
  }

  async function loadNotifications() {
    if (!state.me.authenticated) return;
    try {
      const res = await api("/api/notifications");
      state.notifications = res.notifications || [];
      state.unreadNotifs = Number(res.unread_count || 0);
      renderCustomerSidebar();
    } catch (_) {}
  }

  async function renderNotificationsTab(main) {
    await loadNotifications();
    const list = state.notifications || [];
    main.innerHTML = `
      <div class="portal-header">
        <div>
          <h1 class="portal-title">Notifications</h1>
          <p class="portal-sub">Real-time updates for workshop acceptances, appointment proposals, quotation approvals, and completions.</p>
        </div>
        ${list.length ? `<button type="button" class="btn btn-secondary btn-sm" id="markAllNotifsReadBtn">Mark all read</button>` : ""}
      </div>
      ${list.length === 0
        ? `<div class="card"><p class="card-sub">No notifications yet.</p></div>`
        : list.map((n) => `
            <div class="notif-item ${n.is_read ? "" : "unread"}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <strong>${esc(n.title)}</strong>
                <span class="mono" style="font-size:11.5px;color:var(--muted);">${esc((n.created_at || "").slice(0, 16).replace("T", " "))}</span>
              </div>
              <div style="font-size:13px;color:var(--ink-secondary);margin-top:4px;" data-i18n-skip="1">${esc(n.message)}</div>
              ${n.booking_code ? `<div style="margin-top:6px;"><span class="badge badge-steel mono">${esc(n.booking_code)}</span></div>` : ""}
            </div>
          `).join("")
      }
    `;
    document.getElementById("markAllNotifsReadBtn")?.addEventListener("click", async () => {
      try {
        await api("/api/notifications/read", { method: "POST", body: JSON.stringify({ all: true }) });
        await loadNotifications();
        renderNotificationsTab(main);
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  // ── 6. Invoices Tab ──────────────────────────────────────────────────────
  function renderInvoicesTab(main) {
    const hist = state.me.history || [];
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Invoices</h1>
          <p class="portal-page-sub">Downloadable / printable itemized invoices for all MECH bookings.</p>
        </div>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Invoice #</th>
              <th>Booking</th>
              <th>Vehicle &amp; issues</th>
              <th>Status</th>
              <th class="num-col">Approved bill</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${hist.length === 0 ? `<tr><td colspan="6">No invoices yet.</td></tr>` : hist.map((b) => `
              <tr>
                <td class="mono">${esc(b.invoice_number || "INV-" + b.booking_code)}</td>
                <td class="mono">${esc(b.booking_code)}<div style="font-size:11.5px;color:var(--muted);">${esc((b.created_at || "").slice(0, 10))}</div></td>
                <td>${esc(b.vehicle_model || b.vehicle_type.toUpperCase())}<div style="font-size:12px;color:var(--ink-secondary);">${esc(b.issue_category)}</div></td>
                <td>${statusBadge(b.payment_status)}</td>
                <td class="num-col">${bdt(b.approved_total)}</td>
                <td><button type="button" class="btn btn-secondary btn-sm view-inv-btn" data-code="${esc(b.booking_code)}">View / Print</button></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
      <div id="invoiceDetailSlot" style="margin-top:20px;"></div>
    `;

    main.querySelectorAll(".view-inv-btn").forEach((btn) => {
      btn.onclick = () => {
        const b = hist.find((x) => x.booking_code === btn.dataset.code);
        if (!b) return;
        const slot = document.getElementById("invoiceDetailSlot");
        slot.innerHTML = `
          <div class="card">
            <div class="card-header">
              <div>
                <div class="mono" style="font-size:18px;font-weight:600;">${esc(b.invoice_number || "INV-" + b.booking_code)}</div>
                <div class="card-sub">Customer: ${esc(b.customer_name)} (${esc(b.customer_phone)}) · Workshop: ${esc(b.assigned_shop ? b.assigned_shop.shop_name : "Unassigned")}</div>
              </div>
              <button type="button" class="btn btn-charcoal btn-sm" id="printInvoiceBtn">Print invoice</button>
            </div>
            <div class="jobsheet-ledger">
              <div class="ledger-row"><span>Initial Visit Fee</span><span class="num">${bdt(b.visit_fee)}</span></div>
              ${b.diagnosis_fee > 0 ? `<div class="ledger-row"><span>Preliminary Diagnosis Fee</span><span class="num">${bdt(b.diagnosis_fee)}</span></div>` : ""}
              ${b.additional_visit_fee > 0 ? `<div class="ledger-row"><span>Additional Visit / Transport</span><span class="num">${bdt(b.additional_visit_fee)}</span></div>` : ""}
              <div class="ledger-row"><span>Spare Parts</span><span class="num">${bdt(b.parts_cost)}</span></div>
              <div class="ledger-row"><span>Repair Labour</span><span class="num">${bdt(b.labor_cost)}</span></div>
              ${b.membership_discount > 0 ? `<div class="ledger-row"><span>Membership Discount</span><span class="num">-${bdt(b.membership_discount)}</span></div>` : ""}
              ${b.voucher_discount > 0 ? `<div class="ledger-row"><span>Voucher Discount</span><span class="num">-${bdt(b.voucher_discount)}</span></div>` : ""}
              <div class="ledger-row total"><span>Approved Total (${esc(b.payment_status)})</span><span class="num">${bdt(b.approved_total)}</span></div>
            </div>
          </div>
        `;
        document.getElementById("printInvoiceBtn")?.addEventListener("click", () => window.print());
      };
    });
  }

  // ── 7. Warranty Tab ──────────────────────────────────────────────────────
  function renderWarrantyTab(main) {
    const completed = (state.me.history || []).filter((b) => b.status === "COMPLETED");
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Workmanship warranty</h1>
          <p class="portal-page-sub">Every OTP-completed repair carries a written MECH workmanship warranty.</p>
        </div>
      </div>
      ${completed.length === 0
        ? `<div class="card"><p class="card-sub">Completed repairs with active warranty coverage will appear here.</p></div>`
        : `<div style="display:flex;flex-direction:column;gap:14px;">
            ${completed.map((b) => `
              <div class="card">
                <div class="card-header">
                  <div>
                    <strong class="mono">${esc(b.booking_code)}</strong> · ${esc(b.issue_category)}
                    <div class="card-sub">Coverage until: <strong class="mono">${esc(b.warranty_expires_at || "N/A")}</strong> · ${esc(b.warranty_terms || "")}</div>
                  </div>
                  <span class="badge badge-green">${Number(b.warranty_days || 3)} days warranty</span>
                </div>
                ${(b.warranty_claims || []).map((wc) => `
                  <div class="alert alert-amber">Claim (${esc(wc.status)}): ${esc(wc.issue_description)} ${wc.admin_note ? "— Admin: " + esc(wc.admin_note) : ""}</div>
                `).join("")}
                <form class="warranty-claim-form" data-code="${esc(b.booking_code)}" style="display:flex;gap:8px;flex-wrap:wrap;">
                  <input type="text" name="desc" placeholder="Describe recurring issue on this repaired part..." style="flex:1;min-width:220px;" required />
                  <button type="submit" class="btn btn-secondary btn-sm">Submit warranty claim</button>
                </form>
              </div>
            `).join("")}
          </div>`
      }
    `;

    main.querySelectorAll(".warranty-claim-form").forEach((f) => {
      f.onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api(`/api/bookings/${f.dataset.code}/warranty-claim`, {
            method: "POST",
            body: JSON.stringify({ issue_description: f.elements.desc.value.trim() }),
          });
          await loadMe();
          showToast("Warranty claim submitted for Admin review.");
          renderWarrantyTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 8. Membership Tab ────────────────────────────────────────────────────
  function renderMembershipTab(main) {
    const plans = state.membershipPlans || {};
    const ms = state.me.membership_status || {};
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">MECH membership</h1>
          <p class="portal-page-sub">Current plan: <strong>${esc(ms.plan_name || "Basic (Free)")}</strong> · Free visits left this month: <strong class="mono">${Number(ms.free_visits_remaining || 0)}</strong></p>
        </div>
      </div>
      ${ms.pending_subscription ? `<div class="alert alert-amber">Pending verification for <strong>${esc(ms.pending_subscription.plan_id.toUpperCase())}</strong> (TX: <span class="mono">${esc(ms.pending_subscription.transaction_ref)}</span>).</div>` : ""}
      <div class="grid-3">
        ${["free", "silver", "gold"].map((pid) => {
          const p = plans[pid] || { id: pid, name: pid, price: 0, discount_pct: 0, free_visits: 0, warranty_days: 3, perks: [] };
          const isCurrent = ms.effective_plan === pid;
          return `
            <div class="card" style="${isCurrent ? "border-color:var(--mech-copper);" : ""}">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <h3 class="card-title">${esc(p.name)}</h3>
                ${isCurrent ? `<span class="badge badge-copper">Active</span>` : ""}
              </div>
              <div class="mono" style="font-size:24px;font-weight:600;margin-bottom:12px;">${bdt(p.price)}<span style="font-size:13px;color:var(--muted);">/${esc(p.period || "month")}</span></div>
              <ul style="padding-left:18px;margin:0 0 16px;font-size:13px;color:var(--ink-secondary);line-height:1.7;">
                <li>${Number(p.discount_pct)}% off repair labour charges</li>
                <li>${Number(p.free_visits)} free Home/SOS visit(s) per month</li>
                <li>${Number(p.warranty_days)}-day workmanship warranty</li>
              </ul>
              ${!isCurrent && p.price > 0 ? `
                <form class="mem-sub-form" data-plan="${pid}">
                  <div class="field" style="margin-bottom:8px;">
                    <select name="method">
                      <option value="bKash_Manual">bKash Manual TX</option>
                      <option value="Nagad_Manual">Nagad Manual TX</option>
                      <option value="Cash_Next_Visit">Pay Cash on Next Visit</option>
                    </select>
                  </div>
                  <div class="field" style="margin-bottom:8px;">
                    <input type="text" name="tx" placeholder="Transaction ID (if bKash/Nagad)" />
                  </div>
                  <button type="submit" class="btn btn-primary btn-sm btn-block">Request ${esc(p.name)}</button>
                </form>
              ` : ""}
            </div>
          `;
        }).join("")}
      </div>
    `;

    main.querySelectorAll(".mem-sub-form").forEach((f) => {
      f.onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api("/api/customer/membership", {
            method: "POST",
            body: JSON.stringify({
              plan: f.dataset.plan,
              payment_method: f.elements.method.value,
              transaction_ref: f.elements.tx.value.trim(),
            }),
          });
          await loadMe();
          showToast("Membership upgrade submitted for verification.");
          renderMembershipTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    });
  }

  // ── 9. Vouchers Tab ──────────────────────────────────────────────────────
  function renderVouchersTab(main) {
    const ab = state.me.active_booking;
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Promo vouchers</h1>
          <p class="portal-page-sub">Validate a promo code or apply it directly to an unpaid active booking.</p>
        </div>
      </div>
      <div class="grid-2">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Apply voucher code</h3>
          <form id="portalVoucherForm" style="display:flex;gap:8px;flex-wrap:wrap;">
            <input type="text" id="portalVoucherCode" placeholder="Enter code (e.g. MECH50, MECH10)" style="flex:1;" required />
            <button type="submit" class="btn btn-primary">${ab ? `Apply to ${esc(ab.booking_code)}` : "Check eligibility"}</button>
          </form>
          <div id="portalVoucherMsg" style="margin-top:12px;font-size:13.5px;color:var(--ink-secondary);"></div>
        </div>
        <div class="card">
          <h3 class="card-title" style="margin-bottom:10px;">Available pilot offers</h3>
          <div style="display:flex;flex-direction:column;gap:8px;font-size:13.5px;">
            <div class="card-muted"><strong class="mono">MECH50</strong> — ৳50 flat off (minimum bill ৳200)</div>
            <div class="card-muted"><strong class="mono">MECH10</strong> — 10% off up to ৳300 (minimum bill ৳300)</div>
            <div class="card-muted"><strong class="mono">FIRST100</strong> — ৳100 off first repair (minimum bill ৳400)</div>
          </div>
        </div>
      </div>
    `;

    document.getElementById("portalVoucherForm").onsubmit = async (e) => {
      e.preventDefault();
      const code = document.getElementById("portalVoucherCode").value.trim().toUpperCase();
      const msg = document.getElementById("portalVoucherMsg");
      try {
        if (ab && !["PAYMENT_VERIFICATION_PENDING", "PAID"].includes(ab.payment_status)) {
          const r = await api(`/api/bookings/${ab.booking_code}/apply-voucher`, {
            method: "POST",
            body: JSON.stringify({ voucher_code: code }),
          });
          await loadMe();
          msg.textContent = `Applied ${code}! Updated payable bill on ${ab.booking_code}: ${bdt(r.booking.approved_total)}.`;
        } else {
          const r = await api("/api/vouchers/validate", {
            method: "POST",
            body: JSON.stringify({ code, subtotal: 600, phone: state.me.user?.phone || "" }),
          });
          msg.textContent = `Code ${r.voucher.code} is active (${r.voucher.description}). Sample discount on ৳600 bill: ${bdt(r.discount)}.`;
        }
      } catch (err) {
        msg.textContent = err.message;
      }
    };
  }

  // ── 10. Complaints Tab ───────────────────────────────────────────────────
  function renderComplaintsTab(main) {
    const hist = state.me.history || [];
    const allComps = [];
    hist.forEach((b) => {
      (b.complaints || []).forEach((c) => allComps.push(Object.assign({ booking_code: b.booking_code }, c)));
    });

    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Complaints &amp; billing disputes</h1>
          <p class="portal-page-sub">Report any billing discrepancy, late arrival, or service quality concern directly to MECH Admin.</p>
        </div>
      </div>
      <div class="grid-2">
        <div class="card">
          <h3 class="card-title" style="margin-bottom:12px;">Submit a complaint</h3>
          ${hist.length === 0
            ? `<p class="card-sub">You need at least one booking to file a booking-linked complaint.</p>`
            : `<form id="newComplaintForm">
                <div class="field">
                  <label>Select booking</label>
                  <select id="compBookingCode">
                    ${hist.map((b) => `<option value="${esc(b.booking_code)}">${esc(b.booking_code)} — ${esc(b.issue_category)}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label>Category</label>
                  <select id="compCategory">
                    <option value="BILLING_DISPUTE">Billing / Quotation Dispute</option>
                    <option value="SERVICE_QUALITY">Repair Quality Issue</option>
                    <option value="DELAY_OR_BEHAVIOUR">Arrival Delay or Conduct</option>
                  </select>
                </div>
                <div class="field">
                  <label>Details</label>
                  <textarea id="compDesc" placeholder="Explain what happened so MECH Admin can audit the booking..." required></textarea>
                </div>
                <button type="submit" class="btn btn-primary">Submit complaint</button>
              </form>`
          }
        </div>

        <div class="card">
          <h3 class="card-title" style="margin-bottom:12px;">Submitted tickets (${allComps.length})</h3>
          ${allComps.length === 0
            ? `<p class="card-sub">No open or past complaints.</p>`
            : `<div style="display:flex;flex-direction:column;gap:10px;">
                ${allComps.map((c) => `
                  <div class="card-muted">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <strong class="mono">${esc(c.booking_code)} · ${esc(c.category)}</strong>
                      ${statusBadge(c.status)}
                    </div>
                    <p style="margin:6px 0 0;font-size:13px;">${esc(c.description)}</p>
                    ${c.admin_resolution ? `<div style="margin-top:6px;font-size:12.5px;color:var(--teal);"><strong>Admin resolution:</strong> ${esc(c.admin_resolution)}</div>` : ""}
                  </div>
                `).join("")}
              </div>`
          }
        </div>
      </div>
    `;

    const form = document.getElementById("newComplaintForm");
    if (form) {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const code = document.getElementById("compBookingCode").value;
        try {
          await api(`/api/bookings/${code}/complaints`, {
            method: "POST",
            body: JSON.stringify({
              category: document.getElementById("compCategory").value,
              description: document.getElementById("compDesc").value.trim(),
            }),
          });
          await loadMe();
          showToast("Complaint submitted to MECH Admin.");
          renderComplaintsTab(main);
        } catch (err) {
          showToast(err.message);
        }
      };
    }
  }

  // ── 11. Settings Tab ─────────────────────────────────────────────────────
  function renderSettingsTab(main) {
    const u = state.me.user || {};
    main.innerHTML = `
      <div class="portal-page-head">
        <div>
          <h1 class="portal-page-title">Account settings</h1>
          <p class="portal-page-sub">Keep your Bangladesh mobile number and default Dhaka address updated.</p>
        </div>
      </div>
      <div class="card" style="max-width:640px;">
        <form id="profileSettingsForm">
          <div class="form-grid-2">
            <div class="field">
              <label>Full name</label>
              <input type="text" id="setName" value="${esc(u.name || "")}" required />
            </div>
            <div class="field">
              <label>Bangladesh mobile number</label>
              <input type="tel" id="setPhone" value="${esc(u.phone || "")}" placeholder="017XXXXXXXX" required />
            </div>
          </div>
          <div class="form-grid-2">
            <div class="field">
              <label>Email / Gmail</label>
              <input type="email" id="setEmail" value="${esc(u.email || "")}" />
            </div>
            <div class="field">
              <label>Default Dhaka zone</label>
              <select id="setZone">
                ${Object.entries(ZONE_LABELS).map(([zk, zlbl]) => `<option value="${zk}" ${u.default_zone === zk ? "selected" : ""}>${esc(zlbl)}</option>`).join("")}
              </select>
            </div>
          </div>
          <div class="field">
            <label>Default pickup / parking address</label>
            <input type="text" id="setAddr" value="${esc(u.default_address || "")}" />
          </div>
          <div class="field">
            <label>Default nearby landmark</label>
            <input type="text" id="setLand" value="${esc(u.default_landmark || "")}" />
          </div>
          <button type="submit" class="btn btn-primary">Save profile settings</button>
        </form>
      </div>
    `;

    document.getElementById("profileSettingsForm").onsubmit = async (e) => {
      e.preventDefault();
      const rawPh = document.getElementById("setPhone").value.trim();
      const normPh = normalizeBdPhone(rawPh);
      if (!normPh) {
        showToast("Please enter a valid Bangladesh mobile number (013–019, 11 digits).");
        return;
      }
      try {
        await api("/api/customer/profile", {
          method: "PATCH",
          body: JSON.stringify({
            name: document.getElementById("setName").value.trim(),
            phone: normPh,
            email: document.getElementById("setEmail").value.trim(),
            default_zone: document.getElementById("setZone").value,
            default_address: document.getElementById("setAddr").value.trim(),
            default_landmark: document.getElementById("setLand").value.trim(),
          }),
        });
        await loadMe();
        showToast("Profile updated.");
        renderSettingsTab(main);
      } catch (err) {
        showToast(err.message);
      }
    };
  }

  // ── Data Loading & Non-Destructive Polling ───────────────────────────────
  async function loadCatalogAndAds() {
    try {
      const [catRes, adsRes] = await Promise.all([api("/api/catalog"), api("/api/ads")]);
      state.catalog = catRes.services || [];
      state.visitFees = catRes.visit_fees || state.visitFees;
      state.diagnosisConfig = catRes.diagnosis_config || {};
      state.diagnosisSymptoms = catRes.diagnosis_symptoms || [];
      state.membershipPlans = catRes.membership_plans || {};
      state.ads = adsRes.ads || [];
      if (state.ads.length > 0) {
        const el = document.getElementById("topAnnouncementText");
        if (el) el.textContent = `${state.ads[0].badge}: ${state.ads[0].title}`;
      }
      renderHeroAdsPanel();
      startHeroAdsRotation();
      renderPublicCatalog();
    } catch (_) {}
  }

  async function loadPublicReviews() {
    try {
      state.reviewsData = await api("/api/reviews");
      renderPublicReviews();
    } catch (_) {}
  }

  async function loadMe() {
    try {
      const me = await api("/api/me");
      state.me = me;
      state.lastPollDigest = JSON.stringify({
        ab: me.active_booking ? [me.active_booking.status, me.active_booking.repair_status, me.active_booking.quote_status, me.active_booking.payment_status, me.active_booking.current_quote_version, me.active_booking.approved_total, me.active_booking.proposed_total, (me.active_booking.diagnosis_reports || []).length] : null,
        cnt: me.services_taken,
      });
      renderNavActions();
    } catch (_) {}
  }

  async function pollCustomerUpdates() {
    if (document.hidden || !state.me.authenticated || state.me.role !== "customer") return;
    // Do not clobber active typing in an input or textarea!
    const focused = document.activeElement;
    if (focused && ["INPUT", "TEXTAREA", "SELECT"].includes(focused.tagName) && state.viewMode === "portal") {
      return;
    }
    try {
      const fresh = await api("/api/me");
      const newDigest = JSON.stringify({
        ab: fresh.active_booking ? [fresh.active_booking.status, fresh.active_booking.repair_status, fresh.active_booking.quote_status, fresh.active_booking.payment_status, fresh.active_booking.current_quote_version, fresh.active_booking.approved_total, fresh.active_booking.proposed_total, (fresh.active_booking.diagnosis_reports || []).length] : null,
        cnt: fresh.services_taken,
      });
      if (newDigest !== state.lastPollDigest) {
        state.me = fresh;
        state.lastPollDigest = newDigest;
        renderNavActions();
        if (state.viewMode === "portal" && state.activeTab !== "book") {
          renderCustomerSidebar();
          renderCustomerMain();
        }
      }
    } catch (_) {}
  }

  function bindGlobalEvents() {
    document.getElementById("navBookBtn")?.addEventListener("click", () => startBookingFlow({ bookingType: "specific_issues" }));
    document.getElementById("heroBookSpecificBtn")?.addEventListener("click", () => startBookingFlow({ bookingType: "specific_issues" }));
    document.getElementById("heroBookDiagnosisBtn")?.addEventListener("click", () => startBookingFlow({ bookingType: "diagnosis" }));

    // WhatsApp Synced Booking Modal (saves into MECH DB first, then opens WhatsApp)
    const waModal = document.getElementById("waBookingModal");
    const waForm = document.getElementById("waBookingForm");
    const waErr = document.getElementById("waModalErr");
    const waRes = document.getElementById("waModalResult");

    function openWaModal() {
      if (!waModal) return;
      if (waErr) waErr.style.display = "none";
      if (waRes) waRes.style.display = "none";
      if (state.me && state.me.user) {
        const u = state.me.user;
        const nEl = document.getElementById("waCustName");
        const pEl = document.getElementById("waCustPhone");
        const zEl = document.getElementById("waZone");
        const aEl = document.getElementById("waAddress");
        if (nEl && !nEl.value && u.name) nEl.value = u.name;
        if (pEl && !pEl.value && u.phone) pEl.value = u.phone;
        if (zEl && u.default_zone) zEl.value = u.default_zone;
        if (aEl && !aEl.value && u.default_address) aEl.value = u.default_address;
      }
      waModal.classList.add("open");
    }

    function closeWaModal() {
      waModal?.classList.remove("open");
    }

    document.getElementById("heroBookWhatsappBtn")?.addEventListener("click", openWaModal);
    document.getElementById("floatingWaBtn")?.addEventListener("click", openWaModal);
    document.getElementById("closeWaModalBtn")?.addEventListener("click", closeWaModal);

    // Foodpanda Workshop Discovery & 3-Tap Quick-Book Controls
    let wsSearchTimer = null;
    document.querySelectorAll(".fp-mode-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.wsFilterMode = tab.dataset.mode || "all";
        document.querySelectorAll(".fp-mode-tab").forEach((t) => t.classList.toggle("active", t === tab));
        loadWorkshopDiscovery();
      });
    });
    document.getElementById("wsZoneFilter")?.addEventListener("change", (e) => {
      state.wsFilterZone = e.target.value;
      loadWorkshopDiscovery();
    });
    document.getElementById("wsVehicleFilter")?.addEventListener("change", (e) => {
      state.wsFilterVehicle = e.target.value;
      loadWorkshopDiscovery();
    });
    document.getElementById("wsSortFilter")?.addEventListener("change", (e) => {
      state.wsSort = e.target.value;
      loadWorkshopDiscovery();
    });
    document.getElementById("wsAvailableNowChk")?.addEventListener("change", (e) => {
      state.wsAvailableNow = !!e.target.checked;
      loadWorkshopDiscovery();
    });
    document.getElementById("wsRatingFilter")?.addEventListener("change", (e) => {
      state.wsMinRating = Number(e.target.value || 0);
      renderWorkshopDiscovery();
    });
    document.getElementById("wsSidebarResetBtn")?.addEventListener("click", () => {
      state.wsFilterMode = "all";
      state.wsFilterZone = "all";
      state.wsFilterVehicle = "all";
      state.wsFilterCap = "all";
      state.wsSort = "recommended";
      state.wsAvailableNow = false;
      state.wsMinRating = 0;
      const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
      setVal("wsZoneFilter", "all");
      setVal("wsVehicleFilter", "all");
      setVal("wsSortFilter", "recommended");
      setVal("wsRatingFilter", "0");
      setVal("wsProblemSearch", "");
      const chk = document.getElementById("wsAvailableNowChk");
      if (chk) chk.checked = false;
      document.querySelectorAll(".fp-mode-tab").forEach((t) => t.classList.toggle("active", t.dataset.mode === "all"));
      document.querySelectorAll(".spec-chip").forEach((c) => c.classList.toggle("active", c.dataset.cap === "all"));
      loadWorkshopDiscovery();
    });
    ["wsViewCardsBtn", "wsViewMapBtn"].forEach((id) => {
      document.getElementById(id)?.addEventListener("click", (e) => {
        state.wsViewMode = e.currentTarget.dataset.view || "cards";
        document.querySelectorAll(".mp-view-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === state.wsViewMode));
        renderWorkshopDiscovery();
      });
    });
    document.getElementById("heroQuickSearchForm")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const qVal = (document.getElementById("heroProblemInput")?.value || "").trim();
      const zVal = document.getElementById("heroZoneSelect")?.value || "all";
      const wsSearch = document.getElementById("wsProblemSearch");
      const wsZone = document.getElementById("wsZoneFilter");
      if (wsSearch) wsSearch.value = qVal;
      if (wsZone) wsZone.value = zVal;
      state.wsFilterZone = zVal;
      loadWorkshopDiscovery();
      document.getElementById("workshopsSection")?.scrollIntoView({ behavior: "smooth" });
    });
    document.querySelectorAll("#customerMobileBottomNav .mbn-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.mbn;
        document.querySelectorAll("#customerMobileBottomNav .mbn-item").forEach((b) => b.classList.toggle("active", b === btn));
        if (target === "home") {
          openPublicHome();
          window.scrollTo({ top: 0, behavior: "smooth" });
        } else if (target === "explore") {
          openPublicHome();
          document.getElementById("workshopsSection")?.scrollIntoView({ behavior: "smooth" });
        } else if (target === "bookings") {
          if (state.me.authenticated && state.me.role === "customer") {
            openPortal("active");
          } else {
            openPublicHome();
            document.getElementById("trackSection")?.scrollIntoView({ behavior: "smooth" });
          }
        } else if (target === "profile") {
          if (state.me.authenticated && state.me.role === "customer") {
            openPortal("dashboard");
          } else {
            window.location.href = "/login";
          }
        }
      });
    });
    document.getElementById("wsProblemSearch")?.addEventListener("input", () => {
      clearTimeout(wsSearchTimer);
      wsSearchTimer = setTimeout(loadWorkshopDiscovery, 160);
    });
    document.querySelectorAll(".spec-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.wsFilterCap = chip.dataset.cap || "all";
        document.querySelectorAll(".spec-chip").forEach((c) => c.classList.toggle("active", c === chip));
        loadWorkshopDiscovery();
      });
    });

    const storeModal = document.getElementById("workshopStorefrontModal");
    document.getElementById("closeWsStoreBtn")?.addEventListener("click", () => storeModal?.classList.remove("open"));
    storeModal?.addEventListener("click", (e) => { if (e.target === storeModal) storeModal.classList.remove("open"); });

    const qbModal = document.getElementById("quickBookModal");
    document.getElementById("closeQbModalBtn")?.addEventListener("click", () => qbModal?.classList.remove("open"));
    qbModal?.addEventListener("click", (e) => { if (e.target === qbModal) qbModal.classList.remove("open"); });
    document.getElementById("qbMode")?.addEventListener("change", updateQuickBookFee);
    document.getElementById("qbVehicleType")?.addEventListener("change", updateQuickBookFee);

    document.getElementById("quickBookForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("qbErr");
      const resEl = document.getElementById("qbResult");
      const btn = document.getElementById("qbSubmitBtn");
      if (errEl) errEl.style.display = "none";
      if (resEl) resEl.style.display = "none";

      if (!document.getElementById("qbDisclaimerChk")?.checked) {
        if (errEl) {
          errEl.textContent = "Please tick the Independent Workshop Marketplace disclaimer checkbox to confirm.";
          errEl.style.display = "block";
        }
        return;
      }
      if (btn) { btn.disabled = true; btn.textContent = "Confirming..."; }
      try {
        const res = await api("/api/bookings/quick", {
          method: "POST",
          body: JSON.stringify({
            preferred_shop_id: document.getElementById("qbShopId").value || null,
            service_mode: document.getElementById("qbMode").value,
            vehicle_type: document.getElementById("qbVehicleType").value,
            issue_category: document.getElementById("qbIssue").value.trim(),
            vehicle_model: document.getElementById("qbVehicleModel").value.trim(),
            customer_name: document.getElementById("qbName").value.trim(),
            customer_phone: document.getElementById("qbPhone").value.trim(),
            zone: document.getElementById("qbZone").value,
            address_text: document.getElementById("qbAddress").value.trim(),
            marketplace_disclaimer_accepted: true,
          }),
        });
        if (resEl) {
          resEl.innerHTML = `
            <div><strong>Booking Confirmed!</strong> Code: <span class="mono">${esc(res.booking_code)}</span> · Completion OTP: <strong class="mono">${esc(res.completion_code)}</strong></div>
            <div style="font-size:12.5px;margin-top:4px;">Sent directly to <strong>${esc(res.chosen_workshop_name)}</strong>. Keep your 4-digit OTP safe — share it only after work is done!</div>
            <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;">
              <a href="${esc(res.whatsapp_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-sm">Send on WhatsApp</a>
              ${state.me.authenticated ? `<button type="button" class="btn btn-charcoal btn-sm" id="qbOpenActiveBtn">Open My Active Booking</button>` : ""}
            </div>
          `;
          resEl.style.display = "block";
          document.getElementById("qbOpenActiveBtn")?.addEventListener("click", () => {
            qbModal?.classList.remove("open");
            openPortal("active");
          });
        }
        if (state.me && state.me.authenticated) {
          await loadMe();
        }
        showToast(`Booking ${res.booking_code} sent directly to ${res.chosen_workshop_name}!`);
      } catch (err) {
        if (errEl) { errEl.textContent = err.message || "Could not confirm booking."; errEl.style.display = "block"; }
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Confirm Booking Now"; }
      }
    });
    waModal?.addEventListener("click", (e) => {
      if (e.target === waModal) closeWaModal();
    });

    waForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (waErr) waErr.style.display = "none";
      if (waRes) waRes.style.display = "none";
      const submitBtn = document.getElementById("waSubmitBtn");
      const payload = {
        customer_name: document.getElementById("waCustName")?.value.trim() || "",
        customer_phone: document.getElementById("waCustPhone")?.value.trim() || "",
        vehicle_type: document.getElementById("waVehicleType")?.value || "car",
        vehicle_model: document.getElementById("waVehicleModel")?.value.trim() || "",
        zone: document.getElementById("waZone")?.value || "bashundhara",
        service_mode: document.getElementById("waServiceMode")?.value || "home",
        address_text: document.getElementById("waAddress")?.value.trim() || "",
        issue_category: document.getElementById("waIssue")?.value.trim() || "",
        issue_notes: document.getElementById("waNotes")?.value.trim() || "",
      };
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "Saving to MECH...";
      }
      try {
        const res = await api("/api/bookings/whatsapp", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        const code = res.booking_code || (res.booking && res.booking.booking_code) || "";
        const otp = res.booking && res.booking.completion_code ? res.booking.completion_code : "";
        if (waRes) {
          waRes.innerHTML = `
            <div><strong>Saved to MECH Database!</strong> Booking Code: <span class="mono">${esc(code)}</span>${otp ? ` · Completion OTP: <span class="mono">${esc(otp)}</span>` : ""}</div>
            <div style="font-size:12.5px;margin-top:4px;">Your booking history is linked to <span class="mono">${esc(payload.customer_phone)}</span>.</div>
            <div style="margin-top:10px;">
              <a href="${esc(res.whatsapp_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-sm">Open WhatsApp Chat Now</a>
            </div>
          `;
          waRes.style.display = "block";
        }
        if (res.whatsapp_url) {
          window.open(res.whatsapp_url, "_blank", "noopener,noreferrer");
        }
        if (state.me && state.me.authenticated) {
          refreshSessionAndData();
        }
        showToast(`Booking ${code} saved & ready on WhatsApp!`);
      } catch (err) {
        if (waErr) {
          waErr.textContent = err.message || "Could not create WhatsApp booking.";
          waErr.style.display = "block";
        }
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = "Save to MECH & Open WhatsApp";
        }
      }
    });
    document.getElementById("bannerBookDiagnosisBtn")?.addEventListener("click", () => startBookingFlow({ bookingType: "diagnosis" }));
    document.getElementById("switchToPublicHomeBtn")?.addEventListener("click", openPublicHome);

    document.getElementById("brandHomeLink")?.addEventListener("click", (e) => {
      e.preventDefault();
      if (state.me.authenticated && state.me.role === "customer" && state.viewMode === "public") {
        openPortal("dashboard");
      } else {
        openPublicHome();
      }
    });

    document.getElementById("mobileSidebarToggle")?.addEventListener("click", () => {
      document.getElementById("customerSidebar")?.classList.toggle("open");
      document.getElementById("portalBackdrop")?.classList.toggle("open");
    });
    document.getElementById("portalBackdrop")?.addEventListener("click", closeMobileSidebar);

    document.querySelectorAll(".mode-jump-btn").forEach((btn) => {
      btn.addEventListener("click", () => startBookingFlow({ bookingType: "specific_issues", serviceMode: btn.dataset.mode }));
    });

    document.querySelectorAll(".zone-jump-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.wizard.zone = btn.dataset.zone || "bashundhara";
        startBookingFlow({ bookingType: "specific_issues" });
      });
    });

    document.querySelectorAll(".faq-trigger").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = btn.closest(".faq-item");
        if (!item) return;
        const willOpen = !item.classList.contains("open");
        document.querySelectorAll(".faq-item.open").forEach((other) => {
          other.classList.remove("open");
          other.querySelector(".faq-trigger")?.setAttribute("aria-expanded", "false");
        });
        if (willOpen) {
          item.classList.add("open");
          btn.setAttribute("aria-expanded", "true");
        }
      });
    });

    document.querySelectorAll(".pub-veh-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.publicVehFilter = btn.dataset.veh;
        document.querySelectorAll(".pub-veh-tab").forEach((b) => {
          b.className = b === btn ? "btn btn-charcoal btn-sm pub-veh-tab" : "btn btn-secondary btn-sm pub-veh-tab";
        });
        renderPublicCatalog();
      });
    });

    let searchTimer = null;
    document.getElementById("publicCatalogSearch")?.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(renderPublicCatalog, 150);
    });
    window.addEventListener("mech:langchange", () => {
      renderPublicCatalog();
      renderWorkshopDiscovery();
    });

    const trackForm = document.getElementById("publicTrackForm");
    if (trackForm) {
      trackForm.onsubmit = async (e) => {
        e.preventDefault();
        const val = document.getElementById("publicTrackInput").value.trim();
        const out = document.getElementById("publicTrackResult");
        const isCode = /^MECH-\d+/i.test(val) || /^[A-Z]{2,6}-\d+/i.test(val);
        const qs = isCode ? `code=${encodeURIComponent(val.toUpperCase())}` : `phone=${encodeURIComponent(val)}`;
        try {
          const res = await api(`/api/bookings/track?${qs}`);
          const b = res.booking;
          out.innerHTML = `
            <div class="card-muted">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <strong class="mono">${esc(b.booking_code)}</strong>
                ${statusBadge(b.status)}
              </div>
              <div style="font-size:13px;margin-top:6px;">${esc(b.issue_category)} · Repair: <strong>${esc(b.repair_status)}</strong> · Approved bill: <strong class="mono">${bdt(b.approved_total)}</strong></div>
            </div>
          `;
        } catch (err) {
          out.innerHTML = `<div class="alert alert-red" style="margin:0;">${esc(err.message)}</div>`;
        }
      };
    }
  }

  function initUiCraft() {
    const navbarEl = document.querySelector(".navbar");
    if (navbarEl) {
      const onScroll = () => navbarEl.classList.toggle("scrolled", window.scrollY > 12);
      window.addEventListener("scroll", onScroll, { passive: true });
      onScroll();
    }
    const revealEls = Array.from(document.querySelectorAll(".reveal"));
    if (revealEls.length) {
      if ("IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        const io = new IntersectionObserver(
          (entries) => {
            entries.forEach((entry) => {
              if (entry.isIntersecting) {
                entry.target.classList.add("is-visible");
                io.unobserve(entry.target);
              }
            });
          },
          { threshold: 0.08, rootMargin: "0px 0px -30px 0px" }
        );
        revealEls.forEach((el, idx) => {
          el.style.transitionDelay = `${(idx % 4) * 55}ms`;
          io.observe(el);
        });
      } else {
        revealEls.forEach((el) => el.classList.add("is-visible"));
      }
    }
    // Restrained hover motion only (3D perspective tilt disabled for functional usability)
  }

  async function init() {
    bindGlobalEvents();
    initUiCraft();
    await Promise.all([loadCatalogAndAds(), loadWorkshopDiscovery(), loadPublicReviews(), loadMe()]);
    if (state.me.authenticated) loadNotifications();

    // Restore wizard draft if returning from /login?next=/?resume_booking=1
    const params = new URLSearchParams(window.location.search);
    if (params.get("resume_booking") === "1") {
      try {
        const saved = JSON.parse(sessionStorage.getItem("mech_wizard_draft") || "null");
        if (saved && typeof saved === "object") {
          Object.assign(state.wizard, saved);
          state.wizard.clientRequestId = newClientRequestId();
        }
      } catch (_) {}
      openPortal("book");
    } else if (state.me.authenticated && state.me.role === "customer") {
      openPortal(state.me.active_booking ? "active" : "dashboard");
    }

    setInterval(pollCustomerUpdates, 5000);
  }

  init();
})();
