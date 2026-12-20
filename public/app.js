/* MECH Customer Marketplace Application — Foodpanda-Style Workshop Discovery & 4-Step Flow */
(function () {
  "use strict";

  const ZONE_COORDS = {
    bashundhara: { label: "Bashundhara R/A", lat: 23.8191, lng: 90.4368 },
    mirpur: { label: "Mirpur", lat: 23.8069, lng: 90.3687 },
    uttara: { label: "Uttara", lat: 23.8759, lng: 90.3795 },
    banani: { label: "Banani", lat: 23.7937, lng: 90.4066 },
    gulshan: { label: "Gulshan", lat: 23.7925, lng: 90.4078 },
    mohammadpur: { label: "Mohammadpur", lat: 23.7662, lng: 90.3589 },
    motijheel: { label: "Motijheel", lat: 23.7330, lng: 90.4172 },
    dhanmondi: { label: "Dhanmondi", lat: 23.7465, lng: 90.3760 },
  };

  const LOCAL_KEY = "mech_active_booking_v3";
  const FAV_SHOPS_KEY = "mech_saved_workshops";

  const state = {
    view: "home", // home | wizard | track | vehicles | history | membership | profile | share
    me: null,
    catalog: null,
    ads: [],
    reviewsData: null,
    authConfig: null,
    notifications: [],
    unreadCount: 0,
    trackedBooking: null,
    sharedSummary: null,
    favoriteShopIds: loadFavoriteShopIds(),
    availableAreas: [],
    homeWorkshops: [],
    homeGarageFilter: "all",
    homeStageIdx: 0,
    heroTicketMode: "home",
    heroFinderVehicle: "car",
    heroFinderZone: "all",
    heroFinderQuery: "",
    heroFinderProblemId: "",
    heroFinderUnknown: false,
    wizard: {
      step: 1, // 1: vehicle+problems, 2: gps+location, 3: 20km workshops, 4: confirm
      service_mode: "home", // roadside | home | in_workshop
      vehicle_type: "car",
      vehicle_profile_id: null,
      using_another_vehicle: false,
      vehicle_model: "",
      matched_spec: null,
      selected_issues: [], // problem IDs
      problem_search: "",
      unknown_diagnosis: false,
      parts_supplied_by: "workshop", // workshop | customer
      issue_notes: "",
      zone: "bashundhara",
      address_text: "",
      lat: null,
      lng: null,
      gps_label: "",
      radius_km: 20,
      shop_query: "",
      shop_sort: "nearest",
      favorites_only: false,
      workshops: [],
      outside_radius_count: 0,
      workshops_loading: false,
      selected_shop: null,
      scheduled_date: "",
      scheduled_slot: "Within 45–60 Mins",
      photo_data: "",
      customer_name: "",
      customer_phone: "",
      customer_email: "",
      disclaimer_accepted: false,
      submitting: false,
    },
    specSuggestions: [],
    specTimer: null,
    pollTimer: null,
    editingVehicleId: null,
    trackSearchInput: "",
  };

  const $ = (id) => document.getElementById(id);

  function loadFavoriteShopIds() {
    try {
      const raw = JSON.parse(localStorage.getItem(FAV_SHOPS_KEY) || "[]");
      return Array.isArray(raw) ? raw.map((x) => Number(x)).filter((x) => x > 0) : [];
    } catch {
      return [];
    }
  }

  function toggleFavoriteShop(shopId) {
    const id = Number(shopId);
    if (!id) return;
    if (state.favoriteShopIds.includes(id)) {
      state.favoriteShopIds = state.favoriteShopIds.filter((x) => x !== id);
    } else {
      state.favoriteShopIds = [...state.favoriteShopIds, id];
    }
    try {
      localStorage.setItem(FAV_SHOPS_KEY, JSON.stringify(state.favoriteShopIds));
    } catch {}
    render();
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

  function icon(name, size = 16, cls = "") {
    if (window.MECH_UI && typeof window.MECH_UI.icon === "function") {
      return window.MECH_UI.icon(name, size, cls);
    }
    return "";
  }

  function tLabel(text) {
    if (window.MECH_I18N && typeof window.MECH_I18N.t === "function") {
      return window.MECH_I18N.t(text);
    }
    return text;
  }

  function applyLang() {
    if (window.MECH_I18N && typeof window.MECH_I18N.apply === "function") {
      window.MECH_I18N.apply();
    }
    const langBtn = $("v3LangToggleBtn");
    if (langBtn && window.MECH_I18N) {
      langBtn.textContent = window.MECH_I18N.getLang() === "bn" ? "English" : "বাংলা";
    }
  }

  let toastTimer = null;
  function showToast(msg, isErr = false) {
    const el = $("v3Toast");
    if (!el) return;
    el.textContent = msg;
    el.style.background = isErr ? "#B91C1C" : "#232B32";
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 4200);
  }

  function getCsrf() {
    if (state.me && state.me.csrf_token) return state.me.csrf_token;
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
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  function saveLocalBookingRef(b) {
    if (!b || !b.booking_code) return;
    try {
      localStorage.setItem(
        LOCAL_KEY,
        JSON.stringify({
          booking_code: b.booking_code,
          tracking_secret: b.tracking_secret || "",
          saved_at: Date.now(),
        })
      );
    } catch {}
  }

  function getLocalBookingRef() {
    try {
      const raw = localStorage.getItem(LOCAL_KEY) || localStorage.getItem("mech_v3_active_booking");
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function clearLocalBookingRef() {
    try {
      localStorage.removeItem(LOCAL_KEY);
      localStorage.removeItem("mech_v3_active_booking");
    } catch {}
  }

  async function compressImageToWebpDataUrl(file, maxDim = 1024, quality = 0.78) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Could not read image file."));
      reader.onload = () => {
        const img = new Image();
        img.onerror = () => reject(new Error("Invalid image file."));
        img.onload = () => {
          let w = img.width;
          let h = img.height;
          if (w > maxDim || h > maxDim) {
            if (w >= h) {
              h = Math.round((h * maxDim) / w);
              w = maxDim;
            } else {
              w = Math.round((w * maxDim) / h);
              h = maxDim;
            }
          }
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d");
          ctx.drawImage(img, 0, 0, w, h);
          let out = canvas.toDataURL("image/webp", quality);
          if (!out.startsWith("data:image/webp")) {
            out = canvas.toDataURL("image/jpeg", 0.8);
          }
          resolve(out);
        };
        img.src = reader.result;
      };
      reader.readAsDataURL(file);
    });
  }

  function openModal(title, htmlContent) {
    $("v3ModalTitle").textContent = title;
    $("v3ModalBody").innerHTML = htmlContent;
    $("v3ModalBackdrop").style.display = "flex";
    applyLang();
  }

  function closeModal() {
    $("v3ModalBackdrop").style.display = "none";
    $("v3ModalBody").innerHTML = "";
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const bd = $("v3ModalBackdrop");
      if (bd && bd.style.display && bd.style.display !== "none") closeModal();
    }
  });

  function scrollToTopInstant() {
    try {
      window.scrollTo({ top: 0, left: 0, behavior: "auto" });
    } catch {
      window.scrollTo(0, 0);
    }
    if (document.documentElement) document.documentElement.scrollTop = 0;
    if (document.body) document.body.scrollTop = 0;
  }

  function setActiveNav(view) {
    state.view = view;
    document.querySelectorAll("[data-v3-view]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-v3-view") === view);
    });
  }

  function navigateToView(view, opts = {}) {
    if (view === "wizard" && opts.resetWizard) {
      state.wizard.step = 1;
      state.wizard.selected_shop = null;
    }
    setActiveNav(view);
    render();
    scrollToTopInstant();

    if (!state.me?.authenticated && !opts.silent) {
      if (view === "vehicles") {
        showToast(tLabel("Please sign in first to access My Vehicles."));
      } else if (view === "history") {
        showToast(tLabel("Please sign in first to view your Work History."));
      } else if (view === "profile") {
        showToast(tLabel("Please sign in to access your MECH Account."));
      }
    }
    if (view === "track" && !state.trackedBooking) {
      const inp = $("v3TrackCodeInput");
      if (inp) {
        try { inp.focus({ preventScroll: true }); } catch (_) {}
      }
    }
  }

  function renderHeaderAuth() {
    const btn = $("v3AuthActionBtn");
    const notifBtn = $("v3NotifBtn");
    const notifIcon = $("v3NotifIcon");
    if (notifIcon) notifIcon.innerHTML = icon("bell", 15);
    if (state.me && state.me.authenticated) {
      const u = state.me.user || {};
      const plan = (state.me.membership_status?.plan_id || u.membership_plan || "free").toUpperCase();
      btn.href = "#account";
      btn.textContent = `${(u.name || state.me.username || "Account").split(" ")[0]} · ${plan}`;
      btn.setAttribute("data-i18n-skip", "1");
      btn.onclick = (e) => {
        e.preventDefault();
        navigateToView("profile", { silent: true });
      };
      if (notifBtn) notifBtn.style.display = "inline-flex";
      const badge = $("v3NotifBadge");
      if (badge) {
        badge.style.display = state.unreadCount > 0 ? "inline-block" : "none";
        badge.textContent = String(state.unreadCount);
      }
    } else {
      btn.href = "/login?next=/";
      btn.textContent = tLabel("Sign in / Gmail");
      btn.onclick = null;
      if (notifBtn) notifBtn.style.display = "none";
    }
  }

  function renderRecoveryBanner() {
    const box = $("v3RecoveryBanner");
    if (!box) return;
    const active = state.me?.active_booking || state.trackedBooking;
    const ref = getLocalBookingRef();
    const isSettled = active && (
      ["CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"].includes(active.status) ||
      (active.status === "COMPLETED" && active.payment_status === "PAID")
    );
    if (isSettled && ref && ref.booking_code === active.booking_code) {
      try { localStorage.removeItem(LOCAL_KEY); } catch (_) {}
    }
    if (active && !isSettled && state.view !== "track") {
      box.style.display = "block";
      box.innerHTML = `
        <div class="v3-recovery-banner">
          <div>
            <strong style="font-size:14px;" data-i18n-skip="1">Active Booking: ${esc(active.booking_code)} · ${esc(active.status)}</strong>
            <div style="font-size:12.5px;color:#CBD5E1;" data-i18n-skip="1">${esc(active.issue_category || "")} · Total ${bdt(active.approved_total)}</div>
          </div>
          <button type="button" class="btn btn-primary btn-sm" id="v3ResumeActiveBtn">Track &amp; Manage Job</button>
        </div>
      `;
      $("v3ResumeActiveBtn").onclick = () => {
        state.trackedBooking = active;
        setActiveNav("track");
        render();
      };
    } else if (!active && ref && ref.booking_code && state.view !== "track") {
      box.style.display = "block";
      box.innerHTML = `
        <div class="v3-recovery-banner">
          <div>
            <strong style="font-size:14px;" data-i18n-skip="1">Recent Guest Booking: ${esc(ref.booking_code)}</strong>
            <div style="font-size:12.5px;color:#CBD5E1;">Saved on this browser for quick status check &amp; OTP recovery</div>
          </div>
          <button type="button" class="btn btn-primary btn-sm" id="v3ResumeSavedBtn">Open Booking</button>
        </div>
      `;
      $("v3ResumeSavedBtn").onclick = () => loadTrackBooking(ref.booking_code, ref.tracking_secret, true);
    } else {
      box.style.display = "none";
    }
  }

  function getHeroFinderServices() {
    const q = (state.heroFinderQuery || "").trim().toLowerCase();
    const list = (state.catalog?.services || []).filter((s) => {
      if (s.vehicle !== state.heroFinderVehicle) return false;
      if (!q) return true;
      return String(s.title || "").toLowerCase().includes(q)
        || String(s.description || "").toLowerCase().includes(q);
    });
    return list.slice(0, 4);
  }

  function renderHeroFinderChips() {
    const items = getHeroFinderServices();
    const isSos = state.heroTicketMode === "roadside";
    const pickedId = state.heroFinderProblemId;
    const unkActive = !!state.heroFinderUnknown;
    return `
      ${items.map((s) => {
        const active = !unkActive && String(pickedId) === String(s.id);
        return `
          <button type="button" class="mech-finder-chip ${active ? (isSos ? "active-sos" : "active") : ""}" data-hero-prob="${esc(s.id)}">
            <span>${esc(s.title)}</span>
          </button>
        `;
      }).join("")}
      <button type="button" class="mech-finder-chip mech-finder-chip-unk ${unkActive ? (isSos ? "active-sos" : "active") : ""}" id="v3HeroUnknownBtn">
        ${icon("help-circle", 13)} <span>Not sure what's wrong</span>
      </button>
      ${items.length === 0 && state.heroFinderQuery.trim()
        ? `<div class="mech-finder-empty">No matching catalog issue — pick inspection or browse all</div>`
        : ""}
    `;
  }

  function renderHeroFinderFooterStatus() {
    const picked = (state.catalog?.services || []).find((s) => String(s.id) === String(state.heroFinderProblemId));
    if (state.heroFinderUnknown) {
      return `
        <div class="mech-ticket-price-lbl">Selected option</div>
        <div class="mech-finder-summary">Workshop inspection first</div>
      `;
    }
    if (picked) {
      return `
        <div class="mech-ticket-price-lbl">Selected issue</div>
        <div class="mech-finder-summary">${esc(picked.title)}</div>
      `;
    }
    return `
      <div class="mech-ticket-price-lbl">Open workshop search</div>
      <div class="mech-finder-summary">Open 8 AM – 11 PM daily</div>
    `;
  }

  function renderHomeLiveGarages() {
    const all = state.homeWorkshops || [];
    const f = state.homeGarageFilter || "all";
    const filtered = all.filter((sh) => {
      if (f === "sos") return !!sh.supports_sos;
      if (f === "home") return !!sh.supports_home;
      if (f === "bay") return !!sh.supports_in_workshop;
      if (f === "car") return !!sh.supports_car;
      if (f === "bike") return !!sh.supports_bike;
      return true;
    }).slice(0, 6);

    const pills = [
      { id: "all", label: "All garages" },
      { id: "sos", label: "SOS rescue", sos: true },
      { id: "home", label: "In-home visit" },
      { id: "bay", label: "Workshop bay" },
      { id: "car", label: "Car" },
      { id: "bike", label: "Motorcycle" },
    ];

    return `
      <section class="v3-live-garages" id="v3HomeGaragesSection">
        <div class="v3-section-head">
          <h3 style="margin:0;font-size:17px;font-weight:500;">Verified workshops</h3>
          <span class="v3-tag mono">${all.length} registered</span>
        </div>
        <div class="v3-filter-pills" role="tablist" aria-label="Filter verified workshops">
          ${pills.map((p) => `
            <button type="button" class="v3-filter-pill ${f === p.id ? (p.sos ? "active-sos" : "active") : ""}" data-home-gfilter="${p.id}">
              <span>${p.label}</span>
            </button>
          `).join("")}
        </div>
        ${filtered.length === 0 ? `
          <div class="v3-track-panel" style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div>
              <strong style="font-size:14px;font-weight:500;">${all.length === 0 ? "Partner garages appear here as workshops complete verification" : "No verified workshops match this filter"}</strong>
              <p style="margin:4px 0 0;font-size:13px;color:#4B5660;">${all.length === 0 ? "Own a car or motorcycle garage? List your workshop at zero cost to receive direct customer bookings." : "Switch filter above or browse all open garages in the booking flow."}</p>
            </div>
            ${all.length === 0
              ? `<button type="button" class="btn btn-secondary btn-sm" data-open-partner-apply="1">List your workshop</button>`
              : `<button type="button" class="btn btn-secondary btn-sm" data-home-gfilter="all">Show all garages</button>`}
          </div>
        ` : `
          <div class="v3-garage-grid">
            ${filtered.map((sh) => {
              const coverStyle = sh.cover_path ? `background-image:url('${esc(sh.cover_path)}');` : "";
              const logoUrl = sh.logo_path || "/logo.jpg";
              const isFav = state.favoriteShopIds.includes(Number(sh.id));
              return `
                <article class="v3-garage-card">
                  <div>
                    <div class="v3-garage-banner" style="${coverStyle}">
                      <img src="${esc(logoUrl)}" alt="${esc(sh.shop_name)}" class="v3-garage-avatar" />
                      <div style="display:flex;align-items:center;gap:6px;">
                        <span class="v3-tag ${sh.is_open_now ? "v3-tag-green" : ""}" style="background:#ffffff;color:#232b32;">
                          ${sh.is_open_now ? "Open now" : "Listed"}
                        </span>
                        <button type="button" class="v3-garage-fav-btn ${isFav ? "saved" : ""}" data-fav-shop="${sh.id}" aria-label="Save workshop">
                          ${icon("heart", 14)}
                        </button>
                      </div>
                    </div>
                    <div class="v3-garage-body">
                      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                        <h4 style="margin:0;font-size:15.5px;font-weight:500;color:#232b32;" data-i18n-skip="1">${esc(sh.shop_name)}</h4>
                        <span class="v3-tag mono" style="display:inline-flex;align-items:center;gap:4px;">
                          ${sh.review_count > 0 ? `${icon("star", 12)} <span data-i18n-skip="1">${sh.avg_rating} (${sh.review_count})</span>` : `<span>New</span>`}
                        </span>
                      </div>
                      <div style="font-size:12.5px;color:#536B82;display:flex;align-items:center;gap:5px;">
                        ${icon("map-pin", 13)} <span>${esc(sh.zone_label || sh.zone)}</span>
                      </div>
                      <div class="v3-garage-modes">
                        ${sh.supports_sos ? `<span class="v3-garage-mode-dot sos">SOS</span>` : ""}
                        ${sh.supports_home ? `<span class="v3-garage-mode-dot">In-Home</span>` : ""}
                        ${sh.supports_in_workshop ? `<span class="v3-garage-mode-dot">Bay</span>` : ""}
                        ${sh.supports_car ? `<span class="v3-garage-mode-dot">Car</span>` : ""}
                        ${sh.supports_bike ? `<span class="v3-garage-mode-dot">Motorcycle</span>` : ""}
                      </div>
                    </div>
                  </div>
                  <div class="v3-garage-foot">
                    <span class="mono" style="font-size:12.5px;color:#4b5660;">Bay check ${bdt(sh.est_inspection_price)}</span>
                    <div style="display:flex;gap:6px;">
                      <button type="button" class="btn btn-secondary btn-xs" data-view-shop="${sh.id}">Details</button>
                      <button type="button" class="btn btn-primary btn-xs" data-home-book-shop="${sh.id}">Book</button>
                    </div>
                  </div>
                </article>
              `;
            }).join("")}
          </div>
        `}
      </section>
    `;
  }

  function renderHomeProtectionExplorer() {
    const idx = Number(state.homeStageIdx || 0);
    const stages = [
      {
        num: "01",
        name: "Pick your workshop",
        heading: "You choose the garage — never a blind mechanic dispatch",
        desc: "Compare verified car and motorcycle workshops by service mode, distance, genuine completed-job ratings, and inspection fees before sending a request.",
        aside: `<div class="v3-spec-card" style="margin:0;"><div style="font-size:12px;color:#536B82;margin-bottom:4px;">Direct selection</div><div style="font-size:14px;font-weight:500;color:#232B32;">SOS · In-Home · Workshop Bay</div><div style="font-size:12.5px;color:#4B5660;margin-top:4px;">Switch to another garage in 1 tap if a shop is busy</div></div>`,
      },
      {
        num: "02",
        name: "Inspection & photos",
        heading: "Structured diagnosis & handover evidence before repair",
        desc: "For unknown symptoms or bay drop-offs, the workshop logs odometer, fuel level, before-work photos, and root-cause findings into your booking timeline.",
        aside: `<div class="v3-spec-card" style="margin:0;"><div style="font-size:12px;color:#536B82;margin-bottom:4px;">Recorded in work history</div><div style="font-size:14px;font-weight:500;color:#232B32;">Before &amp; after photo archive</div><div style="font-size:12.5px;color:#4B5660;margin-top:4px;">Protected media visible only to you and your chosen shop</div></div>`,
      },
      {
        num: "03",
        name: "Written quote consent",
        heading: "No extra parts or labour start without your approval",
        desc: "Every revised estimate creates an immutable version showing previous vs proposed line items. Approve or decline right from your phone.",
        aside: window.MECH_UI?.quoteDiffHtml ? window.MECH_UI.quoteDiffHtml(400, 1250, 2, bdt) : "",
      },
      {
        num: "04",
        name: "4-digit OTP closure",
        heading: "The job closes only when you hand over your 4-digit OTP",
        desc: "Your secret completion code stays on your tracking screen. The workshop cannot mark the repair finished until you inspect the vehicle and share the code.",
        aside: window.MECH_UI?.otpKeycapsHtml ? window.MECH_UI.otpKeycapsHtml("4829", "Sample completion keycaps") : "",
      },
    ];
    const cur = stages[idx] || stages[0];
    return `
      <section class="v3-stage-explorer" id="v3StageExplorer">
        <div class="v3-section-head" style="margin-bottom:12px;">
          <h3 style="margin:0;font-size:17px;font-weight:500;">How MECH protects every repair</h3>
          <span class="v3-tag v3-tag-green">${icon("shield-check", 13)} Approval-first billing</span>
        </div>
        <div class="v3-stage-tabs" role="tablist" aria-label="Repair protection stages">
          ${stages.map((st, i) => `
            <button type="button" class="v3-stage-tab ${i === idx ? "active" : ""}" data-stage-tab="${i}">
              <span class="v3-stage-num">${st.num}</span>
              <span class="v3-stage-name">${st.name}</span>
            </button>
          `).join("")}
        </div>
        <div class="v3-stage-panel">
          <div>
            <h4 style="margin:0 0 6px;font-size:16px;font-weight:500;color:#232B32;">${cur.heading}</h4>
            <p style="margin:0;font-size:13.5px;line-height:1.55;color:#4B5660;">${cur.desc}</p>
          </div>
          <div>${cur.aside}</div>
        </div>
      </section>
    `;
  }

  function renderHeroTicket(mode) {
    const modeMeta = {
      roadside: { tag: "SOS rescue", cls: "sos", ctaLabel: "Find SOS garages" },
      home: { tag: "In-home visit", cls: "home", ctaLabel: "Find workshops" },
      in_workshop: { tag: "Workshop bay", cls: "", ctaLabel: "Browse garages" },
    };
    const meta = modeMeta[mode] || modeMeta.home;
    const veh = state.heroFinderVehicle || "car";
    const zone = state.heroFinderZone || "all";
    const areaOpts = state.availableAreas && state.availableAreas.length
      ? state.availableAreas
      : [];
    return `
      <div class="mech-ticket-wrap">
        <div class="mech-ticket" id="v3HeroTicket">
          <div class="mech-ticket-tabs" role="tablist" aria-label="Service category">
            <button type="button" class="mech-ticket-tab ${mode === "roadside" ? "active" : ""}" data-ticket-mode="roadside">SOS</button>
            <button type="button" class="mech-ticket-tab ${mode === "home" ? "active" : ""}" data-ticket-mode="home">In-Home</button>
            <button type="button" class="mech-ticket-tab ${mode === "in_workshop" ? "active" : ""}" data-ticket-mode="in_workshop">In-Workshop</button>
          </div>
          <div class="mech-ticket-body">
            <div class="mech-ticket-head">
              <span class="mech-finder-title">Quick workshop finder</span>
              <span class="mech-ticket-mode-tag ${meta.cls}">${meta.tag}</span>
            </div>

            <div class="mech-finder-row">
              <div class="mech-finder-veh" role="group" aria-label="Vehicle type">
                <button type="button" class="mech-veh-btn ${veh === "car" ? "active" : ""}" data-hero-veh="car">
                  ${icon("car", 14)} <span>Car</span>
                </button>
                <button type="button" class="mech-veh-btn ${veh === "bike" ? "active" : ""}" data-hero-veh="bike">
                  ${icon("bike", 14)} <span>Motorcycle</span>
                </button>
              </div>
              <select id="v3HeroZoneSel" class="mech-finder-select" aria-label="Service area">
                <option value="all" ${zone === "all" ? "selected" : ""}>All areas</option>
                ${areaOpts.map((a) => `<option value="${esc(a)}" ${zone === a ? "selected" : ""}>${esc(a)}</option>`).join("")}
              </select>
            </div>

            <div class="mech-finder-search">
              ${icon("search", 15)}
              <input id="v3HeroProbSearch" type="search" placeholder="Search issue (brake, wiring, AC)" value="${esc(state.heroFinderQuery || "")}" autocomplete="off" />
            </div>

            <div class="mech-finder-chips" id="v3HeroChipsSlot">
              ${renderHeroFinderChips()}
            </div>
          </div>
          <div class="mech-ticket-perf">
            <div id="v3HeroFooterStatus">
              ${renderHeroFinderFooterStatus()}
            </div>
            <button type="button" class="btn ${mode === "roadside" ? "btn-sos-solid" : "btn-primary"} btn-sm" id="v3HeroFindBtn">
              ${meta.ctaLabel}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  function renderHome() {
    const u = state.me?.user || {};
    const vCount = (state.me?.vehicles || []).length;
    const ads = state.ads || [];
    const revSummary = state.reviewsData || {};
    const revList = revSummary.reviews || [];
    const tMode = state.heroTicketMode || "home";

    return `
      <section class="v3-scene-hero">
        <img src="/hero-bay.webp" alt="Dhaka automotive repair lift bay with sedan, motorcycle, and tool chest" class="v3-scene-bg" width="1344" height="756" fetchpriority="high" />
        <div class="v3-scene-mask" aria-hidden="true"></div>
        <div class="v3-scene-copy">
          <div class="v3-scene-meta">
            <span class="v3-scene-dot"></span>
            <span>8:00 AM – 11:00 PM · Verified local garages</span>
          </div>
          <h1 class="v3-hero-title">Choose your workshop directly</h1>
          <p class="v3-hero-sub">
            ${state.me?.authenticated
              ? `<span data-i18n-skip="1">${esc(u.name || state.me.username)}</span> · ${vCount} saved vehicle(s) ready for booking.`
              : `No account needed for SOS rescue or quick booking. Compare verified car and motorcycle workshops within 20 km by rating, distance, and upfront price.`}
          </p>
          <div class="v3-scene-actions">
            <button type="button" class="btn btn-primary" data-start-mode="home">Book a workshop</button>
            <button type="button" class="btn btn-sos-solid" data-start-mode="roadside">${icon("zap", 16)} SOS breakdown help</button>
          </div>
        </div>
        <div class="v3-scene-stage" id="v3HeroTicketSlot">
          ${renderHeroTicket(tMode)}
        </div>
      </section>

      <section class="v3-mode-grid">
        <button type="button" class="v3-mode-card v3-mode-sos" data-start-mode="roadside">
          <div>
            <span class="v3-mode-badge v3-badge-sos">${icon("zap", 14)}<span>Instant SOS</span></span>
            <h2 class="v3-mode-title">SOS Emergency Rescue</h2>
            <p class="v3-mode-desc">Stranded on the road? Share GPS, select an open nearby workshop within 20 km, and request urgent dispatch</p>
          </div>
          <div class="v3-mode-cta" style="color:#B91C1C;">
            <span>Get roadside help</span>
            ${icon("chevron-right", 16)}
          </div>
        </button>

        <button type="button" class="v3-mode-card v3-mode-home" data-start-mode="home">
          <div>
            <span class="v3-mode-badge v3-badge-home">${icon("home", 14)}<span>Doorstep visit</span></span>
            <h2 class="v3-mode-title">In-Home / Parking Service</h2>
            <p class="v3-mode-desc">Mechanic visits your home, apartment basement, or office parking at your chosen Dhaka slot</p>
          </div>
          <div class="v3-mode-cta" style="color:#B84218;">
            <span>Choose home workshop</span>
            ${icon("chevron-right", 16)}
          </div>
        </button>

        <button type="button" class="v3-mode-card v3-mode-shop" data-start-mode="in_workshop">
          <div>
            <span class="v3-mode-badge v3-badge-shop">${icon("wrench", 14)}<span>Free bay visit (৳0)</span></span>
            <h2 class="v3-mode-title">In-Workshop Bay Booking</h2>
            <p class="v3-mode-desc">Drive straight to your chosen Dhaka workshop bay with an itemized quote and reserved slot</p>
          </div>
          <div class="v3-mode-cta" style="color:#232B32;">
            <span>Reserve workshop bay</span>
            ${icon("chevron-right", 16)}
          </div>
        </button>
      </section>

      ${renderHomeLiveGarages()}

      <section class="v3-grid-2">
        <div class="v3-track-panel">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:12px;">
            <h3 style="margin:0;font-size:16px;">Track live order</h3>
            <span class="v3-tag">${icon("lock", 12)} 4-digit OTP protected</span>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="v3HomeTrackCode" type="text" placeholder="Booking code (e.g. MECH-1001)" value="${esc(state.trackSearchInput)}" style="flex:1;min-width:180px;" />
            <button type="button" class="btn btn-primary btn-sm" id="v3HomeTrackBtn">Track</button>
          </div>
          <div style="margin-top:12px;padding-top:12px;border-top:1px solid rgba(35,43,50,0.08);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <span style="font-size:13px;color:#4B5660;">Book over WhatsApp with synced history</span>
            <button type="button" class="btn btn-secondary btn-xs" id="v3OpenWaBookBtn">Book via WhatsApp</button>
          </div>
        </div>

        <div class="v3-track-panel">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
            <h3 style="margin:0;font-size:16px;">Own a Dhaka garage</h3>
            <span class="v3-tag v3-tag-green">Zero listing fee</span>
          </div>
          <p style="margin:0 0 12px;font-size:13.5px;color:#4B5660;">Receive direct car and motorcycle service bookings from verified customers in your area.</p>
          <button type="button" class="btn btn-secondary btn-sm" id="v3HomePartnerBtn">Apply as partner workshop</button>
        </div>
      </section>

      ${ads.length > 0 ? `
        <section>
          <div class="v3-section-head">
            <h3 style="margin:0;font-size:17px;">Featured offers &amp; partner updates</h3>
            <span class="v3-tag">Verified announcements</span>
          </div>
          <div class="v3-ad-grid">
            ${ads.map((ad) => {
              const adText = `${ad.title || ""} ${ad.cta_text || ""}`.toLowerCase();
              const adVeh = (adText.includes("bike") || adText.includes("motorcycle"))
                ? "bike"
                : (adText.includes("car") ? "car" : "");
              return `
              <article class="v3-ad-card">
                <div>
                  ${ad.badge || ad.badge_text ? `<span class="v3-tag v3-tag-amber" style="margin-bottom:8px;">${esc(ad.badge || ad.badge_text)}</span>` : ""}
                  <strong style="display:block;font-size:15px;font-weight:500;margin-bottom:4px;">${esc(ad.title)}</strong>
                  <p style="margin:0;font-size:13.5px;color:#4B5660;">${esc(ad.subtitle || ad.description || "")}</p>
                </div>
                <button type="button" class="btn btn-secondary btn-xs" style="width:fit-content;" data-start-mode="home" data-start-veh="${adVeh}">${esc(ad.cta_text || "Book Service")}</button>
              </article>
            `;
            }).join("")}
          </div>
        </section>
      ` : ""}

      ${renderHomeProtectionExplorer()}

      ${revList.length > 0 ? `
        <section>
          <div class="v3-section-head">
            <h3 style="margin:0;font-size:17px;">Verified customer reviews (${revSummary.total_reviews || revList.length})</h3>
            <span class="v3-tag v3-tag-green mono">${revSummary.average_rating || 0} avg</span>
          </div>
          <div class="v3-grid-2">
            ${revList.slice(0, 4).map((rv) => `
              <div class="v3-spec-card" style="margin:0;" data-i18n-skip="1">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong>${esc(rv.customer_name || "Customer")}</strong>
                  <span class="v3-tag v3-tag-amber mono">${rv.rating_score} / 5</span>
                </div>
                <div style="font-size:12px;color:#4B5660;margin:4px 0 8px;">${esc(rv.shop_name || "Partner Workshop")} · ${esc(rv.issue_category || "")}</div>
                <div style="font-size:13.5px;">${esc(rv.rating_comment || "Verified completed repair")}</div>
              </div>
            `).join("")}
          </div>
        </section>
      ` : ""}
    `;
  }

  function getWizardServices() {
    const w = state.wizard;
    const qTerm = (w.problem_search || "").trim().toLowerCase();
    return (state.catalog?.services || []).filter((s) => {
      if (s.vehicle !== w.vehicle_type) return false;
      if (!qTerm) return true;
      return String(s.title || "").toLowerCase().includes(qTerm) || String(s.description || "").toLowerCase().includes(qTerm);
    });
  }

  function renderWizardStep1Chips() {
    const w = state.wizard;
    const services = getWizardServices();
    if (services.length === 0) {
      return `<div style="font-size:13px;color:#536B82;">No catalog issues match that filter — clear search or select unknown diagnosis above.</div>`;
    }
    return services.map((s) => {
      const picked = w.selected_issues.includes(s.id);
      return `
        <button type="button" class="v3-chip ${picked ? "selected" : ""}" data-toggle-issue="${esc(s.id)}">
          <span>${esc(s.title)}</span>
          <span class="v3-chip-price" data-i18n-skip="1">${bdt(s.price)}</span>
        </button>
      `;
    }).join("");
  }

  function getWizardFilteredShops() {
    const w = state.wizard;
    const sq = (w.shop_query || "").trim().toLowerCase();
    let filteredShops = [...w.workshops];
    if (sq) {
      filteredShops = filteredShops.filter((sh) =>
        String(sh.shop_name || "").toLowerCase().includes(sq) ||
        String(sh.address || "").toLowerCase().includes(sq) ||
        String(sh.zone_label || "").toLowerCase().includes(sq)
      );
    }
    if (w.favorites_only) {
      filteredShops = filteredShops.filter((sh) => state.favoriteShopIds.includes(Number(sh.id)));
    }
    return filteredShops;
  }

  function renderWizardStep3ShopList() {
    const w = state.wizard;
    const filteredShops = getWizardFilteredShops();
    if (w.workshops_loading) {
      return `<div class="v3-skel-grid"><div class="v3-skel v3-skel-card"></div><div class="v3-skel v3-skel-card"></div></div>`;
    }
    if (filteredShops.length === 0) {
      return `
        <div class="v3-track-panel" style="text-align:center;padding:28px 18px;">
          <h3 style="margin:0 0 6px;">No open workshops found matching your filters</h3>
          <p style="margin:0 0 14px;font-size:13.5px;color:#536B82;">
            ${w.outside_radius_count > 0
              ? `${w.outside_radius_count} matching workshop(s) exist outside your ${w.radius_km} km radius in other Dhaka corridors.`
              : `Workshops matching this exact filter may currently be busy or offline.`}
          </p>
          <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap;">
            ${w.favorites_only ? `<button type="button" class="btn btn-secondary btn-sm" id="v3ClearFavFilterBtn">Show All Workshops</button>` : ""}
            ${w.radius_km > 0 ? `<button type="button" class="btn btn-primary btn-sm" id="v3ExpandEmptyBtn">Expand to All Dhaka Workshops</button>` : ""}
          </div>
        </div>
      `;
    }
    return `
      <div class="v3-shop-grid">
        ${filteredShops.map((sh) => {
          const coverStyle = sh.cover_path ? `background-image:url('${esc(sh.cover_path)}');` : "";
          const logoUrl = sh.logo_path || "/logo.jpg";
          const distLbl = sh.approx_distance_km != null ? `${sh.approx_distance_km} km away` : esc(sh.zone_label);
          const priceLbl = sh.matched_problem_price != null
            ? `Custom issue price: ${bdt(sh.matched_problem_price)}`
            : (w.service_mode === "in_workshop" ? `Inspection from ${bdt(sh.est_inspection_price)}` : `Visit fee est. ${bdt(sh.est_mode_price)}`);
          const isFav = state.favoriteShopIds.includes(Number(sh.id));
          return `
            <article class="v3-shop-card">
              <div class="v3-shop-cover" style="${coverStyle}">
                <img src="${esc(logoUrl)}" alt="${esc(sh.shop_name)}" class="v3-shop-logo" />
                <button type="button" class="btn btn-xs btn-secondary" data-fav-shop="${sh.id}" style="position:absolute;top:10px;left:10px;" aria-label="Save workshop">
                  ${icon("heart", 13)} <span>${isFav ? "Saved" : "Save"}</span>
                </button>
                <span class="v3-tag v3-tag-green" style="position:absolute;top:10px;right:10px;">
                  ${sh.verification_status === "VERIFIED" ? "Verified Partner" : "Listed Garage"}
                </span>
              </div>
              <div class="v3-shop-body">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                  <h3 style="margin:0;font-size:16px;" data-i18n-skip="1">${esc(sh.shop_name)}</h3>
                  <span class="v3-tag mono" data-i18n-skip="1" style="display:inline-flex;align-items:center;gap:4px;">${sh.review_count > 0 ? `${icon("star", 12)} ${sh.avg_rating} (${sh.review_count})` : "New workshop"}</span>
                </div>
                <div style="font-size:12.5px;color:#536B82;" data-i18n-skip="1">
                  ${icon("map-pin", 13)} ${distLbl} · ${esc(sh.zone_label)} · ETA ~${sh.avg_eta_mins} mins
                </div>
                <div style="font-size:13px;font-weight:600;color:#B84218;">${priceLbl}</div>
                <div class="v3-spec-badges" data-i18n-skip="1">
                  ${(sh.capabilities || []).slice(0, 4).map((c) => `<span class="v3-tag">${esc(c.replace(/_/g, " "))}</span>`).join("")}
                </div>
              </div>
              <div class="v3-shop-foot">
                <button type="button" class="btn btn-secondary btn-sm" style="flex:1;" data-view-shop="${sh.id}">Details &amp; Reviews</button>
                <button type="button" class="btn btn-primary btn-sm" style="flex:1;" data-choose-shop="${sh.id}">Choose Workshop</button>
              </div>
            </article>
          `;
        }).join("")}
      </div>
    `;
  }

  function renderWizard() {
    const w = state.wizard;
    const modeTitleMap = {
      roadside: "SOS Emergency Rescue",
      home: "In-Home Parking Service",
      in_workshop: "In-Workshop Bay Service",
    };
    const steps = [
      { num: 1, title: "1. Vehicle & Issue" },
      { num: 2, title: "2. GPS Location" },
      { num: 3, title: "3. Open Workshops" },
      { num: 4, title: "4. Confirm Order" },
    ];
    const vehicles = state.me?.vehicles || [];

    let stepBody = "";
    if (w.step === 1) {
      stepBody = `
        ${!state.me?.authenticated ? `
          <div class="v3-spec-card" style="margin-bottom:16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:#FFF7F4;border-color:#F5C7B3;">
            <div style="min-width:220px;flex:1;">
              <strong style="font-size:14px;color:#232B32;">Have an account? Sign in to use saved vehicles &amp; save history</strong>
              <div style="font-size:12.5px;color:#536B82;margin-top:2px;">Or continue booking directly below — no account needed for SOS rescue or quick guest booking.</div>
            </div>
            <a href="/login?next=%2F%3Fview%3Dwizard" class="btn btn-primary btn-xs">Sign in / Gmail</a>
          </div>
        ` : ""}
        ${vehicles.length > 0 ? `
          <div style="margin-bottom:16px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
              <strong>Select from My Vehicles</strong>
              <button type="button" class="btn btn-secondary btn-xs ${w.using_another_vehicle ? "active" : ""}" id="v3UseAnotherVehBtn">
                ${w.using_another_vehicle ? "Using Other Vehicle (Active)" : "+ Book for Another Vehicle"}
              </button>
            </div>
            <div class="v3-grid-2">
              ${vehicles.map((v) => {
                const isSel = !w.using_another_vehicle && Number(w.vehicle_profile_id) === Number(v.id);
                return `
                  <button type="button" class="v3-veh-card ${isSel ? "selected" : ""}" data-pick-veh="${v.id}">
                    ${v.photo_path
                      ? `<img src="${esc(v.photo_path)}" alt="${esc(v.brand_model)}" class="v3-veh-thumb" />`
                      : `<div class="v3-veh-thumb">${icon(v.vehicle_type === "car" ? "car" : "bike", 24)}</div>`}
                    <div style="min-width:0;flex:1;">
                      <div style="font-weight:600;font-size:14px;" data-i18n-skip="1">${esc(v.brand_model)}</div>
                      <div style="font-size:12px;color:#536B82;" data-i18n-skip="1">${v.vehicle_type.toUpperCase()} ${v.plate_number ? "· " + esc(v.plate_number) : ""} ${v.year ? "· " + esc(v.year) : ""}</div>
                      ${v.engine_cc || v.fuel_type ? `<div style="font-size:11.5px;color:#B84218;" data-i18n-skip="1">${esc(v.engine_cc || "")} ${esc(v.fuel_type || "")} ${esc(v.transmission || "")}</div>` : ""}
                    </div>
                  </button>
                `;
              }).join("")}
            </div>
          </div>
        ` : ""}

        <div class="form-grid-2" style="margin-bottom:14px;">
          <div class="field">
            <label>Vehicle Type (Filters Matching Workshops)</label>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <button type="button" class="btn ${w.vehicle_type === "car" ? "btn-primary" : "btn-secondary"} btn-sm" data-set-vtype="car">
                ${icon("car", 15)} Car / SUV
              </button>
              <button type="button" class="btn ${w.vehicle_type === "bike" ? "btn-primary" : "btn-secondary"} btn-sm" data-set-vtype="bike">
                ${icon("bike", 15)} Motorcycle
              </button>
            </div>
          </div>

          <div class="field" style="position:relative;">
            <label for="v3WizModel">Vehicle Model (e.g. Tata Nexon XZ, Toyota Premio, FZ-S)</label>
            <input id="v3WizModel" type="text" placeholder="Type brand/model to auto-load specs..." value="${esc(w.vehicle_model)}" autocomplete="off" />
            <div id="v3WizSpecDropdown" class="v3-spec-dropdown" style="display:none;position:absolute;left:0;right:0;top:100%;z-index:20;background:#fff;border:1px solid #CBD5E1;border-radius:10px;box-shadow:0 8px 20px rgba(0,0,0,0.12);max-height:190px;overflow-y:auto;"></div>
          </div>
        </div>

        ${w.matched_spec ? `
          <div class="v3-spec-card" style="margin-bottom:14px;">
            <strong style="font-size:13px;" data-i18n-skip="1">Auto-Loaded Specs: ${esc(w.matched_spec.display_name || w.matched_spec.model)}</strong>
            <div class="v3-spec-badges" data-i18n-skip="1">
              <span class="v3-tag">${esc(w.matched_spec.engine_cc)}</span>
              <span class="v3-tag">${esc(w.matched_spec.fuel_type)}</span>
              <span class="v3-tag">${esc(w.matched_spec.transmission)}</span>
              ${(w.matched_spec.features || []).slice(0, 4).map((f) => `<span class="v3-tag v3-tag-green">${esc(f)}</span>`).join("")}
            </div>
          </div>
        ` : ""}

        <div style="margin-bottom:14px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
            <label style="font-weight:600;font-size:13.5px;">Select Problem(s) — Optional &amp; Multi-Select (Zero Preselected)</label>
            <button type="button" class="btn btn-xs ${w.unknown_diagnosis ? "btn-primary" : "btn-secondary"}" id="v3ToggleUnknownBtn">
              ${w.unknown_diagnosis ? "Selected: I don't know what's wrong" : "I don't know what's wrong"}
            </button>
          </div>
          ${w.unknown_diagnosis ? `
            <div class="v3-spec-card">
              <strong>Preliminary Diagnosis &amp; Inspection</strong>
              <p style="margin:4px 0 0;font-size:13px;color:#536B82;">Mechanic will inspect your vehicle, report root cause &amp; photos, and get your approval before repair billing starts.</p>
            </div>
          ` : `
            <div style="margin-bottom:10px;">
              <input id="v3ProblemSearch" type="search" placeholder="Search problems (e.g. wiring, brake, battery, AC, flat tyre)..." value="${esc(w.problem_search)}" style="width:100%;" />
            </div>
            <div class="v3-chip-grid" id="v3WizChipsWrap">
              ${renderWizardStep1Chips()}
            </div>
          `}
        </div>

        <div class="form-grid-2" style="margin-bottom:16px;">
          <label style="display:flex;align-items:center;gap:8px;padding:10px 12px;background:#F8F7F4;border:1px solid #E2E5E9;border-radius:10px;cursor:pointer;">
            <input type="checkbox" id="v3PartsSuppliedChk" ${w.parts_supplied_by === "customer" ? "checked" : ""} />
            <span style="font-size:13px;font-weight:500;">I already have my own spare parts (Labour-only work)</span>
          </label>
          <div class="field" style="margin:0;">
            <input id="v3WizNotes" type="text" placeholder="Describe sound, leak, or symptom (optional)..." value="${esc(w.issue_notes)}" />
          </div>
        </div>

        <div class="v3-wiz-summary-bar">
          <div>
            <div style="font-size:11.5px;color:#9CA3AF;">${w.unknown_diagnosis ? "Preliminary inspection selected" : `${w.selected_issues.length} issue(s) selected`}</div>
            <div class="mono" style="font-size:14px;font-weight:500;">
              ${(() => {
                const vf = Number(((state.catalog?.visit_fees || {})[w.service_mode] || {})[w.vehicle_type] || 0);
                const diag = w.unknown_diagnosis ? Number((state.catalog?.diagnosis_config?.[w.vehicle_type]?.[w.service_mode]?.diagnosis_fee) || 0) : 0;
                const lab = (state.catalog?.services || []).filter((s) => w.selected_issues.includes(s.id)).reduce((acc, s) => acc + Number(s.price || 0), 0);
                return `Approx. estimate: ${bdt(vf + diag + lab)}`;
              })()}
            </div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;">
            <button type="button" class="btn btn-secondary btn-sm" id="v3WizCancelBtn">Cancel</button>
            <button type="button" class="btn btn-primary btn-sm" id="v3Step1NextBtn">Next: Location ${icon("chevron-right", 15)}</button>
          </div>
        </div>
      `;
    } else if (w.step === 2) {
      const savedAddrs = state.me?.user?.saved_addresses || [];
      stepBody = `
        <div class="v3-track-panel" style="background:#F8F7F4;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div>
              <strong>Share Live GPS for Accurate 20 km Workshop Radius</strong>
              <div style="font-size:12.5px;color:#536B82;">Works via browser GPS — zero paid Google Maps key needed.</div>
            </div>
            <button type="button" class="btn btn-primary btn-sm" id="v3DetectGpsBtn">
              ${icon("compass", 15)} Turn On GPS / Detect Location
            </button>
          </div>
          ${w.gps_label ? `<div class="v3-tag v3-tag-green" data-i18n-skip="1">${esc(w.gps_label)}</div>` : ""}
          ${savedAddrs.length > 0 ? `
            <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <span style="font-size:12px;color:#536B82;">Saved Addresses:</span>
              ${savedAddrs.map((a, idx) => `
                <button type="button" class="btn btn-secondary btn-xs" data-use-saved-addr="${idx}" data-i18n-skip="1">${esc(a.label || "Saved")}: ${esc(ZONE_COORDS[a.zone]?.label || a.zone)}</button>
              `).join("")}
            </div>
          ` : ""}
        </div>

        <div class="form-grid-2" style="margin-bottom:16px;">
          <div class="field">
            <label for="v3WizZone">Service Area / City</label>
            <input id="v3WizZone" type="text" placeholder="e.g. Mirpur, Uttara, Bashundhara (or leave blank for All)" value="${esc(w.zone && w.zone !== "all" ? (ZONE_COORDS[w.zone]?.label || w.zone) : "")}" />
          </div>
          <div class="field">
            <label for="v3WizAddr">Exact Road / House / Pinpoint Landmark</label>
            <input id="v3WizAddr" type="text" placeholder="e.g. House 14, Road 6, Mirpur 10" value="${esc(w.address_text)}" required />
          </div>
        </div>

        <div style="display:flex;justify-content:space-between;gap:10px;">
          <button type="button" class="btn btn-secondary" id="v3Step2BackBtn">Back</button>
          <button type="button" class="btn btn-primary" id="v3Step2NextBtn">Find Open Workshops (${w.radius_km || "All"} km) ${icon("chevron-right", 15)}</button>
        </div>
      `;
    } else if (w.step === 3) {
      stepBody = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px;">
          <div>
            <strong>${w.radius_km > 0 ? `Open Workshops Within ${w.radius_km} km` : "All Open Dhaka Workshops"}</strong>
            <div style="font-size:12.5px;color:#536B82;">Filtered strictly for: <strong>${w.vehicle_type.toUpperCase()}</strong> · <strong>${esc(modeTitleMap[w.service_mode])}</strong></div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            ${w.radius_km > 0 ? `<button type="button" class="btn btn-secondary btn-xs" id="v3ExpandDhakaBtn">Expand to All Dhaka</button>` : `<button type="button" class="btn btn-secondary btn-xs" id="v3Limit20KmBtn">Strict 20 km Only</button>`}
          </div>
        </div>

        <div class="v3-filter-bar">
          <input id="v3ShopQueryInput" type="search" placeholder="Search workshop name or street..." value="${esc(w.shop_query)}" style="flex:1;min-width:170px;" />
          <select id="v3ShopSortSelect" style="min-width:155px;">
            <option value="nearest" ${w.shop_sort === "nearest" ? "selected" : ""}>Sort: Nearest</option>
            <option value="recommended" ${w.shop_sort === "recommended" ? "selected" : ""}>Sort: Recommended</option>
            <option value="highest_rated" ${w.shop_sort === "highest_rated" ? "selected" : ""}>Sort: Highest Rated</option>
            <option value="most_reviewed" ${w.shop_sort === "most_reviewed" ? "selected" : ""}>Sort: Most Reviewed</option>
            <option value="lowest_price" ${w.shop_sort === "lowest_price" ? "selected" : ""}>Sort: Lowest Est. Price</option>
          </select>
          <button type="button" class="btn btn-xs ${w.favorites_only ? "btn-primary" : "btn-secondary"}" id="v3FavOnlyBtn">
            ${icon("heart", 13)} Saved (${state.favoriteShopIds.length})
          </button>
        </div>

        <div id="v3WizShopsWrap">
          ${renderWizardStep3ShopList()}
        </div>

        <div style="display:flex;justify-content:space-between;gap:10px;margin-top:16px;">
          <button type="button" class="btn btn-secondary" id="v3Step3BackBtn">Back to Location</button>
        </div>
      `;
    } else {
      const sh = w.selected_shop || {};
      const visitFees = state.catalog?.visit_fees || {};
      const baseVisit = Number((visitFees[w.service_mode] || {})[w.vehicle_type] || 0);
      const selectedSvcRows = (state.catalog?.services || []).filter((s) => w.selected_issues.includes(s.id));
      let laborEst = 0;
      selectedSvcRows.forEach((s) => {
        if (sh.allow_custom_pricing && sh.problem_prices && sh.problem_prices[s.id] != null) {
          laborEst += Number(sh.problem_prices[s.id]);
        } else {
          laborEst += Number(s.price || 0);
        }
      });
      const diagEst = w.unknown_diagnosis ? Number((state.catalog?.diagnosis_config?.[w.vehicle_type]?.[w.service_mode]?.diagnosis_fee) || 0) : 0;
      const memStatus = state.me?.membership_status || {};
      const freeVisitsLeft = Number(memStatus.free_visits_remaining || 0);
      const effectiveVisit = freeVisitsLeft > 0 ? 0 : baseVisit;
      const estTotal = effectiveVisit + diagEst + laborEst;

      stepBody = `
        <div class="v3-spec-card" style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div>
              <strong style="font-size:15px;" data-i18n-skip="1">Selected Workshop: ${esc(sh.shop_name || "Open Marketplace")}</strong>
              <div style="font-size:12.5px;color:#536B82;" data-i18n-skip="1">${esc(sh.zone_label || ZONE_COORDS[w.zone]?.label)} · ${esc(modeTitleMap[w.service_mode])} · ${w.vehicle_type.toUpperCase()}</div>
            </div>
            <button type="button" class="btn btn-secondary btn-xs" id="v3ChangeShopBtn">Change Workshop</button>
          </div>
          <div style="margin-top:8px;font-size:13px;">
            Est. Visit: <strong>${bdt(effectiveVisit)}</strong> ${freeVisitsLeft > 0 ? "<span class='v3-tag v3-tag-green'>Membership Free Visit</span>" : ""}
            ${diagEst > 0 ? ` · Inspection: <strong>${bdt(diagEst)}</strong>` : ""}
            ${laborEst > 0 ? ` · Selected Problems: <strong>${bdt(laborEst)}</strong>` : ""}
            · Approximate Total: <strong style="color:#B84218;">${bdt(estTotal)}</strong>
          </div>
          <div style="font-size:11.5px;color:#536B82;margin-top:4px;">Final parts/additional labour require your written confirmation after workshop inspection.</div>
        </div>

        <div class="form-grid-2">
          <div class="field">
            <label for="v3CustName">Your Full Name *</label>
            <input id="v3CustName" type="text" placeholder="Full Name" value="${esc(w.customer_name)}" required />
          </div>
          <div class="field">
            <label for="v3CustPhone">Bangladesh Mobile (013–019) *</label>
            <input id="v3CustPhone" type="tel" placeholder="017XXXXXXXX" value="${esc(w.customer_phone)}" required />
          </div>
          <div class="field">
            <label for="v3CustEmail">Email (optional — for PDF/email receipt)</label>
            <input id="v3CustEmail" type="email" placeholder="you@gmail.com" value="${esc(w.customer_email)}" />
          </div>
          <div class="field">
            <label for="v3CustAddr">Service Street / House Address *</label>
            <input id="v3CustAddr" type="text" placeholder="House, Road, Block (Dhaka)" value="${esc(w.address_text)}" required />
          </div>
          <div class="field" style="grid-column: 1 / -1;">
            <label for="v3PhotoUpload">Optional Photo (Dashboard warning / leak)</label>
            <input id="v3PhotoUpload" type="file" accept="image/*" />
            ${w.photo_data ? `<span style="font-size:11.5px;color:#15803D;">Compressed WebP photo attached</span>` : ""}
          </div>
        </div>

        ${w.service_mode !== "roadside" ? `
          <div class="form-grid-2" style="margin-top:6px;">
            <div class="field">
              <label for="v3SchedDate">Preferred Service Date</label>
              <input id="v3SchedDate" type="date" value="${esc(w.scheduled_date || new Date().toISOString().slice(0, 10))}" />
            </div>
            <div class="field">
              <label for="v3SchedSlot">Preferred Time Window (8 AM – 11 PM)</label>
              <select id="v3SchedSlot">
                ${["Within 45–60 Mins", "Morning (8 AM – 12 PM)", "Afternoon (12 PM – 5 PM)", "Evening (5 PM – 10 PM)"].map((sl) => `<option value="${sl}" ${w.scheduled_slot === sl ? "selected" : ""}>${sl}</option>`).join("")}
              </select>
            </div>
          </div>
        ` : `
          <div class="v3-tag v3-tag-red" style="margin:6px 0 10px;">SOS Priority Dispatch — Immediate Response Window Active</div>
        `}

        <label style="display:flex;align-items:flex-start;gap:10px;margin:12px 0 16px;padding:12px;background:#FFF7F4;border:1px solid #F5C7B3;border-radius:12px;cursor:pointer;">
          <input type="checkbox" id="v3DisclaimerChk" ${w.disclaimer_accepted ? "checked" : ""} style="margin-top:2px;" />
          <span style="font-size:12.5px;line-height:1.45;">
            I chose this independent workshop myself and agree to MECH transparent inspection terms (additional costs require my approval before repair).
          </span>
        </label>

        <div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary" id="v3Step4BackBtn">Back to Workshops</button>
          <button type="button" class="btn btn-primary" id="v3SubmitBookBtn" ${w.submitting ? "disabled" : ""}>
            ${w.submitting ? "Sending Request..." : "Book Mechanic Now"}
          </button>
        </div>
      `;
    }

    return `
      <div class="v3-wizard-box">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
          <h2 style="margin:0;font-size:19px;">${esc(modeTitleMap[w.service_mode])}</h2>
          <button type="button" class="btn btn-secondary btn-xs" id="v3SwitchModeHomeBtn">Change Service Type</button>
        </div>
        <div class="v3-stepper">
          ${steps.map((s) => `<button type="button" class="v3-step-pill ${w.step === s.num ? "active" : (w.step > s.num ? "done" : "")}" data-wiz-jump="${s.num}" ${s.num > w.step ? "disabled" : ""}>${s.title}</button>`).join("")}
        </div>
        ${stepBody}
      </div>
    `;
  }

  function renderTrackView() {
    const b = state.trackedBooking;
    const share = state.sharedSummary;
    if (state.view === "share" && share) {
      return `
        <div class="v3-track-panel">
          <span class="v3-tag v3-tag-green">Live Family Share View (Read-Only)</span>
          <h2 style="margin:10px 0 6px;" data-i18n-skip="1">${esc(share.booking_code)} · ${esc(share.status)}</h2>
          <p style="margin:0 0 12px;color:#536B82;" data-i18n-skip="1">
            Service: ${esc(share.service_mode)} · Vehicle: ${esc(share.vehicle_model || share.vehicle_type)} · Area: ${esc(share.zone_label)}
          </p>
          <div class="v3-spec-card" data-i18n-skip="1">
            <div>Assigned Workshop: <strong>${esc(share.assigned_shop_name || "Awaiting Workshop Acceptance")}</strong> ${share.assigned_mechanic_name ? `(Lead: ${esc(share.assigned_mechanic_name)})` : ""}</div>
            <div>Repair Stage: <strong>${esc(share.repair_status)}</strong> · Approved Bill: <strong>${bdt(share.approved_total)}</strong> · Payment: <strong>${esc(share.payment_status)}</strong></div>
          </div>
          <div style="margin-top:14px;">
            <a href="/" class="btn btn-primary btn-sm">Open Full MECH Marketplace</a>
          </div>
        </div>
      `;
    }

    const searchBox = `
      <div class="v3-track-panel v3-no-print">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
          <strong style="font-size:16px;">Find &amp; Track Live Job</strong>
          ${!state.me?.authenticated ? `<a href="/login?next=%2F%3Fview%3Dtrack" class="btn btn-secondary btn-xs">Sign in to load my bookings</a>` : ""}
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <input id="v3TrackCodeInput" type="text" placeholder="Enter Booking Code (e.g. MECH-1001)" value="${esc(state.trackSearchInput || b?.booking_code || "")}" style="flex:1;min-width:190px;" />
          <button type="button" class="btn btn-primary btn-sm" id="v3TrackSearchBtn">Refresh / Track</button>
        </div>
      </div>
    `;

    if (!b) {
      return `
        ${searchBox}
        <div class="v3-track-panel" style="text-align:center;padding:30px;">
          <h3>No active booking loaded</h3>
          <p style="color:#536B82;">Enter your booking code above${!state.me?.authenticated ? ", sign in to view your account bookings," : ""} or book a mechanic now.</p>
          <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:12px;">
            ${!state.me?.authenticated ? `<a href="/login?next=%2F%3Fview%3Dtrack" class="btn btn-primary btn-sm">Sign in / Gmail</a>` : ""}
            <button type="button" class="btn ${!state.me?.authenticated ? "btn-secondary" : "btn-primary"} btn-sm" data-start-mode="home">Book a Service</button>
            <button type="button" class="btn btn-secondary btn-sm" id="v3EmptyGoHomeBtn">Go to Home</button>
          </div>
        </div>
      `;
    }

    const sh = b.assigned_shop || {};
    const pendingQ = b.pending_quotation;
    const pendingSv = (b.additional_visit_requests || []).find((sv) => sv.status === "PENDING_CUSTOMER");
    const handover = b.vehicle_handover;
    const diags = b.diagnosis_reports || [];
    const statusHist = b.status_history || [];
    const isCompleted = b.status === "COMPLETED" && b.payment_status === "PAID";
    const isClosed = ["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"].includes(b.status);
    const canSwitchShop = b.status === "REJECTED" || (b.status === "SEARCHING_WORKSHOP" && !b.assigned_shop_id) || b.status === "APPOINTMENT_PROPOSED";
    const canCancel = !isClosed && !["REPAIR_IN_PROGRESS", "REPAIR_COMPLETED"].includes(b.repair_status || "");
    const isApptProposed = b.status === "APPOINTMENT_PROPOSED" || b.appointment_status === "PROPOSED";
    const shareUrl = `${window.location.origin}/?share=${encodeURIComponent(b.booking_code)}&secret=${encodeURIComponent(b.tracking_secret || "")}`;
    const qVersions = b.quotation_versions || [];
    const msgs = b.messages || [];

    return `
      ${searchBox}
      <div class="v3-track-panel">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;margin-bottom:12px;">
          <div>
            <span class="v3-tag ${isCompleted ? "v3-tag-green" : "v3-tag-amber"}" data-i18n-skip="1">${esc(b.status)} · ${esc(b.repair_status)}</span>
            <h2 style="margin:6px 0 4px;" data-i18n-skip="1">${esc(b.booking_code)} — ${esc(b.issue_category)}</h2>
            <div style="font-size:13px;color:#536B82;" data-i18n-skip="1">
              ${esc(b.vehicle_model || b.vehicle_type.toUpperCase())} · ${esc(b.zone_label)} · ${sh.shop_name ? `Workshop: ${esc(sh.shop_name)}` : "Waiting for chosen workshop acceptance"}
            </div>
          </div>
          <div class="v3-no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary btn-xs" id="v3CopyShareBtn">Copy Family Share Link</button>
            <button type="button" class="btn btn-secondary btn-xs" id="v3PrintInvBtn">Print Invoice</button>
            ${canSwitchShop ? `<button type="button" class="btn btn-primary btn-xs" id="v3SwitchShopBtn">Switch Workshop</button>` : ""}
            ${canCancel ? `<button type="button" class="btn btn-secondary btn-xs" id="v3CancelBookBtn" style="color:#DC2626;border-color:#FCA5A5;">Cancel Booking</button>` : ""}
          </div>
        </div>

        ${b.rejection_reason ? `
          <div class="v3-spec-card" style="border-color:#FCA5A5;background:#FEF2F2;margin-bottom:14px;">
            <strong style="color:#B91C1C;">Workshop Rejected Request</strong>
            <div style="font-size:13px;margin-top:4px;" data-i18n-skip="1">${esc(b.rejection_reason)}</div>
            <div style="margin-top:8px;"><button type="button" class="btn btn-primary btn-xs" id="v3SwitchShopBannerBtn">Select Another Workshop</button></div>
          </div>
        ` : ""}

        ${isApptProposed ? `
          <div class="v3-spec-card" style="border-color:#F59E0B;background:#FFFBEB;margin-bottom:14px;">
            <strong style="color:#92400E;">Workshop Proposed Alternative Appointment Time</strong>
            <div style="font-size:13px;margin:6px 0;" data-i18n-skip="1">
              Proposed Date: <strong>${esc(b.proposed_date || b.scheduled_date || "Flexible")}</strong> · Slot: <strong>${esc(b.proposed_slot || b.scheduled_slot || "")}</strong>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-primary btn-xs" id="v3AcceptApptBtn">Accept Proposed Time</button>
              <button type="button" class="btn btn-secondary btn-xs" id="v3DeclineApptBtn">Decline &amp; Choose Another Workshop</button>
            </div>
          </div>
        ` : ""}

        ${b.completion_code && !isCompleted && b.status !== "CANCELLED" ? `
          <div class="v3-otp-box" style="margin-bottom:14px;">
            <div>
              <strong style="font-size:13.5px;font-weight:500;">Customer 4-digit completion OTP</strong>
              <div style="font-size:12px;color:#CBD5E1;">Share this code with the workshop only after inspecting your completed vehicle</div>
            </div>
            ${window.MECH_UI?.otpKeycapsHtml ? window.MECH_UI.otpKeycapsHtml(b.completion_code, "Handover code") : `<div class="v3-otp-code" data-i18n-skip="1">${esc(b.completion_code)}</div>`}
          </div>
        ` : ""}

        ${pendingSv ? `
          <div class="v3-spec-card" style="border-color:#DC2626;background:#FEF2F2;margin-bottom:14px;">
            <strong style="color:#B91C1C;">Second Visit &amp; Additional Parts Approval Needed</strong>
            <div style="font-size:13px;margin:6px 0;" data-i18n-skip="1">
              Reason: <strong>${esc(pendingSv.reason_category)}</strong> — ${esc(pendingSv.explanation || "")}
              ${pendingSv.additional_visit_fee ? ` · Extra Visit Fee: <strong>${bdt(pendingSv.additional_visit_fee)}</strong>` : ""}
              ${pendingSv.estimated_parts_cost ? ` · Est. Parts: <strong>${bdt(pendingSv.estimated_parts_cost)}</strong>` : ""}
            </div>
            <label style="display:flex;gap:8px;align-items:center;font-size:12.5px;margin-bottom:10px;">
              <input type="checkbox" id="v3SvConsentChk" checked />
              <span>I understand and consent to the second-visit schedule and revised billing.</span>
            </label>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-primary btn-xs" id="v3SvApproveBtn">Approve Second Visit</button>
              <button type="button" class="btn btn-secondary btn-xs" id="v3SvTowBtn">Request Towing / Workshop Transfer Quote</button>
              <button type="button" class="btn btn-secondary btn-xs" id="v3SvDeclineBtn">Decline Repair (Close Job)</button>
            </div>
          </div>
        ` : ""}

        ${pendingQ ? `
          <div class="v3-spec-card" style="border-color:#B84218;background:#FFF7F4;margin-bottom:14px;">
            <strong style="color:#B84218;" data-i18n-skip="1">Revised Quotation V${pendingQ.version_num} Awaiting Your Approval: ${bdt(pendingQ.new_total)} (Previous: ${bdt(pendingQ.previous_total)})</strong>
            <p style="margin:6px 0;font-size:13px;" data-i18n-skip="1">Reason: ${esc(pendingQ.reason)}</p>
            <ul style="margin:6px 0 10px 18px;font-size:12.5px;" data-i18n-skip="1">
              ${(pendingQ.items || []).map((it) => `<li>${esc(it.description)} (${it.quantity} × ${bdt(it.unit_price)}) = <strong>${bdt(it.amount)}</strong></li>`).join("")}
            </ul>
            <label style="display:flex;gap:8px;align-items:center;font-size:12.5px;margin-bottom:10px;">
              <input type="checkbox" id="v3QuoteConsentChk" checked />
              <span>I review and approve this itemized quotation amount (${bdt(pendingQ.new_total)}).</span>
            </label>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-primary btn-sm" id="v3ApproveQuoteBtn">Approve Revised Bill</button>
              <button type="button" class="btn btn-secondary btn-sm" id="v3RejectQuoteBtn">Reject Extra Charges</button>
            </div>
          </div>
        ` : ""}

        ${handover ? `
          <div class="v3-spec-card" style="margin-bottom:14px;">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
              <strong>In-Workshop Vehicle Handover Record</strong>
              <span class="v3-tag ${handover.customer_acknowledged ? "v3-tag-green" : "v3-tag-amber"}">
                ${handover.customer_acknowledged ? "Acknowledged by Customer" : "Pending Your Acknowledgement"}
              </span>
            </div>
            <div style="font-size:12.5px;margin-top:6px;" data-i18n-skip="1">
              Odometer: <strong>${esc(handover.odometer_km || "N/A")} km</strong> · Fuel: <strong>${esc(handover.fuel_level || "N/A")}</strong> ·
              Condition: ${esc(handover.existing_condition_notes || "Recorded at bay")}
            </div>
            ${!handover.customer_acknowledged ? `
              <div style="margin-top:8px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
                <label style="font-size:12.5px;display:flex;align-items:center;gap:6px;">
                  <input type="checkbox" id="v3TestDriveChk" ${handover.test_drive_authorized ? "checked" : ""} />
                  <span>Authorise test drive if needed</span>
                </label>
                <button type="button" class="btn btn-primary btn-xs" id="v3AckHandoverBtn">Acknowledge Vehicle Condition</button>
              </div>
            ` : ""}
          </div>
        ` : ""}

        ${diags.length > 0 ? `
          <div class="v3-spec-card" style="margin-bottom:14px;">
            <strong>Workshop Inspection &amp; Diagnosis Report (${diags.length})</strong>
            ${diags.map((d) => `
              <div style="margin-top:6px;padding-top:6px;border-top:1px solid #E2E5E9;font-size:12.5px;" data-i18n-skip="1">
                <div><strong>Finding:</strong> ${esc(d.root_cause || d.findings || "Inspected")}</div>
                ${d.recommendation ? `<div><strong>Recommended Action:</strong> ${esc(d.recommendation)}</div>` : ""}
              </div>
            `).join("")}
          </div>
        ` : ""}

        <div class="v3-grid-2" style="margin-bottom:14px;">
          <div class="v3-spec-card">
            <strong style="font-size:13.5px;">Approved Billing Breakdown</strong>
            <div style="margin-top:6px;font-size:13px;line-height:1.6;">
              <div>Visit Fee: <strong>${bdt(b.visit_fee)}</strong></div>
              ${b.diagnosis_fee ? `<div>Diagnosis Fee: <strong>${bdt(b.diagnosis_fee)}</strong></div>` : ""}
              ${b.additional_visit_fee ? `<div>Second-Visit Fee: <strong>${bdt(b.additional_visit_fee)}</strong></div>` : ""}
              <div>Parts: <strong>${bdt(b.parts_cost)}</strong> · Labour: <strong>${bdt(b.labor_cost)}</strong></div>
              ${b.membership_discount ? `<div style="color:#15803D;">Membership Discount: -${bdt(b.membership_discount)}</div>` : ""}
              ${b.voucher_discount ? `<div style="color:#15803D;">Voucher (${esc(b.voucher_code)}): -${bdt(b.voucher_discount)}</div>` : ""}
              <div>Total Payable: <strong style="color:#B84218;font-size:16px;">${bdt(b.approved_total)}</strong> (${esc(b.payment_status)})</div>
            </div>
            ${!isCompleted && b.payment_status === "PAYMENT_PENDING" ? `
              <div class="v3-no-print" style="display:flex;gap:6px;margin-top:8px;">
                <input id="v3VoucherInput" type="text" placeholder="Promo voucher code" style="flex:1;" />
                <button type="button" class="btn btn-secondary btn-xs" id="v3ApplyVoucherBtn">Apply</button>
              </div>
            ` : ""}
            ${qVersions.length > 0 ? `<div style="font-size:11.5px;color:#536B82;margin-top:6px;">Quotation History: ${qVersions.map((q) => `V${q.version_num} (${bdt(q.new_total)})`).join(" → ")}</div>` : ""}
          </div>

          <div class="v3-spec-card">
            <strong style="font-size:13.5px;">Payment &amp; Digital Wallets</strong>
            ${isCompleted ? `
              <div class="v3-tag v3-tag-green" style="margin-top:8px;">Paid &amp; Disbursed (${esc(b.payment_method)})</div>
              <div style="font-size:12px;color:#536B82;margin-top:6px;">Warranty valid until: ${esc(b.warranty_expires_at || `${b.warranty_days} days`)}</div>
            ` : `
              <div style="font-size:12.5px;color:#536B82;margin-top:4px;" data-i18n-skip="1">
                ${sh.bkash_number ? `Workshop bKash: <strong>${esc(sh.bkash_number)}</strong>` : ""}
                ${sh.nagad_number ? ` · Nagad: <strong>${esc(sh.nagad_number)}</strong>` : ""}
                ${!sh.bkash_number && !sh.nagad_number ? "Pay via Cash on completion, bKash, Nagad, or Bank Transfer after OTP verification." : ""}
              </div>
              ${b.repair_status === "REPAIR_COMPLETED" || b.status === "CLOSED_WITHOUT_REPAIR" ? `
                <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">
                  <select id="v3PayMethod" style="flex:1;min-width:120px;">
                    <option value="Cash">Cash</option>
                    <option value="bKash_Manual">bKash</option>
                    <option value="Nagad_Manual">Nagad</option>
                    <option value="Bank_Transfer">Bank Transfer</option>
                  </select>
                  <input id="v3PayTxRef" type="text" placeholder="TxID (if digital)" style="flex:1;min-width:120px;" />
                  <button type="button" class="btn btn-primary btn-xs" id="v3SubmitPayBtn">Submit Payment</button>
                </div>
              ` : `<div style="font-size:12px;color:#536B82;margin-top:8px;">Payment unlocks once repair OTP is verified.</div>`}
            `}
          </div>
        </div>

        ${b.before_photo_path || b.after_photo_path ? `
          <div class="v3-grid-2" style="margin-bottom:14px;">
            ${b.before_photo_path ? `<div><strong style="font-size:12.5px;">Before Work Photo</strong><img src="${esc(b.before_photo_path)}?secret=${encodeURIComponent(b.tracking_secret || "")}" alt="Before photo" style="width:100%;max-height:180px;object-fit:cover;border-radius:10px;margin-top:6px;" /></div>` : ""}
            ${b.after_photo_path ? `<div><strong style="font-size:12.5px;">After Work Photo</strong><img src="${esc(b.after_photo_path)}?secret=${encodeURIComponent(b.tracking_secret || "")}" alt="After photo" style="width:100%;max-height:180px;object-fit:cover;border-radius:10px;margin-top:6px;" /></div>` : ""}
          </div>
        ` : ""}

        ${statusHist.length > 0 ? `
          <div style="margin-bottom:14px;">
            <strong style="font-size:13px;">Status Timeline</strong>
            <div class="v3-timeline-list" data-i18n-skip="1">
              ${statusHist.map((st) => `<span class="v3-tag">${esc(st.to_status)} (${esc((st.created_at || "").slice(11, 16) || st.created_at)})</span>`).join("")}
            </div>
          </div>
        ` : ""}

        <div class="v3-no-print" style="margin-top:12px;">
          <strong style="font-size:14px;">Direct In-Job Chat with Workshop</strong>
          <div class="v3-chat-log" id="v3ChatLog" style="margin-top:6px;">
            ${msgs.length === 0 ? `<div style="font-size:12.5px;color:#64748B;">No messages yet. Ask ETA, parts, or gate instructions here.</div>` : msgs.map((m) => `
              <div class="v3-chat-msg ${m.sender_role === "customer" ? "me" : "other"}" data-i18n-skip="1">
                <div style="font-size:11px;opacity:0.75;">${esc(m.sender_name)} (${esc(m.sender_role)})</div>
                <div>${esc(m.message)}</div>
              </div>
            `).join("")}
          </div>
          <div style="display:flex;gap:8px;">
            <input id="v3ChatInput" type="text" placeholder="Message workshop..." style="flex:1;" />
            <button type="button" class="btn btn-primary btn-sm" id="v3SendChatBtn">Send</button>
          </div>
        </div>

        ${isCompleted && !b.rating_score ? `
          <div class="v3-spec-card v3-no-print" style="margin-top:14px;">
            <strong>Rate This Workshop</strong>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
              <select id="v3RateScore">
                <option value="5">5 Stars — Excellent</option>
                <option value="4">4 Stars — Good</option>
                <option value="3">3 Stars — Average</option>
                <option value="2">2 Stars — Poor</option>
                <option value="1">1 Star — Issue</option>
              </select>
              <input id="v3RateComment" type="text" placeholder="Share honest feedback..." style="flex:1;min-width:180px;" />
              <button type="button" class="btn btn-primary btn-sm" id="v3SubmitRateBtn">Post Review</button>
            </div>
          </div>
        ` : ""}

        <div class="v3-no-print" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;padding-top:12px;border-top:1px solid #EEF1F4;">
          <button type="button" class="btn btn-secondary btn-xs" id="v3OpenComplaintBtn">Report Issue / Billing Dispute</button>
          ${b.status === "COMPLETED" ? `<button type="button" class="btn btn-secondary btn-xs" id="v3OpenWarrantyBtn">Submit Warranty Claim</button>` : ""}
        </div>
      </div>
      <div style="font-size:11.5px;color:#536B82;" data-i18n-skip="1">Share link: ${esc(shareUrl)}</div>
    `;
  }

  function renderSignInRequiredCard(titleText, descText, viewSlug) {
    const nextHref = `/login?next=${encodeURIComponent("/?view=" + viewSlug)}`;
    const regHref = `/login?mode=register&next=${encodeURIComponent("/?view=" + viewSlug)}`;
    return `
      <div class="v3-track-panel" style="max-width:640px;margin:8px auto 24px;text-align:center;padding:34px 24px;">
        <span class="v3-tag v3-tag-amber" style="margin-bottom:10px;">${icon("lock", 13)} Sign in required</span>
        <h2 style="margin:0 0 8px;font-size:21px;">${titleText}</h2>
        <p style="margin:0 auto 18px;max-width:480px;font-size:14px;line-height:1.55;color:#536B82;">${descText}</p>
        <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
          <a href="${nextHref}" class="btn btn-primary">Sign in / Continue with Google</a>
          <a href="${regHref}" class="btn btn-secondary">Create free account</a>
        </div>
        <div style="margin-top:16px;padding-top:14px;border-top:1px solid #EEF1F4;font-size:13px;color:#536B82;">
          Need urgent roadside or guest help right now?
          <button type="button" class="btn btn-secondary btn-xs" style="margin-left:6px;" data-start-mode="roadside">Book SOS without login</button>
        </div>
      </div>
    `;
  }

  function renderVehiclesView() {
    if (!state.me?.authenticated) {
      return renderSignInRequiredCard(
        "Sign in first to access My Vehicles",
        "Please sign in or create your MECH account to save multiple cars and motorcycles with photos, auto-loaded specs, oil change alerts, and 1-tap booking.",
        "vehicles"
      );
    }
    const vehicles = state.me.vehicles || [];
    return `
      <div class="v3-track-panel">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
          <div>
            <h2 style="margin:0;font-size:19px;">My Vehicles (Digital Garage)</h2>
            <div style="font-size:13px;color:#536B82;">Add vehicle photo, model specs, oil change km, and Tax Token / Fitness expiry dates.</div>
          </div>
        </div>
        <div class="v3-grid-2" style="margin-bottom:20px;">
          ${vehicles.length === 0 ? `<div style="color:#4B5660;">No saved vehicles yet. Add your car or motorcycle below</div>` : vehicles.map((v) => `
            <div class="v3-spec-card">
              <div style="display:flex;gap:12px;align-items:flex-start;">
                ${v.photo_path ? `<img src="${esc(v.photo_path)}" alt="${esc(v.brand_model)}" class="v3-veh-thumb" />` : `<div class="v3-veh-thumb">${icon(v.vehicle_type === "car" ? "car" : "bike", 24)}</div>`}
                <div style="flex:1;min-width:0;" data-i18n-skip="1">
                  <strong style="font-size:15px;">${esc(v.brand_model)}</strong>
                  <div style="font-size:12px;color:#536B82;">${v.vehicle_type.toUpperCase()} · ${esc(v.plate_number || "No plate")} · ${esc(v.year || "")} · ${v.odometer_km || 0} km</div>
                  <div class="v3-spec-badges">
                    ${v.engine_cc ? `<span class="v3-tag">${esc(v.engine_cc)}</span>` : ""}
                    ${v.fuel_type ? `<span class="v3-tag">${esc(v.fuel_type)}</span>` : ""}
                    ${v.transmission ? `<span class="v3-tag">${esc(v.transmission)}</span>` : ""}
                    ${v.next_oil_km ? `<span class="v3-tag v3-tag-amber">Next Oil: ${v.next_oil_km} km</span>` : ""}
                    ${v.tax_token_expiry ? `<span class="v3-tag">Tax Token: ${esc(v.tax_token_expiry)}</span>` : ""}
                    ${v.fitness_expiry ? `<span class="v3-tag">Fitness: ${esc(v.fitness_expiry)}</span>` : ""}
                  </div>
                  ${(v.specs?.features || []).length > 0 ? `<div style="font-size:11.5px;color:#536B82;margin-top:6px;">Features: ${esc(v.specs.features.join(", "))}</div>` : ""}
                </div>
              </div>
              <div style="display:flex;gap:8px;margin-top:10px;">
                <button type="button" class="btn btn-primary btn-xs" data-book-this-veh="${v.id}">Book Service</button>
                <button type="button" class="btn btn-secondary btn-xs" data-del-veh="${v.id}">Remove</button>
              </div>
            </div>
          `).join("")}
        </div>

        <h3 style="margin:0 0 10px;font-size:16px;">Add New Vehicle</h3>
        <div class="form-grid-2">
          <div class="field">
            <label for="v3NewVehType">Vehicle Type</label>
            <select id="v3NewVehType"><option value="car">Car / SUV</option><option value="bike">Motorcycle</option></select>
          </div>
          <div class="field">
            <label for="v3NewVehModel">Brand &amp; Model (e.g. Tata Nexon XZ)</label>
            <input id="v3NewVehModel" type="text" placeholder="Tata Nexon XZ / Toyota Premio / FZ-S" />
          </div>
          <div class="field">
            <label for="v3NewVehPlate">Plate Number</label>
            <input id="v3NewVehPlate" type="text" placeholder="DM-GA-23-4512" />
          </div>
          <div class="field">
            <label for="v3NewVehYear">Year &amp; Odometer (km)</label>
            <div style="display:flex;gap:8px;">
              <input id="v3NewVehYear" type="text" placeholder="2020" style="width:90px;" />
              <input id="v3NewVehOdo" type="number" placeholder="Odometer km" style="flex:1;" />
            </div>
          </div>
          <div class="field">
            <label for="v3NewVehOil">Next Oil Change Due (km) &amp; Tax Token Expiry</label>
            <div style="display:flex;gap:8px;">
              <input id="v3NewVehOil" type="number" placeholder="Next oil km" style="flex:1;" />
              <input id="v3NewVehTax" type="date" style="flex:1;" />
            </div>
          </div>
          <div class="field">
            <label for="v3NewVehPhoto">Vehicle Photo (Compressed to WebP)</label>
            <input id="v3NewVehPhoto" type="file" accept="image/*" />
          </div>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="v3AddVehSubmitBtn" style="margin-top:8px;">Save Vehicle &amp; Auto-Load Specs</button>
      </div>
    `;
  }

  function renderHistoryView() {
    if (!state.me?.authenticated) {
      return renderSignInRequiredCard(
        "Sign in first to view Work History & Invoices",
        "Sign in to access your completed repair records, approved quotation versions, before/after photos, and workmanship warranty certificates.",
        "history"
      );
    }
    const hist = state.me.history || [];
    return `
      <div class="v3-track-panel">
        <h2 style="margin:0 0 12px;font-size:19px;">Previous History &amp; Completed Repairs (${hist.length})</h2>
        ${hist.length === 0 ? `<p style="color:#536B82;">No service bookings yet.</p>` : hist.map((b) => `
          <div class="v3-spec-card" style="margin-bottom:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <div data-i18n-skip="1">
                <strong>${esc(b.booking_code)}</strong> · ${esc(b.issue_category)} (${esc(b.vehicle_model || b.vehicle_type)})
                <div style="font-size:12px;color:#536B82;">${esc(b.created_at?.slice(0, 10))} · ${esc(b.assigned_shop?.shop_name || "Marketplace")} · <strong>${bdt(b.approved_total)}</strong></div>
              </div>
              <div style="display:flex;gap:8px;align-items:center;">
                <span class="v3-tag ${b.status === "COMPLETED" ? "v3-tag-green" : "v3-tag-amber"}">${esc(b.status)}</span>
                <button type="button" class="btn btn-secondary btn-xs" data-open-hist="${esc(b.booking_code)}">Open Details</button>
              </div>
            </div>
          </div>
        `).join("")}
      </div>
    `;
  }

  function renderMembershipView() {
    const plans = Object.values(state.me?.membership_plans || state.catalog?.membership_plans || {});
    const curId = state.me?.membership_status?.plan_id || "free";
    return `
      <div class="v3-track-panel">
        <h2 style="margin:0 0 6px;font-size:19px;">MECH Care Memberships (Silver / Gold / Platinum)</h2>
        <p style="margin:0 0 16px;font-size:13.5px;color:#536B82;">Stay protected year-round with free visit calls, labour discounts, and extended workmanship warranty.</p>
        <div class="v3-grid-2">
          ${plans.map((p) => {
            const isCur = p.id === curId;
            return `
              <div class="v3-spec-card" style="${isCur ? "border:2px solid #B84218;background:#FFF7F4;" : ""}">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong style="font-size:16px;">${esc(p.name)}</strong>
                  <strong style="color:#B84218;">${p.price > 0 ? `${bdt(p.price)} / mo` : "Free"}</strong>
                </div>
                <ul style="margin:8px 0 12px 18px;font-size:13px;color:#232B32;">
                  ${(p.perks || []).map((pk) => `<li>${esc(pk)}</li>`).join("")}
                </ul>
                ${isCur ? `<span class="v3-tag v3-tag-green">Current Active Plan</span>` : `
                  <button type="button" class="btn btn-primary btn-xs" data-sub-plan="${esc(p.id)}" data-plan-price="${p.price}">
                    ${p.price > 0 ? `Upgrade to ${esc(p.name)}` : "Switch to Free"}
                  </button>
                `}
              </div>
            `;
          }).join("")}
        </div>
      </div>
    `;
  }

  function renderProfileView() {
    if (!state.me?.authenticated) {
      return renderSignInRequiredCard(
        "Sign in to your MECH Account",
        "Sign in with Google (1-tap) or mobile/email credentials to manage saved vehicles, default addresses, memberships, and repair history.",
        "profile"
      );
    }
    const u = state.me.user || {};
    const addrs = u.saved_addresses || [];
    return `
      <div class="v3-track-panel">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:14px;">
          <h2 style="margin:0;font-size:19px;">My Profile &amp; Saved Addresses</h2>
          <button type="button" class="btn btn-secondary btn-xs" id="v3LogoutBtn">Sign Out</button>
        </div>
        <div class="form-grid-2">
          <div class="field"><label for="v3ProfName">Full Name</label><input id="v3ProfName" type="text" value="${esc(u.name || "")}" /></div>
          <div class="field"><label for="v3ProfPhone">Mobile Number</label><input id="v3ProfPhone" type="tel" value="${esc(u.phone || "")}" /></div>
          <div class="field"><label for="v3ProfEmail">Email</label><input id="v3ProfEmail" type="email" value="${esc(u.email || "")}" /></div>
          <div class="field">
            <label for="v3ProfZone">Default Service Area</label>
            <input id="v3ProfZone" type="text" placeholder="e.g. Mirpur, Uttara, Bashundhara" value="${esc(ZONE_COORDS[u.default_zone]?.label || u.default_zone || "")}" />
          </div>
          <div class="field"><label for="v3ProfAddr">Default Address</label><input id="v3ProfAddr" type="text" value="${esc(u.default_address || "")}" /></div>
          <div class="field"><label for="v3ProfHomeLabel">Quick Saved Tag (e.g. Home, Office)</label><input id="v3ProfHomeLabel" type="text" value="${esc(addrs[0]?.label || "Home")}" /></div>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="v3SaveProfBtn" style="margin-top:8px;">Save Profile</button>
      </div>
    `;
  }

  function render() {
    renderHeaderAuth();
    renderRecoveryBanner();
    const root = $("v3MainRoot");
    if (!root) return;
    if (state.view === "wizard") root.innerHTML = renderWizard();
    else if (state.view === "track" || state.view === "share") root.innerHTML = renderTrackView();
    else if (state.view === "vehicles") root.innerHTML = renderVehiclesView();
    else if (state.view === "history") root.innerHTML = renderHistoryView();
    else if (state.view === "membership") root.innerHTML = renderMembershipView();
    else if (state.view === "profile") root.innerHTML = renderProfileView();
    else root.innerHTML = renderHome();

    document.querySelectorAll(".v3-bnav-icon[data-icon]").forEach((el) => {
      el.innerHTML = icon(el.getAttribute("data-icon"), 18);
    });
    bindDynamicEvents();
    applyLang();
  }

  async function discoverWorkshops() {
    const w = state.wizard;
    w.workshops_loading = true;
    render();
    try {
      const zKey = String(w.zone || "").trim();
      const zc = ZONE_COORDS[zKey.toLowerCase()] || null;
      const lat = w.lat != null ? w.lat : (zc ? zc.lat : null);
      const lng = w.lng != null ? w.lng : (zc ? zc.lng : null);
      const params = new URLSearchParams({
        service_mode: w.service_mode,
        vehicle: w.vehicle_type,
        open_only: "1",
        radius_km: (lat != null && lng != null) ? String(w.radius_km || 0) : "0",
        sort: w.shop_sort || "nearest",
      });
      if (zKey && zKey !== "all") params.set("zone", zKey);
      if (lat != null && lng != null) {
        params.set("lat", String(lat));
        params.set("lng", String(lng));
      }
      if (w.selected_issues.length === 1) params.set("problem_id", w.selected_issues[0]);
      const data = await api(`/api/workshops/discover?${params.toString()}`);
      w.workshops = data.workshops || [];
      w.outside_radius_count = Number(data.outside_radius_count || 0);
    } catch (err) {
      showToast(err.message, true);
      w.workshops = [];
    } finally {
      w.workshops_loading = false;
      render();
    }
  }

  async function loadTrackBooking(code, secret = "", switchTab = false) {
    try {
      const params = new URLSearchParams({ code: code.trim().toUpperCase() });
      if (secret) params.set("secret", secret);
      const data = await api(`/api/bookings/track?${params.toString()}`);
      state.trackedBooking = data.booking;
      saveLocalBookingRef(data.booking);
      if (switchTab) setActiveNav("track");
      render();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function openShopModal(shopId) {
    try {
      const data = await api(`/api/workshops/${shopId}`);
      const sh = data.workshop || {};
      const revs = sh.reviews || [];
      const osmHref = sh.lat && sh.lng ? `https://www.openstreetmap.org/?mlat=${sh.lat}&mlon=${sh.lng}#map=15/${sh.lat}/${sh.lng}` : "";
      openModal(sh.shop_name || "Workshop Profile", `
        <div data-i18n-skip="1">
          <div style="font-size:13px;color:#536B82;margin-bottom:8px;">
            ${esc(sh.address || "")} · Hours: ${esc(sh.operating_hours || "8 AM–11 PM")}
            ${osmHref ? ` · <a href="${esc(osmHref)}" target="_blank" rel="noopener noreferrer" style="color:#B84218;font-weight:600;">View Map</a>` : ""}
          </div>
          <p style="margin:0 0 10px;font-size:13.5px;">${esc(sh.bio || "")}</p>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;">
            <span class="v3-tag v3-tag-green mono" style="display:inline-flex;align-items:center;gap:4px;">${sh.review_count > 0 ? `${icon("star", 12)} ${sh.avg_rating} (${sh.review_count} reviews)` : "New workshop"}</span>
            ${sh.bkash_number ? `<span class="v3-tag">bKash: ${esc(sh.bkash_number)}</span>` : ""}
            ${sh.nagad_number ? `<span class="v3-tag">Nagad: ${esc(sh.nagad_number)}</span>` : ""}
          </div>
          <strong style="font-size:14px;">Customer Reviews (${revs.length})</strong>
          <div style="margin-top:8px;display:flex;flex-direction:column;gap:8px;">
            ${revs.length === 0 ? `<div style="color:#536B82;font-size:13px;">No reviews yet — verified reviews appear once completed bookings are rated.</div>` : revs.map((rv) => `
              <div class="v3-spec-card" style="margin:0;">
                <div style="display:flex;justify-content:space-between;align-items:center;"><strong>${esc(rv.customer_name)}</strong><span class="mono" style="display:inline-flex;align-items:center;gap:4px;">${icon("star", 12)} ${rv.rating_score}</span></div>
                <div style="font-size:13px;margin-top:4px;">${esc(rv.rating_comment)}</div>
                ${rv.workshop_reply ? `<div style="font-size:12px;color:#B84218;margin-top:4px;">Reply: ${esc(rv.workshop_reply)}</div>` : ""}
              </div>
            `).join("")}
          </div>
        </div>
      `);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function openSwitchWorkshopModal(booking) {
    openModal(`Select Replacement Workshop (${booking.booking_code})`, `<div id="v3SwitchList">Loading open workshops...</div>`);
    const zc = ZONE_COORDS[booking.zone] || ZONE_COORDS.bashundhara;
    const params = new URLSearchParams({
      service_mode: booking.service_mode || "home",
      vehicle: booking.vehicle_type || "car",
      open_only: "1",
      radius_km: "0",
      lat: String(booking.lat || zc.lat),
      lng: String(booking.lng || zc.lng),
      sort: "nearest",
    });
    api(`/api/workshops/discover?${params.toString()}`)
      .then((res) => {
        const list = res.workshops || [];
        const box = $("v3SwitchList");
        if (!box) return;
        if (list.length === 0) {
          box.innerHTML = `<div style="color:#536B82;">No open replacement workshops available right now. Please try again shortly.</div>`;
          return;
        }
        box.innerHTML = list.map((sh) => `
          <div class="v3-spec-card" style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px;" data-i18n-skip="1">
            <div>
              <strong>${esc(sh.shop_name)}</strong>
              <div style="font-size:12px;color:#536B82;">${esc(sh.zone_label)} · ETA ~${sh.avg_eta_mins} mins · ${sh.review_count > 0 ? `${sh.avg_rating}/5` : "New workshop"}</div>
            </div>
            <button type="button" class="btn btn-primary btn-xs" data-confirm-switch="${sh.id}">Assign Here</button>
          </div>
        `).join("");
        box.querySelectorAll("[data-confirm-switch]").forEach((btn) => {
          btn.onclick = async () => {
            try {
              const sid = Number(btn.getAttribute("data-confirm-switch"));
              const r = await api(`/api/bookings/${encodeURIComponent(booking.booking_code)}/switch-workshop`, {
                method: "POST",
                body: JSON.stringify({ shop_id: sid, tracking_secret: booking.tracking_secret || "" }),
              });
              state.trackedBooking = r.booking;
              closeModal();
              showToast("Workshop switched! Request sent.");
              render();
            } catch (err) {
              showToast(err.message, true);
            }
          };
        });
      })
      .catch((err) => {
        const box = $("v3SwitchList");
        if (box) box.textContent = err.message;
      });
  }

  function openWhatsAppBookingModal() {
    const u = state.me?.user || {};
    openModal("Book via WhatsApp (Synced to MECH Database)", `
      <p style="margin:0 0 12px;font-size:13px;color:#536B82;">Your booking is saved directly in MECH database for live OTP tracking, history, and transparent billing before opening WhatsApp.</p>
      <div class="form-grid-2">
        <div class="field"><label for="v3WaName">Full Name *</label><input id="v3WaName" type="text" value="${esc(u.name || "")}" placeholder="Your Name" /></div>
        <div class="field"><label for="v3WaPhone">Mobile (01XXXXXXXXX) *</label><input id="v3WaPhone" type="tel" value="${esc(u.phone || "")}" placeholder="017XXXXXXXX" /></div>
        <div class="field">
          <label for="v3WaMode">Service Mode</label>
          <select id="v3WaMode"><option value="roadside">SOS Emergency</option><option value="home" selected>In-Home Visit</option><option value="in_workshop">In-Workshop Bay</option></select>
        </div>
        <div class="field">
          <label for="v3WaVehicle">Vehicle Type</label>
          <select id="v3WaVehicle"><option value="car">Car / SUV</option><option value="bike">Motorcycle</option></select>
        </div>
        <div class="field">
          <label for="v3WaZone">Service Area</label>
          <input id="v3WaZone" type="text" placeholder="e.g. Mirpur, Uttara, Bashundhara" value="${esc(ZONE_COORDS[u.default_zone]?.label || u.default_zone || "")}" />
        </div>
        <div class="field"><label for="v3WaModel">Vehicle Model</label><input id="v3WaModel" type="text" placeholder="e.g. Toyota Axio / R15" /></div>
      </div>
      <div class="field"><label for="v3WaAddr">Location / Street Address *</label><input id="v3WaAddr" type="text" value="${esc(u.default_address || "")}" placeholder="House, Road, Block, Dhaka" /></div>
      <div class="field"><label for="v3WaNotes">Problem Summary</label><input id="v3WaNotes" type="text" placeholder="e.g. Won't start, battery flat" /></div>
      <button type="button" class="btn btn-primary btn-block" id="v3WaSubmitBtn">Save to Database &amp; Open WhatsApp</button>
    `);
    $("v3WaSubmitBtn").onclick = async () => {
      const btn = $("v3WaSubmitBtn");
      btn.disabled = true;
      try {
        const res = await api("/api/bookings/whatsapp", {
          method: "POST",
          body: JSON.stringify({
            customer_name: $("v3WaName").value.trim(),
            customer_phone: $("v3WaPhone").value.trim(),
            service_mode: $("v3WaMode").value,
            vehicle_type: $("v3WaVehicle").value,
            zone: $("v3WaZone").value,
            vehicle_model: $("v3WaModel").value.trim(),
            address_text: $("v3WaAddr").value.trim(),
            issue_category: $("v3WaNotes").value.trim() || "WhatsApp Mechanic Request",
            issue_notes: $("v3WaNotes").value.trim(),
          }),
        });
        state.trackedBooking = res.booking;
        saveLocalBookingRef(res.booking);
        closeModal();
        setActiveNav("track");
        render();
        showToast(`Saved ${res.booking_code} cleanly! Opening WhatsApp...`);
        if (res.whatsapp_url) {
          window.open(res.whatsapp_url, "_blank", "noopener,noreferrer");
        }
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
      }
    };
  }

  function openPartnerApplyModal() {
    openModal("Apply as a Partner Workshop (Free Listing)", `
      <div class="form-grid-2">
        <div class="field"><label for="v3ApplyShopName">Workshop Name *</label><input id="v3ApplyShopName" type="text" placeholder="e.g. Dhaka Pro Motors" /></div>
        <div class="field"><label for="v3ApplyOwner">Owner Name *</label><input id="v3ApplyOwner" type="text" placeholder="Owner Full Name" /></div>
        <div class="field"><label for="v3ApplyPhone">Mobile Number (01XXXXXXXXX) *</label><input id="v3ApplyPhone" type="tel" placeholder="017XXXXXXXX" /></div>
        <div class="field"><label for="v3ApplyZone">Service Area *</label><input id="v3ApplyZone" type="text" placeholder="e.g. Mirpur 10, Uttara, Bashundhara" /></div>
        <div class="field"><label for="v3ApplyAddr">Garage Address *</label><input id="v3ApplyAddr" type="text" placeholder="Road, Block, Area" /></div>
        <div class="field"><label for="v3ApplyBkash">bKash Number (optional)</label><input id="v3ApplyBkash" type="tel" placeholder="017XXXXXXXX" /></div>
        <div class="field"><label for="v3ApplyPass">Workshop Portal Password (8+ chars) *</label><input id="v3ApplyPass" type="password" placeholder="Minimum 8 characters" /></div>
        <div class="field"><label for="v3ApplyLicense">Trade License / NID Photo (optional)</label><input id="v3ApplyLicense" type="file" accept="image/*" /></div>
      </div>
      <div style="display:flex;gap:12px;flex-wrap:wrap;margin:10px 0 14px;font-size:13px;">
        <label><input type="checkbox" id="v3ApplyCar" checked /> Cars</label>
        <label><input type="checkbox" id="v3ApplyBike" checked /> Bikes</label>
        <label><input type="checkbox" id="v3ApplySos" checked /> SOS</label>
        <label><input type="checkbox" id="v3ApplyHome" checked /> In-Home</label>
        <label><input type="checkbox" id="v3ApplyBay" checked /> In-Workshop</label>
      </div>
      <button type="button" class="btn btn-primary btn-block" id="v3SubmitPartnerApplyBtn">Submit Workshop Application</button>
    `);
    $("v3SubmitPartnerApplyBtn").onclick = async () => {
      const btn = $("v3SubmitPartnerApplyBtn");
      btn.disabled = true;
      try {
        let licData = "";
        const licFile = $("v3ApplyLicense")?.files?.[0];
        if (licFile) licData = await compressImageToWebpDataUrl(licFile, 1024, 0.78);
        const res = await api("/api/partners/apply", {
          method: "POST",
          body: JSON.stringify({
            shop_name: $("v3ApplyShopName").value.trim(),
            owner_name: $("v3ApplyOwner").value.trim(),
            phone: $("v3ApplyPhone").value.trim(),
            zone: $("v3ApplyZone").value,
            address: $("v3ApplyAddr").value.trim(),
            bkash_number: $("v3ApplyBkash").value.trim(),
            password: $("v3ApplyPass").value,
            license_photo_data: licData,
            supports_car: $("v3ApplyCar").checked,
            supports_bike: $("v3ApplyBike").checked,
            supports_sos: $("v3ApplySos").checked,
            supports_home: $("v3ApplyHome").checked,
            supports_in_workshop: $("v3ApplyBay").checked,
          }),
        });
        closeModal();
        showToast(`Application received! Login username: ${res.username} (Pending Admin verification).`);
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
      }
    };
  }

  function refreshHeroFinderSlots() {
    const chipsSlot = $("v3HeroChipsSlot");
    const statusSlot = $("v3HeroFooterStatus");
    if (chipsSlot) chipsSlot.innerHTML = renderHeroFinderChips();
    if (statusSlot) statusSlot.innerHTML = renderHeroFinderFooterStatus();
    bindHeroFinderChipEvents();
    applyLang();
  }

  function bindHeroFinderChipEvents() {
    document.querySelectorAll("[data-hero-prob]").forEach((btn) => {
      btn.onclick = () => {
        const id = btn.getAttribute("data-hero-prob") || "";
        state.heroFinderUnknown = false;
        state.heroFinderProblemId = String(state.heroFinderProblemId) === String(id) ? "" : id;
        refreshHeroFinderSlots();
      };
    });
    if ($("v3HeroUnknownBtn")) {
      $("v3HeroUnknownBtn").onclick = () => {
        state.heroFinderUnknown = !state.heroFinderUnknown;
        if (state.heroFinderUnknown) state.heroFinderProblemId = "";
        refreshHeroFinderSlots();
      };
    }
  }

  function bindDynamicEvents() {
    // Interactive Hero Quick Workshop Finder
    document.querySelectorAll("[data-ticket-mode]").forEach((btn) => {
      btn.onclick = () => {
        state.heroTicketMode = btn.getAttribute("data-ticket-mode") || "home";
        const slot = $("v3HeroTicketSlot");
        if (slot) {
          slot.innerHTML = renderHeroTicket(state.heroTicketMode);
          bindDynamicEvents();
          applyLang();
        } else {
          render();
        }
      };
    });
    document.querySelectorAll("[data-hero-veh]").forEach((btn) => {
      btn.onclick = () => {
        const nextVeh = btn.getAttribute("data-hero-veh") || "car";
        if (state.heroFinderVehicle !== nextVeh) {
          state.heroFinderVehicle = nextVeh;
          state.heroFinderProblemId = "";
        }
        const slot = $("v3HeroTicketSlot");
        if (slot) {
          slot.innerHTML = renderHeroTicket(state.heroTicketMode);
          bindDynamicEvents();
          applyLang();
        }
      };
    });
    if ($("v3HeroZoneSel")) {
      $("v3HeroZoneSel").onchange = (e) => {
        state.heroFinderZone = e.target.value || "all";
      };
    }
    if ($("v3HeroProbSearch")) {
      $("v3HeroProbSearch").oninput = (e) => {
        state.heroFinderQuery = e.target.value;
        refreshHeroFinderSlots();
      };
    }
    bindHeroFinderChipEvents();
    if ($("v3HeroFindBtn")) {
      $("v3HeroFindBtn").onclick = () => {
        const w = state.wizard;
        const zoneKey = $("v3HeroZoneSel")?.value || state.heroFinderZone || "all";
        const zc = ZONE_COORDS[zoneKey.toLowerCase()] || null;
        w.service_mode = state.heroTicketMode || "home";
        w.vehicle_type = state.heroFinderVehicle || "car";
        w.zone = zoneKey;
        w.lat = zc ? zc.lat : null;
        w.lng = zc ? zc.lng : null;
        w.selected_shop = null;
        w.problem_search = state.heroFinderQuery || "";
        if (state.heroFinderUnknown) {
          w.unknown_diagnosis = true;
          w.selected_issues = [];
        } else if (state.heroFinderProblemId) {
          w.unknown_diagnosis = false;
          w.selected_issues = [state.heroFinderProblemId];
        } else {
          w.unknown_diagnosis = false;
          w.selected_issues = [];
        }
        if (state.me?.authenticated) {
          const u = state.me.user || {};
          w.customer_name = w.customer_name || u.name || "";
          w.customer_phone = w.customer_phone || u.phone || "";
          w.customer_email = w.customer_email || u.email || "";
          if (!w.address_text && u.default_address && (!u.default_zone || u.default_zone === zoneKey)) {
            w.address_text = u.default_address;
          }
          const matchingVehicle = (state.me.vehicles || []).find((v) => v.vehicle_type === w.vehicle_type);
          if (matchingVehicle) {
            w.using_another_vehicle = false;
            w.vehicle_profile_id = matchingVehicle.id;
            w.vehicle_model = matchingVehicle.brand_model;
            w.matched_spec = matchingVehicle.specs && matchingVehicle.specs.model ? matchingVehicle.specs : null;
          } else {
            w.vehicle_profile_id = null;
            w.matched_spec = null;
          }
        }
        w.radius_km = 20;
        w.step = 3;
        setActiveNav("wizard");
        scrollToTopInstant();
        discoverWorkshops();
      };
    }

    document.querySelectorAll("[data-home-gfilter]").forEach((btn) => {
      btn.onclick = () => {
        state.homeGarageFilter = btn.getAttribute("data-home-gfilter") || "all";
        render();
      };
    });
    document.querySelectorAll("[data-open-partner-apply]").forEach((btn) => {
      btn.onclick = () => openPartnerApplyModal();
    });
    document.querySelectorAll("[data-home-book-shop]").forEach((btn) => {
      btn.onclick = () => {
        const sid = Number(btn.getAttribute("data-home-book-shop"));
        const sh = (state.homeWorkshops || []).find((x) => Number(x.id) === sid);
        if (!sh) return;
        const w = state.wizard;
        w.selected_shop = sh;
        w.service_mode = sh.supports_home ? "home" : (sh.supports_in_workshop ? "in_workshop" : "roadside");
        w.vehicle_type = sh.supports_car ? "car" : "bike";
        w.zone = sh.zone || "all";
        w.step = 4;
        navigateToView("wizard", { silent: true });
      };
    });
    document.querySelectorAll("[data-stage-tab]").forEach((btn) => {
      btn.onclick = () => {
        state.homeStageIdx = Number(btn.getAttribute("data-stage-tab") || 0);
        const box = $("v3StageExplorer");
        if (box) {
          box.outerHTML = renderHomeProtectionExplorer();
          bindDynamicEvents();
          applyLang();
        } else {
          render();
        }
      };
    });
    document.querySelectorAll("[data-wiz-jump]").forEach((btn) => {
      btn.onclick = () => {
        const target = Number(btn.getAttribute("data-wiz-jump"));
        if (target >= 1 && target < state.wizard.step) {
          state.wizard.step = target;
          render();
          scrollToTopInstant();
        }
      };
    });

    // Home Mode Cards
    document.querySelectorAll("[data-start-mode]").forEach((btn) => {
      btn.onclick = () => {
        const w = state.wizard;
        const forcedVeh = btn.getAttribute("data-start-veh") || "";
        w.service_mode = btn.getAttribute("data-start-mode");
        w.step = 1;
        w.selected_shop = null;
        w.shop_query = "";
        w.problem_search = "";
        if (forcedVeh === "car" || forcedVeh === "bike") {
          w.vehicle_type = forcedVeh;
          w.selected_issues = [];
          w.vehicle_profile_id = null;
          w.matched_spec = null;
        }
        if (state.me?.authenticated) {
          const u = state.me.user || {};
          w.customer_name = w.customer_name || u.name || "";
          w.customer_phone = w.customer_phone || u.phone || "";
          w.customer_email = w.customer_email || u.email || "";
          w.zone = u.default_zone || w.zone;
          w.address_text = w.address_text || u.default_address || "";
          const vs = state.me.vehicles || [];
          if (vs.length > 0 && !w.vehicle_profile_id && !w.using_another_vehicle) {
            w.vehicle_profile_id = vs[0].id;
            w.vehicle_type = vs[0].vehicle_type;
            w.vehicle_model = vs[0].brand_model;
            w.matched_spec = vs[0].specs && vs[0].specs.model ? vs[0].specs : null;
          }
        }
        navigateToView("wizard", { silent: true });
      };
    });

    if ($("v3HomeTrackBtn")) {
      $("v3HomeTrackBtn").onclick = () => {
        const c = $("v3HomeTrackCode").value.trim();
        state.trackSearchInput = c;
        if (!c) return showToast("Enter your Booking Code first.", true);
        loadTrackBooking(c, "", true);
      };
    }
    if ($("v3HomePartnerBtn")) $("v3HomePartnerBtn").onclick = openPartnerApplyModal;
    if ($("v3OpenWaBookBtn")) $("v3OpenWaBookBtn").onclick = openWhatsAppBookingModal;

    // Wizard Step 1
    if ($("v3SwitchModeHomeBtn")) $("v3SwitchModeHomeBtn").onclick = () => navigateToView("home", { silent: true });
    if ($("v3WizCancelBtn")) $("v3WizCancelBtn").onclick = () => navigateToView("home", { silent: true });
    if ($("v3UseAnotherVehBtn")) {
      $("v3UseAnotherVehBtn").onclick = () => {
        state.wizard.using_another_vehicle = !state.wizard.using_another_vehicle;
        if (state.wizard.using_another_vehicle) {
          state.wizard.vehicle_profile_id = null;
          state.wizard.vehicle_model = "";
          state.wizard.matched_spec = null;
        }
        render();
      };
    }
    document.querySelectorAll("[data-pick-veh]").forEach((btn) => {
      btn.onclick = () => {
        const vid = Number(btn.getAttribute("data-pick-veh"));
        const v = (state.me?.vehicles || []).find((x) => Number(x.id) === vid);
        if (v) {
          state.wizard.using_another_vehicle = false;
          state.wizard.vehicle_profile_id = v.id;
          state.wizard.vehicle_type = v.vehicle_type;
          state.wizard.vehicle_model = v.brand_model;
          state.wizard.matched_spec = v.specs && v.specs.model ? v.specs : null;
          state.wizard.selected_issues = [];
          render();
        }
      };
    });
    document.querySelectorAll("[data-set-vtype]").forEach((btn) => {
      btn.onclick = () => {
        state.wizard.vehicle_type = btn.getAttribute("data-set-vtype");
        state.wizard.selected_issues = [];
        state.wizard.vehicle_profile_id = null;
        state.wizard.matched_spec = null;
        render();
      };
    });
    if ($("v3ProblemSearch")) {
      $("v3ProblemSearch").oninput = (e) => {
        state.wizard.problem_search = e.target.value;
        const wrap = $("v3WizChipsWrap");
        if (wrap) {
          wrap.innerHTML = renderWizardStep1Chips();
          document.querySelectorAll("[data-toggle-issue]").forEach((btn) => {
            btn.onclick = () => {
              const id = btn.getAttribute("data-toggle-issue");
              const arr = state.wizard.selected_issues;
              state.wizard.unknown_diagnosis = false;
              state.wizard.selected_issues = arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id];
              render();
            };
          });
          applyLang();
        } else {
          render();
        }
      };
    }
    if ($("v3WizModel")) {
      $("v3WizModel").oninput = (e) => {
        const val = e.target.value;
        state.wizard.vehicle_model = val;
        clearTimeout(state.specTimer);
        if (val.trim().length < 2) {
          $("v3WizSpecDropdown").style.display = "none";
          return;
        }
        state.specTimer = setTimeout(async () => {
          try {
            const res = await api(`/api/vehicles/specs?q=${encodeURIComponent(val)}&vehicle_type=${encodeURIComponent(state.wizard.vehicle_type)}`);
            const specs = res.specs || [];
            const dd = $("v3WizSpecDropdown");
            if (!dd) return;
            if (specs.length === 0) {
              dd.style.display = "none";
              return;
            }
            dd.style.display = "block";
            dd.innerHTML = specs.map((sp, i) => `
              <button type="button" class="v3-spec-opt" data-spec-idx="${i}" style="display:block;width:100%;text-align:left;padding:8px 12px;border:none;border-bottom:1px solid #EEF1F4;background:#fff;cursor:pointer;" data-i18n-skip="1">
                <strong>${esc(sp.display_name || sp.model)}</strong> <span style="font-size:12px;color:#536B82;">(${esc(sp.engine_cc)} · ${esc(sp.fuel_type)})</span>
              </button>
            `).join("");
            dd.querySelectorAll("[data-spec-idx]").forEach((opt) => {
              opt.onclick = () => {
                const sp = specs[Number(opt.getAttribute("data-spec-idx"))];
                state.wizard.vehicle_model = sp.display_name || sp.model;
                state.wizard.matched_spec = sp;
                dd.style.display = "none";
                render();
              };
            });
          } catch {}
        }, 250);
      };
    }
    if ($("v3ToggleUnknownBtn")) {
      $("v3ToggleUnknownBtn").onclick = () => {
        state.wizard.unknown_diagnosis = !state.wizard.unknown_diagnosis;
        if (state.wizard.unknown_diagnosis) state.wizard.selected_issues = [];
        render();
      };
    }
    document.querySelectorAll("[data-toggle-issue]").forEach((btn) => {
      btn.onclick = () => {
        const id = btn.getAttribute("data-toggle-issue");
        const arr = state.wizard.selected_issues;
        state.wizard.unknown_diagnosis = false;
        state.wizard.selected_issues = arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id];
        render();
      };
    });
    if ($("v3PartsSuppliedChk")) {
      $("v3PartsSuppliedChk").onchange = (e) => {
        state.wizard.parts_supplied_by = e.target.checked ? "customer" : "workshop";
      };
    }
    if ($("v3Step1NextBtn")) {
      $("v3Step1NextBtn").onclick = () => {
        if ($("v3WizModel")) state.wizard.vehicle_model = $("v3WizModel").value.trim();
        if ($("v3WizNotes")) state.wizard.issue_notes = $("v3WizNotes").value.trim();
        state.wizard.step = 2;
        render();
        scrollToTopInstant();
      };
    }

    // Wizard Step 2
    if ($("v3DetectGpsBtn")) {
      $("v3DetectGpsBtn").onclick = () => {
        if (!navigator.geolocation) return showToast("Browser GPS not supported — select Dhaka area below.", true);
        $("v3DetectGpsBtn").textContent = "Locating GPS...";
        navigator.geolocation.getCurrentPosition(
          (pos) => {
            state.wizard.lat = Number(pos.coords.latitude.toFixed(5));
            state.wizard.lng = Number(pos.coords.longitude.toFixed(5));
            state.wizard.gps_label = `GPS Locked (${state.wizard.lat}, ${state.wizard.lng})`;
            let bestZ = "bashundhara";
            let bestDist = 9999;
            Object.entries(ZONE_COORDS).forEach(([zk, zc]) => {
              const d = Math.hypot(state.wizard.lat - zc.lat, state.wizard.lng - zc.lng);
              if (d < bestDist) { bestDist = d; bestZ = zk; }
            });
            state.wizard.zone = bestZ;
            if (!state.wizard.address_text) state.wizard.address_text = `${ZONE_COORDS[bestZ].label} (GPS ${state.wizard.lat}, ${state.wizard.lng})`;
            showToast("Live GPS detected!");
            render();
          },
          () => showToast("GPS permission denied or unavailable. Please choose your Dhaka area below.", true),
          { timeout: 7000 }
        );
      };
    }
    document.querySelectorAll("[data-use-saved-addr]").forEach((btn) => {
      btn.onclick = () => {
        const a = (state.me?.user?.saved_addresses || [])[Number(btn.getAttribute("data-use-saved-addr"))];
        if (a) {
          state.wizard.zone = a.zone || "bashundhara";
          state.wizard.address_text = a.address || "";
          render();
        }
      };
    });
    if ($("v3Step2BackBtn")) $("v3Step2BackBtn").onclick = () => { state.wizard.step = 1; render(); scrollToTopInstant(); };
    if ($("v3Step2NextBtn")) {
      $("v3Step2NextBtn").onclick = () => {
        if ($("v3WizZone")) state.wizard.zone = $("v3WizZone").value;
        if ($("v3WizAddr")) state.wizard.address_text = $("v3WizAddr").value.trim();
        if (state.wizard.address_text.length < 4) {
          return showToast("Please enter your street/road/house address (at least 4 characters).", true);
        }
        state.wizard.radius_km = 20;
        state.wizard.step = 3;
        scrollToTopInstant();
        discoverWorkshops();
      };
    }

    // Wizard Step 3
    if ($("v3ShopQueryInput")) {
      $("v3ShopQueryInput").oninput = (e) => {
        state.wizard.shop_query = e.target.value;
        const wrap = $("v3WizShopsWrap");
        if (wrap) {
          wrap.innerHTML = renderWizardStep3ShopList();
          if ($("v3ClearFavFilterBtn")) {
            $("v3ClearFavFilterBtn").onclick = () => {
              state.wizard.favorites_only = false;
              state.wizard.shop_query = "";
              render();
            };
          }
          if ($("v3ExpandEmptyBtn")) $("v3ExpandEmptyBtn").onclick = () => { state.wizard.radius_km = 0; discoverWorkshops(); };
          document.querySelectorAll("[data-fav-shop]").forEach((btn) => {
            btn.onclick = (ev) => { ev.stopPropagation(); toggleFavoriteShop(btn.getAttribute("data-fav-shop")); };
          });
          document.querySelectorAll("[data-view-shop]").forEach((btn) => {
            btn.onclick = () => openShopModal(btn.getAttribute("data-view-shop"));
          });
          document.querySelectorAll("[data-choose-shop]").forEach((btn) => {
            btn.onclick = () => {
              const sid = Number(btn.getAttribute("data-choose-shop"));
              const sh = state.wizard.workshops.find((x) => Number(x.id) === sid);
              if (sh) {
                state.wizard.selected_shop = sh;
                state.wizard.step = 4;
                render();
              }
            };
          });
          applyLang();
        } else {
          render();
        }
      };
    }
    if ($("v3ShopSortSelect")) {
      $("v3ShopSortSelect").onchange = (e) => {
        state.wizard.shop_sort = e.target.value;
        discoverWorkshops();
      };
    }
    if ($("v3FavOnlyBtn")) {
      $("v3FavOnlyBtn").onclick = () => {
        state.wizard.favorites_only = !state.wizard.favorites_only;
        render();
      };
    }
    if ($("v3ClearFavFilterBtn")) {
      $("v3ClearFavFilterBtn").onclick = () => {
        state.wizard.favorites_only = false;
        state.wizard.shop_query = "";
        render();
      };
    }
    if ($("v3ExpandDhakaBtn")) $("v3ExpandDhakaBtn").onclick = () => { state.wizard.radius_km = 0; discoverWorkshops(); };
    if ($("v3ExpandEmptyBtn")) $("v3ExpandEmptyBtn").onclick = () => { state.wizard.radius_km = 0; discoverWorkshops(); };
    if ($("v3Limit20KmBtn")) $("v3Limit20KmBtn").onclick = () => { state.wizard.radius_km = 20; discoverWorkshops(); };
    if ($("v3Step3BackBtn")) $("v3Step3BackBtn").onclick = () => { state.wizard.step = 2; render(); scrollToTopInstant(); };
    document.querySelectorAll("[data-fav-shop]").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        toggleFavoriteShop(btn.getAttribute("data-fav-shop"));
      };
    });
    document.querySelectorAll("[data-view-shop]").forEach((btn) => {
      btn.onclick = () => openShopModal(btn.getAttribute("data-view-shop"));
    });
    document.querySelectorAll("[data-choose-shop]").forEach((btn) => {
      btn.onclick = () => {
        const sid = Number(btn.getAttribute("data-choose-shop"));
        const sh = state.wizard.workshops.find((x) => Number(x.id) === sid);
        if (sh) {
          state.wizard.selected_shop = sh;
          state.wizard.step = 4;
          render();
          scrollToTopInstant();
        }
      };
    });

    // Wizard Step 4
    if ($("v3ChangeShopBtn")) $("v3ChangeShopBtn").onclick = () => { state.wizard.step = 3; render(); scrollToTopInstant(); };
    if ($("v3Step4BackBtn")) $("v3Step4BackBtn").onclick = () => { state.wizard.step = 3; render(); scrollToTopInstant(); };
    if ($("v3PhotoUpload")) {
      $("v3PhotoUpload").onchange = async (e) => {
        const f = e.target.files?.[0];
        if (!f) return;
        try {
          state.wizard.photo_data = await compressImageToWebpDataUrl(f, 1024, 0.78);
          showToast("Photo compressed & attached!");
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
    if ($("v3DisclaimerChk")) $("v3DisclaimerChk").onchange = (e) => { state.wizard.disclaimer_accepted = e.target.checked; };
    if ($("v3SubmitBookBtn")) {
      $("v3SubmitBookBtn").onclick = async () => {
        const w = state.wizard;
        w.customer_name = $("v3CustName")?.value.trim() || "";
        w.customer_phone = $("v3CustPhone")?.value.trim() || "";
        w.customer_email = $("v3CustEmail")?.value.trim() || "";
        if ($("v3CustAddr")) w.address_text = $("v3CustAddr").value.trim();
        if ($("v3SchedDate")) w.scheduled_date = $("v3SchedDate").value;
        if ($("v3SchedSlot")) w.scheduled_slot = $("v3SchedSlot").value;
        if (!w.customer_name || !w.customer_phone) return showToast("Name and valid Bangladesh phone are required.", true);
        if ((w.address_text || "").trim().length < 4) return showToast("Please enter your street/road/house address (at least 4 characters).", true);
        if (!$("v3DisclaimerChk")?.checked) return showToast("Please accept the marketplace inspection & workshop terms.", true);
        w.submitting = true;
        render();
        try {
          const payload = {
            customer_name: w.customer_name,
            customer_phone: w.customer_phone,
            customer_email: w.customer_email,
            zone: w.zone,
            service_mode: w.service_mode,
            vehicle_type: w.vehicle_type,
            vehicle_profile_id: w.vehicle_profile_id,
            vehicle_model: w.vehicle_model,
            address_text: w.address_text,
            lat: w.lat,
            lng: w.lng,
            selected_issues: w.unknown_diagnosis ? ["unknown"] : w.selected_issues,
            booking_type: w.unknown_diagnosis ? "diagnosis" : "specific_issues",
            parts_supplied_by: w.parts_supplied_by,
            issue_notes: w.issue_notes,
            scheduled_date: w.scheduled_date,
            scheduled_slot: w.scheduled_slot,
            photo_data: w.photo_data,
            preferred_shop_id: w.selected_shop?.id,
            marketplace_disclaimer_accepted: true,
          };
          const res = await api("/api/bookings/quick", { method: "POST", body: JSON.stringify(payload) });
          state.trackedBooking = res.booking;
          saveLocalBookingRef(res.booking);
          showToast(`Booking ${res.booking_code} sent! Save your 4-digit OTP: ${res.completion_code}`);
          setActiveNav("track");
          await bootstrapData(true);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          w.submitting = false;
          render();
        }
      };
    }

    // Track View Events
    if ($("v3TrackSearchBtn")) {
      $("v3TrackSearchBtn").onclick = () => {
        const c = $("v3TrackCodeInput").value.trim();
        state.trackSearchInput = c;
        if (c) loadTrackBooking(c, state.trackedBooking?.tracking_secret || "", true);
      };
    }
    if ($("v3EmptyGoHomeBtn")) $("v3EmptyGoHomeBtn").onclick = () => navigateToView("home", { silent: true });
    if ($("v3CopyShareBtn")) {
      $("v3CopyShareBtn").onclick = () => {
        const b = state.trackedBooking;
        const url = `${window.location.origin}/?share=${encodeURIComponent(b.booking_code)}&secret=${encodeURIComponent(b.tracking_secret || "")}`;
        navigator.clipboard?.writeText(url).catch(() => {});
        showToast("Read-only Family Share link copied!");
      };
    }
    if ($("v3PrintInvBtn")) $("v3PrintInvBtn").onclick = () => window.print();
    if ($("v3SwitchShopBtn") && state.trackedBooking) $("v3SwitchShopBtn").onclick = () => openSwitchWorkshopModal(state.trackedBooking);
    if ($("v3SwitchShopBannerBtn") && state.trackedBooking) $("v3SwitchShopBannerBtn").onclick = () => openSwitchWorkshopModal(state.trackedBooking);

    if ($("v3CancelBookBtn") && state.trackedBooking) {
      $("v3CancelBookBtn").onclick = () => {
        const b = state.trackedBooking;
        openModal(`Cancel Booking ${b.booking_code}`, `
          <div class="field"><label for="v3CancelReason">Reason for cancellation</label><input id="v3CancelReason" type="text" placeholder="e.g. Found solution / Rescheduling" /></div>
          <button type="button" class="btn btn-primary btn-block" id="v3ConfirmCancelBtn" style="background:#DC2626;border-color:#DC2626;">Confirm Cancel Booking</button>
        `);
        $("v3ConfirmCancelBtn").onclick = async () => {
          try {
            const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/cancel`, {
              method: "POST",
              body: JSON.stringify({
                reason: $("v3CancelReason").value.trim() || "Cancelled by customer",
                tracking_secret: b.tracking_secret || "",
              }),
            });
            state.trackedBooking = res.booking;
            closeModal();
            showToast("Booking cancelled.");
            render();
          } catch (err) {
            showToast(err.message, true);
          }
        };
      };
    }

    if ($("v3AcceptApptBtn") && state.trackedBooking) {
      $("v3AcceptApptBtn").onclick = async () => {
        try {
          const b = state.trackedBooking;
          const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/respond-appointment`, {
            method: "POST",
            body: JSON.stringify({ decision: "accept", tracking_secret: b.tracking_secret || "" }),
          });
          state.trackedBooking = res.booking;
          showToast("Proposed appointment accepted!");
          render();
        } catch (err) { showToast(err.message, true); }
      };
    }
    if ($("v3DeclineApptBtn") && state.trackedBooking) {
      $("v3DeclineApptBtn").onclick = async () => {
        try {
          const b = state.trackedBooking;
          const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/respond-appointment`, {
            method: "POST",
            body: JSON.stringify({ decision: "decline", tracking_secret: b.tracking_secret || "" }),
          });
          state.trackedBooking = res.booking;
          showToast("Appointment declined — you can now choose another workshop.");
          render();
        } catch (err) { showToast(err.message, true); }
      };
    }

    const sendSvChoice = async (choice) => {
      const b = state.trackedBooking;
      if (!b) return;
      if (choice === "APPROVE_SECOND_VISIT" && !$("v3SvConsentChk")?.checked) {
        return showToast("Please accept the second-visit consent checkbox.", true);
      }
      try {
        const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/second-visit-response`, {
          method: "POST",
          body: JSON.stringify({
            choice,
            updated_consent_accepted: true,
            tracking_secret: b.tracking_secret || "",
          }),
        });
        state.trackedBooking = res.booking;
        showToast("Second-visit decision saved!");
        render();
      } catch (err) { showToast(err.message, true); }
    };
    if ($("v3SvApproveBtn")) $("v3SvApproveBtn").onclick = () => sendSvChoice("APPROVE_SECOND_VISIT");
    if ($("v3SvTowBtn")) $("v3SvTowBtn").onclick = () => sendSvChoice("REQUEST_TOWING_QUOTE");
    if ($("v3SvDeclineBtn")) $("v3SvDeclineBtn").onclick = () => sendSvChoice("DECLINE_REPAIR");

    if ($("v3AckHandoverBtn") && state.trackedBooking) {
      $("v3AckHandoverBtn").onclick = async () => {
        try {
          const b = state.trackedBooking;
          const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/ack-handover`, {
            method: "POST",
            body: JSON.stringify({
              test_drive_authorized: Boolean($("v3TestDriveChk")?.checked),
              tracking_secret: b.tracking_secret || "",
            }),
          });
          state.trackedBooking = res.booking;
          showToast("Vehicle handover condition acknowledged!");
          render();
        } catch (err) { showToast(err.message, true); }
      };
    }

    if ($("v3ApplyVoucherBtn") && state.trackedBooking) {
      $("v3ApplyVoucherBtn").onclick = async () => {
        const vc = $("v3VoucherInput").value.trim();
        if (!vc) return showToast("Enter a voucher code.", true);
        try {
          const b = state.trackedBooking;
          const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/apply-voucher`, {
            method: "POST",
            body: JSON.stringify({ voucher_code: vc, tracking_secret: b.tracking_secret || "" }),
          });
          state.trackedBooking = res.booking;
          showToast("Voucher discount applied!");
          render();
        } catch (err) { showToast(err.message, true); }
      };
    }

    if ($("v3ApproveQuoteBtn") && state.trackedBooking) {
      $("v3ApproveQuoteBtn").onclick = async () => {
        if (!$("v3QuoteConsentChk")?.checked) return showToast("Please check consent first.", true);
        try {
          const res = await api(`/api/bookings/${encodeURIComponent(state.trackedBooking.booking_code)}/quote-response`, {
            method: "POST",
            body: JSON.stringify({ action: "approve", updated_consent_accepted: true, tracking_secret: state.trackedBooking.tracking_secret || "" }),
          });
          state.trackedBooking = res.booking;
          showToast("Quotation approved! Workshop can proceed with work.");
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
    if ($("v3RejectQuoteBtn") && state.trackedBooking) {
      $("v3RejectQuoteBtn").onclick = async () => {
        try {
          const res = await api(`/api/bookings/${encodeURIComponent(state.trackedBooking.booking_code)}/quote-response`, {
            method: "POST",
            body: JSON.stringify({ action: "reject", note: "Customer declined additional charges", tracking_secret: state.trackedBooking.tracking_secret || "" }),
          });
          state.trackedBooking = res.booking;
          showToast("Additional charges declined.");
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
    if ($("v3SubmitPayBtn") && state.trackedBooking) {
      $("v3SubmitPayBtn").onclick = async () => {
        try {
          const res = await api(`/api/bookings/${encodeURIComponent(state.trackedBooking.booking_code)}/submit-payment`, {
            method: "POST",
            body: JSON.stringify({
              payment_method: $("v3PayMethod").value,
              transaction_ref: $("v3PayTxRef").value.trim(),
              tracking_secret: state.trackedBooking.tracking_secret || "",
            }),
          });
          state.trackedBooking = res.booking;
          showToast("Payment submitted cleanly!");
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
    if ($("v3SendChatBtn") && state.trackedBooking) {
      $("v3SendChatBtn").onclick = async () => {
        const msg = $("v3ChatInput").value.trim();
        if (!msg) return;
        try {
          await api(`/api/bookings/${encodeURIComponent(state.trackedBooking.booking_code)}/messages`, {
            method: "POST",
            body: JSON.stringify({ message: msg, tracking_secret: state.trackedBooking.tracking_secret || "" }),
          });
          await loadTrackBooking(state.trackedBooking.booking_code, state.trackedBooking.tracking_secret || "");
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
    if ($("v3SubmitRateBtn") && state.trackedBooking) {
      $("v3SubmitRateBtn").onclick = async () => {
        try {
          const res = await api(`/api/bookings/${encodeURIComponent(state.trackedBooking.booking_code)}/rate`, {
            method: "POST",
            body: JSON.stringify({
              rating: Number($("v3RateScore").value),
              comment: $("v3RateComment").value.trim(),
              tracking_secret: state.trackedBooking.tracking_secret || "",
            }),
          });
          state.trackedBooking = res.booking;
          showToast("Thank you for reviewing this workshop!");
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
    if ($("v3OpenComplaintBtn") && state.trackedBooking) {
      $("v3OpenComplaintBtn").onclick = () => {
        const b = state.trackedBooking;
        openModal(`Report Issue / Dispute (${b.booking_code})`, `
          <div class="field">
            <label for="v3CompCat">Issue Category</label>
            <select id="v3CompCat">
              <option value="BILLING_DISPUTE">Billing / Overcharge Dispute</option>
              <option value="WORK_QUALITY">Work Quality Issue</option>
              <option value="DELAY">Severe Delay / No Show</option>
              <option value="BEHAVIOR">Misconduct / Safety Concern</option>
            </select>
          </div>
          <div class="field">
            <label for="v3CompDesc">Description *</label>
            <textarea id="v3CompDesc" rows="3" placeholder="Explain clearly what happened..."></textarea>
          </div>
          <button type="button" class="btn btn-primary btn-block" id="v3SubmitCompBtn">Submit Report to MECH Admin</button>
        `);
        $("v3SubmitCompBtn").onclick = async () => {
          try {
            const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/complaints`, {
              method: "POST",
              body: JSON.stringify({
                category: $("v3CompCat").value,
                description: $("v3CompDesc").value.trim(),
                tracking_secret: b.tracking_secret || "",
              }),
            });
            state.trackedBooking = res.booking;
            closeModal();
            showToast("Report submitted to MECH Admin!");
            render();
          } catch (err) { showToast(err.message, true); }
        };
      };
    }
    if ($("v3OpenWarrantyBtn") && state.trackedBooking) {
      $("v3OpenWarrantyBtn").onclick = () => {
        const b = state.trackedBooking;
        openModal(`Submit Warranty Claim (${b.booking_code})`, `
          <div class="field">
            <label for="v3WarDesc">Describe recurring problem *</label>
            <textarea id="v3WarDesc" rows="3" placeholder="Describe the recurring issue covered under service warranty..."></textarea>
          </div>
          <button type="button" class="btn btn-primary btn-block" id="v3SubmitWarBtn">Submit Warranty Claim</button>
        `);
        $("v3SubmitWarBtn").onclick = async () => {
          try {
            const res = await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/warranty-claim`, {
              method: "POST",
              body: JSON.stringify({
                issue_description: $("v3WarDesc").value.trim(),
                tracking_secret: b.tracking_secret || "",
              }),
            });
            state.trackedBooking = res.booking;
            closeModal();
            showToast("Warranty claim logged cleanly!");
            render();
          } catch (err) { showToast(err.message, true); }
        };
      };
    }

    // My Vehicles Events
    if ($("v3AddVehSubmitBtn")) {
      $("v3AddVehSubmitBtn").onclick = async () => {
        try {
          let pData = "";
          const f = $("v3NewVehPhoto")?.files?.[0];
          if (f) pData = await compressImageToWebpDataUrl(f, 960, 0.78);
          await api("/api/customer/vehicles", {
            method: "POST",
            body: JSON.stringify({
              vehicle_type: $("v3NewVehType").value,
              brand_model: $("v3NewVehModel").value.trim(),
              plate_number: $("v3NewVehPlate").value.trim(),
              year: $("v3NewVehYear").value.trim(),
              odometer_km: $("v3NewVehOdo").value,
              next_oil_km: $("v3NewVehOil").value,
              tax_token_expiry: $("v3NewVehTax").value,
              photo_data: pData,
            }),
          });
          showToast("Vehicle saved with auto-loaded specs!");
          await bootstrapData(true);
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    }
    document.querySelectorAll("[data-del-veh]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/customer/vehicles/${btn.getAttribute("data-del-veh")}`, { method: "DELETE" });
          showToast("Vehicle removed.");
          await bootstrapData(true);
          render();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });
    document.querySelectorAll("[data-book-this-veh]").forEach((btn) => {
      btn.onclick = () => {
        const vid = Number(btn.getAttribute("data-book-this-veh"));
        const v = (state.me?.vehicles || []).find((x) => Number(x.id) === vid);
        if (v) {
          state.wizard.vehicle_profile_id = v.id;
          state.wizard.vehicle_type = v.vehicle_type;
          state.wizard.vehicle_model = v.brand_model;
          state.wizard.using_another_vehicle = false;
          state.wizard.step = 1;
          navigateToView("wizard", { silent: true });
        }
      };
    });

    // History Open Details
    document.querySelectorAll("[data-open-hist]").forEach((btn) => {
      btn.onclick = () => {
        const code = btn.getAttribute("data-open-hist");
        const found = (state.me?.history || []).find((x) => x.booking_code === code);
        if (found) {
          state.trackedBooking = found;
          navigateToView("track", { silent: true });
        }
      };
    });

    // Memberships
    document.querySelectorAll("[data-sub-plan]").forEach((btn) => {
      btn.onclick = async () => {
        const plan = btn.getAttribute("data-sub-plan");
        const price = Number(btn.getAttribute("data-plan-price") || 0);
        if (!state.me?.authenticated) {
          showToast(tLabel("Please sign in first to subscribe."), true);
          window.location.href = "/login?next=" + encodeURIComponent("/?view=membership");
          return;
        }
        if (price <= 0) {
          try {
            await api("/api/customer/membership", { method: "POST", body: JSON.stringify({ plan }) });
            showToast("Switched to Free plan.");
            await bootstrapData(true);
            render();
          } catch (err) { showToast(err.message, true); }
          return;
        }
        openModal(`Subscribe to ${plan.toUpperCase()} Plan (${bdt(price)}/mo)`, `
          <div class="field"><label for="v3MemPayMethod">Payment Method</label><select id="v3MemPayMethod"><option value="bKash_Manual">bKash</option><option value="Nagad_Manual">Nagad</option><option value="Cash_Next_Visit">Pay Cash on Next Visit</option></select></div>
          <div class="field"><label for="v3MemTxRef">Transaction ID (if bKash/Nagad)</label><input id="v3MemTxRef" type="text" placeholder="e.g. BK991122" /></div>
          <button type="button" class="btn btn-primary btn-block" id="v3ConfirmMemBtn">Submit Upgrade Request</button>
        `);
        $("v3ConfirmMemBtn").onclick = async () => {
          try {
            await api("/api/customer/membership", {
              method: "POST",
              body: JSON.stringify({
                plan,
                payment_method: $("v3MemPayMethod").value,
                transaction_ref: $("v3MemTxRef").value.trim(),
              }),
            });
            closeModal();
            showToast("Membership upgrade submitted for Admin verification!");
            await bootstrapData(true);
            render();
          } catch (err) { showToast(err.message, true); }
        };
      };
    });

    // Profile
    if ($("v3SaveProfBtn")) {
      $("v3SaveProfBtn").onclick = async () => {
        try {
          const z = $("v3ProfZone").value;
          const addr = $("v3ProfAddr").value.trim();
          const lbl = $("v3ProfHomeLabel").value.trim() || "Home";
          await api("/api/customer/profile", {
            method: "PATCH",
            body: JSON.stringify({
              name: $("v3ProfName").value.trim(),
              phone: $("v3ProfPhone").value.trim(),
              email: $("v3ProfEmail").value.trim(),
              default_zone: z,
              default_address: addr,
              saved_addresses: addr ? [{ label: lbl, zone: z, address: addr }] : [],
            }),
          });
          showToast("Profile updated!");
          await bootstrapData(true);
          render();
        } catch (err) { showToast(err.message, true); }
      };
    }
    if ($("v3LogoutBtn")) {
      $("v3LogoutBtn").onclick = async () => {
        try { sessionStorage.removeItem("mech_home_boot_v1"); } catch (_) {}
        await api("/api/logout", { method: "POST", body: JSON.stringify({}) }).catch(() => {});
        window.location.reload();
      };
    }
  }

  async function refreshNotifications() {
    if (!state.me?.authenticated) return;
    try {
      const data = await api("/api/notifications");
      state.notifications = data.notifications || [];
      state.unreadCount = Number(data.unread_count || 0);
      renderHeaderAuth();
    } catch {}
  }

  const HOME_BOOT_CACHE_KEY = "mech_home_boot_v1";

  function applyBootstrapBundle(bundle) {
    if (!bundle) return;
    state.me = bundle.me || null;
    state.catalog = bundle.catalog || null;
    state.ads = Array.isArray(bundle.ads) ? bundle.ads : (bundle.ads?.ads || []);
    state.reviewsData = bundle.reviews || null;
    state.authConfig = bundle.auth_config || null;
    state.availableAreas = bundle.discover?.available_areas || [];
    state.homeWorkshops = bundle.discover?.workshops || [];
    const bizPhone = String(state.authConfig?.whatsapp_business_phone || "01700000000").trim();
    const fPhoneTxt = $("v3FooterPhoneText");
    const fPhoneLink = $("v3FooterPhoneLink");
    if (fPhoneTxt) fPhoneTxt.textContent = bizPhone;
    if (fPhoneLink) fPhoneLink.href = `tel:${bizPhone.replace(/\s+/g, "")}`;
    if (state.me && state.me.authenticated && state.me.active_booking) {
      state.trackedBooking = state.me.active_booking;
    }
  }

  function hydrateHomeFromInlineMeta() {
    try {
      const meta = document.querySelector('meta[name="mech-boot"]');
      const raw = meta?.getAttribute("content");
      if (!raw) return false;
      const bundle = JSON.parse(raw);
      if (!bundle || (!bundle.catalog && !bundle.discover)) return false;
      applyBootstrapBundle(bundle);
      try {
        sessionStorage.setItem(HOME_BOOT_CACHE_KEY, JSON.stringify({ ts: Date.now(), bundle }));
      } catch (_) {}
      return true;
    } catch {
      return false;
    }
  }

  function hydrateHomeFromCache() {
    try {
      const raw = sessionStorage.getItem(HOME_BOOT_CACHE_KEY);
      if (!raw) return false;
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.ts || Date.now() - parsed.ts > 300000 || !parsed.bundle) return false;
      applyBootstrapBundle(parsed.bundle);
      return true;
    } catch {
      return false;
    }
  }

  async function bootstrapData(skipInitialNav = false) {
    let bundle = await api("/api/bootstrap").catch(() => null);
    if (!bundle || (!bundle.catalog && !bundle.discover)) {
      const [meRes, catRes, adsRes, revRes, cfgRes, discRes] = await Promise.all([
        api("/api/me").catch(() => null),
        api("/api/catalog").catch(() => null),
        api("/api/ads").catch(() => null),
        api("/api/reviews").catch(() => null),
        api("/api/auth/config").catch(() => null),
        api("/api/workshops/discover?radius_km=0").catch(() => null),
      ]);
      bundle = { me: meRes, catalog: catRes, ads: adsRes, reviews: revRes, auth_config: cfgRes, discover: discRes };
    }
    applyBootstrapBundle(bundle);
    try {
      sessionStorage.setItem(HOME_BOOT_CACHE_KEY, JSON.stringify({ ts: Date.now(), bundle }));
    } catch (_) {}

    if (state.me && state.me.authenticated) {
      refreshNotifications();
    } else if (!skipInitialNav) {
      const ref = getLocalBookingRef();
      if (ref && ref.booking_code) {
        api(`/api/bookings/track?code=${encodeURIComponent(ref.booking_code)}&secret=${encodeURIComponent(ref.tracking_secret || "")}`)
          .then((d) => { state.trackedBooking = d.booking; renderRecoveryBanner(); })
          .catch(() => clearLocalBookingRef());
      }
    }
  }

  async function init() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    const qs = new URLSearchParams(window.location.search);
    const initialView = qs.get("view") || "";
    if (["wizard", "vehicles", "track", "history", "membership", "profile"].includes(initialView)) {
      setActiveNav(initialView);
    }
    if (qs.get("share") && qs.get("secret")) {
      setActiveNav("share");
      try {
        const res = await api(`/api/bookings/share?code=${encodeURIComponent(qs.get("share"))}&secret=${encodeURIComponent(qs.get("secret"))}`);
        state.sharedSummary = res.share;
      } catch (err) {
        showToast(err.message, true);
        setActiveNav("home");
      }
    }

    if (!qs.get("share") && hydrateHomeFromInlineMeta()) {
      render();
      if (initialView) scrollToTopInstant();
      if (state.me?.authenticated) refreshNotifications();
      else {
        const ref = getLocalBookingRef();
        if (ref && ref.booking_code) {
          api(`/api/bookings/track?code=${encodeURIComponent(ref.booking_code)}&secret=${encodeURIComponent(ref.tracking_secret || "")}`)
            .then((d) => { state.trackedBooking = d.booking; renderRecoveryBanner(); })
            .catch(() => clearLocalBookingRef());
        }
      }
    } else if (!qs.get("share") && hydrateHomeFromCache()) {
      render();
      if (initialView) scrollToTopInstant();
      bootstrapData().then(() => render()).catch(() => {});
    } else {
      await bootstrapData();
      render();
      if (initialView) scrollToTopInstant();
    }

    document.querySelectorAll("[data-v3-view]").forEach((btn) => {
      btn.onclick = () => {
        const targetView = btn.getAttribute("data-v3-view");
        navigateToView(targetView, { resetWizard: targetView === "wizard" });
      };
    });
    if ($("v3LangToggleBtn")) {
      $("v3LangToggleBtn").onclick = () => {
        if (window.MECH_I18N) {
          const cur = window.MECH_I18N.getLang();
          window.MECH_I18N.setLang(cur === "bn" ? "en" : "bn");
          render();
        }
      };
    }
    if ($("openPartnerApplyBtn")) $("openPartnerApplyBtn").onclick = openPartnerApplyModal;
    if ($("v3FooterPartnerBtn")) $("v3FooterPartnerBtn").onclick = openPartnerApplyModal;
    if ($("v3FooterWaBtn")) $("v3FooterWaBtn").onclick = openWhatsAppBookingModal;
    if ($("v3FooterWaIconBtn")) $("v3FooterWaIconBtn").onclick = openWhatsAppBookingModal;
    document.querySelectorAll("[data-footer-mode]").forEach((btn) => {
      btn.onclick = () => {
        state.wizard.service_mode = btn.getAttribute("data-footer-mode");
        navigateToView("wizard", { resetWizard: true });
      };
    });
    document.querySelectorAll("[data-footer-view]").forEach((btn) => {
      btn.onclick = () => {
        const targetView = btn.getAttribute("data-footer-view");
        navigateToView(targetView, { resetWizard: targetView === "wizard" });
      };
    });
    if ($("v3FooterTermsBtn")) {
      $("v3FooterTermsBtn").onclick = () => openModal("Inspection & Transparent Billing Terms", `
        <p style="margin:0 0 8px;font-size:13.5px;">Customers choose their preferred independent workshop directly on MECH. Initial estimates cover disclosed visit fees and selected repair issues.</p>
        <p style="margin:0;font-size:13.5px;">Any revised spare parts, additional labour, or second-visit transportation must be itemized by the workshop and explicitly approved by you before work begins.</p>
      `);
    }
    if ($("v3FooterWarrantyBtn")) {
      $("v3FooterWarrantyBtn").onclick = () => openModal("MECH Service Warranty Policy", `
        <p style="margin:0 0 8px;font-size:13.5px;">Completed repairs carry workmanship warranty based on your membership plan (Basic: 3 days, Silver/Gold/Platinum: extended protection).</p>
        <p style="margin:0;font-size:13.5px;">Submit warranty claims directly from Track Job / Work History inside your warranty window for Admin &amp; Workshop review.</p>
      `);
    }
    if ($("v3ModalCloseBtn")) $("v3ModalCloseBtn").onclick = closeModal;
    if ($("v3NotifBtn")) {
      $("v3NotifBtn").onclick = () => {
        const dr = $("v3NotifDrawer");
        const list = $("v3NotifList");
        list.innerHTML = state.notifications.length === 0
          ? `<div style="font-size:13px;color:#536B82;">No notifications yet.</div>`
          : state.notifications.map((n) => `
            <div class="v3-spec-card" style="margin:0;${n.is_read ? "" : "border-color:#B84218;"}" data-i18n-skip="1">
              <strong style="font-size:13px;">${esc(n.title)}</strong>
              <div style="font-size:12px;color:#536B82;margin-top:2px;">${esc(n.message)}</div>
            </div>
          `).join("");
        dr.style.display = dr.style.display === "flex" ? "none" : "flex";
      };
    }
    if ($("v3CloseNotifBtn")) $("v3CloseNotifBtn").onclick = () => { $("v3NotifDrawer").style.display = "none"; };
    if ($("v3MarkReadBtn")) {
      $("v3MarkReadBtn").onclick = async () => {
        await api("/api/notifications/read", { method: "POST", body: JSON.stringify({}) }).catch(() => {});
        state.unreadCount = 0;
        renderHeaderAuth();
      };
    }

    // Live polling every 12s when on tracking tab or signed in
    state.pollTimer = setInterval(() => {
      if (state.view === "track" && state.trackedBooking?.booking_code) {
        loadTrackBooking(state.trackedBooking.booking_code, state.trackedBooking.tracking_secret || "");
      } else if (state.me?.authenticated) {
        refreshNotifications();
      }
    }, 12000);
  }

  window.addEventListener("DOMContentLoaded", init);
})();
