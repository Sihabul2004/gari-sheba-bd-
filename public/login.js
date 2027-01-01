/* MECH Login & Registration (Externalized for Strict CSP — zero inline scripts) */
(function () {
  "use strict";

  function boot() {
    const errBox = document.getElementById("authErr");
    const loginForm = document.getElementById("loginForm");
    const registerForm = document.getElementById("registerForm");
    const tabLoginBtn = document.getElementById("tabLoginBtn");
    const tabRegisterBtn = document.getElementById("tabRegisterBtn");
    if (!errBox || !loginForm || !registerForm) return;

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

    let cachedCsrfToken = "";
    let authConfigPromise = null;

    function getAuthConfig() {
      if (!authConfigPromise) {
        authConfigPromise = fetch("/api/auth/config", { credentials: "same-origin" })
          .then((r) => r.json())
          .then((cfg) => {
            if (cfg && cfg.csrf_token) cachedCsrfToken = cfg.csrf_token;
            return cfg || {};
          })
          .catch(() => ({}));
      }
      return authConfigPromise;
    }

    function readCsrfCookie() {
      const m = document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
      if (m && m[1]) return decodeURIComponent(m[1]);
      return cachedCsrfToken || "";
    }

    async function refreshFreshCsrf() {
      try {
        const r = await fetch("/api/auth/config", { credentials: "same-origin", cache: "no-store" });
        const cfg = await r.json();
        if (cfg && cfg.csrf_token) {
          cachedCsrfToken = cfg.csrf_token;
          return cfg.csrf_token;
        }
      } catch (_) {}
      return readCsrfCookie();
    }

    async function postAuthJson(url, payload) {
      let csrf = readCsrfCookie();
      if (!csrf) csrf = await refreshFreshCsrf();
      const send = (tok) => {
        const headers = { "Content-Type": "application/json" };
        if (tok) headers["X-CSRF-Token"] = tok;
        return fetch(url, {
          method: "POST",
          headers,
          body: JSON.stringify(payload || {}),
          credentials: "same-origin",
        });
      };
      let res = await send(csrf);
      if (res.status === 403) {
        const fresh = await refreshFreshCsrf();
        if (fresh && fresh !== csrf) res = await send(fresh);
      }
      return res;
    }

    async function parseJsonSafe(res) {
      try {
        return await res.json();
      } catch {
        return { error: `Request failed (HTTP ${res.status}). Refresh the page and try again.` };
      }
    }

    function clearRegFieldErrors() {
      ["regNameErr", "regPhoneErr", "regZoneErr", "regEmailErr", "regOtpErr", "regPasswordErr"].forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.textContent = "";
      });
      document.querySelectorAll("#registerForm .field.has-error").forEach((f) => f.classList.remove("has-error"));
    }

    function showRegFieldError(inputId, errId, msg) {
      clearRegFieldErrors();
      const errEl = document.getElementById(errId);
      const inpEl = document.getElementById(inputId);
      if (errEl) errEl.textContent = msg;
      if (inpEl) {
        inpEl.closest(".field")?.classList.add("has-error");
        inpEl.scrollIntoView({ behavior: "smooth", block: "center" });
        try { inpEl.focus({ preventScroll: true }); } catch (_) {}
      } else {
        showErr(msg);
      }
    }

    [
      ["regName", "regNameErr"],
      ["regPhone", "regPhoneErr"],
      ["regZone", "regZoneErr"],
      ["regEmail", "regEmailErr"],
      ["regOtpCode", "regOtpErr"],
      ["regPassword", "regPasswordErr"],
    ].forEach(([inpId, errId]) => {
      const inp = document.getElementById(inpId);
      if (inp) {
        inp.addEventListener("input", () => {
          const errEl = document.getElementById(errId);
          if (errEl) errEl.textContent = "";
          inp.closest(".field")?.classList.remove("has-error");
        });
      }
    });

    const regPassInput = document.getElementById("regPassword");
    const regPwdMeter = document.getElementById("regPwdMeter");
    if (regPassInput && regPwdMeter) {
      regPassInput.addEventListener("input", () => {
        const v = regPassInput.value || "";
        let score = 0;
        if (v.length >= 8) score++;
        if (/[a-z]/.test(v) && /[A-Z]/.test(v)) score++;
        if (/\d/.test(v)) score++;
        if (/[^A-Za-z0-9]/.test(v) || v.length >= 12) score++;
        const cls = score <= 1 ? "weak" : (score <= 2 ? "fair" : "strong");
        regPwdMeter.querySelectorAll(".pwd-meter-seg").forEach((seg, i) => {
          seg.className = "pwd-meter-seg" + (v.length > 0 && i < Math.max(1, score) ? ` ${cls}` : "");
        });
      });
    }

    function clearErr() {
      errBox.style.display = "none";
      errBox.textContent = "";
      clearRegFieldErrors();
    }

    function isSafeRelativeRedirect(url) {
      return typeof url === "string" && url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");
    }

    function routeAfterAuth(data) {
      try {
        sessionStorage.removeItem("mech_home_boot_v1");
        sessionStorage.removeItem("mech_ws_boot_v1");
        sessionStorage.removeItem("mech_adm_boot_v1");
      } catch (_) {}
      window.MECH_UI?.showLoader?.("Opening your workspace...");
      if (isSafeRelativeRedirect(nextUrl) && data.role === "customer") {
        window.location.replace(nextUrl);
      } else if (isSafeRelativeRedirect(data.redirect)) {
        window.location.replace(data.redirect);
      } else {
        window.location.replace("/");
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
    const waSupportLink = document.getElementById("waSupportResetLink");

    async function initAuthConfigConsumers() {
      try {
        const cfg = await getAuthConfig();
        if (cfg.whatsapp_business_phone && waSupportLink) {
          const clean = String(cfg.whatsapp_business_phone).replace(/\D/g, "");
          const waNum = clean.startsWith("01") && clean.length === 11 ? "88" + clean : clean;
          const msg = encodeURIComponent("Assalamu Alaikum MECH. I forgot my account password. Please send me a 6-digit password reset code.");
          waSupportLink.href = `https://wa.me/${waNum}?text=${msg}`;
          waSupportLink.style.display = "inline-flex";
        }
        if (!cfg.google_client_id) return;
        googleConfigured = true;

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
          ux_mode: "popup",
          use_fedcm_for_prompt: false,
          auto_select: false,
          cancel_on_tap_outside: true,
          callback: async (resp) => {
            clearErr();
            if (!resp || !resp.credential) {
              showErr("Google did not return a login credential. Please try again.");
              return;
            }
            window.MECH_UI?.showLoader?.("Signing in with Google...");
            try {
              const res = await postAuthJson("/api/auth/google", { credential: resp.credential });
              const d = await parseJsonSafe(res);
              if (res.ok) {
                routeAfterAuth(d);
              } else {
                window.MECH_UI?.hideLoader?.();
                showErr(d.error || "Google sign-in failed.");
              }
            } catch {
              window.MECH_UI?.hideLoader?.();
              showErr("Network error during Google sign-in.");
            }
          },
        });

        const availW = Math.min(window.innerWidth - 64, (slot?.parentElement?.clientWidth || 360) - 32);
        const slotWidth = Math.min(382, Math.max(220, availW));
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
              showErr("Google Sign-In popup could not open on this origin or was dismissed. Please sign in with Email or Mobile below.");
            }
          });
        } catch {
          showErr("Google Sign-In could not start on this browser. Please sign in with Email or Mobile below.");
        }
        return;
      }
      showErr("Google Account Chooser popup requires a Google OAuth Web Client ID in settings. Please sign in with Mobile or Email below.");
    };

    initAuthConfigConsumers();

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
      window.MECH_UI?.showLoader?.("Signing in...");
      try {
        const res = await postAuthJson("/api/login", { username, password });
        const data = await parseJsonSafe(res);
        if (res.ok && data.redirect) {
          routeAfterAuth(data);
        } else {
          window.MECH_UI?.hideLoader?.();
          showErr(data.error || "Invalid credentials.");
          btn.disabled = false;
          btn.textContent = "Sign in";
        }
      } catch {
        window.MECH_UI?.hideLoader?.();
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
          showRegFieldError("regEmail", "regEmailErr", "Please enter a valid Email / Gmail first so we can send your 6-digit OTP.");
          return;
        }
        sendRegOtpBtn.disabled = true;
        sendRegOtpBtn.textContent = "Sending...";
        try {
          const res = await postAuthJson("/api/auth/email-otp/send", { email, purpose: "register" });
          const data = await parseJsonSafe(res);
          const esc = window.MECH_UI?.escHtml || ((v) => String(v || ""));
          if (!res.ok) {
            showRegFieldError("regEmail", "regEmailErr", data.error || "Could not send registration OTP.");
          } else if (regOtpInfo) {
            regOtpInfo.innerHTML = data.dev_otp
              ? `<strong style="color:#15803d;">Local Dev OTP:</strong> <span class="mono" style="font-weight:600;">${esc(data.dev_otp)}</span>`
              : `<span style="color:#15803d;">${esc(data.message || "6-digit OTP sent to your email. Check inbox or spam.")}</span>`;
          }
        } catch {
          showRegFieldError("regEmail", "regEmailErr", "Network error while sending OTP.");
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
      const default_zone = document.getElementById("regZone").value.trim();
      const email = document.getElementById("regEmail").value.trim();
      const otp_code = (document.getElementById("regOtpCode")?.value || "").replace(/\s+/g, "");
      const password = document.getElementById("regPassword").value;

      if (name.length < 2) {
        showRegFieldError("regName", "regNameErr", "Please enter your full name (at least 2 characters).");
        return;
      }
      if (!normPhone) {
        showRegFieldError("regPhone", "regPhoneErr", "Please enter a valid Bangladesh mobile number (013–019, 11 digits).");
        return;
      }
      if (default_zone.length < 2) {
        showRegFieldError("regZone", "regZoneErr", "Please enter your area (e.g. Mirpur, Uttara, Bashundhara).");
        return;
      }
      if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
        showRegFieldError("regEmail", "regEmailErr", "Please enter a valid Email / Gmail address for OTP verification.");
        return;
      }
      if (!/^\d{6}$/.test(otp_code)) {
        showRegFieldError("regOtpCode", "regOtpErr", "Please click 'Send OTP' and enter the 6-digit verification code sent to your email.");
        return;
      }
      if (password.length < 8) {
        showRegFieldError("regPassword", "regPasswordErr", "Password must be at least 8 characters.");
        return;
      }

      const btn = document.getElementById("registerBtn");
      btn.disabled = true;
      btn.textContent = "Creating account...";
      try {
        const res = await postAuthJson("/api/register", { name, phone: normPhone, default_zone, email, otp_code, require_otp: true, password });
        const data = await parseJsonSafe(res);
        if (res.ok) {
          routeAfterAuth(data);
        } else {
          const msg = data.error || "Registration failed.";
          const low = msg.toLowerCase();
          if (low.includes("name")) showRegFieldError("regName", "regNameErr", msg);
          else if (low.includes("phone") || low.includes("mobile") || low.includes("number")) showRegFieldError("regPhone", "regPhoneErr", msg);
          else if (low.includes("otp") || low.includes("code")) showRegFieldError("regOtpCode", "regOtpErr", msg);
          else if (low.includes("email") || low.includes("gmail")) showRegFieldError("regEmail", "regEmailErr", msg);
          else if (low.includes("password")) showRegFieldError("regPassword", "regPasswordErr", msg);
          else showErr(msg);
          btn.disabled = false;
          btn.textContent = "Create customer account";
        }
      } catch {
        showErr("Network error while creating account.");
        btn.disabled = false;
        btn.textContent = "Create customer account";
      }
    });

    const toggleResetBtn = document.getElementById("toggleResetBtn");
    const resetBox = document.getElementById("resetPasswordBox");
    const resetMsg = document.getElementById("resetMsg");
    const submitResetBtn = document.getElementById("submitResetBtn");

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
            resetMsg.textContent = data.message || "Password updated. You can now sign in above.";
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
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
