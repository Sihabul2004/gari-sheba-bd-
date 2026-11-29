import base64
import json
import os
import random
import re
import secrets
import sqlite3
import urllib.parse
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)
UPLOADS_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.path.join(DATA_DIR, "data.db")
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "")

# In-memory session store: token -> {"role": "admin", "created": iso_str}
SESSIONS = {}

VISIT_FEES = {
    "home": {"car": 400, "bike": 250},
    "roadside": {"car": 600, "bike": 350},
}

VALID_ZONES = {"bashundhara", "dhanmondi"}
VALID_MODES = {"home", "roadside"}
VALID_VEHICLES = {"car", "bike"}
VALID_STATUSES = {
    "pending",
    "confirmed",
    "dispatched",
    "quote_pending",
    "quote_approved",
    "in_shop",
    "completed",
    "cancelled",
}


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS partner_shops (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_name TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                zone TEXT NOT NULL,
                address TEXT NOT NULL,
                supports_car INTEGER NOT NULL DEFAULT 1,
                supports_bike INTEGER NOT NULL DEFAULT 1,
                is_available INTEGER NOT NULL DEFAULT 1,
                payout_account TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_code TEXT NOT NULL UNIQUE,
                completion_code TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                zone TEXT NOT NULL,
                service_mode TEXT NOT NULL,
                vehicle_type TEXT NOT NULL,
                vehicle_model TEXT DEFAULT '',
                issue_category TEXT NOT NULL,
                issue_notes TEXT DEFAULT '',
                address_text TEXT NOT NULL,
                lat REAL,
                lng REAL,
                scheduled_date TEXT DEFAULT '',
                scheduled_slot TEXT DEFAULT '',
                photo_path TEXT DEFAULT '',
                visit_fee INTEGER NOT NULL DEFAULT 0,
                parts_cost INTEGER NOT NULL DEFAULT 0,
                labor_cost INTEGER NOT NULL DEFAULT 0,
                platform_commission INTEGER NOT NULL DEFAULT 0,
                quote_note TEXT DEFAULT '',
                quote_status TEXT NOT NULL DEFAULT 'none',
                escalated_to_shop INTEGER NOT NULL DEFAULT 0,
                payment_method TEXT NOT NULL DEFAULT 'bKash',
                payment_status TEXT NOT NULL DEFAULT 'unpaid',
                shop_payout_status TEXT NOT NULL DEFAULT 'pending',
                assigned_shop_id INTEGER,
                assigned_mechanic_name TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (assigned_shop_id) REFERENCES partner_shops(id)
            );
            """
        )

        count = conn.execute("SELECT COUNT(*) FROM partner_shops").fetchone()[0]
        if count == 0:
            now = datetime.now().isoformat(timespec="seconds")
            shops = [
                (
                    "Bismillah Auto Care & Parts",
                    "Md. Rafiqul Islam",
                    "01711-000101",
                    "bashundhara",
                    "Bashundhara Gate / Kuril Bishwa Road, Block A Edge",
                    1,
                    0,
                    1,
                    "DBBL Bank / bKash Merchant",
                    now,
                ),
                (
                    "300 Feet Bike & Quick Fix",
                    "Sohel Rana",
                    "01819-000102",
                    "bashundhara",
                    "Near Apollo / Evercare Link Road, Bashundhara R/A",
                    1,
                    1,
                    1,
                    "bKash / Bank NPSB",
                    now,
                ),
                (
                    "Dhanmondi Metro Motors",
                    "Kamrul Hasan",
                    "01712-000201",
                    "dhanmondi",
                    "Satmasjid Road (Near Road 9/A), Dhanmondi",
                    1,
                    0,
                    1,
                    "City Bank / Nagad",
                    now,
                ),
                (
                    "Jigatola Two-Wheeler Workshop",
                    "Tariqul Alam",
                    "01911-000202",
                    "dhanmondi",
                    "Jigatola Bus Stand / Road 5, Dhanmondi",
                    0,
                    1,
                    1,
                    "bKash / Bank Transfer",
                    now,
                ),
            ]
            conn.executemany(
                """
                INSERT INTO partner_shops
                (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, is_available, payout_account, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                shops,
            )

        b_count = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
        if b_count == 0:
            now = datetime.now().isoformat(timespec="seconds")
            sample_bookings = [
                (
                    "GC-1001",
                    "4829",
                    "Tanvir Ahmed",
                    "01715-550112",
                    "bashundhara",
                    "roadside",
                    "car",
                    "Toyota Premio 2016",
                    "Dead Battery / Jumpstart",
                    "Car won't start near 300 Feet entrance after dinner.",
                    "300 Feet Expressway, near Bashundhara Gate",
                    23.8223,
                    90.4257,
                    "",
                    "Immediate SOS",
                    "",
                    600,
                    0,
                    400,
                    200,
                    "Jumpstart + alternator check on spot.",
                    "approved",
                    0,
                    "bKash",
                    "paid_to_platform",
                    "pending",
                    2,
                    "Rashed (Senior Helper)",
                    "dispatched",
                    now,
                    now,
                ),
                (
                    "GC-1002",
                    "7315",
                    "Nusrat Jahan",
                    "01817-882244",
                    "dhanmondi",
                    "home",
                    "bike",
                    "Yamaha FZ-S V3",
                    "Flat Tire / Puncture",
                    "Rear tire flat in basement parking.",
                    "House 24, Road 10/A, Dhanmondi",
                    23.7461,
                    90.3742,
                    datetime.now().strftime("%Y-%m-%d"),
                    "04:00 PM - 06:00 PM",
                    "",
                    250,
                    0,
                    0,
                    0,
                    "",
                    "none",
                    0,
                    "bKash",
                    "unpaid",
                    "pending",
                    None,
                    "",
                    "pending",
                    now,
                    now,
                ),
            ]
            conn.executemany(
                """
                INSERT INTO bookings (
                    booking_code, completion_code, customer_name, customer_phone, zone,
                    service_mode, vehicle_type, vehicle_model, issue_category, issue_notes,
                    address_text, lat, lng, scheduled_date, scheduled_slot, photo_path,
                    visit_fee, parts_cost, labor_cost, platform_commission, quote_note,
                    quote_status, escalated_to_shop, payment_method, payment_status,
                    shop_payout_status, assigned_shop_id, assigned_mechanic_name, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sample_bookings,
            )


def generate_booking_code(conn):
    row = conn.execute("SELECT MAX(id) AS max_id FROM bookings").fetchone()
    next_num = 1001 + (row["max_id"] or 0)
    return f"GC-{next_num}"


def save_photo_data_url(data_url, booking_code):
    if not data_url or not isinstance(data_url, str):
        return ""
    match = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=]+)$", data_url.strip())
    if not match:
        return ""
    ext = "jpg" if match.group(1) == "jpeg" else match.group(1)
    raw = base64.b64decode(match.group(2))
    if len(raw) > 3 * 1024 * 1024:
        raise ValueError("Photo exceeds 3 MB limit.")
    safe_name = f"{booking_code}_{random.randint(100, 999)}.{ext}"
    full_path = os.path.join(UPLOADS_DIR, safe_name)
    with open(full_path, "wb") as f:
        f.write(raw)
    return f"/uploads/{safe_name}"


def serialize_booking(row, shop_row=None, hide_secret=False):
    data = dict(row)
    total_bill = int(data["visit_fee"] or 0) + int(data["parts_cost"] or 0) + int(data["labor_cost"] or 0)
    data["total_bill"] = total_bill
    data["shop_net_payout"] = max(0, total_bill - int(data["platform_commission"] or 0))
    if data.get("lat") is not None and data.get("lng") is not None:
        data["maps_url"] = f"https://www.google.com/maps?q={data['lat']},{data['lng']}"
    else:
        data["maps_url"] = ""
    if shop_row:
        data["assigned_shop"] = dict(shop_row)
    else:
        data["assigned_shop"] = None
    if hide_secret:
        pass
    return data


def fetch_booking_full(conn, where_clause, params):
    row = conn.execute(f"SELECT * FROM bookings WHERE {where_clause}", params).fetchone()
    if not row:
        return None
    shop = None
    if row["assigned_shop_id"]:
        shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (row["assigned_shop_id"],)).fetchone()
    return serialize_booking(row, shop)


class AppHandler(SimpleHTTPRequestHandler):

    # ── Session helpers ──────────────────────────────────────────────────────

    def _get_session_role(self):
        """Read gc_session cookie and return 'admin' or None."""
        cookie_header = self.headers.get("Cookie", "")
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("gc_session="):
                token = part[len("gc_session="):]
                session = SESSIONS.get(token)
                if session:
                    return session.get("role")
        return None

    def _create_session(self, role):
        """Create a new session token and return it."""
        token = secrets.token_hex(32)
        SESSIONS[token] = {"role": role, "created": datetime.now().isoformat()}
        return token

    def _clear_session(self):
        """Remove the current session token from the store."""
        cookie_header = self.headers.get("Cookie", "")
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("gc_session="):
                token = part[len("gc_session="):]
                SESSIONS.pop(token, None)

    def _require_admin(self):
        """Return True if request is admin-authenticated, else send redirect/401 and return False."""
        if self._get_session_role() == "admin":
            return True
        # API calls get a 401 JSON; page requests get a redirect to /login
        accept = self.headers.get("Accept", "")
        if "text/html" in accept:
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login")
            self.end_headers()
        else:
            self.send_json({"error": "Authentication required. Please log in."}, HTTPStatus.UNAUTHORIZED)
        return False

    # ── Path translation ─────────────────────────────────────────────────────

    def translate_path(self, path):
        clean_path = urllib.parse.urlparse(path).path
        if clean_path.startswith("/uploads/"):
            rel = os.path.basename(clean_path[len("/uploads/"):])
            return os.path.join(UPLOADS_DIR, rel)
        if clean_path == "/admin" or clean_path == "/admin.html":
            return os.path.join(PUBLIC_DIR, "admin.html")
        if clean_path == "/login" or clean_path == "/login.html":
            return os.path.join(PUBLIC_DIR, "login.html")
        if clean_path == "/" or clean_path == "":
            return os.path.join(PUBLIC_DIR, "index.html")
        rel = clean_path.lstrip("/").replace("/", os.sep)
        return os.path.join(PUBLIC_DIR, rel)

    # ── Helpers ──────────────────────────────────────────────────────────────

    def send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0 or length > 6 * 1024 * 1024:
            return None
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    # ── GET ──────────────────────────────────────────────────────────────────

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # Protect admin page and admin API endpoints
        if path in ("/admin", "/admin.html", "/api/bookings", "/api/shops"):
            if not self._require_admin():
                return

        if path == "/api/health":
            return self.send_json({"ok": True, "hours": "8:00 AM - 11:00 PM", "zones": ["bashundhara", "dhanmondi"]})

        if path == "/api/shops":
            zone = (qs.get("zone", [""])[0]).strip().lower()
            with get_conn() as conn:
                if zone in VALID_ZONES:
                    rows = conn.execute("SELECT * FROM partner_shops WHERE zone = ? ORDER BY id ASC", (zone,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM partner_shops ORDER BY zone ASC, id ASC").fetchall()
                return self.send_json({"shops": [dict(r) for r in rows]})

        if path == "/api/bookings":
            zone = (qs.get("zone", [""])[0]).strip().lower()
            with get_conn() as conn:
                if zone in VALID_ZONES:
                    rows = conn.execute("SELECT * FROM bookings WHERE zone = ? ORDER BY id DESC", (zone,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
                shops_map = {
                    s["id"]: s for s in conn.execute("SELECT * FROM partner_shops").fetchall()
                }
                result = [serialize_booking(r, shops_map.get(r["assigned_shop_id"])) for r in rows]
                return self.send_json({"bookings": result})

        if path == "/api/bookings/track":
            code = (qs.get("code", [""])[0]).strip().upper()
            phone = (qs.get("phone", [""])[0]).strip()
            with get_conn() as conn:
                if code:
                    item = fetch_booking_full(conn, "UPPER(booking_code) = ?", (code,))
                    if not item:
                        return self.send_json({"error": "Booking ID not found."}, HTTPStatus.NOT_FOUND)
                    return self.send_json({"booking": item})
                if phone:
                    digits = re.sub(r"\D", "", phone)[-8:]
                    rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
                    for r in rows:
                        if digits and digits in re.sub(r"\D", "", r["customer_phone"]):
                            shop = None
                            if r["assigned_shop_id"]:
                                shop = conn.execute(
                                    "SELECT * FROM partner_shops WHERE id = ?", (r["assigned_shop_id"],)
                                ).fetchone()
                            return self.send_json({"booking": serialize_booking(r, shop)})
                    return self.send_json({"error": "No booking found for that phone number."}, HTTPStatus.NOT_FOUND)
                return self.send_json({"error": "Provide a booking code or phone number."}, HTTPStatus.BAD_REQUEST)

        return super().do_GET()

    # ── POST ─────────────────────────────────────────────────────────────────

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # ── Login ────────────────────────────────────────────────────────────
        if path == "/api/login":
            try:
                data = self.read_json_body()
            except Exception:
                return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
            if data is None:
                return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

            username = str(data.get("username", "")).strip()
            password = str(data.get("password", "")).strip()

            # Admin auth — ADMIN_PASS must be set; if empty, deny everyone
            if ADMIN_PASS and username == ADMIN_USER and password == ADMIN_PASS:
                token = self._create_session("admin")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header(
                    "Set-Cookie",
                    f"gc_session={token}; HttpOnly; Path=/; SameSite=Strict"
                )
                body = json.dumps({"role": "admin", "redirect": "/admin"}, ensure_ascii=False).encode("utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return

            return self.send_json(
                {"error": "Invalid username or password. Contact your administrator."},
                HTTPStatus.UNAUTHORIZED,
            )

        # ── Logout ───────────────────────────────────────────────────────────
        if path == "/api/logout":
            self._clear_session()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            # Expire the cookie
            self.send_header(
                "Set-Cookie",
                "gc_session=; HttpOnly; Path=/; SameSite=Strict; Max-Age=0"
            )
            body = json.dumps({"redirect": "/login"}).encode("utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)

        if data is None:
            return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

        if path == "/api/bookings":
            customer_name = str(data.get("customer_name", "")).strip()
            customer_phone = str(data.get("customer_phone", "")).strip()
            zone = str(data.get("zone", "")).strip().lower()
            service_mode = str(data.get("service_mode", "")).strip().lower()
            vehicle_type = str(data.get("vehicle_type", "")).strip().lower()
            vehicle_model = str(data.get("vehicle_model", "")).strip()
            issue_category = str(data.get("issue_category", "")).strip()
            issue_notes = str(data.get("issue_notes", "")).strip()
            address_text = str(data.get("address_text", "")).strip()
            scheduled_date = str(data.get("scheduled_date", "")).strip()
            scheduled_slot = str(data.get("scheduled_slot", "")).strip()
            payment_method = str(data.get("payment_method", "bKash")).strip()
            lat = data.get("lat")
            lng = data.get("lng")

            if not customer_name or not customer_phone or not address_text or not issue_category:
                return self.send_json(
                    {"error": "Please fill in your name, phone number, issue, and location."},
                    HTTPStatus.BAD_REQUEST,
                )
            if zone not in VALID_ZONES or service_mode not in VALID_MODES or vehicle_type not in VALID_VEHICLES:
                return self.send_json({"error": "Invalid zone, service mode, or vehicle type."}, HTTPStatus.BAD_REQUEST)

            visit_fee = VISIT_FEES[service_mode][vehicle_type]
            now = datetime.now().isoformat(timespec="seconds")
            completion_code = f"{random.randint(1000, 9999)}"

            with get_conn() as conn:
                booking_code = generate_booking_code(conn)
                try:
                    photo_path = save_photo_data_url(data.get("photo_data", ""), booking_code)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                conn.execute(
                    """
                    INSERT INTO bookings (
                        booking_code, completion_code, customer_name, customer_phone, zone,
                        service_mode, vehicle_type, vehicle_model, issue_category, issue_notes,
                        address_text, lat, lng, scheduled_date, scheduled_slot, photo_path,
                        visit_fee, payment_method, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                    """,
                    (
                        booking_code,
                        completion_code,
                        customer_name,
                        customer_phone,
                        zone,
                        service_mode,
                        vehicle_type,
                        vehicle_model,
                        issue_category,
                        issue_notes,
                        address_text,
                        float(lat) if lat not in (None, "") else None,
                        float(lng) if lng not in (None, "") else None,
                        scheduled_date,
                        scheduled_slot or ("Immediate SOS" if service_mode == "roadside" else "04:00 PM - 06:00 PM"),
                        photo_path,
                        visit_fee,
                        payment_method if payment_method in ("bKash", "Nagad", "Cash") else "bKash",
                        now,
                        now,
                    ),
                )
                booking = fetch_booking_full(conn, "booking_code = ?", (booking_code,))
                return self.send_json({"booking": booking}, HTTPStatus.CREATED)

        if path == "/api/shops":
            if not self._require_admin():
                return
            shop_name = str(data.get("shop_name", "")).strip()
            owner_name = str(data.get("owner_name", "")).strip()
            phone = str(data.get("phone", "")).strip()
            zone = str(data.get("zone", "")).strip().lower()
            address = str(data.get("address", "")).strip()
            if not shop_name or not owner_name or not phone or zone not in VALID_ZONES or not address:
                return self.send_json({"error": "All partner shop fields are required."}, HTTPStatus.BAD_REQUEST)
            now = datetime.now().isoformat(timespec="seconds")
            with get_conn() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO partner_shops
                    (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, is_available, payout_account, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        shop_name,
                        owner_name,
                        phone,
                        zone,
                        address,
                        1 if data.get("supports_car", True) else 0,
                        1 if data.get("supports_bike", True) else 0,
                        str(data.get("payout_account", "bKash / Bank")).strip(),
                        now,
                    ),
                )
                shop = dict(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (cur.lastrowid,)).fetchone())
                return self.send_json({"shop": shop}, HTTPStatus.CREATED)

        match_approve = re.match(r"^/api/bookings/([^/]+)/approve-quote$", path)
        if match_approve:
            code = urllib.parse.unquote(match_approve.group(1)).upper()
            approved = bool(data.get("approved", True))
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                new_q_status = "approved" if approved else "rejected"
                new_status = "quote_approved" if approved else existing["status"]
                conn.execute(
                    "UPDATE bookings SET quote_status = ?, status = ?, updated_at = ? WHERE id = ?",
                    (new_q_status, new_status, datetime.now().isoformat(timespec="seconds"), existing["id"]),
                )
                booking = fetch_booking_full(conn, "id = ?", (existing["id"],))
                return self.send_json({"booking": booking})

        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)

    # ── PATCH ────────────────────────────────────────────────────────────────

    def do_PATCH(self):
        if not self._require_admin():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
        if data is None:
            return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

        match_booking = re.match(r"^/api/bookings/([^/]+)$", path)
        if match_booking:
            code = urllib.parse.unquote(match_booking.group(1)).upper()
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)

                if data.get("status") == "completed" and "verify_code" in data:
                    entered = str(data.get("verify_code", "")).strip()
                    if entered and entered != existing["completion_code"]:
                        return self.send_json(
                            {"error": "4-digit completion code does not match customer's code."},
                            HTTPStatus.BAD_REQUEST,
                        )

                fields = {}
                if "status" in data and data["status"] in VALID_STATUSES:
                    fields["status"] = data["status"]
                if "assigned_shop_id" in data:
                    fields["assigned_shop_id"] = int(data["assigned_shop_id"]) if data["assigned_shop_id"] else None
                if "assigned_mechanic_name" in data:
                    fields["assigned_mechanic_name"] = str(data["assigned_mechanic_name"]).strip()
                if "parts_cost" in data:
                    fields["parts_cost"] = max(0, int(data["parts_cost"] or 0))
                if "labor_cost" in data:
                    fields["labor_cost"] = max(0, int(data["labor_cost"] or 0))
                if "platform_commission" in data:
                    fields["platform_commission"] = max(0, int(data["platform_commission"] or 0))
                if "quote_note" in data:
                    fields["quote_note"] = str(data["quote_note"]).strip()
                if "quote_status" in data and data["quote_status"] in ("none", "pending", "approved", "rejected"):
                    fields["quote_status"] = data["quote_status"]
                if "escalated_to_shop" in data:
                    fields["escalated_to_shop"] = 1 if data["escalated_to_shop"] else 0
                if "payment_method" in data and data["payment_method"] in ("bKash", "Nagad", "Cash"):
                    fields["payment_method"] = data["payment_method"]
                if "payment_status" in data and data["payment_status"] in ("unpaid", "paid_to_platform"):
                    fields["payment_status"] = data["payment_status"]
                if "shop_payout_status" in data and data["shop_payout_status"] in ("pending", "settled"):
                    fields["shop_payout_status"] = data["shop_payout_status"]

                if not fields:
                    return self.send_json({"error": "No valid fields to update."}, HTTPStatus.BAD_REQUEST)

                fields["updated_at"] = datetime.now().isoformat(timespec="seconds")
                set_sql = ", ".join(f"{k} = ?" for k in fields.keys())
                conn.execute(
                    f"UPDATE bookings SET {set_sql} WHERE id = ?",
                    list(fields.values()) + [existing["id"]],
                )
                booking = fetch_booking_full(conn, "id = ?", (existing["id"],))
                return self.send_json({"booking": booking})

        match_shop = re.match(r"^/api/shops/(\d+)$", path)
        if match_shop:
            shop_id = int(match_shop.group(1))
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Shop not found."}, HTTPStatus.NOT_FOUND)
                if "is_available" in data:
                    conn.execute(
                        "UPDATE partner_shops SET is_available = ? WHERE id = ?",
                        (1 if data["is_available"] else 0, shop_id),
                    )
                shop = dict(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone())
                return self.send_json({"shop": shop})

        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    init_db()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"GariCare BD server listening on http://{host}:{port}")
    print(f"Local URL: http://localhost:{port} | Admin: http://localhost:{port}/admin")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
