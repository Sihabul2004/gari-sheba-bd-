let tState = { lang: "bn", technician: null, shop: null, jobs: [], lastSig: "" };
const el = (id) => document.getElementById(id);

function badgeClass(st) {
  return `badge badge-${st || "pending"}`;
}

function getCsrf() {
  const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

async function techFetch(url, opts = {}) {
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

function showToast(msg, isErr = false) {
  const box = el("techToast");
  box.textContent = msg;
  box.className = "notice-box " + (isErr ? "notice-warn" : "notice-success");
  box.style.display = "block";
  setTimeout(() => (box.style.display = "none"), 4000);
}

function compressFile(file) {
  return new Promise((resolve) => {
    if (!file) return resolve("");
    const r = new FileReader();
    r.onload = () => {
      const img = new Image();
      img.onload = () => {
        const c = document.createElement("canvas");
        const sc = Math.min(1, 900 / img.width);
        c.width = Math.round(img.width * sc);
        c.height = Math.round(img.height * sc);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        resolve(c.toDataURL("image/jpeg", 0.78));
      };
      img.src = r.result;
    };
    r.readAsDataURL(file);
  });
}

function hasTechActiveFocus() {
  const wrap = el("techJobsList");
  if (!wrap) return false;
  if (document.activeElement && wrap.contains(document.activeElement)) return true;
  for (const fi of wrap.querySelectorAll('input[type="file"]')) {
    if (fi.files && fi.files.length > 0) return true;
  }
  return false;
}

function renderTech(fromPoll = false) {
  const bn = tState.lang === "bn";
  const t = tState.technician;
  const sh = tState.shop;
  el("techPortalTitle").textContent = bn ? "Mech টেকনিশিয়ান প্যানেল" : "Mech Technician Panel";
  el("techLangBtn").textContent = bn ? "English" : "বাংলা";
  el("techSubInfo").textContent = t ? `${t.name} • ${sh?.shop_name || ""} (${t.verification_status})` : "";

  if (t) {
    el("techBanner").innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
        <div>
          <strong style="font-size:17px;">${t.name}</strong>
          <span class="badge ${t.verification_status === "VERIFIED" ? "badge-completed" : "badge-pending"}" style="margin-left:8px;">${t.verification_status}</span>
          <div style="font-size:13px; color:#cbd5e1; margin-top:4px;">${bn ? "ওয়ার্কশপ" : "Workshop"}: ${sh?.shop_name || "-"} • ${bn ? "দক্ষতা" : "Skills"}: ${t.skills || "-"}</div>
        </div>
        <div style="font-size:13px;">${bn ? "সম্পন্ন কাজ" : "Completed Jobs"}: <strong>${t.completed_jobs}</strong></div>
      </div>
    `;
  }

  const sig =
    tState.lang +
    "|" +
    JSON.stringify(
      tState.jobs.map((b) => [
        b.booking_code,
        b.status,
        b.quote_status,
        b.total_bill,
        b.proposed_total,
        b.otp_verified,
        b.before_photo_path,
        b.after_photo_path,
      ])
    );
  if (fromPoll && (sig === tState.lastSig || hasTechActiveFocus())) return;
  tState.lastSig = sig;

  if (!tState.jobs.length) {
    el("techJobsList").innerHTML = `<div class="card-compact" style="text-align:center; color:var(--muted); padding:28px;">${
      bn ? "আপনার জন্য এখনো কোনো কাজ নির্ধারিত হয়নি।" : "No jobs assigned to you yet."
    }</div>`;
    return;
  }

  el("techJobsList").innerHTML = tState.jobs
    .map((b) => {
      const qPending = b.quote_status === "PENDING_CUSTOMER" || b.quote_status === "REJECTED" || b.quote_status === "CLARIFICATION_REQUESTED";
      const pq = b.pending_quotation;
      return `
      <div class="card-compact">
        <div style="display:flex; justify-content:space-between; align-items:start; flex-wrap:wrap; gap:8px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:12px;">
          <div>
            <strong style="font-size:18px;">${b.booking_code}</strong>
            <span class="${badgeClass(b.status)}" style="margin-left:6px;">${b.status}</span>
            <div style="font-size:13.5px; margin-top:4px;"><strong>${b.customer_name}</strong> • <a href="tel:${b.customer_phone}" style="color:var(--blue); font-weight:700;">📞 ${b.customer_phone}</a></div>
            <div style="font-size:13px;">${b.vehicle_type.toUpperCase()} ${b.vehicle_model ? `(${b.vehicle_model})` : ""} • <strong>${b.issue_category}</strong></div>
            <div style="font-size:12.5px; color:var(--muted);">📍 ${b.address_text} ${b.maps_url ? `• <a href="${b.maps_url}" target="_blank" style="color:var(--blue);">🗺️ Map</a>` : ""}</div>
          </div>
          <div style="text-align:right;">
            <div style="font-size:12px; color:var(--muted);">${bn ? "অনুমোদিত বিল" : "Approved Bill"}: <strong>৳${b.total_bill}</strong></div>
            ${pq ? `<div style="font-size:12px; color:#c2410c; font-weight:700;">Pending V${pq.version_num}: ৳${pq.new_total}</div>` : ""}
            <span class="${badgeClass(b.quote_status)}">${b.quote_status}</span>
          </div>
        </div>

        ${
          qPending
            ? `<div class="notice-box notice-warn">${bn ? "⚠️ কাস্টমার সংশোধিত বিল অনুমোদন না করা পর্যন্ত অতিরিক্ত কাজ শুরু করবেন না।" : "⚠️ Do not begin additional chargeable repair until customer approves the updated quotation."}</div>`
            : ""
        }

        <div class="form-row">
          <div style="background:var(--bg); padding:12px; border-radius:10px;">
            <div style="font-weight:700; font-size:13px; margin-bottom:8px;">${bn ? "১. কাজের অগ্রগতি ও পরিদর্শন নোট" : "1. Field Progress & Inspection"}</div>
            <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:10px;">
              <button type="button" class="btn btn-outline btn-sm" onclick="setTechStatus('${b.booking_code}','EN_ROUTE')">${bn ? "রওনা হয়েছি" : "En Route"}</button>
              <button type="button" class="btn btn-outline btn-sm" onclick="setTechStatus('${b.booking_code}','ARRIVED')">${bn ? "পৌঁছেছি" : "Arrived"}</button>
              <button type="button" class="btn btn-outline btn-sm" onclick="setTechStatus('${b.booking_code}','INSPECTION_IN_PROGRESS')">${bn ? "চেক চলছে" : "Inspecting"}</button>
              <button type="button" class="btn btn-primary btn-sm" onclick="setTechStatus('${b.booking_code}','REPAIR_IN_PROGRESS')" ${qPending ? "disabled" : ""}>${bn ? "মেরামত শুরু" : "Start Repair"}</button>
            </div>
            <textarea id="tFind-${b.booking_code}" rows="2" placeholder="${bn ? "গাড়ির অবস্থা ও সমস্যা লিখুন..." : "Inspection findings..."}">${b.inspection_findings || ""}</textarea>
            <input type="text" id="tExtra-${b.booking_code}" value="${(b.additional_problems || "").replace(/"/g, "&quot;")}" placeholder="${bn ? "অতিরিক্ত সমস্যা থাকলে লিখুন..." : "Additional problems found..."}" style="margin-top:6px;" />
            <button type="button" class="btn btn-dark btn-sm" style="margin-top:8px;" onclick="saveInspection('${b.booking_code}')">${bn ? "পরিদর্শন নোট সেভ করুন" : "Save Findings"}</button>
          </div>

          <div style="background:var(--bg); padding:12px; border-radius:10px;">
            <div style="font-weight:700; font-size:13px; margin-bottom:8px;">${bn ? "২. কাজের আগে/পরে ছবি ও OTP সমাপ্তি" : "2. Before/After Photos & OTP Completion"}</div>
            <div class="photo-compare-grid" style="margin-top:0; margin-bottom:10px;">
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11px; font-weight:700;">BEFORE</div>
                <input type="file" accept="image/*" id="tBef-${b.booking_code}" style="font-size:11px; width:100%;" />
                ${b.before_photo_path ? `<img src="${b.before_photo_path}" />` : ""}
              </div>
              <div class="photo-compare-card" style="background:#fff;">
                <div style="font-size:11px; font-weight:700;">AFTER</div>
                <input type="file" accept="image/*" id="tAft-${b.booking_code}" style="font-size:11px; width:100%;" />
                ${b.after_photo_path ? `<img src="${b.after_photo_path}" />` : ""}
              </div>
            </div>
            <button type="button" class="btn btn-outline btn-sm" onclick="uploadTechPhotos('${b.booking_code}')">${bn ? "ছবি আপলোড করুন" : "Upload Photos"}</button>

            ${
              !b.otp_verified && b.status !== "COMPLETED"
                ? `<div style="margin-top:12px; padding-top:10px; border-top:1px dashed var(--border);">
                    <div style="font-size:12px; font-weight:700; margin-bottom:6px;">${bn ? "কাস্টমারের ৪-ডিজিট OTP কোড দিয়ে কাজ শেষ করুন:" : "Enter Customer's 4-Digit OTP to Submit Completion:"}</div>
                    <div style="display:flex; gap:8px;">
                      <input type="text" maxlength="4" id="tOtp-${b.booking_code}" placeholder="OTP" style="max-width:110px; padding:7px 10px;" ${qPending ? "disabled" : ""} />
                      <button type="button" class="btn btn-primary btn-sm" onclick="submitTechCompletion('${b.booking_code}')" ${qPending ? "disabled" : ""}>${bn ? "কাজ সম্পন্ন জমা দিন" : "Submit Completion"}</button>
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

window.setTechStatus = async function (code, status) {
  const res = await techFetch(`/api/technician/jobs/${encodeURIComponent(code)}/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "Update failed", true);
  showToast(`Updated ${code} -> ${status}`);
  tState.lastSig = "";
  loadTech(false);
};

window.saveInspection = async function (code) {
  const res = await techFetch(`/api/technician/jobs/${encodeURIComponent(code)}/inspection`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      inspection_findings: el(`tFind-${code}`).value.trim(),
      additional_problems: el(`tExtra-${code}`).value.trim(),
    }),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "Failed", true);
  showToast("Saved inspection findings! Workshop can now view them for billing.");
  tState.lastSig = "";
  loadTech(false);
};

window.uploadTechPhotos = async function (code) {
  const f1 = el(`tBef-${code}`).files?.[0];
  const f2 = el(`tAft-${code}`).files?.[0];
  if (!f1 && !f2) return showToast("Select a photo first.", true);
  if (f1) {
    const p1 = await compressFile(f1);
    const r1 = await techFetch(`/api/bookings/${encodeURIComponent(code)}/photos`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ photo_type: "BEFORE_SERVICE", photo_data: p1 }),
    });
    if (r1 && !r1.ok) return showToast((await r1.json()).error, true);
  }
  if (f2) {
    const p2 = await compressFile(f2);
    const r2 = await techFetch(`/api/bookings/${encodeURIComponent(code)}/photos`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ photo_type: "AFTER_SERVICE", photo_data: p2 }),
    });
    if (r2 && !r2.ok) return showToast((await r2.json()).error, true);
  }
  showToast("Photos saved!");
  tState.lastSig = "";
  loadTech(false);
};

window.submitTechCompletion = async function (code) {
  const otp = el(`tOtp-${code}`).value.trim();
  const res = await techFetch(`/api/bookings/${encodeURIComponent(code)}/submit-completion`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ otp }),
  });
  if (!res) return;
  const d = await res.json();
  if (!res.ok) return showToast(d.error || "OTP verification failed", true);
  showToast("Completion verified & submitted!");
  tState.lastSig = "";
  loadTech(false);
};

async function loadTech(fromPoll = false) {
  if (fromPoll && document.hidden) return;
  const res = await techFetch("/api/technician/jobs");
  if (!res) return;
  const d = await res.json();
  tState.technician = d.technician;
  tState.shop = d.shop;
  tState.jobs = d.jobs || [];
  renderTech(fromPoll);
}

document.addEventListener("DOMContentLoaded", () => {
  el("techLangBtn").onclick = () => {
    tState.lang = tState.lang === "bn" ? "en" : "bn";
    tState.lastSig = "";
    renderTech(false);
  };
  el("techRefreshBtn").onclick = () => {
    tState.lastSig = "";
    loadTech(false);
  };
  el("techLogoutBtn").onclick = async () => {
    await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    window.location.href = "/login";
  };
  window.addEventListener("focus", () => loadTech(true));
  loadTech(false);
  setInterval(() => loadTech(true), 6000);
});
