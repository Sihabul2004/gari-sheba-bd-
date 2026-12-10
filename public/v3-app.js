/* MECH v3 Parallel Marketplace Application — Customer-Selected Workshops & Guest-First 4-Step Flow */
(function () {
  "use strict";

  const ZONE_COORDS = {
    bashundhara: { label: "Bashundhara R/A", lat: 23.8191, lng: 90.4368 },
    "300ft": { label: "300 Feet Corridor", lat: 23.8355, lng: 90.4712 },
    "100ft": { label: "100 Feet Corridor", lat: 23.7979, lng: 90.4495 },
    dhanmondi: { label: "Dhanmondi", lat: 23.7465, lng: 90.3760 },
  };

  const LOCAL_KEY = "mech_v3_active_booking";

  const state = {
    view: "home", // home | wizard | track | vehicles | history | membership | profile | share
    me: null,
    catalog: null,
    notifications: [],
    unreadCount: 0,
    trackedBooking: null,
    sharedSummary: null,
    wizard: {
      step: 1, // 1: vehicle+problems, 2: gps+location, 3: 20km workshops, 4: confirm
      service_mode: "home", // roadside | home | in_workshop
      vehicle_type: "car",
      vehicle_profile_id: null,
      using_another_vehicle: false,
      vehicle_model: "",
      matched_spec: null,
      selected_issues: [], // problem IDs
      unknown_diagnosis: false,
      parts_supplied_by: "workshop", // workshop | customer
      issue_notes: "",
      zone: "bashundhara",
      address_text: "",
      lat: null,
      lng: null,
      gps_label: "",
      radius_km: 20,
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
      const raw = localStorage.getItem(LOCAL_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function clearLocalBookingRef() {
    try {
      localStorage.removeItem(LOCAL_KEY);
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

  function setActiveNav(view) {
    state.view = view;
    document.querySelectorAll("[data-v3-view]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-v3-view") === view);
    });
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
        setActiveNav("profile");
        render();
      };
      if (notifBtn) notifBtn.style.display = "inline-flex";
      const badge = $("v3NotifBadge");
      if (badge) {
        badge.style.display = state.unreadCount > 0 ? "inline-block" : "none";
        badge.textContent = String(state.unreadCount);
      }
    } else {
      btn.href = "/login?next=/v3";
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
    const isSettled = active && ["COMPLETED", "CANCELLED", "CLOSED_WITHOUT_REPAIR", "REFUNDED"].includes(active.status) && active.payment_status === "PAID";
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

  function renderHome() {
    const u = state.me?.user || {};
    const vCount = (state.me?.vehicles || []).length;
    return `
      <section class="v3-hero-head">
        <div class="v3-hero-pill">${icon("shield", 14)} Choose Your Verified Dhaka Workshop Directly</div>
        <h1 class="v3-hero-title">Book a Trusted Garage in 4 Simple Steps</h1>
        <p class="v3-hero-sub">
          ${state.me?.authenticated
            ? `Welcome back, <strong data-i18n-skip="1">${esc(u.name || state.me.username)}</strong>! You have <strong>${vCount}</strong> vehicle(s) in your garage for 1-tap booking.`
            : `No login required for SOS or quick bookings. Compare verified car & motorcycle workshops within 20 km by rating, area, and transparent pricing.`}
        </p>
      </section>

      <section class="v3-mode-grid">
        <button type="button" class="v3-mode-card v3-mode-sos" data-start-mode="roadside">
          <div>
            <span class="v3-mode-badge v3-badge-sos">${icon("zap", 13)} Instant SOS</span>
            <h2 class="v3-mode-title">SOS Emergency Rescue</h2>
            <p class="v3-mode-desc">Stuck on the road? No login needed. Share GPS, pick an open nearby workshop within 20 km, and request urgent mechanic dispatch.</p>
          </div>
          <div class="v3-mode-cta" style="color:#DC2626;">
            <span>Get Immediate Help (8 AM–11 PM)</span>
            ${icon("chevron-right", 16)}
          </div>
        </button>

        <button type="button" class="v3-mode-card v3-mode-home" data-start-mode="home">
          <div>
            <span class="v3-mode-badge v3-badge-home">${icon("home", 13)} Doorstep Visit</span>
            <h2 class="v3-mode-title">In-Home / Parking Service</h2>
            <p class="v3-mode-desc">Mechanic comes to your house, apartment basement, or office parking at your chosen Dhaka time slot.</p>
          </div>
          <div class="v3-mode-cta" style="color:#B84218;">
            <span>Choose Home Workshop</span>
            ${icon("chevron-right", 16)}
          </div>
        </button>

        <button type="button" class="v3-mode-card v3-mode-shop" data-start-mode="in_workshop">
          <div>
            <span class="v3-mode-badge v3-badge-shop">${icon("wrench", 13)} ৳0 Visit Fee</span>
            <h2 class="v3-mode-title">In-Workshop Bay Booking</h2>
            <p class="v3-mode-desc">Drive directly to your selected Dhaka workshop bay with an upfront problem quote and reserved slot.</p>
          </div>
          <div class="v3-mode-cta" style="color:#232B32;">
            <span>Reserve Workshop Bay</span>
            ${icon("chevron-right", 16)}
          </div>
        </button>
      </section>

      <section class="v3-grid-2">
        <div class="v3-track-panel">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">
            <h3 style="margin:0;font-size:16px;">Already Booked? Track Live Status</h3>
            <span class="v3-tag">${icon("lock", 12)} 4-Digit OTP Protected</span>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="v3HomeTrackCode" type="text" placeholder="Enter Booking Code (e.g. MECH-1001)" value="${esc(state.trackSearchInput)}" style="flex:1;min-width:190px;" />
            <button type="button" class="btn btn-primary btn-sm" id="v3HomeTrackBtn">Track Now</button>
          </div>
        </div>

        <div class="v3-track-panel">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
            <h3 style="margin:0;font-size:16px;">Own a Dhaka Garage? Join MECH</h3>
            <span class="v3-tag v3-tag-green">Zero Listing Fee</span>
          </div>
          <p style="margin:0 0 12px;font-size:13px;color:#536B82;">Receive direct Car & Bike service bookings in Bashundhara R/A, 300ft, 100ft & Dhanmondi with instant bKash/Nagad/Cash payouts.</p>
          <button type="button" class="btn btn-secondary btn-sm" id="v3HomePartnerBtn">Apply as Partner Workshop</button>
        </div>
      </section>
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
    const services = (state.catalog?.services || []).filter((s) => s.vehicle === w.vehicle_type);

    let stepBody = "";
    if (w.step === 1) {
      stepBody = `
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
                      <div style="font-weight:700;font-size:14px;" data-i18n-skip="1">${esc(v.brand_model)}</div>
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
            <div class="v3-chip-grid">
              ${services.map((s) => {
                const picked = w.selected_issues.includes(s.id);
                return `
                  <button type="button" class="v3-chip ${picked ? "selected" : ""}" data-toggle-issue="${esc(s.id)}">
                    <span data-i18n-skip="1">${esc(s.title)}</span>
                    <span class="v3-chip-price">${bdt(s.price)}</span>
                  </button>
                `;
              }).join("")}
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

        <div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary" id="v3WizCancelBtn">Cancel</button>
          <button type="button" class="btn btn-primary" id="v3Step1NextBtn">Next: GPS &amp; Location ${icon("chevron-right", 15)}</button>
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
            <label for="v3WizZone">Dhaka Service Area</label>
            <select id="v3WizZone">
              ${Object.entries(ZONE_COORDS).map(([k, info]) => `<option value="${k}" ${w.zone === k ? "selected" : ""}>${info.label}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label for="v3WizAddr">Exact Road / House / Pinpoint Landmark</label>
            <input id="v3WizAddr" type="text" placeholder="e.g. House 14, Road 6, Block C, Bashundhara R/A" value="${esc(w.address_text)}" required />
          </div>
        </div>

        <div style="display:flex;justify-content:space-between;gap:10px;">
          <button type="button" class="btn btn-secondary" id="v3Step2BackBtn">Back</button>
          <button type="button" class="btn btn-primary" id="v3Step2NextBtn">Find Open Workshops (${w.radius_km || "All"} km) ${icon("chevron-right", 15)}</button>
        </div>
      `;
    } else if (w.step === 3) {
      stepBody = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
          <div>
            <strong>${w.radius_km > 0 ? `Open Workshops Within ${w.radius_km} km` : "All Open Dhaka Workshops"}</strong>
            <div style="font-size:12.5px;color:#536B82;">Filtered strictly for: <strong>${w.vehicle_type.toUpperCase()}</strong> · <strong>${esc(modeTitleMap[w.service_mode])}</strong></div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            ${w.radius_km > 0 ? `<button type="button" class="btn btn-secondary btn-xs" id="v3ExpandDhakaBtn">Expand to All Dhaka</button>` : `<button type="button" class="btn btn-secondary btn-xs" id="v3Limit20KmBtn">Strict 20 km Only</button>`}
          </div>
        </div>

        ${w.workshops_loading ? `
          <div class="v3-skel-grid"><div class="v3-skel v3-skel-card"></div><div class="v3-skel v3-skel-card"></div></div>
        ` : w.workshops.length === 0 ? `
          <div class="v3-track-panel" style="text-align:center;padding:28px 18px;">
            <h3 style="margin:0 0 6px;">No open workshops found inside ${w.radius_km > 0 ? w.radius_km + " km" : "this filter"}</h3>
            <p style="margin:0 0 14px;font-size:13.5px;color:#536B82;">
              ${w.outside_radius_count > 0
                ? `${w.outside_radius_count} matching workshop(s) exist outside your ${w.radius_km} km radius in other Dhaka corridors.`
                : `Workshops matching this exact filter may currently be busy or offline.`}
            </p>
            <button type="button" class="btn btn-primary btn-sm" id="v3ExpandEmptyBtn">Expand to All Dhaka Workshops</button>
          </div>
        ` : `
          <div class="v3-shop-grid">
            ${w.workshops.map((sh) => {
              const coverStyle = sh.cover_path ? `background-image:url('${esc(sh.cover_path)}');` : "";
              const logoUrl = sh.logo_path || "/logo.jpg";
              const distLbl = sh.approx_distance_km != null ? `${sh.approx_distance_km} km away` : esc(sh.zone_label);
              const priceLbl = sh.matched_problem_price != null
                ? `Custom issue price: ${bdt(sh.matched_problem_price)}`
                : (w.service_mode === "in_workshop" ? `Inspection from ${bdt(sh.est_inspection_price)}` : `Visit fee est. ${bdt(sh.est_mode_price)}`);
              return `
                <article class="v3-shop-card">
                  <div class="v3-shop-cover" style="${coverStyle}">
                    <img src="${esc(logoUrl)}" alt="${esc(sh.shop_name)}" class="v3-shop-logo" />
                    <span class="v3-tag v3-tag-green" style="position:absolute;top:10px;right:10px;">
                      ${sh.verification_status === "VERIFIED" ? "Verified Partner" : "Listed Garage"}
                    </span>
                  </div>
                  <div class="v3-shop-body">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                      <h3 style="margin:0;font-size:16px;" data-i18n-skip="1">${esc(sh.shop_name)}</h3>
                      <span class="v3-tag" data-i18n-skip="1">${sh.review_count > 0 ? `${sh.avg_rating} ★ (${sh.review_count})` : "New workshop"}</span>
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
        `}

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
          ${steps.map((s) => `<div class="v3-step-pill ${w.step === s.num ? "active" : (w.step > s.num ? "done" : "")}">${s.title}</div>`).join("")}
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
            <a href="/v3" class="btn btn-primary btn-sm">Open Full MECH v3 Portal</a>
          </div>
        </div>
      `;
    }

    const searchBox = `
      <div class="v3-track-panel v3-no-print">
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
          <p style="color:#536B82;">Enter your booking code above, or return Home to book a mechanic.</p>
          <button type="button" class="btn btn-primary btn-sm" id="v3EmptyGoHomeBtn">Go to Home</button>
        </div>
      `;
    }

    const sh = b.assigned_shop || {};
    const pendingQ = b.pending_quotation;
    const isCompleted = b.status === "COMPLETED" && b.payment_status === "PAID";
    const shareUrl = `${window.location.origin}/v3?share=${encodeURIComponent(b.booking_code)}&secret=${encodeURIComponent(b.tracking_secret || "")}`;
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
          </div>
        </div>

        ${b.completion_code && !isCompleted ? `
          <div class="v3-otp-box" style="margin-bottom:14px;">
            <div>
              <strong style="font-size:13.5px;">Customer 4-Digit Completion OTP</strong>
              <div style="font-size:12px;color:#CBD5E1;">Share this OTP with the mechanic ONLY after repair inspection is satisfactory.</div>
            </div>
            <div class="v3-otp-code" data-i18n-skip="1">${esc(b.completion_code)}</div>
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

        <div class="v3-grid-2" style="margin-bottom:14px;">
          <div class="v3-spec-card">
            <strong style="font-size:13.5px;">Approved Billing Breakdown</strong>
            <div style="margin-top:6px;font-size:13px;line-height:1.6;">
              <div>Visit Fee: <strong>${bdt(b.visit_fee)}</strong></div>
              ${b.diagnosis_fee ? `<div>Diagnosis Fee: <strong>${bdt(b.diagnosis_fee)}</strong></div>` : ""}
              <div>Parts: <strong>${bdt(b.parts_cost)}</strong> · Labour: <strong>${bdt(b.labor_cost)}</strong></div>
              <div>Total Payable: <strong style="color:#B84218;font-size:16px;">${bdt(b.approved_total)}</strong> (${esc(b.payment_status)})</div>
            </div>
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
              ${b.repair_status === "REPAIR_COMPLETED" ? `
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
      </div>
      <div style="font-size:11.5px;color:#536B82;" data-i18n-skip="1">Share link: ${esc(shareUrl)}</div>
    `;
  }

  function renderVehiclesView() {
    if (!state.me?.authenticated) {
      return `
        <div class="v3-track-panel" style="text-align:center;padding:30px;">
          <h2>Sign in to manage My Vehicles</h2>
          <p style="color:#536B82;">Save multiple cars &amp; motorcycles with photos, auto-loaded specs, oil change km alerts, and Tax Token/Fitness expiry dates.</p>
          <a href="/login?next=/v3" class="btn btn-primary">Sign in / Continue with Google</a>
        </div>
      `;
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
          ${vehicles.length === 0 ? `<div style="color:#536B82;">No saved vehicles yet. Add your car or motorcycle below!</div>` : vehicles.map((v) => `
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
      return `<div class="v3-track-panel" style="text-align:center;padding:30px;"><h2>Sign in to view Work History</h2><a href="/login?next=/v3" class="btn btn-primary">Sign in / Gmail</a></div>`;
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
      return `
        <div class="v3-track-panel" style="text-align:center;padding:30px;">
          <h2>Sign in to Your MECH Profile</h2>
          <p style="color:#536B82;">Sign in with Gmail (1-tap) or create an OTP-verified customer account to save vehicles, addresses, and work history.</p>
          <a href="/login?next=/v3" class="btn btn-primary">Go to Sign In / Register</a>
        </div>
      `;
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
            <label for="v3ProfZone">Default Dhaka Area</label>
            <select id="v3ProfZone">${Object.entries(ZONE_COORDS).map(([k, i]) => `<option value="${k}" ${u.default_zone === k ? "selected" : ""}>${i.label}</option>`).join("")}</select>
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
      const zc = ZONE_COORDS[w.zone] || ZONE_COORDS.bashundhara;
      const lat = w.lat != null ? w.lat : zc.lat;
      const lng = w.lng != null ? w.lng : zc.lng;
      const params = new URLSearchParams({
        service_mode: w.service_mode,
        vehicle: w.vehicle_type,
        open_only: "1",
        radius_km: String(w.radius_km || 0),
        lat: String(lat),
        lng: String(lng),
        sort: "nearest",
      });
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
      openModal(sh.shop_name || "Workshop Profile", `
        <div data-i18n-skip="1">
          <div style="font-size:13px;color:#536B82;margin-bottom:8px;">${esc(sh.address || "")} · Hours: ${esc(sh.operating_hours || "8 AM–11 PM")}</div>
          <p style="margin:0 0 10px;font-size:13.5px;">${esc(sh.bio || "")}</p>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;">
            <span class="v3-tag v3-tag-green">${sh.review_count > 0 ? `${sh.avg_rating} ★ (${sh.review_count} reviews)` : "New workshop"}</span>
            ${sh.bkash_number ? `<span class="v3-tag">bKash: ${esc(sh.bkash_number)}</span>` : ""}
            ${sh.nagad_number ? `<span class="v3-tag">Nagad: ${esc(sh.nagad_number)}</span>` : ""}
          </div>
          <strong style="font-size:14px;">Customer Reviews (${revs.length})</strong>
          <div style="margin-top:8px;display:flex;flex-direction:column;gap:8px;">
            ${revs.length === 0 ? `<div style="color:#536B82;font-size:13px;">No reviews yet — verified reviews appear once completed bookings are rated.</div>` : revs.map((rv) => `
              <div class="v3-spec-card" style="margin:0;">
                <div style="display:flex;justify-content:space-between;"><strong>${esc(rv.customer_name)}</strong><span>${rv.rating_score} ★</span></div>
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

  function openPartnerApplyModal() {
    openModal("Apply as a Partner Workshop (Free Listing)", `
      <div class="form-grid-2">
        <div class="field"><label for="v3ApplyShopName">Workshop Name *</label><input id="v3ApplyShopName" type="text" placeholder="e.g. Dhaka Pro Motors" /></div>
        <div class="field"><label for="v3ApplyOwner">Owner Name *</label><input id="v3ApplyOwner" type="text" placeholder="Owner Full Name" /></div>
        <div class="field"><label for="v3ApplyPhone">Mobile Number (01XXXXXXXXX) *</label><input id="v3ApplyPhone" type="tel" placeholder="017XXXXXXXX" /></div>
        <div class="field"><label for="v3ApplyZone">Dhaka Zone *</label><select id="v3ApplyZone">${Object.entries(ZONE_COORDS).map(([k, i]) => `<option value="${k}">${i.label}</option>`).join("")}</select></div>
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

  function bindDynamicEvents() {
    // Home Mode Cards
    document.querySelectorAll("[data-start-mode]").forEach((btn) => {
      btn.onclick = () => {
        const w = state.wizard;
        w.service_mode = btn.getAttribute("data-start-mode");
        w.step = 1;
        w.selected_shop = null;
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
        setActiveNav("wizard");
        render();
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

    // Wizard Step 1
    if ($("v3SwitchModeHomeBtn")) $("v3SwitchModeHomeBtn").onclick = () => { setActiveNav("home"); render(); };
    if ($("v3WizCancelBtn")) $("v3WizCancelBtn").onclick = () => { setActiveNav("home"); render(); };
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
            // Pick nearest corridor center label cleanly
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
    if ($("v3Step2BackBtn")) $("v3Step2BackBtn").onclick = () => { state.wizard.step = 1; render(); };
    if ($("v3Step2NextBtn")) {
      $("v3Step2NextBtn").onclick = () => {
        if ($("v3WizZone")) state.wizard.zone = $("v3WizZone").value;
        if ($("v3WizAddr")) state.wizard.address_text = $("v3WizAddr").value.trim();
        if (state.wizard.address_text.length < 4) {
          return showToast("Please enter your street/road/house address (at least 4 characters).", true);
        }
        state.wizard.radius_km = 20;
        state.wizard.step = 3;
        discoverWorkshops();
      };
    }

    // Wizard Step 3
    if ($("v3ExpandDhakaBtn")) $("v3ExpandDhakaBtn").onclick = () => { state.wizard.radius_km = 0; discoverWorkshops(); };
    if ($("v3ExpandEmptyBtn")) $("v3ExpandEmptyBtn").onclick = () => { state.wizard.radius_km = 0; discoverWorkshops(); };
    if ($("v3Limit20KmBtn")) $("v3Limit20KmBtn").onclick = () => { state.wizard.radius_km = 20; discoverWorkshops(); };
    if ($("v3Step3BackBtn")) $("v3Step3BackBtn").onclick = () => { state.wizard.step = 2; render(); };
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

    // Wizard Step 4
    if ($("v3ChangeShopBtn")) $("v3ChangeShopBtn").onclick = () => { state.wizard.step = 3; render(); };
    if ($("v3Step4BackBtn")) $("v3Step4BackBtn").onclick = () => { state.wizard.step = 3; render(); };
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
        if ($("v3SchedDate")) w.scheduled_date = $("v3SchedDate").value;
        if ($("v3SchedSlot")) w.scheduled_slot = $("v3SchedSlot").value;
        if (!w.customer_name || !w.customer_phone) return showToast("Name and valid Bangladesh phone are required.", true);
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
    if ($("v3EmptyGoHomeBtn")) $("v3EmptyGoHomeBtn").onclick = () => { setActiveNav("home"); render(); };
    if ($("v3CopyShareBtn")) {
      $("v3CopyShareBtn").onclick = () => {
        const b = state.trackedBooking;
        const url = `${window.location.origin}/v3?share=${encodeURIComponent(b.booking_code)}&secret=${encodeURIComponent(b.tracking_secret || "")}`;
        navigator.clipboard?.writeText(url).catch(() => {});
        showToast("Read-only Family Share link copied!");
      };
    }
    if ($("v3PrintInvBtn")) $("v3PrintInvBtn").onclick = () => window.print();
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
          setActiveNav("wizard");
          render();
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
          setActiveNav("track");
          render();
        }
      };
    });

    // Memberships
    document.querySelectorAll("[data-sub-plan]").forEach((btn) => {
      btn.onclick = async () => {
        const plan = btn.getAttribute("data-sub-plan");
        const price = Number(btn.getAttribute("data-plan-price") || 0);
        if (!state.me?.authenticated) return showToast("Please sign in first to subscribe.", true);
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

  async function bootstrapData(skipInitialNav = false) {
    const [meRes, catRes] = await Promise.all([
      api("/api/me").catch(() => null),
      api("/api/catalog").catch(() => null),
    ]);
    state.me = meRes;
    state.catalog = catRes;
    if (meRes && meRes.authenticated) {
      if (meRes.active_booking) state.trackedBooking = meRes.active_booking;
      await refreshNotifications();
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

    await bootstrapData();
    render();

    document.querySelectorAll("[data-v3-view]").forEach((btn) => {
      btn.onclick = () => {
        setActiveNav(btn.getAttribute("data-v3-view"));
        render();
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
