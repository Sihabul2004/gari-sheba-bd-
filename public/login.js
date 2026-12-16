/* MECH Login & Registration (Externalized for Strict CSP — zero inline scripts) */
(function () {
  "use strict";

  const errBox = document.getElementById("authErr");
  const loginForm = document.getElementById("loginForm");
  const registerForm = document.getElementById("registerForm");
  const tabLoginBtn = document.getElementById("tabLoginBtn");
  const tabRegisterBtn = document.getElementById("tabRegisterBtn");
  const params = new URLSearchParams(window.location.search);
  const nextUrl = params.get("next") || "";

  function normalizeBdPhoneClient(raw) {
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

  function showErr(msg) {
    errBox.textContent = msg;
    errBox.style.display = "block";
  }

  function readCsrfCookie() {
    const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  async function postAuthJson(url, payload) {
    let csrf = readCsrfCookie();
    if (!csrf) {
      try {
        const meRes = await fetch("/api/me", { credentials: "same-origin" });
        const meData = await meRes.json();
        csrf = meData.csrf_token || readCsrfCookie();
      } catch (_) {}
    }
    const headers = { "Content-Type": "application/json" };
    if (csrf) headers["X-CSRF-Token"] = csrf;
    return fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(payload || {}),
      credentials: "same-origin",
    });
  }

  async function parseJsonSafe(res) {
    try {
      return await res.json();
    } catch {
      return { error: `Request failed (HTTP ${res.status}). Refresh the page and try again.` };
    }
  }

  function clearErr() {
    errBox.style.display = "none";
    errBox.textContent = "";
  }

  function isSafeRelativeRedirect(url) {
    return typeof url === "string" && url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");
  }

  function routeAfterAuth(data) {
    if (isSafeRelativeRedirect(nextUrl) && data.role === "customer") {
      window.location.href = nextUrl;
    } else if (isSafeRelativeRedirect(data.redirect)) {
      window.location.href = data.redirect;
    } else {
      window.location.href = "/";
    }
  }

  tabLoginBtn.onclick = () => {
    clearErr();
    tabLoginBtn.classList.add("active");
    tabRegisterBtn.classList.remove("active");
    loginForm.style.display = "block";
    registerForm.style.display = "none";
    const h1 = document.getElementById("authPageHeading");
    const sub = document.getElementById("authPageSub");
    if (h1) h1.textContent = "Sign in";
    if (sub) sub.textContent = "Enter your mobile, Gmail, or username to continue.";
  };

  tabRegisterBtn.onclick = () => {
    clearErr();
    tabRegisterBtn.classList.add("active");
    tabLoginBtn.classList.remove("active");
    loginForm.style.display = "none";
    registerForm.style.display = "block";
    const h1 = document.getElementById("authPageHeading");
    const sub = document.getElementById("authPageSub");
    if (h1) h1.textContent = "Create customer account";
    if (sub) sub.textContent = "Register with Bangladesh mobile and Email OTP to save vehicles & book faster.";
  };

  [
    ["toggleLoginPassBtn", "loginPassword"],
    ["toggleRegPassBtn", "regPassword"],
  ].forEach(([btnId, inpId]) => {
    const b = document.getElementById(btnId);
    const inp = document.getElementById(inpId);
    if (b && inp) {
      b.onclick = () => {
        inp.type = inp.type === "password" ? "text" : "password";
      };
    }
  });

  if (params.get("mode") === "register") {
    tabRegisterBtn.click();
  }

  let googleConfigured = false;

  async function initGoogleSignIn() {
    try {
      const r = await fetch("/api/auth/config");
      const cfg = await r.json();
      if (!cfg.google_client_id) return;
      googleConfigured = true;

      // Wait up to 5s for Google Identity Services script (async defer) to finish loading
      let tries = 0;
      while (!window.google?.accounts?.id && tries < 25) {
        await new Promise((res) => setTimeout(res, 200));
        tries++;
      }
      if (!window.google?.accounts?.id) return;

      const assistBtn = document.getElementById("googleAssistBtn");
      const slot = document.getElementById("googleLoginSlot");
      if (assistBtn) assistBtn.style.display = "none";

      window.google.accounts.id.initialize({
        client_id: cfg.google_client_id,
        auto_select: false,
        cancel_on_tap_outside: true,
        callback: async (resp) => {
          clearErr();
          try {
            const res = await postAuthJson("/api/auth/google", { credential: resp.credential });
            const d = await parseJsonSafe(res);
            if (res.ok) routeAfterAuth(d);
            else showErr(d.error || "Google sign-in failed.");
          } catch {
            showErr("Network error during Google sign-in.");
          }
        },
      });

      const slotWidth = Math.min(398, Math.max(260, (slot?.parentElement?.clientWidth || 360) - 48));
      window.google.accounts.id.renderButton(slot, {
        theme: "outline",
        size: "large",
        width: slotWidth,
        text: "continue_with",
        shape: "rectangular",
      });
    } catch (_) {}
  }

  document.getElementById("googleAssistBtn").onclick = () => {
    if (googleConfigured && window.google?.accounts?.id) {
      try {
        window.google.accounts.id.prompt((notification) => {
          if (notification && (notification.isNotDisplayed?.() || notification.isSkippedMoment?.())) {
            showErr(
              "Google Sign-In popup could not open on this origin (check authorized JavaScript origins in Google Cloud Console) or was dismissed. Please sign in with Email/Mobile below."
            );
          }
        });
      } catch {
        showErr("Google Sign-In could not start on this browser. Please sign in with Email/Mobile below.");
      }
      return;
    }
    showErr(
      "Google Account Chooser popup requires a free Google OAuth Web Client ID. Admin: paste GOOGLE_CLIENT_ID in Render Environment or Admin → Settings to enable 1-click Gmail sign-in & sign-up."
    );
  };

  window.addEventListener("load", initGoogleSignIn);

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearErr();
    const username = document.getElementById("loginUsername").value.trim();
    const password = document.getElementById("loginPassword").value;
    if (!username || !password) {
      showErr("Please enter your mobile number, Gmail, or username and password.");
      return;
    }
    const btn = document.getElementById("loginBtn");
    btn.disabled = true;
    btn.textContent = "Signing in...";
    try {
      const res = await postAuthJson("/api/login", { username, password });
      const data = await parseJsonSafe(res);
      if (res.ok && data.redirect) {
        routeAfterAuth(data);
      } else {
        showErr(data.error || "Invalid credentials.");
        btn.disabled = false;
        btn.textContent = "Sign in";
      }
    } catch {
      showErr("Network error while signing in.");
      btn.disabled = false;
      btn.textContent = "Sign in";
    }
  });

  const sendRegOtpBtn = document.getElementById("sendRegOtpBtn");
  const regOtpInfo = document.getElementById("regOtpInfo");
  if (sendRegOtpBtn) {
    sendRegOtpBtn.addEventListener("click", async () => {
      clearErr();
      const email = document.getElementById("regEmail").value.trim();
      if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
        showErr("Please enter a valid Email / Gmail first so we can send your 6-digit OTP.");
        return;
      }
      sendRegOtpBtn.disabled = true;
      sendRegOtpBtn.textContent = "Sending...";
      try {
        const res = await postAuthJson("/api/auth/email-otp/send", { email, purpose: "register" });
        const data = await res.json();
        if (!res.ok) {
          showErr(data.error || "Could not send registration OTP.");
        } else if (regOtpInfo) {
          regOtpInfo.innerHTML = data.dev_otp
            ? `<strong style="color:#15803d;">Local Dev OTP:</strong> <span class="mono" style="font-weight:700;">${data.dev_otp}</span> (auto-ready for local testing)`
            : `<span style="color:#15803d;">${data.message || "6-digit OTP sent to your email. Check inbox/spam."}</span>`;
        }
      } catch {
        showErr("Network error while sending OTP.");
      } finally {
        sendRegOtpBtn.disabled = false;
        sendRegOtpBtn.textContent = "Resend OTP";
      }
    });
  }

  registerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearErr();
    const name = document.getElementById("regName").value.trim();
    const rawPhone = document.getElementById("regPhone").value.trim();
    const normPhone = normalizeBdPhoneClient(rawPhone);
    const default_zone = document.getElementById("regZone").value;
    const email = document.getElementById("regEmail").value.trim();
    const username = document.getElementById("regUsername").value.trim();
    const otp_code = (document.getElementById("regOtpCode")?.value || "").replace(/\s+/g, "");
    const password = document.getElementById("regPassword").value;

    if (name.length < 2) {
      showErr("Please enter your full name (at least 2 characters).");
      return;
    }
    if (!normPhone) {
      showErr("Please enter a valid Bangladesh mobile number (013–019, 11 digits) / অনুগ্রহ করে সঠিক বাংলাদেশি মোবাইল নম্বর লিখুন (01XXXXXXXXX)।");
      return;
    }
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
      showErr("Please enter a valid Email / Gmail address for OTP verification.");
      return;
    }
    if (!/^\d{6}$/.test(otp_code)) {
      showErr("Please click 'Send OTP' and enter the 6-digit verification code sent to your email.");
      return;
    }
    if (password.length < 8) {
      showErr("Password must be at least 8 characters.");
      return;
    }

    const btn = document.getElementById("registerBtn");
    btn.disabled = true;
    btn.textContent = "Creating account...";
    try {
      const res = await postAuthJson("/api/register", { name, phone: normPhone, default_zone, email, username, otp_code, require_otp: true, password });
      const data = await res.json();
      if (res.ok) {
        routeAfterAuth(data);
      } else {
        showErr(data.error || "Registration failed.");
        btn.disabled = false;
        btn.textContent = "Create customer account";
      }
    } catch {
      showErr("Network error while creating account.");
      btn.disabled = false;
      btn.textContent = "Create customer account";
    }
  });
  // Zero-cost Forgot Password (Admin-issued 6-digit 1-time reset code)
  const toggleResetBtn = document.getElementById("toggleResetBtn");
  const resetBox = document.getElementById("resetPasswordBox");
  const resetMsg = document.getElementById("resetMsg");
  const submitResetBtn = document.getElementById("submitResetBtn");
  const waSupportLink = document.getElementById("waSupportResetLink");

  fetch("/api/auth/config", { credentials: "same-origin" })
    .then((r) => r.json())
    .then((cfg) => {
      if (cfg.whatsapp_business_phone && waSupportLink) {
        const clean = String(cfg.whatsapp_business_phone).replace(/\D/g, "");
        const waNum = clean.startsWith("01") && clean.length === 11 ? "88" + clean : clean;
        const msg = encodeURIComponent("Assalamu Alaikum MECH! I forgot my account password. Please send me a 6-digit password reset code.");
        waSupportLink.href = `https://wa.me/${waNum}?text=${msg}`;
        waSupportLink.style.display = "inline-flex";
      }
    })
    .catch(() => {});

  if (toggleResetBtn && resetBox) {
    toggleResetBtn.addEventListener("click", () => {
      resetBox.style.display = resetBox.style.display === "none" ? "block" : "none";
    });
  }

  const sendEmailOtpBtn = document.getElementById("sendEmailOtpBtn");
  if (sendEmailOtpBtn) {
    sendEmailOtpBtn.addEventListener("click", async () => {
      resetMsg.style.display = "none";
      const val = document.getElementById("resetPhone").value.trim();
      if (!val || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(val)) {
        resetMsg.className = "alert alert-red";
        resetMsg.textContent = "Enter your registered Gmail / email address in the field below to receive a 6-digit code.";
        resetMsg.style.display = "block";
        return;
      }
      sendEmailOtpBtn.disabled = true;
      sendEmailOtpBtn.textContent = "Sending...";
      try {
        const res = await postAuthJson("/api/auth/email-otp/send", { email: val, purpose: "reset" });
        const data = await res.json();
        resetMsg.className = res.ok ? "alert alert-green" : "alert alert-red";
        resetMsg.textContent = data.message || data.error || "Check your email inbox.";
        resetMsg.style.display = "block";
      } catch {
        resetMsg.className = "alert alert-red";
        resetMsg.textContent = "Network error while sending email code.";
        resetMsg.style.display = "block";
      } finally {
        sendEmailOtpBtn.disabled = false;
        sendEmailOtpBtn.textContent = "Send 6-Digit Email Code";
      }
    });
  }

  if (submitResetBtn) {
    submitResetBtn.addEventListener("click", async () => {
      resetMsg.style.display = "none";
      const rawId = document.getElementById("resetPhone").value.trim();
      const isEmail = rawId.includes("@");
      const phone = isEmail ? "" : normalizeBdPhoneClient(rawId);
      const email = isEmail ? rawId : "";
      const reset_code = document.getElementById("resetCode").value.trim();
      const new_password = document.getElementById("resetNewPass").value;
      if (!isEmail && !phone) {
        resetMsg.className = "alert alert-red";
        resetMsg.textContent = "Enter a valid Gmail/email address or 11-digit Bangladesh mobile number (013–019).";
        resetMsg.style.display = "block";
        return;
      }
      if (!/^\d{6}$/.test(reset_code)) {
        resetMsg.className = "alert alert-red";
        resetMsg.textContent = "Enter the 6-digit reset code.";
        resetMsg.style.display = "block";
        return;
      }
      if (new_password.length < 8 || new_password.length > 128) {
        resetMsg.className = "alert alert-red";
        resetMsg.textContent = "New password must be 8-128 characters.";
        resetMsg.style.display = "block";
        return;
      }
      submitResetBtn.disabled = true;
      submitResetBtn.textContent = "Updating...";
      try {
        const res = await postAuthJson("/api/auth/reset-password", { phone, email, reset_code, new_password });
        const data = await res.json();
        if (res.ok) {
          resetMsg.className = "alert alert-green";
          resetMsg.textContent = data.message || "Password updated! You can now sign in above.";
          resetMsg.style.display = "block";
          document.getElementById("loginUsername").value = isEmail ? email : phone;
          document.getElementById("resetCode").value = "";
          document.getElementById("resetNewPass").value = "";
        } else {
          resetMsg.className = "alert alert-red";
          resetMsg.textContent = data.error || "Could not reset password.";
          resetMsg.style.display = "block";
        }
      } catch {
        resetMsg.className = "alert alert-red";
        resetMsg.textContent = "Network error while resetting password.";
        resetMsg.style.display = "block";
      } finally {
        submitResetBtn.disabled = false;
        submitResetBtn.textContent = "Update Password";
      }
    });
  }
})();
