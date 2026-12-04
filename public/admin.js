let allShops = [];
let allBookings = [];
let allAds = [];
let allUsers = [];
let allVouchers = [];
let activeView = "queue";
let statusFilter = "";
let selectedBookingCode = null;
let activeModalTab = "dispatch";

const el = (id) => document.getElementById(id);

function redirectToLogin() {
  window.location.href = "/login";
}

async function authFetch(url, opts = {}) {
  const res = await fetch(url, { credentials: "same-origin", ...opts });
  if (res.status === 401 || res.status === 403) {
    redirectToLogin();
    return null;
  }
  return res;
}

function showToast(msg, isError = false) {
  const box = el("toastBox");
  box.textContent = msg;
  box.className = "notice-box " + (isError ? "notice-warn" : "notice-success");
  box.style.display = "block";
  setTimeout(() => (box.style.display = "none"), 3500);
}

async function fetchData() {
  const zone = el("zoneFilter").value;
  const q = zone ? `?zone=${encodeURIComponent(zone)}` : "";
  const [shopsRes, bookingsRes, adsRes, usersRes, vouchersRes] = await Promise.all([
    authFetch("/api/shops"),
    authFetch(`/api/bookings${q}`),
    authFetch("/api/ads?all=1"),
    authFetch("/api/admin/users"),
    authFetch("/api/admin/vouchers"),
  ]);
  if (!shopsRes || !bookingsRes) return;
  allShops = (await shopsRes.json()).shops || [];
  allBookings = (await bookingsRes.json()).bookings || [];
  allAds = adsRes && adsRes.ok ? (await adsRes.json()).ads || [] : [];
  allUsers = usersRes && usersRes.ok ? (await usersRes.json()).users || [] : [];
  allVouchers = vouchersRes && vouchersRes.ok ? (await vouchersRes.json()).vouchers || [] : [];
  renderStats();
  renderQueue();
  renderShops();
  renderSettlements();
  renderAdsAdmin();
  renderUsersAdmin();
  renderVouchersAdmin();
  if (selectedBookingCode) {
    const updated = allBookings.find((b) => b.booking_code === selectedBookingCode);
    if (updated) renderModalContent(updated);
  }
}

function renderStats() {
  const pending = allBookings.filter((b) => b.status === "pending").length;
  const active = allBookings.filter((b) =>
    ["confirmed", "dispatched", "quote_pending", "quote_approved", "in_shop"].includes(b.status)
  ).length;
  const collected = allBookings
    .filter((b) => b.payment_status === "paid_to_platform")
    .reduce((sum, b) => sum + Number(b.total_bill || 0), 0);
  const payoutPending = allBookings
    .filter((b) => b.shop_payout_status === "pending" && b.assigned_shop_id && b.status !== "cancelled")
    .reduce((sum, b) => sum + Number(b.shop_net_payout || 0), 0);

  el("statPending").textContent = pending;
  el("statActive").textContent = active;
  el("statCollected").textContent = `৳${collected}`;
  el("statPayoutPending").textContent = `৳${payoutPending}`;
  el("navPendingCount").textContent = pending;
  el("navShopCount").textContent = allShops.length;
  el("navUsersCount").textContent = allUsers.length;
}

function modeBadgeText(mode) {
  if (mode === "roadside") return "🚨 Roadside SOS";
  if (mode === "in_workshop") return "🏪 In Workshop";
  return "🏠 Home";
}

function renderQueue() {
  const query = el("searchInput").value.trim().toLowerCase();
  const filtered = allBookings.filter((b) => {
    if (statusFilter && b.status !== statusFilter) return false;
    if (query) {
      const hay = `${b.booking_code} ${b.customer_name} ${b.customer_phone} ${b.issue_category}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });

  const tbody = el("bookingsTableBody");
  if (filtered.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:26px;">No matching requests found.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map(
      (b) => `
      <tr>
        <td>
          <strong>${b.booking_code}</strong>
          <div style="font-size:11.5px;color:var(--muted);">OTP: ${b.completion_code}</div>
        </td>
        <td>
          <strong>${b.customer_name}</strong>
          <div style="font-size:12px;"><a href="tel:${b.customer_phone}" style="color:var(--blue);">${b.customer_phone}</a></div>
        </td>
        <td>
          <div style="font-weight:600;text-transform:capitalize;">${b.zone}</div>
          <div style="font-size:12px;color:var(--muted);">${modeBadgeText(b.service_mode)}</div>
        </td>
        <td>
          <div>${b.issue_category}</div>
          <div style="font-size:12px;color:var(--muted);">${b.vehicle_type.toUpperCase()} ${b.vehicle_model ? "• " + b.vehicle_model : ""}</div>
        </td>
        <td>
          ${b.assigned_shop ? `<strong>${b.assigned_shop.shop_name}</strong><div style="font-size:12px;color:var(--muted);">${b.assigned_mechanic_name || "Mechanic pending"}</div>` : `<span style="color:var(--amber);font-weight:600;">Unassigned</span>`}
        </td>
        <td>
          <strong>৳${b.total_bill}</strong>
          <div style="font-size:12px;color:var(--muted);">${b.payment_method} (${b.payment_status === "paid_to_platform" ? "Paid" : "Due"})</div>
        </td>
        <td><span class="badge badge-${b.status}">${b.status.replace("_", " ").toUpperCase()}</span></td>
        <td>
          <button type="button" class="btn btn-dark btn-sm" onclick="openBookingModal('${b.booking_code}')">Manage</button>
        </td>
      </tr>
    `
    )
    .join("");
}

window.openBookingModal = function (code, tab = "dispatch") {
  selectedBookingCode = code;
  activeModalTab = tab;
  const b = allBookings.find((x) => x.booking_code === code);
  if (!b) return;
  el("manageModal").classList.add("open");
  renderModalContent(b);
};

function closeModal() {
  selectedBookingCode = null;
  el("manageModal").classList.remove("open");
}

function buildBanglaDispatchText(b) {
  const modeLabel =
    b.service_mode === "roadside"
      ? "রোডসাইড / হাইওয়ে SOS"
      : b.service_mode === "in_workshop"
        ? "ইন-ওয়ার্কশপ সার্ভিস"
        : "হোম সার্ভিস";
  const vehLabel = b.vehicle_type === "car" ? "গাড়ি" : "মোটরবাইক";
  const zoneLabel = b.zone === "bashundhara" ? "বসুন্ধরা" : "ধানমন্ডি";
  return [
    `নতুন কাজ (${b.booking_code}) - ${modeLabel}`,
    `এলাকা: ${zoneLabel}`,
    `যানবাহন: ${vehLabel} ${b.vehicle_model ? `(${b.vehicle_model})` : ""}`,
    `সমস্যা: ${b.issue_category}`,
    `ঠিকানা: ${b.address_text}`,
    b.maps_url ? `লোকেশন ম্যাপ: ${b.maps_url}` : "",
    `কাস্টমার: ${b.customer_name} (${b.customer_phone})`,
    `মোট বর্তমান বিল: ${b.total_bill} টাকা (ভিজিট ফি: ${b.visit_fee} টাকা)`,
    `নোট: অতিরিক্ত পার্টস বা খরচের আগে অবশ্যই আপডেট করবেন।`,
  ]
    .filter(Boolean)
    .join("\n");
}

window.copyBanglaWhatsApp = function (code) {
  const b = allBookings.find((x) => x.booking_code === code);
  if (!b) return;
  const text = buildBanglaDispatchText(b);
  navigator.clipboard?.writeText(text).then(
    () => showToast(`Copied Bangla WhatsApp dispatch for ${code}`),
    () => alert(text)
  );
};

function renderModalContent(b) {
  el("modalTitle").textContent = b.booking_code;
  el("modalBadge").textContent = b.status.replace("_", " ").toUpperCase();
  el("modalBadge").className = `badge badge-${b.status}`;
  el("modalSubtitle").textContent = `${b.customer_name} (${b.customer_phone}) • ${b.zone.toUpperCase()} • ${b.service_mode.toUpperCase()} • ${b.scheduled_slot || "Immediate"}`;

  document.querySelectorAll(".modal-tab-btn").forEach((btn) => {
    const isThis = btn.getAttribute("data-mtab") === activeModalTab;
    btn.className = `btn btn-sm modal-tab-btn ${isThis ? "btn-primary" : "btn-outline"}`;
  });

  if (activeModalTab === "dispatch") {
    const zoneShops = allShops.filter((s) => s.zone === b.zone);
    const shopOptions = [
      `<option value="">-- Select ${b.zone.toUpperCase()} Partner Shop --</option>`,
      ...zoneShops.map(
        (s) =>
          `<option value="${s.id}" ${b.assigned_shop_id === s.id ? "selected" : ""}>${s.shop_name} (${s.owner_name}) — ${s.is_online ? "ONLINE 25km" : s.is_available ? "Available" : "Busy"}</option>`
      ),
    ].join("");
    const statuses = ["pending", "confirmed", "dispatched", "quote_pending", "quote_approved", "in_shop", "completed", "cancelled"]
      .map((st) => `<option value="${st}" ${b.status === st ? "selected" : ""}>${st}</option>`)
      .join("");

    const beforeImg = b.before_photo_path || b.photo_path;
    const afterImg = b.after_photo_path;

    el("modalBody").innerHTML = `
      <div class="form-row" style="margin-bottom:14px;">
        <div class="card-compact" style="background:var(--bg);">
          <div style="font-size:12px;font-weight:700;color:var(--muted);margin-bottom:6px;">CUSTOMER LOCATION &amp; ISSUE</div>
          <div><strong>Issue:</strong> ${b.issue_category}</div>
          <div><strong>Location:</strong> ${b.address_text}</div>
          <div><strong>Bill Condition Policy:</strong> ${b.bill_condition_accepted ? "✓ Accepted by Customer" : "No"}</div>
          ${b.issue_notes ? `<div style="font-size:13px;color:var(--muted);margin-top:4px;">"${b.issue_notes}"</div>` : ""}
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
            <a href="tel:${b.customer_phone}" class="btn btn-outline btn-sm">📞 Call Customer</a>
            ${b.maps_url ? `<a href="${b.maps_url}" target="_blank" class="btn btn-outline btn-sm">🗺️ Google Maps Pin</a>` : ""}
          </div>
        </div>
        <div>
          <div class="form-group">
            <label class="form-label">Partner Workshop (${b.zone.toUpperCase()})</label>
            <select id="mShopId">${shopOptions}</select>
          </div>
          <div class="form-group">
            <label class="form-label">Mechanic Name</label>
            <input type="text" id="mMech" value="${b.assigned_mechanic_name || ""}" placeholder="e.g., Rashed" />
          </div>
          <div class="form-group">
            <label class="form-label">Status</label>
            <select id="mStatus">${statuses}</select>
          </div>
          <label style="display:flex;gap:8px;align-items:center;font-size:13px;margin-bottom:14px;">
            <input type="checkbox" id="mInShop" ${b.escalated_to_shop ? "checked" : ""} />
            In Workshop / Escalated to Partner Bay
          </label>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" onclick="saveDispatchModal('${b.booking_code}')">Save Dispatch</button>
            <button type="button" class="btn btn-outline" onclick="copyBanglaWhatsApp('${b.booking_code}')">📋 Copy Bangla WhatsApp</button>
          </div>
        </div>
      </div>

      <div class="card-compact" style="background:var(--bg);">
        <div style="font-size:12px;font-weight:700;color:var(--muted);margin-bottom:6px;">WORKSHOP BEFORE &amp; AFTER SERVICE PHOTOS</div>
        ${
          beforeImg || afterImg
            ? `<div class="photo-compare-grid">
                <div class="photo-compare-card" style="background:#fff;">
                  <div style="font-size:11.5px;font-weight:700;color:var(--muted);">BEFORE SERVICE</div>
                  ${beforeImg ? `<a href="${beforeImg}" target="_blank"><img src="${beforeImg}" alt="Before" /></a>` : `<div style="font-size:12px;color:var(--muted);padding:20px 0;">Not uploaded</div>`}
                </div>
                <div class="photo-compare-card" style="background:#fff;">
                  <div style="font-size:11.5px;font-weight:700;color:var(--teal);">AFTER SERVICE</div>
                  ${afterImg ? `<a href="${afterImg}" target="_blank"><img src="${afterImg}" alt="After" /></a>` : `<div style="font-size:12px;color:var(--muted);padding:20px 0;">Not uploaded yet</div>`}
                </div>
              </div>`
            : `<div style="font-size:13px;color:var(--muted);">No before/after photos attached yet. Partner workshops can upload them from the Workshop Portal.</div>`
        }
      </div>
    `;
  } else if (activeModalTab === "quote") {
    el("modalBody").innerHTML = `
      <div class="form-row">
        <div class="form-group">
          <label class="form-label">Spare Parts Cost (৳)</label>
          <input type="number" id="mParts" value="${b.parts_cost}" min="0" />
        </div>
        <div class="form-group">
          <label class="form-label">Service / Repair Labor Cost (৳)</label>
          <input type="number" id="mLabor" value="${b.labor_cost}" min="0" />
        </div>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label class="form-label">Mech Platform Commission (৳)</label>
          <input type="number" id="mComm" value="${b.platform_commission}" min="0" />
        </div>
        <div class="form-group">
          <label class="form-label">Billing / Condition Note</label>
          <input type="text" id="mQNote" value="${b.quote_note || ""}" placeholder="e.g., Genuine battery + fitting" />
        </div>
      </div>
      <div class="card-compact" style="background:var(--bg);margin-bottom:14px;">
        <div class="summary-row"><span>Base Visit Fee</span><strong>৳${b.visit_fee}</strong></div>
        <div class="summary-row"><span>Current Total Bill</span><strong>৳${b.total_bill}</strong></div>
        <div class="summary-row"><span>Shop Net Payout</span><strong>৳${b.shop_net_payout}</strong></div>
      </div>
      <button type="button" class="btn btn-primary" onclick="sendQuoteModal('${b.booking_code}')">Update Bill &amp; Notify Customer</button>
    `;
  } else {
    el("modalBody").innerHTML = `
      <div class="form-row">
        <div class="form-group">
          <label class="form-label">Payment Method</label>
          <select id="mPMethod">
            <option value="bKash" ${b.payment_method === "bKash" ? "selected" : ""}>bKash</option>
            <option value="Nagad" ${b.payment_method === "Nagad" ? "selected" : ""}>Nagad</option>
            <option value="Cash" ${b.payment_method === "Cash" ? "selected" : ""}>Cash</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Customer Payment Status</label>
          <select id="mPStatus">
            <option value="unpaid" ${b.payment_status === "unpaid" ? "selected" : ""}>Unpaid</option>
            <option value="paid_to_platform" ${b.payment_status === "paid_to_platform" ? "selected" : ""}>Paid to Mech</option>
          </select>
        </div>
      </div>
      <div class="form-group">
        <label class="form-label">Partner Shop Payout Status (Same/Next Day)</label>
        <select id="mPayout">
          <option value="pending" ${b.shop_payout_status === "pending" ? "selected" : ""}>Pending (Due: ৳${b.shop_net_payout})</option>
          <option value="settled" ${b.shop_payout_status === "settled" ? "selected" : ""}>Settled</option>
        </select>
      </div>
      <button type="button" class="btn btn-outline" style="margin-bottom:18px;" onclick="savePaymentModal('${b.booking_code}')">Save Payment &amp; Settlement</button>

      <div class="card-compact" style="background:var(--bg);">
        <div class="form-label">Verify Customer's 4-Digit Code</div>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          <input type="text" id="mOtp" maxlength="4" placeholder="Enter 4-digit code (e.g. ${b.completion_code})" style="max-width:240px;" />
          <button type="button" class="btn btn-primary" onclick="verifyOtpModal('${b.booking_code}')">Verify &amp; Mark Completed</button>
        </div>
      </div>
    `;
  }
}

async function patchBooking(code, payload, msg) {
  const res = await authFetch(`/api/bookings/${encodeURIComponent(code)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res) return;
  const data = await res.json();
  if (!res.ok) {
    showToast(data.error || "Update failed", true);
    return;
  }
  showToast(msg);
  await fetchData();
}

window.saveDispatchModal = function (code) {
  const shopVal = el("mShopId").value;
  patchBooking(
    code,
    {
      assigned_shop_id: shopVal ? Number(shopVal) : null,
      assigned_mechanic_name: el("mMech").value.trim(),
      status: el("mStatus").value,
      escalated_to_shop: el("mInShop").checked,
    },
    `Updated dispatch for ${code}`
  );
};

window.sendQuoteModal = function (code) {
  patchBooking(
    code,
    {
      parts_cost: Number(el("mParts").value || 0),
      labor_cost: Number(el("mLabor").value || 0),
      platform_commission: Number(el("mComm").value || 0),
      quote_note: el("mQNote").value.trim(),
      quote_status: "pending",
      status: "quote_pending",
    },
    `Updated bill & sent quote for ${code}`
  );
};

window.savePaymentModal = function (code) {
  patchBooking(
    code,
    {
      payment_method: el("mPMethod").value,
      payment_status: el("mPStatus").value,
      shop_payout_status: el("mPayout").value,
    },
    `Saved payment & settlement for ${code}`
  );
};

window.verifyOtpModal = function (code) {
  patchBooking(
    code,
    {
      status: "completed",
      verify_code: el("mOtp").value.trim(),
    },
    `Verified 4-digit code & completed ${code}!`
  );
};

window.toggleShopAvailability = async function (shopId, current) {
  const res = await authFetch(`/api/shops/${shopId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_available: !current }),
  });
  if (!res) return;
  showToast("Updated partner workshop availability.");
  fetchData();
};

function renderShops() {
  const zoneFilter = el("zoneFilter").value;
  const list = zoneFilter ? allShops.filter((s) => s.zone === zoneFilter) : allShops;
  el("shopsList").innerHTML = list
    .map(
      (s) => `
      <div class="card-compact">
        <div style="display:flex;justify-content:space-between;align-items:start;gap:8px;">
          <div>
            <strong>${s.shop_name}</strong>
            <div style="font-size:12.5px;color:var(--muted);">${s.zone.toUpperCase()} • ${s.owner_name}</div>
          </div>
          <div style="display:flex; flex-direction:column; align-items:flex-end; gap:4px;">
            <span class="badge ${s.is_online ? "badge-completed" : "badge-pending"}">${s.is_online ? "ONLINE 25km" : "OFFLINE"}</span>
            <span class="badge ${s.is_available ? "badge-confirmed" : "badge-cancelled"}">${s.is_available ? "AVAILABLE" : "BUSY"}</span>
          </div>
        </div>
        <div style="font-size:13px;margin-top:10px;">
          <div>📞 <a href="tel:${s.phone}" style="color:var(--blue);font-weight:600;">${s.phone}</a></div>
          <div>📍 ${s.address}</div>
          <div>🔧 ${s.supports_car ? "Cars" : ""}${s.supports_car && s.supports_bike ? " &amp; " : ""}${s.supports_bike ? "Bikes" : ""}</div>
          <div style="color:var(--muted);">💳 ${s.payout_account || "Bank / bKash"}</div>
          <div style="margin-top:6px; padding:6px 8px; border-radius:8px; background:var(--bg); font-size:12px;">
            <strong>Workshop Login:</strong> <code>${s.username || "-"}</code> / <code>${s.password || "mech123"}</code>
          </div>
        </div>
        <button type="button" class="btn btn-outline btn-sm" style="margin-top:12px;" onclick="toggleShopAvailability(${s.id}, ${s.is_available})">
          Mark ${s.is_available ? "Busy" : "Available"}
        </button>
      </div>
    `
    )
    .join("");
}

function renderSettlements() {
  const rows = allBookings.filter((b) => b.assigned_shop_id && b.status !== "cancelled");
  const tbody = el("settlementsBody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:24px;">No assigned jobs yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map(
      (b) => `
      <tr>
        <td><strong>${b.booking_code}</strong></td>
        <td>${b.assigned_shop?.shop_name || "-"}</td>
        <td><strong>৳${b.total_bill}</strong></td>
        <td>৳${b.platform_commission}</td>
        <td><strong>৳${b.shop_net_payout}</strong></td>
        <td><span class="badge ${b.payment_status === "paid_to_platform" ? "badge-completed" : "badge-pending"}">${b.payment_status === "paid_to_platform" ? "Paid Us" : "Unpaid"}</span></td>
        <td><span class="badge ${b.shop_payout_status === "settled" ? "badge-completed" : "badge-quote_pending"}">${b.shop_payout_status.toUpperCase()}</span></td>
        <td><button type="button" class="btn btn-outline btn-sm" onclick="openBookingModal('${b.booking_code}', 'complete')">Update</button></td>
      </tr>
    `
    )
    .join("");
}

function renderAdsAdmin() {
  const list = el("adsList");
  if (!allAds.length) {
    list.innerHTML = `<div class="card-compact" style="grid-column:1/-1;color:var(--muted);">No ads created yet.</div>`;
    return;
  }
  list.innerHTML = allAds
    .map(
      (ad) => `
      <div class="card-compact">
        <div style="display:flex;justify-content:space-between;align-items:start;gap:8px;">
          <span class="badge badge-confirmed">${ad.badge}</span>
          <span class="badge ${ad.is_active ? "badge-completed" : "badge-cancelled"}">${ad.is_active ? "ACTIVE" : "PAUSED"}</span>
        </div>
        <h4 style="margin:10px 0 4px;">${ad.title}</h4>
        <p style="margin:0 0 10px; font-size:13px; color:var(--muted);">${ad.subtitle}</p>
        <div style="font-size:12px; color:var(--muted); margin-bottom:12px;">Theme: ${ad.bg_style} • Target: ${ad.target_filter}</div>
        <div style="display:flex; gap:8px;">
          <button type="button" class="btn btn-outline btn-sm" onclick="toggleAd(${ad.id}, ${ad.is_active})">${ad.is_active ? "Pause Ad" : "Activate Ad"}</button>
          <button type="button" class="btn btn-sm" style="background:#fee2e2;color:#991b1b;" onclick="deleteAd(${ad.id})">Delete</button>
        </div>
      </div>`
    )
    .join("");
}

window.toggleAd = async function (id, current) {
  const res = await authFetch(`/api/ads/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_active: !current }),
  });
  if (res) {
    showToast("Updated ad visibility on Home Page.");
    fetchData();
  }
};

window.deleteAd = async function (id) {
  const res = await authFetch(`/api/ads/${id}`, { method: "DELETE" });
  if (res) {
    showToast("Deleted ad banner.");
    fetchData();
  }
};

function renderUsersAdmin() {
  const tbody = el("usersTableBody");
  if (!allUsers.length) {
    tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:24px;">No registered users yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = allUsers
    .map(
      (u) => `
      <tr>
        <td><strong>${u.name}</strong><div style="font-size:12px;color:var(--muted);">📞 ${u.phone}</div></td>
        <td><code>${u.username}</code></td>
        <td><span class="badge badge-confirmed">${(u.membership_plan || "free").toUpperCase()}</span></td>
        <td><span class="badge ${u.role === "admin" ? "badge-cancelled" : u.role === "workshop" ? "badge-completed" : "badge-pending"}">${u.role.toUpperCase()}</span></td>
        <td>
          <div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
            <select id="userRoleSel-${u.id}" style="width:auto; padding:6px 10px;">
              <option value="customer" ${u.role === "customer" ? "selected" : ""}>Customer</option>
              <option value="workshop" ${u.role === "workshop" ? "selected" : ""}>Workshop</option>
              <option value="admin" ${u.role === "admin" ? "selected" : ""}>Admin</option>
            </select>
            <select id="userZoneSel-${u.id}" style="width:auto; padding:6px 10px;">
              <option value="bashundhara">Bashundhara</option>
              <option value="dhanmondi">Dhanmondi</option>
            </select>
            <button type="button" class="btn btn-primary btn-sm" onclick="updateUserRole(${u.id})">Update</button>
          </div>
        </td>
      </tr>`
    )
    .join("");
}

window.updateUserRole = async function (uid) {
  const role = el(`userRoleSel-${uid}`).value;
  const zone = el(`userZoneSel-${uid}`).value;
  const res = await authFetch(`/api/admin/users/${uid}/role`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role, zone }),
  });
  if (res && res.ok) {
    showToast(`Updated user role to ${role.toUpperCase()}!`);
    fetchData();
  }
};

function renderVouchersAdmin() {
  const list = el("vouchersList");
  if (!allVouchers.length) {
    list.innerHTML = `<div class="card-compact" style="grid-column:1/-1;color:var(--muted);">No vouchers yet.</div>`;
    return;
  }
  list.innerHTML = allVouchers
    .map(
      (v) => `
      <div class="card-compact">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <strong style="font-size:18px; color:var(--primary);">${v.code}</strong>
          <span class="badge ${v.is_active ? "badge-completed" : "badge-cancelled"}">${v.is_active ? "ACTIVE" : "INACTIVE"}</span>
        </div>
        <div style="margin:8px 0; font-weight:700;">
          ${v.discount_type === "percent" ? `${v.discount_value}% OFF (max ৳${v.max_discount})` : `৳${v.discount_value} FLAT OFF`}
        </div>
        <div style="font-size:13px; color:var(--muted); margin-bottom:12px;">${v.description || ""}</div>
        <button type="button" class="btn btn-sm" style="background:#fee2e2;color:#991b1b;" onclick="deleteVoucher(${v.id})">Delete Voucher</button>
      </div>`
    )
    .join("");
}

window.deleteVoucher = async function (id) {
  const res = await authFetch(`/api/admin/vouchers/${id}`, { method: "DELETE" });
  if (res && res.ok) {
    showToast("Deleted voucher.");
    fetchData();
  }
};

function switchView(view) {
  activeView = view;
  el("viewQueue").style.display = view === "queue" ? "block" : "none";
  el("viewShops").style.display = view === "shops" ? "block" : "none";
  el("viewSettlements").style.display = view === "settlements" ? "block" : "none";
  el("viewAds").style.display = view === "ads" ? "block" : "none";
  el("viewUsers").style.display = view === "users" ? "block" : "none";
  el("viewVouchers").style.display = view === "vouchers" ? "block" : "none";
  el("navQueue").classList.toggle("active", view === "queue");
  el("navShops").classList.toggle("active", view === "shops");
  el("navSettlements").classList.toggle("active", view === "settlements");
  el("navAds").classList.toggle("active", view === "ads");
  el("navUsers").classList.toggle("active", view === "users");
  el("navVouchers").classList.toggle("active", view === "vouchers");
}

document.addEventListener("DOMContentLoaded", () => {
  el("navQueue").onclick = () => switchView("queue");
  el("navShops").onclick = () => switchView("shops");
  el("navSettlements").onclick = () => switchView("settlements");
  el("navAds").onclick = () => switchView("ads");
  el("navUsers").onclick = () => switchView("users");
  el("navVouchers").onclick = () => switchView("vouchers");
  el("closeModalBtn").onclick = closeModal;
  el("manageModal").onclick = (e) => {
    if (e.target === el("manageModal")) closeModal();
  };

  document.querySelectorAll(".modal-tab-btn").forEach((btn) => {
    btn.onclick = () => {
      activeModalTab = btn.getAttribute("data-mtab");
      const b = allBookings.find((x) => x.booking_code === selectedBookingCode);
      if (b) renderModalContent(b);
    };
  });

  document.querySelectorAll("#statusFilterChips .chip").forEach((chip) => {
    chip.onclick = () => {
      statusFilter = chip.getAttribute("data-status");
      document.querySelectorAll("#statusFilterChips .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      renderQueue();
    };
  });

  el("searchInput").oninput = renderQueue;
  el("zoneFilter").onchange = fetchData;

  el("addShopForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await authFetch("/api/shops", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        shop_name: el("shopName").value.trim(),
        owner_name: el("ownerName").value.trim(),
        phone: el("shopPhone").value.trim(),
        zone: el("shopZone").value,
        address: el("shopAddress").value.trim(),
        payout_account: el("shopPayoutAccount").value.trim(),
        username: el("shopUsername").value.trim(),
        password: el("shopPassword").value.trim(),
        supports_car: el("supportsCar").checked,
        supports_bike: el("supportsBike").checked,
      }),
    });
    if (res && res.ok) {
      el("addShopForm").reset();
      showToast("Added partner workshop with portal login!");
      fetchData();
    }
  };

  el("addAdForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await authFetch("/api/ads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        badge: el("adBadge").value.trim(),
        title: el("adTitle").value.trim(),
        subtitle: el("adSubtitle").value.trim(),
        cta_text: el("adCta").value.trim(),
        target_filter: el("adTarget").value,
        bg_style: el("adBg").value,
      }),
    });
    if (res && res.ok) {
      el("addAdForm").reset();
      showToast("Published new home page ad!");
      fetchData();
    }
  };

  el("addVoucherForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await authFetch("/api/admin/vouchers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: el("vCode").value.trim().toUpperCase(),
        discount_type: el("vType").value,
        discount_value: Number(el("vValue").value || 0),
        max_discount: Number(el("vMax").value || 0),
        description: el("vDesc").value.trim(),
      }),
    });
    if (res && res.ok) {
      el("addVoucherForm").reset();
      showToast("Added new promo voucher!");
      fetchData();
    } else if (res) {
      const d = await res.json();
      showToast(d.error || "Failed adding voucher.", true);
    }
  };

  el("refreshBtn").onclick = fetchData;
  el("logoutBtn").onclick = async () => {
    try {
      await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    } catch (_) {}
    redirectToLogin();
  };

  fetchData();
});
