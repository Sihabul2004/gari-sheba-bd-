let wsState = {
  lang: "en",
  shop: null,
  nearby: [],
  activeJobs: [],
  technicians: [],
  settlements: [],
  activeTab: "nearby",
  seenPopupCodes: new Set(),
};

const el = (id) => document.getElementById(id);

function getCsrf() {
  const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

function showToast(msg, isError = false) {
  const box = el("wsToast");
  box.textContent = msg;
  box.className = "notice-box " + (isError ? "notice-warn" : "notice-success");
  box.style.display = "block";
  setTimeout(() => (box.style.display = "none"), 4200);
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
  showToast(`Accepted ${code}! Assign a technician and submit revised quotes if needed.`);
  switchWsTab("jobs");
  loadWorkshopData();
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
  loadWorkshopData();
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

function renderJobs() {
  const jobs = wsState.activeJobs;
  el("jobsCountNum").textContent = String(jobs.length);
  if (!jobs.length) {
    el("activeJobsList").innerHTML = `<div class="card-compact" style="text-align:center; color:var(--muted); padding:28px;">No accepted jobs yet.</div>`;
    return;
  }

  el("activeJobsList").innerHTML = jobs
    .map((b) => {
      const techOpts = [
        `<option value="">-- Assign Technician --</option>`,
        ...wsState.technicians.map(
          (t) => `<option value="${t.id}" ${b.assigned_technician_id === t.id ? "selected" : ""}>${t.name} (${t.verification_status})</option>`
        ),
      ].join("");

      const qHistoryHtml = (b.quotation_versions || [])
        .map(
          (q) => `<div style="font-size:12px; padding:4px 0; border-bottom:1px dashed var(--border);">
            <strong>V${q.version_num}</strong>: ৳${q.new_total} (${q.status}) — <em>${q.reason}</em>
          </div>`
        )
        .join("");

      const qBlocked = b.quote_status === "PENDING_CUSTOMER" || b.quote_status === "REJECTED" || b.quote_status === "CLARIFICATION_REQUESTED";

      return `
      <div class="card-compact">
        <div style="display:flex; justify-content:space-between; align-items:start; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:12px; margin-bottom:14px;">
          <div>
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
              <strong style="font-size:18px;">${b.booking_code}</strong>
              <span class="badge badge-confirmed">${b.status}</span>
              <span class="badge ${b.quote_status === "APPROVED" ? "badge-completed" : "badge-pending"}">Quote V${b.current_quote_version}: ${b.quote_status}</span>
            </div>
            <div style="font-size:13.5px; margin-top:4px;">
              <strong>${b.customer_name}</strong> • <a href="tel:${b.customer_phone}" style="color:var(--blue); font-weight:700;">📞 ${b.customer_phone}</a> • ${b.vehicle_type.toUpperCase()} ${b.vehicle_model || ""}
            </div>
            <div style="font-size:12.5px; color:var(--muted);">${b.issue_category} • 📍 ${b.address_text}</div>
          </div>
          <div style="text-align:right;">
            <div style="font-size:12px; color:var(--muted);">Current Quote Total</div>
            <div style="font-size:22px; font-weight:800; color:var(--primary);">৳${b.total_bill}</div>
            <span class="badge ${b.payment_status === "VERIFIED" ? "badge-completed" : "badge-pending"}">Payment: ${b.payment_status}</span>
          </div>
        </div>

        <!-- Technician Assignment & Progress -->
        <div style="display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-bottom:14px; padding:10px; background:var(--bg); border-radius:10px;">
          <select id="wsTechSel-${b.booking_code}" style="width:auto; min-width:200px; padding:7px 10px;">${techOpts}</select>
          <button type="button" class="btn btn-dark btn-sm" onclick="assignTech('${b.booking_code}')">Assign Tech</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="setJobStatus('${b.booking_code}','EN_ROUTE')">En Route</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="setJobStatus('${b.booking_code}','ARRIVED')">Arrived</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="setJobStatus('${b.booking_code}','INSPECTION_IN_PROGRESS')">Inspecting</button>
          <button type="button" class="btn btn-primary btn-sm" onclick="setJobStatus('${b.booking_code}','REPAIR_IN_PROGRESS')" ${qBlocked ? "disabled" : ""}>Start Repair</button>
        </div>

        <div class="form-row">
          <!-- Revised Quotation Builder -->
          <div style="background:var(--bg); padding:14px; border-radius:12px; border:1px solid var(--border);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:10px;">📝 Propose Revised Quotation (Creates V${Number(b.current_quote_version) + 1})</div>
            <div class="form-row">
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Parts Cost (৳)</label>
                <input type="number" id="wsParts-${b.booking_code}" value="${b.parts_cost}" min="0" />
              </div>
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Labor Cost (৳)</label>
                <input type="number" id="wsLabor-${b.booking_code}" value="${b.labor_cost}" min="0" />
              </div>
            </div>
            <div class="form-row">
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Inspection Charge (৳)</label>
                <input type="number" id="wsInsp-${b.booking_code}" value="${b.inspection_charge || 0}" min="0" />
              </div>
              <div class="form-group" style="margin-bottom:8px;">
                <label class="form-label">Other Charges (৳)</label>
                <input type="number" id="wsOther-${b.booking_code}" value="${b.other_charges || 0}" min="0" />
              </div>
            </div>
            <div class="form-group" style="margin-bottom:8px;">
              <label class="form-label">Mandatory Reason for Quotation Change *</label>
              <input type="text" id="wsReason-${b.booking_code}" placeholder="Explain exact parts/repair needed..." />
            </div>
            <button type="button" class="btn btn-primary btn-sm" onclick="submitRevisedQuote('${b.booking_code}')">Send Revised Quotation to Customer</button>
            <div style="margin-top:10px;">${qHistoryHtml}</div>
          </div>

          <!-- Photos & OTP Completion -->
          <div style="background:var(--bg); padding:14px; border-radius:12px; border:1px solid var(--border);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:10px;">📸 Before &amp; After Photos + Customer OTP</div>
            <div class="photo-compare-grid" style="margin-top:0; margin-bottom:10px;">
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11px; font-weight:700;">BEFORE PHOTO</div>
                <input type="file" accept="image/*" id="wsBef-${b.booking_code}" style="font-size:11px; width:100%;" />
                ${b.before_photo_path ? `<img src="${b.before_photo_path}" />` : ""}
              </div>
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11px; font-weight:700;">AFTER PHOTO</div>
                <input type="file" accept="image/*" id="wsAft-${b.booking_code}" style="font-size:11px; width:100%;" />
                ${b.after_photo_path ? `<img src="${b.after_photo_path}" />` : ""}
              </div>
            </div>
            <button type="button" class="btn btn-dark btn-sm" onclick="uploadWsPhotos('${b.booking_code}')">Upload Photos</button>

            ${
              !b.otp_verified && b.status !== "COMPLETED"
                ? `<div style="margin-top:12px; padding-top:10px; border-top:1px dashed var(--border);">
                    <div style="font-size:12px; font-weight:700; margin-bottom:6px;">Ask Customer for 4-Digit OTP to Submit Completion:</div>
                    <div style="display:flex; gap:8px;">
                      <input type="text" maxlength="4" id="wsOtp-${b.booking_code}" placeholder="4-digit OTP" style="max-width:130px; padding:7px 10px;" />
                      <button type="button" class="btn btn-primary btn-sm" onclick="submitCompletionOtp('${b.booking_code}')">Submit Completion</button>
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
    loadWorkshopData();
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
  loadWorkshopData();
};

window.submitRevisedQuote = async function (code) {
  const reason = el(`wsReason-${code}`).value.trim();
  if (!reason) return showToast("Please explain why the quotation is changing.", true);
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
  if (!res.ok) return showToast(d.error || "Failed", true);
  showToast(`Sent revised quotation for ${code} — awaiting customer approval.`);
  loadWorkshopData();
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
  loadWorkshopData();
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
  showToast(`Completion submitted for ${code}! Customer can now submit payment.`);
  loadWorkshopData();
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
    loadWorkshopData();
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
    loadWorkshopData();
  }
}

async function loadWorkshopData() {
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
  renderJobs();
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
  el("refreshWsBtn").onclick = loadWorkshopData;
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
    loadWorkshopData();
  };
  el("logoutBtn").onclick = async () => {
    await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    window.location.href = "/login";
  };

  loadWorkshopData();
  setInterval(() => {
    if (wsState.shop?.is_online) loadWorkshopData();
  }, 5000);
});
