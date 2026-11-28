# GariCare BD (গাড়িকেয়ার বিডি) — Stage 1 MVP

Stage 1 web platform for booking vehicle technicians (Cars & Bikes) in **Bashundhara** and **Dhanmondi** (Dhaka), operating daily from **8:00 AM – 11:00 PM**.

## Features
* **Bilingual Customer Website (`/` — বাংলা & English):** 3-step booking wizard for Roadside SOS & Home Service, GPS pin detection, before-service photo upload, live order tracker, and quote approval.
* **Operator Dispatch Panel (`/admin`):** Zone-filtered dispatch queue, Bashundhara & Dhanmondi partner workshop directory, 1-click Bangla WhatsApp message generator, quote & parts manager, 4-digit OTP completion check, and same/next-day shop settlement tracker.
* **Optional Admin Protection:** Set `ADMIN_USER` and `ADMIN_PASS` environment variables in production to protect `/admin` and dispatch APIs with HTTP Basic Auth.

## Run Locally
```powershell
cd C:\Users\sihab\.gemini\antigravity\scratch\gari-sheba-bd
python server.py
```
Open:
* Customer Website: `http://localhost:8080`
* Operator Dispatch Panel: `http://localhost:8080/admin`

## Deploy Publicly on Render (Free HTTPS URL)
1. Push this repository to your GitHub account.
2. Go to [render.com](https://render.com) → **New +** → **Web Service** (or **Blueprint** using `render.yaml`).
3. Connect your GitHub repo (`gari-sheba-bd`).
   * **Start Command:** `python server.py`
   * **Environment Variables:** `ADMIN_USER=admin` and `ADMIN_PASS=<your-secret-password>`
4. Click **Deploy Web Service**. Within ~1 minute you get a live public link (e.g., `https://garicare-bd.onrender.com`) that anyone can open from any phone.
