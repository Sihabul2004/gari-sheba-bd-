let allShops = [];
let allBookings = [];
let allTechs = [];
let allAds = [];
let allUsers = [];
let allVouchers = [];
let allPayments = [];
let allRefunds = [];
let allMemSubs = [];
let allComplaints = [];
let allClaims = [];
let analytics = {};
let activeView = "queue";
let statusFilter = "";
let selectedBookingCode = null;
let activeModalTab = "dispatch";

const el = (id) => document.getElementById(id);

function badgeClass(st) {
  return `badge badge-${st || "pending"}`;
}

function getCsrf() {
  const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

async function authFetch(url, opts = {}) {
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

function showToast(msg, isError = false) {
  const box = el("toastBox");
  box.textContent = msg;
  box.className = "notice-box " + (isError ? "notice-warn" : "notice-success");
  box.style.display = "block";
  setTimeout(() => (box.style.display = "none"), 4000);
}

async function fetchData(fromPoll = false) {
  if (fromPoll && document.hidden) return;
  // Do not interrupt Admin if typing in an input/select/textarea during background poll
  if (fromPoll && document.activeElement && ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName) && document.activeElement.id !== "searchInput") {
    return;
  }
  const zone = el("zoneFilter").value;
  const q = zone ? `?zone=${encodeURIComponent(zone)}` : "";
  const [shopsR, bookR, techR, adsR, usersR, vouR, payR, compR, claimR, anaR, catR] = await Promise.all([
    authFetch("/api/shops"),
    authFetch(`/api/bookings${q}`),
    authFetch("/api/admin/technicians"),
    authFetch("/api/ads?all=1"),
    authFetch("/api/admin/users"),
    authFetch("/api/admin/vouchers"),
    authFetch("/api/admin/payments"),
    authFetch("/api/admin/complaints"),
    authFetch("/api/admin/warranty-claims"),
    authFetch("/api/admin/analytics"),
    fetch("/api/catalog"),
  ]);
  if (!shopsR || !bookR) return;

  allShops = (await shopsR.json()).shops || [];
  allBookings = (await bookR.json()).bookings || [];
  allTechs = techR && techR.ok ? (await techR.json()).technicians || [] : [];
  allAds = adsR && adsR.ok ? (await adsR.json()).ads || [] : [];
  allUsers = usersR && usersR.ok ? (await usersR.json()).users || [] : [];
  allVouchers = vouR && vouR.ok ? (await vouR.json()).vouchers || [] : [];
  if (payR && payR.ok) {
    const pd = await payR.json();
    allPayments = pd.payments || [];
    allRefunds = pd.refunds || [];
    allMemSubs = pd.membership_subscriptions || [];
    if (!fromPoll && el("googleClientIdInput")) {
      el("googleClientIdInput").value = pd.google_client_id || "";
    }
  }
  allComplaints = compR && compR.ok ? (await compR.json()).complaints || [] : [];
  allClaims = claimR && claimR.ok ? (await claimR.json()).claims || [] : [];
  analytics = anaR && anaR.ok ? await anaR.json() : {};
  if (catR.ok && !fromPoll) {
    const cd = await catR.json();
    const vf = cd.visit_fees || {};
    el("vfSosCar").value = vf.roadside?.car ?? 600;
    el("vfSosBike").value = vf.roadside?.bike ?? 350;
    el("vfHomeCar").value = vf.home?.car ?? 400;
    el("vfHomeBike").value = vf.home?.bike ?? 250;
    el("vfWsCar").value = vf.in_workshop?.car ?? 0;
    el("vfWsBike").value = vf.in_workshop?.bike ?? 0;
  }

  el("ephemeralBanner").style.display = analytics.ephemeral_storage ? "block" : "none";
  renderStats();
  renderQueue();
  renderShops();
  renderTechs();
  renderPaymentsAndSettlements();
  renderDisputes();
  renderUsers();
  renderVouchers();
  renderAdsAndAudit();

  if (selectedBookingCode) {
    const upd = allBookings.find((b) => b.booking_code === selectedBookingCode);
    if (upd) renderModalContent(upd);
  }
}

function renderStats() {
  const searching = allBookings.filter((b) => ["REQUESTED", "SEARCHING_WORKSHOP"].includes(b.status)).length;
  el("statTotal").textContent = String(analytics.total_bookings ?? allBookings.length);
  el("statCompleted").textContent = String(analytics.completed ?? 0);
  el("statRevenue").textContent = `৳${analytics.verified_revenue ?? 0}`;
  const pendingMem = allMemSubs.filter((m) => m.status === "PENDING_VERIFICATION").length;
  el("statAlerts").textContent = `${(analytics.pending_payments ?? 0) + pendingMem} / ${analytics.open_complaints ?? 0}`;
  el("navPendingCount").textContent = String(searching);
  el("navShopCount").textContent = String(allShops.length);
  el("navDisputeCount").textContent = String((analytics.open_complaints ?? 0) + allClaims.filter((c) => c.status === "SUBMITTED").length);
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

  const tb = el("bookingsTableBody");
  if (!filtered.length) {
    tb.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:24px;">No matching bookings.</td></tr>`;
    return;
  }
  tb.innerHTML = filtered
    .map(
      (b) => {
        const pq = b.pending_quotation;
        return `
      <tr>
        <td><strong>${b.booking_code}</strong><div style="font-size:11.5px;color:var(--muted);">OTP ${b.otp_verified ? "Verified ✓" : "Pending"}</div></td>
        <td><strong>${b.customer_name}</strong><div style="font-size:12px;">${b.customer_phone}</div></td>
        <td><div style="font-weight:600;text-transform:capitalize;">${b.zone}</div><div style="font-size:12px;color:var(--muted);">${b.service_mode}</div></td>
        <td><div>${b.issue_category}</div><div style="font-size:12px;color:var(--muted);">${b.vehicle_type.toUpperCase()} ${b.vehicle_model || ""}</div></td>
        <td>${b.assigned_shop ? `<strong>${b.assigned_shop.shop_name}</strong><div style="font-size:12px;color:var(--muted);">${b.assigned_technician?.name || b.assigned_mechanic_name || "No tech"}</div>` : `<span style="color:var(--amber);">Unassigned</span>`}</td>
        <td>
          <strong>Approved: ৳${b.total_bill}</strong>
          ${pq ? `<div style="font-size:11.5px;font-weight:700;color:#c2410c;">⏳ Pending V${pq.version_num}: ৳${pq.new_total}</div>` : ""}
          <div style="font-size:11.5px;color:var(--muted);">V${b.current_quote_version} (${b.quote_status}) • ${b.payment_status}</div>
        </td>
        <td><span class="${badgeClass(b.status)}">${b.status}</span></td>
        <td><button type="button" class="btn btn-dark btn-sm" onclick="openBookingModal('${b.booking_code}')">Manage</button></td>
      </tr>`;
      }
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

function renderModalContent(b) {
  el("modalTitle").textContent = b.booking_code;
  el("modalBadge").textContent = b.status;
  el("modalBadge").className = badgeClass(b.status);
  el("modalSubtitle").textContent = `${b.customer_name} (${b.customer_phone}) • ${b.zone.toUpperCase()} • ${b.service_mode}`;

  document.querySelectorAll(".modal-tab-btn").forEach((btn) => {
    const act = btn.getAttribute("data-mtab") === activeModalTab;
    btn.className = `btn btn-sm modal-tab-btn ${act ? "btn-primary" : "btn-outline"}`;
  });

  if (activeModalTab === "dispatch") {
    const shopOpts = [
      `<option value="">-- Unassigned --</option>`,
      ...allShops.map((s) => `<option value="${s.id}" ${b.assigned_shop_id === s.id ? "selected" : ""}>${s.shop_name} (${s.zone} • ${s.verification_status})</option>`),
    ].join("");
    const techOpts = [
      `<option value="">-- No Technician --</option>`,
      ...allTechs
        .filter((t) => !b.assigned_shop_id || t.shop_id === b.assigned_shop_id)
        .map((t) => `<option value="${t.id}" ${b.assigned_technician_id === t.id ? "selected" : ""}>${t.name} (${t.shop_name || ""})</option>`),
    ].join("");
    const statuses = [
      "REQUESTED", "SEARCHING_WORKSHOP", "ACCEPTED", "TECHNICIAN_ASSIGNED", "EN_ROUTE", "ARRIVED",
      "INSPECTION_IN_PROGRESS", "QUOTE_PENDING_CUSTOMER", "QUOTE_APPROVED", "REPAIR_IN_PROGRESS",
      "COMPLETION_SUBMITTED", "CUSTOMER_CONFIRMATION_PENDING", "COMPLETED", "CANCELLED", "REJECTED", "DISPUTED",
    ]
      .map((st) => `<option value="${st}" ${b.status === st ? "selected" : ""}>${st}</option>`)
      .join("");

    const histHtml = (b.status_history || [])
      .map((h) => `<div style="font-size:12px; padding:3px 0; border-bottom:1px dashed var(--border);"><strong>${h.to_status}</strong> (${h.changed_by_role}) — ${h.note} <span style="color:var(--muted);">${h.created_at.slice(0, 16)}</span></div>`)
      .join("");

    el("modalBody").innerHTML = `
      <div class="form-row" style="margin-bottom:12px;">
        <div class="card-compact" style="background:var(--bg);">
          <div><strong>Issue:</strong> ${b.issue_category}</div>
          <div><strong>Address:</strong> ${b.address_text}</div>
          <div><strong>Findings:</strong> ${b.inspection_findings || "-"}</div>
          <div><strong>Extra Issues:</strong> ${b.additional_problems || "-"}</div>
          <div style="margin-top:8px; display:flex; gap:6px; flex-wrap:wrap;">
            <a href="tel:${b.customer_phone}" class="btn btn-outline btn-sm">📞 Call Customer</a>
            <button type="button" class="btn btn-outline btn-sm" onclick="copyBanglaDispatch('${b.booking_code}')">📋 Copy Bangla Summary</button>
          </div>
        </div>
        <div>
          <div class="form-group"><label class="form-label">Manual Shop Dispatch</label><select id="mShopId">${shopOpts}</select></div>
          <div class="form-group"><label class="form-label">Assign Technician</label><select id="mTechId">${techOpts}</select></div>
          <div class="form-group"><label class="form-label">Status</label><select id="mStatus">${statuses}</select></div>
          <button type="button" class="btn btn-primary btn-sm" onclick="saveDispatch('${b.booking_code}')">Save Manual Dispatch</button>
        </div>
      </div>

      <div class="photo-compare-grid" style="margin-bottom:12px;">
        <div class="photo-compare-card"><div style="font-size:11px;font-weight:700;">BEFORE PHOTO</div>${b.before_photo_path ? `<img src="${b.before_photo_path}" />` : `<div style="font-size:12px;color:var(--muted);">None</div>`}</div>
        <div class="photo-compare-card"><div style="font-size:11px;font-weight:700;color:var(--teal);">AFTER PHOTO</div>${b.after_photo_path ? `<img src="${b.after_photo_path}" />` : `<div style="font-size:12px;color:var(--muted);">None</div>`}</div>
      </div>

      <div class="card-compact" style="background:var(--bg);">
        <div style="font-weight:700; font-size:12.5px; margin-bottom:6px;">Status History Audit Trail</div>
        ${histHtml}
      </div>
    `;
  } else if (activeModalTab === "quote") {
    const pq = b.pending_quotation;
    const qHist = (b.quotation_versions || [])
      .map(
        (q) => `<div style="font-size:12px; padding:5px 0; border-bottom:1px dashed var(--border);">
          <strong>V${q.version_num}</strong>: ৳${q.previous_total} → <strong>৳${q.new_total}</strong>
          <span class="${badgeClass(q.status)}">${q.status}</span> • <em>${q.reason}</em> (${q.created_by_role}, ${q.created_at.slice(0, 16)})
          ${q.customer_consent_accepted ? `<span style="color:var(--teal); font-weight:700;">✓ Customer Consent Confirmed</span>` : ""}
          ${q.customer_note ? `<div style="color:#1e40af; margin-top:2px;">💬 Customer Note: "${q.customer_note}"</div>` : ""}
        </div>`
      )
      .join("");

    el("modalBody").innerHTML = `
      ${
        pq
          ? `<div class="notice-box notice-warn">
              ⏳ <strong>Pending Workshop Quotation V${pq.version_num}: ৳${pq.new_total}</strong> (Parts: ৳${pq.parts_cost}, Labor: ৳${pq.labor_cost}, Inspection: ৳${pq.inspection_charge || 0}, Other: ৳${pq.other_charges || 0})<br/>
              Reason: <em>"${pq.reason}"</em> — Currently awaiting Customer's Updated Consent! Approved bill stays at <strong>৳${b.total_bill}</strong> until approved (or Admin override below).
            </div>`
          : ""
      }
      <div class="notice-box notice-info">Admin bill corrections immediately apply an authoritative <strong>ADMIN_CORRECTION</strong> quotation version and audit log without deleting history.</div>
      <div class="form-row">
        <div class="form-group"><label class="form-label">Parts Cost (৳)</label><input type="number" id="mParts" value="${pq ? pq.parts_cost : b.parts_cost}" min="0" /></div>
        <div class="form-group"><label class="form-label">Labor Cost (৳)</label><input type="number" id="mLabor" value="${pq ? pq.labor_cost : b.labor_cost}" min="0" /></div>
      </div>
      <div class="form-row">
        <div class="form-group"><label class="form-label">Inspection Charge (৳)</label><input type="number" id="mInsp" value="${pq ? pq.inspection_charge || 0 : b.inspection_charge || 0}" min="0" /></div>
        <div class="form-group"><label class="form-label">Other Charges (৳)</label><input type="number" id="mOther" value="${pq ? pq.other_charges || 0 : b.other_charges || 0}" min="0" /></div>
      </div>
      <div class="form-row">
        <div class="form-group"><label class="form-label">Platform Commission (৳)</label><input type="number" id="mComm" value="${b.platform_commission || 0}" min="0" /></div>
        <div class="form-group"><label class="form-label">Mandatory Audit Reason *</label><input type="text" id="mReason" placeholder="Reason for Admin bill correction" /></div>
      </div>
      <button type="button" class="btn btn-primary btn-sm" onclick="submitAdminCorrection('${b.booking_code}')">Record Audited Bill Correction</button>
      <div class="card-compact" style="background:var(--bg); margin-top:14px;">
        <div style="font-weight:700; font-size:12.5px; margin-bottom:6px;">Quotation Version History (Approved Total: ৳${b.total_bill})</div>
        ${qHist}
      </div>
    `;
  } else {
    el("modalBody").innerHTML = `
      <div class="form-row">
        <div class="form-group">
          <label class="form-label">Shop Payout Status</label>
          <select id="mPayout">
            <option value="PENDING" ${b.shop_payout_status === "PENDING" ? "selected" : ""}>PENDING (Net: ৳${b.shop_net_payout})</option>
            <option value="SETTLED" ${b.shop_payout_status === "SETTLED" ? "selected" : ""}>SETTLED</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Platform Commission (৳)</label>
          <input type="number" id="mComm2" value="${b.platform_commission || 0}" min="0" />
        </div>
      </div>
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <button type="button" class="btn btn-primary btn-sm" onclick="saveSettlementModal('${b.booking_code}')">Save Settlement</button>
        <button type="button" class="btn btn-outline btn-sm" onclick="resetOtp('${b.booking_code}')">🔄 Reset Locked OTP (${b.otp_attempts}/5 fails)</button>
      </div>
    `;
  }
}

window.copyBanglaDispatch = async function (code) {
  const b = allBookings.find((x) => x.booking_code === code);
  if (!b) return;
  const pq = b.pending_quotation;
  const txt = [
    `🔧 *Mech Dispatch — ${b.booking_code}*`,
    `কাস্টমার: ${b.customer_name} (${b.customer_phone})`,
    `যানবাহন: ${b.vehicle_type.toUpperCase()} ${b.vehicle_model || ""}`,
    `সমস্যা: ${b.issue_category}`,
    `ঠিকানা: ${b.address_text} (${b.zone.toUpperCase()})`,
    b.maps_url ? `লোকেশন পিন: ${b.maps_url}` : "",
    `অনুমোদিত বিল: ৳${b.total_bill}${pq ? ` (সংশোধিত প্রস্তাব V${pq.version_num}: ৳${pq.new_total} — কাস্টমার অনুমোদনের অপেক্ষায়)` : ""}`,
  ]
    .filter(Boolean)
    .join("\n");
  try {
    await navigator.clipboard.writeText(txt);
    showToast(`Copied Bangla WhatsApp summary for ${code}!`);
  } catch {
    prompt("Copy Bangla Dispatch Summary:", txt);
  }
};

window.saveDispatch = async function (code) {
  const res = await authFetch(`/api/bookings/${encodeURIComponent(code)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      assigned_shop_id: el("mShopId").value ? Number(el("mShopId").value) : null,
      assigned_technician_id: el("mTechId").value ? Number(el("mTechId").value) : null,
      status: el("mStatus").value,
    }),
  });
  if (res && res.ok) {
    showToast(`Saved dispatch for ${code}`);
    fetchData();
  }
};

window.submitAdminCorrection = async function (code) {
  const reason = el("mReason").value.trim();
  if (!reason) return showToast("Audit reason is mandatory.", true);
  const res = await authFetch(`/api/admin/bookings/${encodeURIComponent(code)}/bill-correction`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      parts_cost: Number(el("mParts").value || 0),
      labor_cost: Number(el("mLabor").value || 0),
      inspection_charge: Number(el("mInsp").value || 0),
      other_charges: Number(el("mOther").value || 0),
      platform_commission: Number(el("mComm").value || 0),
      reason,
    }),
  });
  if (res && res.ok) {
    showToast(`Audited bill correction saved for ${code}`);
    fetchData();
  }
};

window.saveSettlementModal = async function (code) {
  const res = await authFetch(`/api/bookings/${encodeURIComponent(code)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      shop_payout_status: el("mPayout").value,
      platform_commission: Number(el("mComm2").value || 0),
    }),
  });
  if (res && res.ok) {
    showToast(`Updated settlement for ${code}`);
    fetchData();
  }
};

window.resetOtp = async function (code) {
  const res = await authFetch(`/api/admin/bookings/${encodeURIComponent(code)}/reset-otp`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  if (res && res.ok) {
    showToast(`Generated fresh OTP & unlocked attempts for ${code}`);
    fetchData();
  }
};

function renderShops() {
  el("shopsList").innerHTML = allShops
    .map(
      (s) => `
      <div class="card-compact">
        <div style="display:flex; justify-content:space-between; align-items:start; gap:8px;">
          <div><strong>${s.shop_name}</strong><div style="font-size:12px;color:var(--muted);">${s.zone.toUpperCase()} • ${s.owner_name}</div></div>
          <span class="badge ${s.verification_status === "VERIFIED" ? "badge-completed" : "badge-pending"}">${s.verification_status}</span>
        </div>
        <div style="font-size:13px; margin:8px 0;">
          <div>📞 ${s.phone} • ${s.is_online ? "🟢 ONLINE 25km" : "⚪ OFFLINE"}</div>
          <div>📍 ${s.address}</div>
          ${s.is_suspended ? `<div style="color:#dc2626;font-weight:700;">⛔ SUSPENDED</div>` : ""}
        </div>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" onclick="verifyShop(${s.id},'VERIFIED',false)">✓ Verify</button>
          <button type="button" class="btn btn-outline btn-sm" onclick="verifyShop(${s.id},'REJECTED',false)">Reject</button>
          <button type="button" class="btn btn-sm" style="background:#fee2e2;color:#991b1b;" onclick="verifyShop(${s.id},'${s.verification_status}',${!s.is_suspended})">${s.is_suspended ? "Unsuspend" : "Suspend"}</button>
        </div>
      </div>`
    )
    .join("");
}

window.verifyShop = async function (id, verification_status, is_suspended) {
  const res = await authFetch(`/api/admin/shops/${id}/verify`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ verification_status, is_suspended }),
  });
  if (res && res.ok) {
    showToast("Updated workshop verification/suspension.");
    fetchData();
  }
};

function renderTechs() {
  el("adminTechsList").innerHTML = allTechs.length
    ? allTechs
        .map(
          (t) => `
          <div class="card-compact">
            <div style="display:flex; justify-content:space-between;"><strong>${t.name}</strong><span class="badge ${t.verification_status === "VERIFIED" ? "badge-completed" : "badge-pending"}">${t.verification_status}</span></div>
            <div style="font-size:12.5px; color:var(--muted); margin:6px 0;">Shop: ${t.shop_name || "-"} • 📞 ${t.phone} • Jobs: ${t.completed_jobs}</div>
            <button type="button" class="btn btn-primary btn-sm" onclick="verifyTech(${t.id}, '${t.verification_status === "VERIFIED" ? "UNVERIFIED" : "VERIFIED"}')">
              ${t.verification_status === "VERIFIED" ? "Revoke Verification" : "✓ Verify Technician"}
            </button>
          </div>`
        )
        .join("")
    : `<div style="color:var(--muted);">No technicians found.</div>`;
}

window.verifyTech = async function (id, verification_status) {
  const res = await authFetch(`/api/admin/technicians/${id}/verify`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ verification_status }),
  });
  if (res && res.ok) {
    showToast("Updated technician verification.");
    fetchData();
  }
};

function renderPaymentsAndSettlements() {
  el("paymentsBody").innerHTML = allPayments.length
    ? allPayments
        .map(
          (p) => `
          <tr>
            <td>#${p.id}</td>
            <td><strong>${p.booking_code}</strong><div style="font-size:11.5px;color:var(--muted);">${p.invoice_number}</div></td>
            <td>${p.customer_name}</td>
            <td>${p.payment_method}<div style="font-size:11.5px;">TX: <code>${p.transaction_ref}</code></div></td>
            <td><strong>৳${p.amount}</strong></td>
            <td><span class="badge ${p.status === "VERIFIED" ? "badge-completed" : p.status === "REJECTED" ? "badge-cancelled" : "badge-pending"}">${p.status}</span></td>
            <td>
              ${
                p.status === "PENDING_VERIFICATION"
                  ? `<div style="display:flex;gap:6px;"><button class="btn btn-primary btn-sm" onclick="verifyPayment(${p.id},'VERIFIED')">Verify</button><button class="btn btn-outline btn-sm" onclick="verifyPayment(${p.id},'REJECTED')">Reject</button></div>`
                  : p.verification_note || "-"
              }
            </td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:18px;">No submitted payment records yet.</td></tr>`;

  if (el("membershipSubsBody")) {
    el("membershipSubsBody").innerHTML = allMemSubs.length
      ? allMemSubs
          .map(
            (m) => `
            <tr>
              <td>#${m.id}</td>
              <td><strong>${m.customer_name}</strong><div style="font-size:11.5px;color:var(--muted);">${m.customer_phone || ""} ${m.customer_email ? `• ${m.customer_email}` : ""}</div></td>
              <td><strong>${m.plan_id.toUpperCase()}</strong> • ৳${m.amount}</td>
              <td>${m.payment_method}<div style="font-size:11.5px;">TX: <code>${m.transaction_ref}</code> ${m.sender_phone ? `(${m.sender_phone})` : ""}</div></td>
              <td><span class="badge ${m.status === "VERIFIED" ? "badge-completed" : m.status === "REJECTED" ? "badge-cancelled" : "badge-pending"}">${m.status}</span></td>
              <td>
                ${
                  m.status === "PENDING_VERIFICATION"
                    ? `<div style="display:flex;gap:6px;"><button class="btn btn-primary btn-sm" onclick="verifyMemSub(${m.id},'VERIFIED')">Activate</button><button class="btn btn-outline btn-sm" onclick="verifyMemSub(${m.id},'REJECTED')">Reject</button></div>`
                    : m.admin_note || "-"
                }
              </td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:18px;">No membership subscription requests yet.</td></tr>`;
  }

  const assigned = allBookings.filter((b) => b.assigned_shop_id && b.status !== "CANCELLED");
  el("settlementsBody").innerHTML = assigned.length
    ? assigned
        .map(
          (b) => `
          <tr>
            <td><strong>${b.booking_code}</strong></td>
            <td>${b.assigned_shop?.shop_name || "-"}</td>
            <td>৳${b.total_bill}</td>
            <td>৳${b.platform_commission}</td>
            <td><strong>৳${b.shop_net_payout}</strong></td>
            <td>${b.payment_status}</td>
            <td><span class="badge ${b.shop_payout_status === "SETTLED" ? "badge-completed" : "badge-pending"}">${b.shop_payout_status}</span></td>
            <td><button class="btn btn-outline btn-sm" onclick="openBookingModal('${b.booking_code}','complete')">Settle</button></td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:18px;">No assigned jobs yet.</td></tr>`;

  el("refundsList").innerHTML = allRefunds.length
    ? allRefunds
        .map(
          (r) => `<div style="display:flex;justify-content:space-between;align-items:center;padding:8px;border:1px solid var(--border);border-radius:8px;margin-bottom:6px;">
            <div><strong>${r.booking_code}</strong> • ৳${r.amount} — ${r.reason} <span class="badge badge-pending">${r.status}</span></div>
            ${r.status === "REFUND_PENDING" ? `<button class="btn btn-primary btn-sm" onclick="markRefunded(${r.id})">Mark Refunded</button>` : ""}
          </div>`
        )
        .join("")
    : `<div style="color:var(--muted);font-size:13px;">No refunds initiated.</div>`;
}

window.verifyMemSub = async function (id, status) {
  const admin_note = status === "REJECTED" ? prompt("Reason for rejecting membership payment:", "Invalid Transaction ID") || "Rejected" : "Verified & activated 30-day plan";
  const res = await authFetch(`/api/admin/membership-subscriptions/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status, admin_note }),
  });
  if (res && res.ok) {
    showToast(`Membership request #${id} ${status === "VERIFIED" ? "activated" : "rejected"}.`);
    fetchData(false);
  }
};

window.verifyPayment = async function (pid, status) {
  const note = status === "REJECTED" ? prompt("Reason for rejecting payment:", "TX ID not received") || "Rejected" : "Verified by Admin";
  const res = await authFetch(`/api/admin/payments/${pid}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status, verification_note: note }),
  });
  if (res && res.ok) {
    showToast(`Payment #${pid} marked ${status}!`);
    fetchData();
  }
};

window.markRefunded = async function (rid) {
  const res = await authFetch(`/api/admin/refunds/${rid}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  if (res && res.ok) {
    showToast("Refund marked REFUNDED.");
    fetchData();
  }
};

function renderDisputes() {
  el("complaintsList").innerHTML = allComplaints.length
    ? allComplaints
        .map(
          (c) => `
          <div class="card-compact" style="background:var(--bg);">
            <div style="display:flex;justify-content:space-between;"><strong>${c.booking_code} • ${c.category}</strong><span class="badge ${c.status === "RESOLVED" ? "badge-completed" : "badge-pending"}">${c.status}</span></div>
            <div style="font-size:13px;margin:6px 0;">${c.description}</div>
            ${c.admin_resolution ? `<div style="font-size:12px;color:var(--teal);">Resolution: ${c.admin_resolution}</div>` : ""}
            ${c.status !== "RESOLVED" ? `<button class="btn btn-primary btn-sm" style="margin-top:6px;" onclick="resolveComplaint(${c.id})">Resolve Dispute</button>` : ""}
          </div>`
        )
        .join("")
    : `<div style="color:var(--muted);font-size:13px;">No complaints reported.</div>`;

  el("claimsList").innerHTML = allClaims.length
    ? allClaims
        .map(
          (w) => `
          <div class="card-compact" style="background:var(--bg);">
            <div style="display:flex;justify-content:space-between;"><strong>${w.booking_code} • Warranty until ${w.warranty_expires_at || "-"}</strong><span class="badge badge-pending">${w.status}</span></div>
            <div style="font-size:13px;margin:6px 0;">${w.issue_description}</div>
            ${w.status === "SUBMITTED" ? `<div style="display:flex;gap:6px;"><button class="btn btn-primary btn-sm" onclick="updateClaim(${w.id},'APPROVED')">Approve</button><button class="btn btn-outline btn-sm" onclick="updateClaim(${w.id},'REJECTED')">Reject</button></div>` : ""}
          </div>`
        )
        .join("")
    : `<div style="color:var(--muted);font-size:13px;">No warranty claims.</div>`;
}

window.resolveComplaint = async function (cid) {
  const admin_resolution = prompt("Enter resolution details:", "Reviewed audit trail and adjusted bill.");
  if (!admin_resolution) return;
  const res = await authFetch(`/api/admin/complaints/${cid}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status: "RESOLVED", admin_resolution }),
  });
  if (res && res.ok) {
    showToast("Complaint resolved.");
    fetchData();
  }
};

window.updateClaim = async function (wid, status) {
  const admin_note = prompt("Admin warranty note:", "");
  const res = await authFetch(`/api/admin/warranty-claims/${wid}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status, admin_note }),
  });
  if (res && res.ok) {
    showToast(`Warranty claim ${status}.`);
    fetchData();
  }
};

function renderUsers() {
  el("usersTableBody").innerHTML = allUsers
    .map(
      (u) => `
      <tr>
        <td><strong>${u.name}</strong><div style="font-size:12px;color:var(--muted);">${u.phone || "-"} ${u.email ? `• ${u.email}` : ""}</div></td>
        <td><code>${u.username}</code></td>
        <td>${(u.membership_plan || "free").toUpperCase()}</td>
        <td><span class="badge badge-confirmed">${u.role.toUpperCase()}</span></td>
        <td>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <select id="uRole-${u.id}" style="width:auto;padding:6px;">
              <option value="customer" ${u.role === "customer" ? "selected" : ""}>Customer</option>
              <option value="workshop" ${u.role === "workshop" ? "selected" : ""}>Workshop</option>
              <option value="technician" ${u.role === "technician" ? "selected" : ""}>Technician</option>
              <option value="admin" ${u.role === "admin" ? "selected" : ""}>Admin</option>
            </select>
            <select id="uPlan-${u.id}" style="width:auto;padding:6px;">
              <option value="free" ${(u.membership_plan || "free") === "free" ? "selected" : ""}>Basic (Free)</option>
              <option value="silver" ${u.membership_plan === "silver" ? "selected" : ""}>Silver</option>
              <option value="gold" ${u.membership_plan === "gold" ? "selected" : ""}>Gold</option>
            </select>
            <select id="uZone-${u.id}" style="width:auto;padding:6px;"><option value="bashundhara">Bashundhara</option><option value="dhanmondi">Dhanmondi</option></select>
            <button class="btn btn-primary btn-sm" onclick="changeUserRole(${u.id})">Save</button>
          </div>
        </td>
      </tr>`
    )
    .join("");
}

window.changeUserRole = async function (uid) {
  const res = await authFetch(`/api/admin/users/${uid}/role`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      role: el(`uRole-${uid}`).value,
      membership_plan: el(`uPlan-${uid}`).value,
      zone: el(`uZone-${uid}`).value,
    }),
  });
  if (res && res.ok) {
    showToast("Updated user role & membership.");
    fetchData(false);
  }
};

function renderVouchers() {
  el("vouchersList").innerHTML = allVouchers
    .map(
      (v) => `
      <div class="card-compact">
        <div style="display:flex;justify-content:space-between;"><strong>${v.code}</strong><span class="badge badge-completed">${v.used_count}/${v.usage_limit || "∞"} used</span></div>
        <div style="font-size:13px;margin:6px 0;">${v.discount_type === "percent" ? `${v.discount_value}% (cap ৳${v.max_discount})` : `৳${v.discount_value} flat`} • Min ৳${v.min_bill || 0}</div>
        <div style="font-size:12px;color:var(--muted);margin-bottom:8px;">Exp: ${v.expires_at || "None"} • ${v.description}</div>
        <button class="btn btn-sm" style="background:#fee2e2;color:#991b1b;" onclick="deleteVoucher(${v.id})">Delete</button>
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

function renderAdsAndAudit() {
  el("adsList").innerHTML = allAds
    .map(
      (ad) => `
      <div class="card-compact">
        <div style="display:flex;justify-content:space-between;"><span class="badge badge-confirmed">${ad.badge}</span><span class="badge ${ad.is_active ? "badge-completed" : "badge-cancelled"}">${ad.is_active ? "ACTIVE" : "PAUSED"}</span></div>
        <h4 style="margin:8px 0 4px;">${ad.title}</h4>
        <p style="font-size:12.5px;color:var(--muted);margin:0 0 10px;">${ad.subtitle}</p>
        <div style="display:flex;gap:6px;"><button class="btn btn-outline btn-sm" onclick="toggleAd(${ad.id},${ad.is_active})">${ad.is_active ? "Pause" : "Activate"}</button><button class="btn btn-sm" style="background:#fee2e2;color:#991b1b;" onclick="deleteAd(${ad.id})">Delete</button></div>
      </div>`
    )
    .join("");

  const logs = analytics.audit_logs || [];
  el("auditLogsList").innerHTML = logs.length
    ? logs
        .map(
          (l) => `<div style="padding:6px 8px;border:1px solid var(--border);border-radius:8px;background:var(--bg);">
            <strong>${l.action}</strong> on <code>${l.target_type}:${l.target_id}</code> by <strong>${l.actor_name}</strong> (${l.actor_role}) — ${l.details} <span style="color:var(--muted);">${l.created_at}</span>
          </div>`
        )
        .join("")
    : `<div style="color:var(--muted);">No audit logs yet.</div>`;
}

window.toggleAd = async function (id, curr) {
  await authFetch(`/api/ads/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ is_active: !curr }) });
  fetchData();
};

window.deleteAd = async function (id) {
  await authFetch(`/api/ads/${id}`, { method: "DELETE" });
  fetchData();
};

function switchView(view) {
  activeView = view;
  const views = ["queue", "shops", "techs", "payments", "disputes", "users", "config", "ads"];
  views.forEach((v) => {
    const cap = v.charAt(0).toUpperCase() + v.slice(1);
    el(`view${cap}`).style.display = v === view ? "block" : "none";
  });
  document.querySelectorAll(".sidebar-btn").forEach((b) => b.classList.toggle("active", b.getAttribute("data-view") === view));
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".sidebar-btn").forEach((b) => {
    b.onclick = () => switchView(b.getAttribute("data-view"));
  });
  el("closeModalBtn").onclick = () => {
    selectedBookingCode = null;
    el("manageModal").classList.remove("open");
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
  el("zoneFilter").onchange = () => fetchData(false);
  el("refreshBtn").onclick = () => fetchData(false);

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
      showToast("Workshop added (UNVERIFIED until Admin verifies).");
      fetchData();
    } else if (res) showToast((await res.json()).error, true);
  };

  el("refundForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await authFetch("/api/admin/refunds", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        booking_code: el("rfCode").value.trim(),
        amount: Number(el("rfAmount").value || 0),
        reason: el("rfReason").value.trim(),
      }),
    });
    if (res && res.ok) {
      el("refundForm").reset();
      showToast("Refund record created.");
      fetchData();
    }
  };

  el("visitFeesForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await authFetch("/api/admin/settings/visit-fees", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        roadside: { car: Number(el("vfSosCar").value), bike: Number(el("vfSosBike").value) },
        home: { car: Number(el("vfHomeCar").value), bike: Number(el("vfHomeBike").value) },
        in_workshop: { car: Number(el("vfWsCar").value), bike: Number(el("vfWsBike").value) },
      }),
    });
    if (res && res.ok) {
      showToast("Visit fees updated!");
      fetchData();
    }
  };

  el("catalogForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await authFetch("/api/admin/catalog", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: el("catId").value.trim(),
        vehicle: el("catVeh").value,
        title: el("catTitle").value.trim(),
        description: el("catDesc").value.trim(),
        price: Number(el("catPrice").value || 0),
        warranty_days: Number(el("catWarranty").value || 3),
      }),
    });
    if (res && res.ok) {
      el("catalogForm").reset();
      showToast("Saved service catalog item!");
      fetchData();
    }
  };

  el("addVoucherForm").onsubmit = async (e) => {
    e.preventDefault();
    const res = await authFetch("/api/admin/vouchers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: el("vCode").value.trim(),
        discount_type: el("vType").value,
        discount_value: Number(el("vValue").value || 0),
        max_discount: Number(el("vMax").value || 0),
        min_bill: Number(el("vMinBill")?.value || 0),
        per_user_limit: Number(el("vPerUser")?.value || 1),
        usage_limit: Number(el("vLimit").value || 0),
        expires_at: el("vExp").value,
        description: el("vDesc").value.trim(),
      }),
    });
    if (res && res.ok) {
      el("addVoucherForm").reset();
      showToast("Voucher created!");
      fetchData();
    } else if (res) showToast((await res.json()).error, true);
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
      showToast("Ad published!");
      fetchData();
    }
  };

  if (el("googleAuthForm")) {
    el("googleAuthForm").onsubmit = async (e) => {
      e.preventDefault();
      const res = await authFetch("/api/admin/settings/google-auth", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ google_client_id: el("googleClientIdInput").value.trim() }),
      });
      if (res && res.ok) {
        showToast("Saved Google Sign-In Client ID.");
      }
    };
  }

  el("logoutBtn").onclick = async () => {
    await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    window.location.href = "/login";
  };

  window.addEventListener("focus", () => fetchData(true));
  fetchData(false);
  setInterval(() => fetchData(true), 8000);
});
