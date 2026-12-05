let wsState = {
  lang: "en",
  shop: null,
  nearby: [],
  activeJobs: [],
  technicians: [],
  settlements: [],
  activeTab: "nearby",
  seenPopupCodes: new Set(),
  lastJobsSig: "",
  drafts: {},
};

const el = (id) => document.getElementById(id);

function badgeClass(st) {
  return `badge badge-${st || "pending"}`;
}

function getCsrf() {
  const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

function showToast(msg, isError = false) {
  const box = el("wsToast");
  box.textContent = msg;
  box.className = "notice-box " + (isError ? "notice-warn" : "notice-success");
  box.style.display = "block";
  setTimeout(() => (box.style.display = "none"), 4800);
}

async function wsFetch(url, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (opts.method && opts.method !== "GET") {
    headers["X-CSRF-Token"] = getCsrf();
  }
  const res = await fetch(url, { credentials: "same-origin", ...opts, headers });
  if (res.status === 401 || res.status === 403) {
    window.location.href = "/login";
    return null;
  }
  return res;
}

function playBeep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value = 880;
    gain.gain.value = 0.08;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    setTimeout(() => {
      osc.stop();
      ctx.close();
    }, 200);
  } catch (_) {}
}

function getDeviceCoords() {
  return new Promise((resolve) => {
    if (!navigator.geolocation) return resolve(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: Number(pos.coords.latitude.toFixed(6)), lng: Number(pos.coords.longitude.toFixed(6)) }),
      () => resolve(null),
      { timeout: 5000 }
    );
  });
}

function saveJobDraftsFromDom() {
  wsState.activeJobs.forEach((b) => {
    const code = b.booking_code;
    const pEl = el(`wsParts-${code}`);
    if (!pEl) return;
    wsState.drafts[code] = {
      parts: pEl.value,
      labor: el(`wsLabor-${code}`)?.value ?? "",
      insp: el(`wsInsp-${code}`)?.value ?? "",
      other: el(`wsOther-${code}`)?.value ?? "",
      reason: el(`wsReason-${code}`)?.value ?? "",
      otp: el(`wsOtp-${code}`)?.value ?? "",
      techId: el(`wsTechSel-${code}`)?.value ?? "",
      dirty: Boolean(pEl.dataset.dirty === "1"),
    };
  });
}

function hasActiveJobInteraction() {
  const container = el("activeJobsList");
  if (!container) return false;
  if (document.activeElement && container.contains(document.activeElement)) return true;
  const fileInputs = container.querySelectorAll('input[type="file"]');
  for (const fi of fileInputs) {
    if (fi.files && fi.files.length > 0) return true;
  }
  return false;
}

window.markQuoteDirty = function (code) {
  const pEl = el(`wsParts-${code}`);
  if (pEl) pEl.dataset.dirty = "1";
  updateWsQuotePreview(code);
};

window.updateWsQuotePreview = function (code) {
  const b = wsState.activeJobs.find((x) => x.booking_code === code);
  if (!b) return;
  const vf = Number(b.visit_fee || 0);
  const pc = Math.max(0, Number(el(`wsParts-${code}`)?.value || 0));
  const lc = Math.max(0, Number(el(`wsLabor-${code}`)?.value || 0));
  const ic = Math.max(0, Number(el(`wsInsp-${code}`)?.value || 0));
  const oc = Math.max(0, Number(el(`wsOther-${code}`)?.value || 0));
  const disc = Number(b.membership_discount || 0) + Number(b.voucher_discount || 0);
  const est = Math.max(0, vf + pc + lc + ic + oc - disc);
  const prevNode = el(`wsPreviewTotal-${code}`);
  if (prevNode) prevNode.textContent = `৳${est}`;
};

function renderBanner() {
  const s = wsState.shop;
  if (!s) return;
  const bn = wsState.lang === "bn";
  el("wsHeaderName").textContent = `${s.shop_name} • ${s.zone.toUpperCase()}`;
  el("wsVerBadge").textContent = s.verification_status;
  el("wsVerBadge").className = `badge ${s.verification_status === "VERIFIED" ? "badge-completed" : "badge-pending"}`;

  if (s.is_suspended) {
    el("wsVerifyNotice").style.display = "block";
    el("wsVerifyNotice").textContent = "⚠️ Your workshop is currently SUSPENDED by Admin. You cannot accept new requests.";
  } else if (s.verification_status !== "VERIFIED") {
    el("wsVerifyNotice").style.display = "block";
    el("wsVerifyNotice").textContent = `Verification status: ${s.verification_status}. Admin review is required for the Verified badge.`;
  } else {
    el("wsVerifyNotice").style.display = "none";
  }

  const online = Boolean(s.is_online);
  el("wsStatusBanner").classList.toggle("ws-online", online);
  el("radarDot").classList.toggle("offline", !online);
  el("wsStatusTitle").textContent = online
    ? bn ? "অনলাইন — ২৫ কিমি রেডিয়াসে রিকোয়েস্ট খুঁজছে" : "Online — Scanning 25 km Radius"
    : bn ? "অফলাইন — নতুন রিকোয়েস্ট বন্ধ" : "Offline — Not Receiving Requests";
  el("wsGpsCoords").textContent = s.lat != null ? `📍 GPS: ${Number(s.lat).toFixed(4)}, ${Number(s.lng).toFixed(4)}` : "";

  const btn = el("toggleOnlineBtn");
  btn.textContent = online ? (bn ? "অফলাইন হোন" : "Go Offline") : (bn ? "অনলাইন হোন (২৫ কিমি)" : "Go Online (25 km Radar)");
  btn.className = online ? "btn btn-outline btn-lg" : "btn btn-primary btn-lg";
}

function renderNearby() {
  const list = wsState.nearby;
  el("nearbyCountNum").textContent = String(list.length);

  if (!wsState.shop?.is_online) {
    el("nearbyRequestsList").innerHTML = `<div class="card-compact" style="grid-column:1/-1; text-align:center; color:var(--muted); padding:26px;">Go Online above to search for requests within 25 km.</div>`;
    return;
  }
  if (!list.length) {
    el("nearbyRequestsList").innerHTML = `<div class="card-compact" style="grid-column:1/-1; text-align:center; color:var(--muted); padding:26px;">Scanning 25 km radius... No pending requests right now.</div>`;
    return;
  }

  el("nearbyRequestsList").innerHTML = list
    .map(
      (b) => `
      <div class="card-compact" style="border: 1.5px solid var(--primary-border);">
        <div style="display:flex; justify-content:space-between; align-items:start; gap:8px;">
          <div>
            <strong>${b.booking_code}</strong>
            <div style="font-size:12px; color:var(--primary); font-weight:700;">📡 ${b.distance_km ?? "?"} km away</div>
          </div>
          <span class="badge badge-confirmed">${b.service_mode.replace("_", " ").toUpperCase()}</span>
        </div>
        <div style="margin:10px 0; font-size:13.5px;">
          <div><strong>${b.vehicle_type.toUpperCase()}</strong>${b.vehicle_model ? ` • ${b.vehicle_model}` : ""}</div>
          <div style="font-weight:600;">${b.issue_category}</div>
          <div style="font-size:12.5px; color:var(--muted); margin-top:4px;">📍 ${b.address_text}</div>
          <div style="font-size:13px; margin-top:6px;">Initial Est.: <strong>৳${b.total_bill}</strong></div>
        </div>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          <button type="button" class="btn btn-outline btn-sm" onclick="openDetailsModal('${b.booking_code}')">Details &amp; Phone</button>
          <button type="button" class="btn btn-primary btn-sm" onclick="acceptBooking('${b.booking_code}')">✓ Accept</button>
          <button type="button" class="btn btn-sm" style="background:#fee2e2;color:#991b1b;" onclick="rejectBooking('${b.booking_code}')">Decline</button>
        </div>
      </div>`
    )
    .join("");
}

function checkPopups() {
  if (!wsState.shop?.is_online || !wsState.nearby.length) return;
  const fresh = wsState.nearby.find((b) => !wsState.seenPopupCodes.has(b.booking_code));
  if (!fresh) return;
  wsState.seenPopupCodes.add(fresh.booking_code);
  playBeep();
  el("popupTitle").textContent = `${fresh.booking_code} — ${fresh.issue_category}`;
  el("popupDistance").textContent = `📡 ${fresh.distance_km ?? "?"} km away • ${fresh.service_mode.toUpperCase()} • ${fresh.vehicle_type.toUpperCase()}`;
  el("popupBody").innerHTML = `
    <div class="card-compact" style="background:var(--bg); margin-bottom:14px;">
      <div><strong>Customer:</strong> ${fresh.customer_name}</div>
      <div style="margin:4px 0;"><strong>Phone:</strong> <a href="tel:${fresh.customer_phone}" style="color:var(--blue); font-weight:700;">📞 ${fresh.customer_phone}</a></div>
      <div><strong>Location:</strong> ${fresh.address_text}</div>
      <div style="margin-top:6px;"><strong>Initial Estimate:</strong> ৳${fresh.total_bill}</div>
    </div>
    <div style="display:flex; gap:8px; justify-content:flex-end; flex-wrap:wrap;">
      <button type="button" class="btn btn-outline" onclick="el('incomingPopupModal').classList.remove('open'); openDetailsModal('${fresh.booking_code}')">Details</button>
      <button type="button" class="btn btn-sm" style="background:#fee2e2;color:#991b1b;" onclick="rejectBooking('${fresh.booking_code}', true)">Decline</button>
      <button type="button" class="btn btn-primary" onclick="acceptBooking('${fresh.booking_code}', true)">✓ Accept Job</button>
    </div>`;
  el("incomingPopupModal").classList.add("open");
}

window.openDetailsModal = function (code) {
  const b = wsState.nearby.find((x) => x.booking_code === code) || wsState.activeJobs.find((x) => x.booking_code === code);
  if (!b) return;
  el("detailsTitle").textContent = `${b.booking_code} — ${b.issue_category}`;
  el("detailsSub").textContent = `${b.zone.toUpperCase()} • ${b.status} • ${b.distance_km != null ? b.distance_km + " km away" : ""}`;
  el("detailsBody").innerHTML = `
    <div class="card-compact" style="background:var(--bg); margin-bottom:14px;">
      <div><strong>Customer:</strong> ${b.customer_name}</div>
      <div style="margin:6px 0;"><a href="tel:${b.customer_phone}" class="btn btn-primary btn-sm">📞 Call ${b.customer_phone}</a></div>
      <div><strong>Vehicle:</strong> ${b.vehicle_type.toUpperCase()} ${b.vehicle_model || ""}</div>
      <div><strong>Address:</strong> ${b.address_text} ${b.landmark ? `(${b.landmark})` : ""}</div>
      ${b.maps_url ? `<div style="margin-top:4px;"><a href="${b.maps_url}" target="_blank" style="color:var(--blue); font-weight:700;">🗺️ Open Google Maps Pin →</a></div>` : ""}
      ${b.issue_notes ? `<div style="margin-top:6px;"><strong>Notes:</strong> ${b.issue_notes}</div>` : ""}
    </div>
    ${b.before_photo_path ? `<div style="margin-bottom:12px;"><img src="${b.before_photo_path}" style="max-width:220px;border-radius:10px;border:1px solid var(--border);" /></div>` : ""}
  `;
  el("detailsModal").classList.add("open");
};

window.acceptBooking = async function (code, fromPopup = false) {
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}/accept`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "Could not accept", true);
  if (fromPopup) el("incomingPopupModal").classList.remove("open");
  showToast(`Accepted ${code}! Assign a technician and inspect before confirming/updating bill.`);
  switchWsTab("jobs");
  wsState.lastJobsSig = "";
  loadWorkshopData(false);
};

window.rejectBooking = async function (code, fromPopup = false) {
  const reason = prompt("Reason for declining/releasing this job:", "Technician unavailable") || "Declined";
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}/reject`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason }),
  });
  if (!res) return;
  if (fromPopup) el("incomingPopupModal").classList.remove("open");
  showToast(`Declined ${code}.`);
  wsState.lastJobsSig = "";
  loadWorkshopData(false);
};

function compressImageFile(file) {
  return new Promise((resolve) => {
    if (!file) return resolve("");
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const c = document.createElement("canvas");
        const sc = Math.min(1, 900 / img.width);
        c.width = Math.round(img.width * sc);
        c.height = Math.round(img.height * sc);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        resolve(c.toDataURL("image/jpeg", 0.78));
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  });
}

function renderJobs(fromPoll = false) {
  const jobs = wsState.activeJobs;
  el("jobsCountNum").textContent = String(jobs.length);

  const sig = JSON.stringify(
    jobs.map((b) => [
      b.booking_code,
      b.status,
      b.quote_status,
      b.current_quote_version,
      b.total_bill,
      b.proposed_total,
      b.pending_quotation?.status,
      b.pending_quotation?.customer_note,
      b.payment_status,
      b.otp_verified,
      b.assigned_technician_id,
      b.inspection_findings,
      b.additional_problems,
      b.before_photo_path,
      b.after_photo_path,
    ])
  ) + `|techs:${wsState.technicians.length}`;

  // Never overwrite the DOM while the workshop user is typing or holding a file selection!
  if (fromPoll && (sig === wsState.lastJobsSig || hasActiveJobInteraction())) {
    return;
  }
  saveJobDraftsFromDom();
  wsState.lastJobsSig = sig;

  if (!jobs.length) {
    el("activeJobsList").innerHTML = `<div class="card-compact" style="text-align:center; color:var(--muted); padding:28px;">No accepted jobs yet.</div>`;
    return;
  }

  el("activeJobsList").innerHTML = jobs
    .map((b) => {
      const code = b.booking_code;
      const pq = b.pending_quotation;
      const draft = wsState.drafts[code] || {};
      const selectedTech = draft.techId || b.assigned_technician_id || "";

      const techOpts = [
        `<option value="">-- Assign Technician --</option>`,
        ...wsState.technicians.map(
          (t) => `<option value="${t.id}" ${String(selectedTech) === String(t.id) ? "selected" : ""}>${t.name} (${t.verification_status})</option>`
        ),
      ].join("");

      const qHistoryHtml = (b.quotation_versions || [])
        .map(
          (q) => `<div style="font-size:12px; padding:4px 0; border-bottom:1px dashed var(--border);">
            <strong>V${q.version_num}</strong>: ৳${q.new_total}
            <span class="${badgeClass(q.status)}">${q.status}</span> — <em>${q.reason}</em>
            ${q.customer_consent_accepted ? `<span style="color:var(--teal); font-weight:700;">(✓ Customer Consent Confirmed)</span>` : ""}
            ${q.customer_note ? `<div style="color:#1e40af; margin-top:2px;">💬 Customer Note: "${q.customer_note}"</div>` : ""}
          </div>`
        )
        .join("");

      const qBlocked = b.quote_status === "PENDING_CUSTOMER" || b.quote_status === "REJECTED" || b.quote_status === "CLARIFICATION_REQUESTED";
      const isClosed = ["COMPLETED", "CANCELLED", "REJECTED", "REFUNDED"].includes(b.status) || ["PENDING_VERIFICATION", "VERIFIED"].includes(b.payment_status);

      const initParts = draft.dirty ? draft.parts : pq ? pq.parts_cost : b.parts_cost;
      const initLabor = draft.dirty ? draft.labor : pq ? pq.labor_cost : b.labor_cost;
      const initInsp = draft.dirty ? draft.insp : pq ? pq.inspection_charge || 0 : b.inspection_charge || 0;
      const initOther = draft.dirty ? draft.other : pq ? pq.other_charges || 0 : b.other_charges || 0;
      const initReason = draft.dirty ? draft.reason : "";

      const previewTotal = Math.max(
        0,
        Number(b.visit_fee || 0) +
          Number(initParts || 0) +
          Number(initLabor || 0) +
          Number(initInsp || 0) +
          Number(initOther || 0) -
          Number(b.membership_discount || 0) -
          Number(b.voucher_discount || 0)
      );

      const techFindingsHtml =
        b.inspection_findings || b.additional_problems
          ? `<div class="notice-box notice-info" style="margin-bottom:12px;">
              <strong>👷 Technician Field Inspection Report:</strong><br/>
              ${b.inspection_findings ? `<div>Findings: <strong>${b.inspection_findings}</strong></div>` : ""}
              ${b.additional_problems ? `<div>Extra Issues Found: <strong>${b.additional_problems}</strong></div>` : ""}
            </div>`
          : "";

      const pendingBannerHtml = pq
        ? `<div class="notice-box notice-warn" style="margin-bottom:12px;">
            ⏳ <strong>Awaiting Customer Updated Consent (V${pq.version_num}: ৳${pq.new_total}):</strong>
            Sent to customer with reason <em>"${pq.reason}"</em>. Repair &amp; completion stay paused until customer confirms consent.
            ${pq.customer_note ? `<div style="margin-top:4px; color:#1e40af; font-weight:700;">💬 Customer Clarification Question: "${pq.customer_note}" — You can send an updated quotation below with full details.</div>` : ""}
          </div>`
        : b.quote_status === "REJECTED"
          ? `<div class="notice-box notice-warn" style="margin-bottom:12px;">
              ⚠️ Customer rejected Quotation V${b.current_quote_version}. Active approved bill remains <strong>৳${b.total_bill}</strong>. Discuss with customer and submit a revised quotation below.
            </div>`
          : "";

      return `
      <div class="card-compact">
        <div style="display:flex; justify-content:space-between; align-items:start; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:12px; margin-bottom:14px;">
          <div>
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
              <strong style="font-size:18px;">${code}</strong>
              <span class="${badgeClass(b.status)}">${b.status}</span>
              <span class="${badgeClass(b.quote_status)}">Quote V${b.current_quote_version}: ${b.quote_status}</span>
            </div>
            <div style="font-size:13.5px; margin-top:4px;">
              <strong>${b.customer_name}</strong> • <a href="tel:${b.customer_phone}" style="color:var(--blue); font-weight:700;">📞 ${b.customer_phone}</a> • ${b.vehicle_type.toUpperCase()} ${b.vehicle_model || ""}
            </div>
            <div style="font-size:12.5px; color:var(--muted);">${b.issue_category} • 📍 ${b.address_text}</div>
          </div>
          <div style="text-align:right;">
            <div style="font-size:12px; color:var(--muted);">Approved Bill</div>
            <div style="font-size:22px; font-weight:800; color:var(--primary);">৳${b.total_bill}</div>
            ${pq ? `<div style="font-size:12.5px; font-weight:700; color:#c2410c;">Pending V${pq.version_num}: ৳${pq.new_total}</div>` : ""}
            <span class="${badgeClass(b.payment_status)}">Payment: ${b.payment_status}</span>
          </div>
        </div>

        ${techFindingsHtml}
        ${pendingBannerHtml}

        <!-- Technician Assignment & Progress -->
        <div style="display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-bottom:14px; padding:10px; background:var(--bg); border-radius:10px;">
          <select id="wsTechSel-${code}" style="width:auto; min-width:200px; padding:7px 10px;">${techOpts}</select>
          <button type="button" class="btn btn-dark btn-sm" onclick="assignTech('${code}')">Assign Tech</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="setJobStatus('${code}','EN_ROUTE')">En Route</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="setJobStatus('${code}','ARRIVED')">Arrived</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="setJobStatus('${code}','INSPECTION_IN_PROGRESS')">Inspecting</button>
          <button type="button" class="btn btn-primary btn-sm" onclick="setJobStatus('${code}','REPAIR_IN_PROGRESS')" ${qBlocked ? 'disabled title="Customer must approve pending quotation first"' : ""}>Start Repair</button>
        </div>

        <div class="form-row">
          <!-- Revised Quotation Builder -->
          <div style="background:var(--bg); padding:14px; border-radius:12px; border:1px solid var(--border);">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:10px;">
              <div style="font-weight:700; font-size:13.5px;">📝 Update Billing / Quotation (V${Number(b.current_quote_version) + 1})</div>
              <div style="font-size:12px; color:var(--muted);">Visit Fee: ৳${b.visit_fee}</div>
            </div>
            <div class="form-row">
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Parts Cost (৳)</label>
                <input type="number" id="wsParts-${code}" data-dirty="${draft.dirty ? "1" : "0"}" value="${initParts}" min="0" oninput="markQuoteDirty('${code}')" ${isClosed ? "disabled" : ""} />
              </div>
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Labor Cost (৳)</label>
                <input type="number" id="wsLabor-${code}" value="${initLabor}" min="0" oninput="markQuoteDirty('${code}')" ${isClosed ? "disabled" : ""} />
              </div>
            </div>
            <div class="form-row">
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Inspection Charge (৳)</label>
                <input type="number" id="wsInsp-${code}" value="${initInsp}" min="0" oninput="markQuoteDirty('${code}')" ${isClosed ? "disabled" : ""} />
              </div>
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Other Charges (৳)</label>
                <input type="number" id="wsOther-${code}" value="${initOther}" min="0" oninput="markQuoteDirty('${code}')" ${isClosed ? "disabled" : ""} />
              </div>
            </div>
            <div class="form-group" style="margin-bottom:8px;">
              <label class="form-label">Reason / Condition Details for Customer Consent *</label>
              <input type="text" id="wsReason-${code}" value="${initReason.replace(/"/g, "&quot;")}" oninput="markQuoteDirty('${code}')" placeholder="Explain exact parts/repair needed after inspection..." ${isClosed ? "disabled" : ""} />
            </div>
            <div style="display:flex; justify-content:space-between; align-items:center; background:#fff; padding:8px 10px; border-radius:8px; border:1px solid var(--border); margin-bottom:10px; font-size:13px;">
              <span>Proposed Customer Total (incl. visit &amp; discounts):</span>
              <strong id="wsPreviewTotal-${code}" style="font-size:16px; color:var(--primary);">৳${previewTotal}</strong>
            </div>
            <div style="display:flex; gap:8px; flex-wrap:wrap;">
              <button type="button" class="btn btn-primary btn-sm" onclick="submitRevisedQuote('${code}')" ${isClosed ? "disabled" : ""}>Send Updated Bill for Customer Consent</button>
              ${
                b.quote_status === "ESTIMATE" && !isClosed
                  ? `<button type="button" class="btn btn-outline btn-sm" onclick="confirmInitialEstimate('${code}')">✓ Confirm Estimate (৳${b.total_bill} — No Extra)</button>`
                  : ""
              }
            </div>
            <div style="margin-top:10px;">${qHistoryHtml}</div>
          </div>

          <!-- Photos & OTP Completion -->
          <div style="background:var(--bg); padding:14px; border-radius:12px; border:1px solid var(--border);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:10px;">📸 Before &amp; After Photos + Customer OTP</div>
            <div class="photo-compare-grid" style="margin-top:0; margin-bottom:10px;">
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11px; font-weight:700;">BEFORE PHOTO</div>
                <input type="file" accept="image/*" id="wsBef-${code}" style="font-size:11px; width:100%;" />
                ${b.before_photo_path ? `<img src="${b.before_photo_path}" />` : ""}
              </div>
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11px; font-weight:700;">AFTER PHOTO</div>
                <input type="file" accept="image/*" id="wsAft-${code}" style="font-size:11px; width:100%;" />
                ${b.after_photo_path ? `<img src="${b.after_photo_path}" />` : ""}
              </div>
            </div>
            <button type="button" class="btn btn-dark btn-sm" onclick="uploadWsPhotos('${code}')">Upload Photos</button>

            ${
              !b.otp_verified && b.status !== "COMPLETED"
                ? `<div style="margin-top:12px; padding-top:10px; border-top:1px dashed var(--border);">
                    <div style="font-size:12px; font-weight:700; margin-bottom:6px;">Ask Customer for 4-Digit OTP to Submit Completion:</div>
                    <div style="display:flex; gap:8px;">
                      <input type="text" maxlength="4" id="wsOtp-${code}" value="${(draft.otp || "").replace(/"/g, "&quot;")}" placeholder="4-digit OTP" style="max-width:130px; padding:7px 10px;" ${qBlocked ? "disabled" : ""} />
                      <button type="button" class="btn btn-primary btn-sm" onclick="submitCompletionOtp('${code}')" ${qBlocked ? "disabled" : ""}>Submit Completion</button>
                    </div>
                  </div>`
                : `<div class="notice-box notice-success" style="margin-top:10px; margin-bottom:0;">✓ OTP Verified (${b.status})</div>`
            }
          </div>
        </div>
      </div>`;
    })
    .join("");
}

window.assignTech = async function (code) {
  const tid = Number(el(`wsTechSel-${code}`).value || 0);
  if (!tid) return showToast("Select a technician first.", true);
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}/assign-technician`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ technician_id: tid }),
  });
  if (res && res.ok) {
    showToast(`Assigned technician to ${code}`);
    wsState.lastJobsSig = "";
    loadWorkshopData(false);
  }
};

window.setJobStatus = async function (code, status) {
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "Update failed", true);
  showToast(`Status updated to ${status}`);
  wsState.lastJobsSig = "";
  loadWorkshopData(false);
};

window.confirmInitialEstimate = async function (code) {
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}/confirm-estimate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "Failed to confirm estimate", true);
  delete wsState.drafts[code];
  wsState.lastJobsSig = "";
  showToast(`Confirmed initial estimate for ${code} — ready for repair!`);
  loadWorkshopData(false);
};

window.submitRevisedQuote = async function (code) {
  const reasonEl = el(`wsReason-${code}`);
  const reason = (reasonEl?.value || "").trim();
  if (!reason) {
    if (reasonEl) reasonEl.focus();
    return showToast("Please enter the mandatory reason explaining why the billing amount changed.", true);
  }
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}/quotations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      parts_cost: Number(el(`wsParts-${code}`).value || 0),
      labor_cost: Number(el(`wsLabor-${code}`).value || 0),
      inspection_charge: Number(el(`wsInsp-${code}`).value || 0),
      other_charges: Number(el(`wsOther-${code}`).value || 0),
      reason,
    }),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "Failed to send updated quotation", true);
  delete wsState.drafts[code];
  wsState.lastJobsSig = "";
  const pq = d.booking?.pending_quotation;
  showToast(`✓ Sent Quotation V${pq?.version_num || ""} (৳${pq?.new_total ?? ""}) for ${code} — Customer & Admin views updated and awaiting Customer Consent!`);
  loadWorkshopData(false);
};

window.uploadWsPhotos = async function (code) {
  const f1 = el(`wsBef-${code}`).files?.[0];
  const f2 = el(`wsAft-${code}`).files?.[0];
  if (!f1 && !f2) return showToast("Select Before or After photo first.", true);
  if (f1) {
    const p1 = await compressImageFile(f1);
    const r = await wsFetch(`/api/bookings/${encodeURIComponent(code)}/photos`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ photo_type: "BEFORE_SERVICE", photo_data: p1 }),
    });
    if (r && !r.ok) return showToast((await r.json()).error, true);
  }
  if (f2) {
    const p2 = await compressImageFile(f2);
    const r = await wsFetch(`/api/bookings/${encodeURIComponent(code)}/photos`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ photo_type: "AFTER_SERVICE", photo_data: p2 }),
    });
    if (r && !r.ok) return showToast((await r.json()).error, true);
  }
  showToast("Photos uploaded securely!");
  wsState.lastJobsSig = "";
  loadWorkshopData(false);
};

window.submitCompletionOtp = async function (code) {
  const otp = el(`wsOtp-${code}`).value.trim();
  const res = await wsFetch(`/api/bookings/${encodeURIComponent(code)}/submit-completion`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ otp }),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "OTP verification failed", true);
  delete wsState.drafts[code];
  wsState.lastJobsSig = "";
  showToast(`Completion submitted for ${code}! Customer can now submit payment.`);
  loadWorkshopData(false);
};

function renderTechs() {
  el("techsCountNum").textContent = String(wsState.technicians.length);
  el("techsList").innerHTML = wsState.technicians.length
    ? wsState.technicians
        .map(
          (t) => `
          <div class="card-compact">
            <div style="display:flex; justify-content:space-between; align-items:start;">
              <strong>${t.name}</strong>
              <span class="badge ${t.verification_status === "VERIFIED" ? "badge-completed" : "badge-pending"}">${t.verification_status}</span>
            </div>
            <div style="font-size:13px; margin-top:6px;">📞 ${t.phone} • ${t.vehicle_types}</div>
            <div style="font-size:12.5px; color:var(--muted);">Skills: ${t.skills || "-"} • Completed: ${t.completed_jobs}</div>
          </div>`
        )
        .join("")
    : `<div class="card-compact" style="grid-column:1/-1; color:var(--muted);">No technicians added yet.</div>`;
}

function renderSettlements() {
  const tb = el("wsSettlementsBody");
  if (!wsState.settlements.length) {
    tb.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:20px;">No verified settlement records yet.</td></tr>`;
    return;
  }
  tb.innerHTML = wsState.settlements
    .map(
      (st) => `
      <tr>
        <td><strong>${st.booking_code}</strong></td>
        <td>৳${st.gross_amount}</td>
        <td>৳${st.platform_commission}</td>
        <td><strong>৳${st.net_shop_payout}</strong></td>
        <td><span class="badge ${st.status === "SETTLED" ? "badge-completed" : "badge-pending"}">${st.status}</span></td>
        <td>${st.payout_reference || "-"}</td>
      </tr>`
    )
    .join("");
}

function switchWsTab(tab) {
  wsState.activeTab = tab;
  el("wsTabNearby").style.display = tab === "nearby" ? "block" : "none";
  el("wsTabJobs").style.display = tab === "jobs" ? "block" : "none";
  el("wsTabTechs").style.display = tab === "techs" ? "block" : "none";
  el("wsTabEarnings").style.display = tab === "earnings" ? "block" : "none";
  document.querySelectorAll("#wsTabs .chip").forEach((c) => c.classList.toggle("active", c.getAttribute("data-wtab") === tab));
}

async function toggleOnline() {
  if (!wsState.shop) return;
  const target = !Boolean(wsState.shop.is_online);
  const coords = target ? await getDeviceCoords() : null;
  const payload = { is_online: target, ...(coords || {}) };
  const res = await wsFetch("/api/workshop/status", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (res && res.ok) {
    wsState.shop = (await res.json()).shop;
    showToast(target ? "Workshop ONLINE — scanning 25 km radius!" : "Workshop OFFLINE.");
    loadWorkshopData(false);
  }
}

async function updateDeviceGps() {
  const coords = await getDeviceCoords();
  if (!coords) return showToast("GPS unavailable on this device.", true);
  const res = await wsFetch("/api/workshop/status", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_online: Boolean(wsState.shop?.is_online), ...coords }),
  });
  if (res && res.ok) {
    showToast(`GPS updated (${coords.lat}, ${coords.lng})`);
    loadWorkshopData(false);
  }
}

async function loadWorkshopData(fromPoll = false) {
  if (fromPoll && document.hidden) return;
  const res = await wsFetch("/api/workshop/requests");
  if (!res) return;
  const d = await res.json();
  wsState.shop = d.shop;
  wsState.nearby = d.nearby_requests || [];
  wsState.activeJobs = d.active_jobs || [];
  wsState.technicians = d.technicians || [];
  wsState.settlements = d.settlements || [];
  renderBanner();
  renderNearby();
  renderJobs(fromPoll);
  renderTechs();
  renderSettlements();
  checkPopups();
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("#wsTabs .chip").forEach((c) => {
    c.onclick = () => switchWsTab(c.getAttribute("data-wtab"));
  });
  el("wsLangBtn").onclick = () => {
    wsState.lang = wsState.lang === "en" ? "bn" : "en";
    el("wsLangBtn").textContent = wsState.lang === "en" ? "বাংলা" : "English";
    renderBanner();
  };
  el("toggleOnlineBtn").onclick = toggleOnline;
  el("updateGpsBtn").onclick = updateDeviceGps;
  el("refreshWsBtn").onclick = () => {
    wsState.lastJobsSig = "";
    loadWorkshopData(false);
  };
  el("closePopupBtn").onclick = () => el("incomingPopupModal").classList.remove("open");
  el("closeDetailsBtn").onclick = () => el("detailsModal").classList.remove("open");
  el("addTechForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await wsFetch("/api/workshop/technicians", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: el("tName").value.trim(),
        phone: el("tPhone").value.trim(),
        username: el("tUser").value.trim(),
        password: el("tPass").value.trim(),
        skills: el("tSkills").value.trim(),
        vehicle_types: el("tVehicles").value,
      }),
    });
    if (!res) return;
    const d = await res.json();
    if (!res.ok) return showToast(d.error || "Failed creating technician", true);
    el("addTechForm").reset();
    showToast("Technician sub-account created! Pending Admin verification.");
    wsState.lastJobsSig = "";
    loadWorkshopData(false);
  };
  el("logoutBtn").onclick = async () => {
    await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    window.location.href = "/login";
  };

  window.addEventListener("focus", () => loadWorkshopData(true));
  loadWorkshopData(false);
  setInterval(() => {
    if (wsState.shop?.is_online || wsState.activeJobs.length > 0) {
      loadWorkshopData(true);
    }
  }, 5000);
});
