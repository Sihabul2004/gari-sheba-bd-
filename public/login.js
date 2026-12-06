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
  };

  tabRegisterBtn.onclick = () => {
    clearErr();
    tabRegisterBtn.classList.add("active");
    tabLoginBtn.classList.remove("active");
    loginForm.style.display = "none";
    registerForm.style.display = "block";
  };

  if (params.get("mode") === "register") {
    tabRegisterBtn.click();
  }

  async function initGoogleSignIn() {
    try {
      const r = await fetch("/api/auth/config");
      const cfg = await r.json();
      if (cfg.google_client_id && window.google?.accounts?.id) {
        document.getElementById("googleAssistBtn").style.display = "none";
        window.google.accounts.id.initialize({
          client_id: cfg.google_client_id,
          callback: async (resp) => {
            clearErr();
            const res = await fetch("/api/auth/google", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ credential: resp.credential }),
              credentials: "same-origin",
            });
            const d = await res.json();
            if (res.ok) routeAfterAuth(d);
            else showErr(d.error || "Google sign-in failed");
          },
        });
        window.google.accounts.id.renderButton(document.getElementById("googleLoginSlot"), {
          theme: "outline",
          size: "large",
          width: 390,
          text: "continue_with",
        });
      }
    } catch (_) {}
  }

  document.getElementById("googleAssistBtn").onclick = () => {
    tabRegisterBtn.click();
    document.getElementById("regEmail").focus();
    showErr("Enter your Gmail address and Bangladesh mobile number below to create your customer account.");
  };

  window.addEventListener("load", () => setTimeout(initGoogleSignIn, 250));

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
      const res = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
        credentials: "same-origin",
      });
      const data = await res.json();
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

  registerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearErr();
    const name = document.getElementById("regName").value.trim();
    const rawPhone = document.getElementById("regPhone").value.trim();
    const normPhone = normalizeBdPhoneClient(rawPhone);
    const default_zone = document.getElementById("regZone").value;
    const email = document.getElementById("regEmail").value.trim();
    const username = document.getElementById("regUsername").value.trim();
    const password = document.getElementById("regPassword").value;

    if (name.length < 2) {
      showErr("Please enter your full name (at least 2 characters).");
      return;
    }
    if (!normPhone) {
      showErr("Please enter a valid Bangladesh mobile number (013–019, 11 digits) / অনুগ্রহ করে সঠিক বাংলাদেশি মোবাইল নম্বর লিখুন (01XXXXXXXXX)।");
      return;
    }
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
      showErr("Please enter a valid email address.");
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
      const res = await fetch("/api/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, phone: normPhone, default_zone, email, username, password }),
        credentials: "same-origin",
      });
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
})();
