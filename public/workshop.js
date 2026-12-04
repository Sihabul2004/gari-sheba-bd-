let wsState = {
  shop: null,
  nearby: [],
  activeJobs: [],
  seenPopupCodes: new Set(),
  pollTimer: null,
};

const el = (id) => document.getElementById(id);

function showToast(msg, isError = false) {
  const box = el("wsToast");
  box.textContent = msg;
  box.className = "notice-box " + (isError ? "notice-warn" : "notice-success");
  box.style.display = "block";
  setTimeout(() => (box.style.display = "none"), 4000);
}

async function wsFetch(url, opts = {}) {
  const res = await fetch(url, { credentials: "same-origin", ...opts });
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
    osc.type = "sine";
    osc.frequency.value = 880;
    gain.gain.value = 0.08;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    setTimeout(() => {
      osc.stop();
      ctx.close();
    }, 220);
  } catch (_) {}
}

function getDeviceCoords() {
  return new Promise((resolve) => {
    if (!navigator.geolocation) {
      resolve(null);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) =>
        resolve({
          lat: Number(pos.coords.latitude.toFixed(6)),
          lng: Number(pos.coords.longitude.toFixed(6)),
        }),
      () => resolve(null),
      { timeout: 5000 }
    );
  });
}

function renderStatusBanner() {
  const s = wsState.shop;
  if (!s) return;
  el("wsHeaderName").textContent = `${s.shop_name} • ${s.zone.toUpperCase()}`;

  const online = Boolean(s.is_online);
  el("wsStatusBanner").classList.toggle("ws-online", online);
  el("radarDot").classList.toggle("offline", !online);
  el("wsStatusTitle").textContent = online
    ? "Online — Searching 25 km Radius for Mechanic Requests"
    : "Offline — Not Receiving Nearby Requests";
  el("wsStatusSub").innerHTML = online
    ? "Your device is actively scanning every 5 seconds for Car &amp; Bike requests within <strong>25 km</strong>."
    : "Click <strong>Go Online</strong> to start receiving nearby customer requests within 25 km.";
  el("wsGpsCoords").textContent =
    s.lat != null && s.lng != null ? `📍 Workshop GPS: ${Number(s.lat).toFixed(4)}, ${Number(s.lng).toFixed(4)}` : "";

  const btn = el("toggleOnlineBtn");
  btn.textContent = online ? "Go Offline" : "Go Online (25 km Radar)";
  btn.className = online ? "btn btn-outline btn-lg" : "btn btn-primary btn-lg";
}

function renderNearbyRequests() {
  const list = wsState.nearby;
  el("nearbyCountBadge").textContent = `${list.length} nearby`;

  if (!wsState.shop?.is_online) {
    el("nearbyRequestsList").innerHTML = `
      <div class="card-compact" style="grid-column:1/-1; text-align:center; color:var(--muted); padding:28px;">
        You are currently <strong>Offline</strong>. Click <strong>Go Online (25 km Radar)</strong> above to search for nearby requests.
      </div>`;
    return;
  }

  if (!list.length) {
    el("nearbyRequestsList").innerHTML = `
      <div class="card-compact" style="grid-column:1/-1; text-align:center; color:var(--muted); padding:28px;">
        Scanning within 25 km... No open mechanic requests right now. New requests will pop up automatically!
      </div>`;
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
          <span class="badge badge-${b.service_mode === "roadside" ? "cancelled" : "confirmed"}">${b.service_mode.replace("_", " ").toUpperCase()}</span>
        </div>
        <div style="margin:10px 0; font-size:13.5px;">
          <div><strong>${b.vehicle_type.toUpperCase()}</strong>${b.vehicle_model ? ` • ${b.vehicle_model}` : ""}</div>
          <div style="color:var(--ink-secondary); font-weight:600;">${b.issue_category}</div>
          <div style="font-size:12.5px; color:var(--muted); margin-top:4px;">📍 ${b.address_text}</div>
          <div style="font-size:13px; margin-top:6px;">Est. Bill: <strong>৳${b.total_bill}</strong></div>
        </div>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          <button type="button" class="btn btn-outline btn-sm" onclick="openDetailsModal('${b.booking_code}')">Details &amp; Phone</button>
          <button type="button" class="btn btn-primary btn-sm" onclick="acceptBooking('${b.booking_code}')">✓ Accept Job</button>
        </div>
      </div>`
    )
    .join("");
}

function checkIncomingPopups() {
  if (!wsState.shop?.is_online || !wsState.nearby.length) return;
  const fresh = wsState.nearby.find((b) => !wsState.seenPopupCodes.has(b.booking_code));
  if (!fresh) return;
  wsState.seenPopupCodes.add(fresh.booking_code);
  playBeep();

  el("popupTitle").textContent = `${fresh.booking_code} — ${fresh.issue_category}`;
  el("popupDistance").textContent = `📡 ${fresh.distance_km ?? "?"} km away • ${fresh.service_mode.replace("_", " ").toUpperCase()} • ${fresh.vehicle_type.toUpperCase()}`;
  el("popupBody").innerHTML = `
    <div class="card-compact" style="background:var(--bg); margin-bottom:14px;">
      <div><strong>Customer:</strong> ${fresh.customer_name}</div>
      <div style="margin:4px 0;"><strong>Phone:</strong> <a href="tel:${fresh.customer_phone}" style="color:var(--blue); font-weight:700;">📞 ${fresh.customer_phone}</a></div>
      <div><strong>Address:</strong> ${fresh.address_text}</div>
      <div><strong>Vehicle:</strong> ${fresh.vehicle_type.toUpperCase()} ${fresh.vehicle_model ? `(${fresh.vehicle_model})` : ""}</div>
      <div style="margin-top:6px;"><strong>Current Estimated Bill:</strong> ৳${fresh.total_bill}</div>
    </div>
    <div style="display:flex; gap:10px; flex-wrap:wrap; justify-content:flex-end;">
      <button type="button" class="btn btn-outline" onclick="el('incomingPopupModal').classList.remove('open'); openDetailsModal('${fresh.booking_code}')">View Full Details</button>
      <button type="button" class="btn btn-primary" onclick="acceptBooking('${fresh.booking_code}', true)">✓ Accept Request</button>
    </div>
  `;
  el("incomingPopupModal").classList.add("open");
}

window.openDetailsModal = function (code) {
  const b = wsState.nearby.find((x) => x.booking_code === code) || wsState.activeJobs.find((x) => x.booking_code === code);
  if (!b) return;
  el("detailsTitle").textContent = `${b.booking_code} — ${b.issue_category}`;
  el("detailsSub").textContent = `${b.zone.toUpperCase()} • ${b.service_mode.replace("_", " ").toUpperCase()} • ${b.distance_km != null ? b.distance_km + " km away" : ""}`;

  const beforeImg = b.before_photo_path || b.photo_path;
  el("detailsBody").innerHTML = `
    <div class="card-compact" style="background:var(--bg); margin-bottom:14px;">
      <div style="font-size:15px; margin-bottom:6px;"><strong>Customer:</strong> ${b.customer_name}</div>
      <div style="font-size:15px; margin-bottom:8px;">
        <strong>Contact Phone:</strong>
        <a href="tel:${b.customer_phone}" class="btn btn-primary btn-sm" style="margin-left:8px;">📞 Call ${b.customer_phone}</a>
      </div>
      <div><strong>Vehicle:</strong> ${b.vehicle_type.toUpperCase()} ${b.vehicle_model ? `— ${b.vehicle_model}` : ""}</div>
      <div style="margin-top:4px;"><strong>Location:</strong> ${b.address_text}</div>
      ${b.maps_url ? `<div style="margin-top:6px;"><a href="${b.maps_url}" target="_blank" style="color:var(--blue); font-weight:700;">🗺️ Open Customer Pin in Google Maps →</a></div>` : ""}
      ${b.scheduled_date || b.scheduled_slot ? `<div style="margin-top:4px;"><strong>Schedule:</strong> ${b.scheduled_date} ${b.scheduled_slot}</div>` : ""}
      ${b.issue_notes ? `<div style="margin-top:6px;"><strong>Customer Notes:</strong> ${b.issue_notes}</div>` : ""}
      <div style="margin-top:6px;"><strong>Condition Policy Accepted:</strong> ${b.bill_condition_accepted ? "✓ Yes (Bill may change based on vehicle condition)" : "No"}</div>
    </div>

    ${
      beforeImg
        ? `<div style="margin-bottom:14px;">
            <div style="font-size:12px; font-weight:700; color:var(--muted); margin-bottom:6px;">CUSTOMER / BEFORE PHOTO</div>
            <a href="${beforeImg}" target="_blank"><img src="${beforeImg}" style="max-width:240px; border-radius:10px; border:1px solid var(--border);" /></a>
          </div>`
        : ""
    }

    <div style="display:flex; justify-content:flex-end; gap:10px;">
      ${
        !b.assigned_shop_id
          ? `<button type="button" class="btn btn-primary" onclick="acceptBooking('${b.booking_code}', false, true)">✓ Accept This Job</button>`
          : `<span class="badge badge-completed">Assigned to Your Workshop</span>`
      }
    </div>
  `;
  el("detailsModal").classList.add("open");
};

window.acceptBooking = async function (code, fromPopup = false, fromDetails = false) {
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}/accept`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mechanic_name: wsState.shop?.owner_name || "" }),
  });
  if (!res) return;
  const data = await res.json();
  if (!res.ok) {
    showToast(data.error || "Could not accept job.", true);
    return;
  }
  if (fromPopup) el("incomingPopupModal").classList.remove("open");
  if (fromDetails) el("detailsModal").classList.remove("open");
  showToast(`Accepted ${code}! You can now contact the customer, update billing, and attach before/after photos.`);
  loadWorkshopData();
};

function compressImageFile(file) {
  return new Promise((resolve) => {
    if (!file) {
      resolve("");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const canvas = document.createElement("canvas");
        const scale = Math.min(1, 900 / img.width);
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
        resolve(canvas.toDataURL("image/jpeg", 0.78));
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  });
}

function renderActiveJobs() {
  const jobs = wsState.activeJobs;
  el("activeCountBadge").textContent = `${jobs.length} jobs`;

  if (!jobs.length) {
    el("activeJobsList").innerHTML = `
      <div class="card-compact" style="text-align:center; color:var(--muted); padding:28px;">
        No accepted jobs yet. Accept a nearby request to manage billing and before/after service photos.
      </div>`;
    return;
  }

  el("activeJobsList").innerHTML = jobs
    .map((b) => {
      const beforeImg = b.before_photo_path || b.photo_path;
      const afterImg = b.after_photo_path;
      return `
      <div class="card-compact">
        <div style="display:flex; justify-content:space-between; align-items:start; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:12px; margin-bottom:14px;">
          <div>
            <div style="display:flex; align-items:center; gap:8px;">
              <strong style="font-size:18px;">${b.booking_code}</strong>
              <span class="badge badge-${b.status}">${b.status.replace("_", " ").toUpperCase()}</span>
              <span class="badge badge-confirmed">${b.service_mode.replace("_", " ").toUpperCase()}</span>
            </div>
            <div style="font-size:13.5px; margin-top:4px;">
              <strong>${b.customer_name}</strong> • <a href="tel:${b.customer_phone}" style="color:var(--blue); font-weight:700;">📞 ${b.customer_phone}</a>
              • ${b.vehicle_type.toUpperCase()} ${b.vehicle_model ? `(${b.vehicle_model})` : ""}
            </div>
            <div style="font-size:12.5px; color:var(--muted);">${b.issue_category} • 📍 ${b.address_text}</div>
          </div>
          <div style="text-align:right;">
            <div style="font-size:12px; color:var(--muted);">Total Customer Bill</div>
            <div style="font-size:22px; font-weight:800; color:var(--primary);">৳${b.total_bill}</div>
            <div style="margin:4px 0;">
              <span class="badge ${b.payment_status === "paid_to_platform" ? "badge-completed" : b.bill_released ? "badge-confirmed" : "badge-pending"}">
                ${b.payment_status === "paid_to_platform" ? "PAID & COMPLETED" : b.bill_released ? "BILL RELEASED (AWAIT PAY)" : "BILL ON HOLD"}
              </span>
            </div>
            <button type="button" class="btn btn-outline btn-sm" style="margin-top:4px;" onclick="openDetailsModal('${b.booking_code}')">View Customer Details</button>
          </div>
        </div>

        <div class="form-row">
          <!-- Left: Billing Sync (Updates Customer Billing & Admin Data) -->
          <div style="background:var(--bg); padding:14px; border-radius:12px; border:1px solid var(--border);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:10px;">💳 Update Billing (Syncs to Customer &amp; Admin)</div>
            <div class="form-row">
              <div class="form-group" style="margin-bottom:10px;">
                <label class="form-label">Service / Labor (৳)</label>
                <input type="number" id="wsLabor-${b.booking_code}" value="${b.labor_cost}" min="0" />
              </div>
              <div class="form-group" style="margin-bottom:10px;">
                <label class="form-label">Spare Parts (৳)</label>
                <input type="number" id="wsParts-${b.booking_code}" value="${b.parts_cost}" min="0" />
              </div>
            </div>
            <div class="form-row">
              <div class="form-group" style="margin-bottom:10px;">
                <label class="form-label">Job Status</label>
                <select id="wsStatus-${b.booking_code}">
                  <option value="confirmed" ${b.status === "confirmed" ? "selected" : ""}>Confirmed</option>
                  <option value="dispatched" ${b.status === "dispatched" ? "selected" : ""}>Mechanic Dispatched</option>
                  <option value="in_shop" ${b.status === "in_shop" ? "selected" : ""}>In Workshop</option>
                  <option value="quote_pending" ${b.status === "quote_pending" ? "selected" : ""}>Bill Updated (Await Approval)</option>
                  <option value="quote_approved" ${b.status === "quote_approved" ? "selected" : ""}>Approved / Active</option>
                  <option value="completed" ${b.status === "completed" ? "selected" : ""}>Completed</option>
                </select>
              </div>
              <div class="form-group" style="margin-bottom:10px;">
                <label class="form-label">Mechanic Assigned</label>
                <input type="text" id="wsMech-${b.booking_code}" value="${b.assigned_mechanic_name || ""}" placeholder="Technician name" />
              </div>
            </div>
            <div class="form-group" style="margin-bottom:10px;">
              <label class="form-label">Billing Note (Vehicle Condition Reason)</label>
              <input type="text" id="wsNote-${b.booking_code}" value="${b.quote_note || ""}" placeholder="e.g., Clutch plate worn, replaced genuine cable" />
            </div>
            <div style="display:flex; gap:8px; flex-wrap:wrap;">
              <button type="button" class="btn btn-outline btn-sm" onclick="saveWorkshopBilling('${b.booking_code}', false)">
                Save Draft (Keep On Hold)
              </button>
              <button type="button" class="btn btn-primary btn-sm" onclick="saveWorkshopBilling('${b.booking_code}', true)">
                ✓ Confirm &amp; Release Bill for Customer Pay
              </button>
            </div>
          </div>

          <!-- Right: Before & After Service Photos + OTP Completion -->
          <div style="background:var(--bg); padding:14px; border-radius:12px; border:1px solid var(--border);">
            <div style="font-weight:700; font-size:13.5px; margin-bottom:10px;">📸 Before &amp; After Service Photos (Stored for Admin)</div>
            <div class="photo-compare-grid" style="margin-top:0; margin-bottom:12px;">
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11.5px; font-weight:700; color:var(--muted);">BEFORE PHOTO</div>
                <input type="file" accept="image/*" id="wsBeforeInput-${b.booking_code}" style="margin-top:6px; font-size:11.5px; width:100%;" />
                ${beforeImg ? `<a href="${beforeImg}" target="_blank"><img src="${beforeImg}" alt="Before"/></a>` : `<div style="font-size:11.5px; color:var(--muted); margin-top:8px;">No before photo yet</div>`}
              </div>
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11.5px; font-weight:700; color:var(--teal);">AFTER PHOTO</div>
                <input type="file" accept="image/*" id="wsAfterInput-${b.booking_code}" style="margin-top:6px; font-size:11.5px; width:100%;" />
                ${afterImg ? `<a href="${afterImg}" target="_blank"><img src="${afterImg}" alt="After"/></a>` : `<div style="font-size:11.5px; color:var(--muted); margin-top:8px;">No after photo yet</div>`}
              </div>
            </div>
            <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
              <button type="button" class="btn btn-dark btn-sm" onclick="uploadBeforeAfterPhotos('${b.booking_code}')">Upload Selected Photos</button>
            </div>

            ${
              b.status !== "completed"
                ? `<div style="margin-top:14px; padding-top:12px; border-top:1px dashed var(--border);">
                    <div style="font-size:12px; font-weight:700; margin-bottom:6px;">Complete Job with Customer's 4-Digit OTP</div>
                    <div style="display:flex; gap:8px;">
                      <input type="text" maxlength="4" id="wsOtp-${b.booking_code}" placeholder="4-digit OTP" style="max-width:140px; padding:8px 10px;" />
                      <button type="button" class="btn btn-primary btn-sm" onclick="completeWithOtp('${b.booking_code}')">Verify &amp; Complete</button>
                    </div>
                  </div>`
                : `<div class="notice-box notice-success" style="margin-top:12px; margin-bottom:0;">✓ Completed &amp; Verified</div>`
            }
          </div>
        </div>
      </div>`;
    })
    .join("");
}

window.saveWorkshopBilling = async function (code, releaseBill = false) {
  const parts_cost = Number(el(`wsParts-${code}`).value || 0);
  const labor_cost = Number(el(`wsLabor-${code}`).value || 0);
  const status = el(`wsStatus-${code}`).value;
  const quote_note = el(`wsNote-${code}`).value.trim();
  const assigned_mechanic_name = el(`wsMech-${code}`).value.trim();

  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      parts_cost,
      labor_cost,
      status: releaseBill ? "quote_pending" : status,
      quote_note,
      assigned_mechanic_name,
      release_bill: releaseBill,
    }),
  });
  if (!res) return;
  const data = await res.json();
  if (!res.ok) {
    showToast(data.error || "Failed updating bill.", true);
    return;
  }
  showToast(
    releaseBill
      ? `Confirmed & released final bill for ${code}! Customer can now pay & complete.`
      : `Saved draft bill for ${code} (bill remains on hold).`
  );
  loadWorkshopData();
};

window.uploadBeforeAfterPhotos = async function (code) {
  const beforeFile = el(`wsBeforeInput-${code}`).files?.[0];
  const afterFile = el(`wsAfterInput-${code}`).files?.[0];
  if (!beforeFile && !afterFile) {
    showToast("Select a Before or After photo file first.", true);
    return;
  }
  const before_photo_data = beforeFile ? await compressImageFile(beforeFile) : "";
  const after_photo_data = afterFile ? await compressImageFile(afterFile) : "";

  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ before_photo_data, after_photo_data }),
  });
  if (!res) return;
  const data = await res.json();
  if (!res.ok) {
    showToast(data.error || "Photo upload failed.", true);
    return;
  }
  showToast(`Saved Before/After photos for ${code}! Visible in Admin & Customer view.`);
  loadWorkshopData();
};

window.completeWithOtp = async function (code) {
  const verify_code = el(`wsOtp-${code}`).value.trim();
  if (!verify_code) {
    showToast("Enter the customer's 4-digit OTP code.", true);
    return;
  }
  const res = await wsFetch(`/api/workshop/bookings/${encodeURIComponent(code)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status: "completed", verify_code }),
  });
  if (!res) return;
  const data = await res.json();
  if (!res.ok) {
    showToast(data.error || "OTP verification failed.", true);
    return;
  }
  showToast(`Job ${code} verified and marked COMPLETED!`);
  loadWorkshopData();
};

async function toggleOnline() {
  if (!wsState.shop) return;
  const targetOnline = !Boolean(wsState.shop.is_online);
  let coords = null;
  if (targetOnline) {
    coords = await getDeviceCoords();
  }
  const payload = { is_online: targetOnline };
  if (coords) {
    payload.lat = coords.lat;
    payload.lng = coords.lng;
  }
  const res = await wsFetch("/api/workshop/status", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res) return;
  const data = await res.json();
  if (res.ok) {
    wsState.shop = data.shop;
    showToast(targetOnline ? "Workshop is now ONLINE — scanning 25 km radius!" : "Workshop is now OFFLINE.");
    await loadWorkshopData();
  }
}

async function updateDeviceGps() {
  const coords = await getDeviceCoords();
  if (!coords) {
    showToast("Device GPS permission unavailable — using workshop saved location.", true);
    return;
  }
  const res = await wsFetch("/api/workshop/status", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_online: Boolean(wsState.shop?.is_online), lat: coords.lat, lng: coords.lng }),
  });
  if (!res) return;
  const data = await res.json();
  if (res.ok) {
    wsState.shop = data.shop;
    showToast(`Updated device GPS (${coords.lat}, ${coords.lng}) for 25 km radar.`);
    loadWorkshopData();
  }
}

async function loadWorkshopData() {
  const res = await wsFetch("/api/workshop/requests");
  if (!res) return;
  const data = await res.json();
  if (!res.ok) return;
  wsState.shop = data.shop;
  wsState.nearby = data.nearby_requests || [];
  wsState.activeJobs = data.active_jobs || [];
  renderStatusBanner();
  renderNearbyRequests();
  renderActiveJobs();
  checkIncomingPopups();
}

document.addEventListener("DOMContentLoaded", () => {
  el("toggleOnlineBtn").onclick = toggleOnline;
  el("updateGpsBtn").onclick = updateDeviceGps;
  el("refreshWsBtn").onclick = loadWorkshopData;
  el("closePopupBtn").onclick = () => el("incomingPopupModal").classList.remove("open");
  el("closeDetailsBtn").onclick = () => el("detailsModal").classList.remove("open");
  el("logoutBtn").onclick = async () => {
    try {
      await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    } catch (_) {}
    window.location.href = "/login";
  };

  loadWorkshopData();
  wsState.pollTimer = setInterval(() => {
    if (wsState.shop?.is_online) loadWorkshopData();
  }, 5000);
});
