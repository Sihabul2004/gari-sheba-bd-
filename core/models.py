"""Django-managed ORM models mapping all 33 MECH SQLite / Neon PostgreSQL tables."""
from django.db import models


class PlatformSetting(models.Model):
    key = models.TextField(primary_key=True)
    value_json = models.TextField()
    updated_at = models.TextField()

    class Meta:
        db_table = "platform_settings"

    def __str__(self):
        return self.key


class User(models.Model):
    name = models.TextField()
    phone = models.TextField(default="", db_default="", blank=True)
    email = models.TextField(default="", db_default="", blank=True, null=True)
    google_sub = models.TextField(default="", db_default="", blank=True, null=True)
    avatar_url = models.TextField(default="", db_default="", blank=True, null=True)
    default_zone = models.TextField(default="bashundhara", db_default="bashundhara", blank=True, null=True)
    default_address = models.TextField(default="", db_default="", blank=True, null=True)
    default_landmark = models.TextField(default="", db_default="", blank=True, null=True)
    username = models.TextField(unique=True)
    password_hash = models.TextField(default="", db_default="")
    role = models.TextField(default="customer", db_default="customer")
    shop_id = models.IntegerField(blank=True, null=True)
    membership_plan = models.TextField(default="free", db_default="free")
    membership_since = models.TextField(default="", db_default="", blank=True, null=True)
    membership_expires_at = models.TextField(default="", db_default="", blank=True, null=True)
    is_suspended = models.IntegerField(default=0, db_default=0)
    created_at = models.TextField()
    password = models.TextField(default="", db_default="", blank=True, null=True)
    email_verified = models.IntegerField(default=0, db_default=0)
    phone_verified = models.IntegerField(default=0, db_default=0)
    saved_addresses_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)

    class Meta:
        db_table = "users"
        indexes = [
            models.Index(fields=["phone"], name="idx_users_phone"),
            models.Index(fields=["email"], name="idx_u_email"),
        ]

    def __str__(self):
        return f"{self.username} ({self.role})"


class Session(models.Model):
    token = models.TextField(primary_key=True)
    user_id = models.IntegerField(blank=True, null=True)
    role = models.TextField()
    shop_id = models.IntegerField(blank=True, null=True)
    technician_id = models.IntegerField(blank=True, null=True)
    username = models.TextField()
    csrf_token = models.TextField()
    expires_at = models.TextField()
    created_at = models.TextField()

    class Meta:
        db_table = "sessions"
        indexes = [
            models.Index(fields=["expires_at"], name="idx_sessions_exp"),
        ]


class LoginAttempt(models.Model):
    ip_key = models.TextField(primary_key=True)
    attempts = models.IntegerField(default=0, db_default=0)
    locked_until = models.TextField(default="", db_default="", blank=True, null=True)
    updated_at = models.TextField()

    class Meta:
        db_table = "login_attempts"


class VehicleProfile(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    vehicle_type = models.TextField()
    brand_model = models.TextField()
    plate_number = models.TextField(default="", db_default="", blank=True, null=True)
    year = models.TextField(default="", db_default="", blank=True, null=True)
    odometer_km = models.IntegerField(default=0, db_default=0, blank=True, null=True)
    notes = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()
    photo_path = models.TextField(default="", db_default="", blank=True, null=True)
    fuel_type = models.TextField(default="", db_default="", blank=True, null=True)
    transmission = models.TextField(default="", db_default="", blank=True, null=True)
    engine_cc = models.TextField(default="", db_default="", blank=True, null=True)
    specs_json = models.TextField(default="{}", db_default="{}", blank=True, null=True)
    next_oil_km = models.IntegerField(default=0, db_default=0, blank=True, null=True)
    tax_token_expiry = models.TextField(default="", db_default="", blank=True, null=True)
    fitness_expiry = models.TextField(default="", db_default="", blank=True, null=True)

    class Meta:
        db_table = "vehicle_profiles"

    def __str__(self):
        return f"{self.brand_model} ({self.plate_number or self.vehicle_type})"


class PartnerShop(models.Model):
    shop_name = models.TextField()
    owner_name = models.TextField()
    phone = models.TextField()
    zone = models.TextField()
    address = models.TextField()
    supports_car = models.IntegerField(default=1, db_default=1)
    supports_bike = models.IntegerField(default=1, db_default=1)
    supports_sos = models.IntegerField(default=1, db_default=1)
    supports_home = models.IntegerField(default=1, db_default=1)
    supports_in_workshop = models.IntegerField(default=1, db_default=1)
    capabilities_json = models.TextField(
        default='["general_repair","battery_electrical","tire_puncture","brake_clutch","ac_cooling","obd_diagnostics"]',
        db_default='["general_repair","battery_electrical","tire_puncture","brake_clutch","ac_cooling","obd_diagnostics"]',
        blank=True,
        null=True,
    )
    is_available = models.IntegerField(default=1, db_default=1)
    is_online = models.IntegerField(default=0, db_default=0)
    is_suspended = models.IntegerField(default=0, db_default=0)
    verification_status = models.TextField(default="UNVERIFIED", db_default="UNVERIFIED")
    verification_doc_note = models.TextField(default="", db_default="", blank=True, null=True)
    payout_account = models.TextField(default="bKash / Bank", db_default="bKash / Bank", blank=True, null=True)
    lat = models.FloatField(default=23.8191, db_default=23.8191, blank=True, null=True)
    lng = models.FloatField(default=90.4368, db_default=90.4368, blank=True, null=True)
    username = models.TextField(default="", db_default="", blank=True, null=True)
    password = models.TextField(default="", db_default="", blank=True, null=True)
    services_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    created_at = models.TextField()
    commission_rate_pct = models.IntegerField(default=10, db_default=10)
    commission_paused = models.IntegerField(default=0, db_default=0)
    bio = models.TextField(default="", db_default="", blank=True, null=True)
    avg_eta_mins = models.IntegerField(default=35, db_default=35)
    logo_path = models.TextField(default="", db_default="", blank=True, null=True)
    cover_path = models.TextField(default="", db_default="", blank=True, null=True)
    gallery_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    operating_hours = models.TextField(default="8:00 AM - 11:00 PM", db_default="8:00 AM - 11:00 PM", blank=True, null=True)
    holidays_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    max_active_jobs = models.IntegerField(default=5, db_default=5)
    mechanics_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    service_areas_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    custom_pricing_json = models.TextField(default="{}", db_default="{}", blank=True, null=True)
    response_window_mins = models.IntegerField(default=10, db_default=10)
    commission_rate_override = models.FloatField(blank=True, null=True)
    allow_custom_pricing = models.IntegerField(default=0, db_default=0)
    snooze_until = models.TextField(default="", db_default="", blank=True, null=True)
    license_photo_path = models.TextField(default="", db_default="", blank=True, null=True)
    bkash_number = models.TextField(default="", db_default="", blank=True, null=True)
    nagad_number = models.TextField(default="", db_default="", blank=True, null=True)

    class Meta:
        db_table = "partner_shops"

    def __str__(self):
        return f"{self.shop_name} ({self.zone})"


class ServiceCatalog(models.Model):
    id = models.TextField(primary_key=True)
    vehicle = models.TextField()
    category_label = models.TextField()
    title = models.TextField()
    title_bn = models.TextField()
    description = models.TextField()
    description_bn = models.TextField()
    price = models.IntegerField()
    featured = models.IntegerField(default=0, db_default=0)
    tag = models.TextField(default="", db_default="", blank=True, null=True)
    accent = models.TextField(default="#CC5828", db_default="#CC5828", blank=True, null=True)
    icon = models.TextField(default="wrench", db_default="wrench", blank=True, null=True)
    image_path = models.TextField(default="", db_default="", blank=True, null=True)
    required_capability = models.TextField(default="general_repair", db_default="general_repair", blank=True, null=True)
    display_order = models.IntegerField(default=100, db_default=100)
    warranty_days = models.IntegerField(default=3, db_default=3)
    photos_required = models.IntegerField(default=1, db_default=1)
    is_active = models.IntegerField(default=1, db_default=1)

    class Meta:
        db_table = "service_catalog"
        indexes = [
            models.Index(fields=["is_active", "display_order"], name="idx_sc_active_ord"),
        ]

    def __str__(self):
        return f"{self.title} ({self.vehicle} - ৳{self.price})"


class Booking(models.Model):
    user_id = models.IntegerField(blank=True, null=True)
    vehicle_profile_id = models.IntegerField(blank=True, null=True)
    service_id = models.TextField(default="", db_default="", blank=True, null=True)
    booking_type = models.TextField(default="specific_issues", db_default="specific_issues")
    booking_code = models.TextField(unique=True)
    client_request_id = models.TextField(default="", db_default="", blank=True, null=True)
    tracking_secret = models.TextField(default="", db_default="")
    completion_code = models.TextField(default="", db_default="")
    otp_attempts = models.IntegerField(default=0, db_default=0)
    otp_verified = models.IntegerField(default=0, db_default=0)
    otp_used = models.IntegerField(default=0, db_default=0)
    customer_name = models.TextField()
    customer_phone = models.TextField()
    zone = models.TextField()
    service_mode = models.TextField()
    vehicle_type = models.TextField()
    vehicle_model = models.TextField(default="", db_default="", blank=True, null=True)
    vehicle_plate = models.TextField(default="", db_default="", blank=True, null=True)
    odometer_km = models.IntegerField(blank=True, null=True)
    issue_category = models.TextField()
    issue_notes = models.TextField(default="", db_default="", blank=True, null=True)
    reported_symptoms_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    inspection_findings = models.TextField(default="", db_default="", blank=True, null=True)
    additional_problems = models.TextField(default="", db_default="", blank=True, null=True)
    completion_notes = models.TextField(default="", db_default="", blank=True, null=True)
    address_text = models.TextField()
    landmark = models.TextField(default="", db_default="", blank=True, null=True)
    lat = models.FloatField(blank=True, null=True)
    lng = models.FloatField(blank=True, null=True)
    scheduled_date = models.TextField(default="", db_default="", blank=True, null=True)
    scheduled_slot = models.TextField(default="", db_default="", blank=True, null=True)
    photo_path = models.TextField(default="", db_default="", blank=True, null=True)
    before_photo_path = models.TextField(default="", db_default="", blank=True, null=True)
    after_photo_path = models.TextField(default="", db_default="", blank=True, null=True)
    current_quote_version = models.IntegerField(default=1, db_default=1)
    visit_fee = models.IntegerField(default=0, db_default=0)
    diagnosis_fee = models.IntegerField(default=0, db_default=0)
    additional_visit_fee = models.IntegerField(default=0, db_default=0)
    service_issue_price = models.IntegerField(default=0, db_default=0)
    parts_cost = models.IntegerField(default=0, db_default=0)
    labor_cost = models.IntegerField(default=0, db_default=0)
    inspection_charge = models.IntegerField(default=0, db_default=0)
    other_charges = models.IntegerField(default=0, db_default=0)
    voucher_code = models.TextField(default="", db_default="", blank=True, null=True)
    voucher_discount = models.IntegerField(default=0, db_default=0)
    membership_discount = models.IntegerField(default=0, db_default=0)
    membership_free_visit_used = models.IntegerField(default=0, db_default=0)
    platform_commission = models.IntegerField(default=0, db_default=0)
    quote_note = models.TextField(default="", db_default="", blank=True, null=True)
    quote_status = models.TextField(default="ESTIMATE", db_default="ESTIMATE")
    repair_status = models.TextField(default="NOT_STARTED", db_default="NOT_STARTED")
    bill_condition_accepted = models.IntegerField(default=0, db_default=0)
    escalated_to_shop = models.IntegerField(default=0, db_default=0)
    payment_method = models.TextField(default="bKash_Manual", db_default="bKash_Manual")
    payment_status = models.TextField(default="PAYMENT_PENDING", db_default="PAYMENT_PENDING")
    workshop_cash_received = models.IntegerField(default=0, db_default=0)
    shop_payout_status = models.TextField(default="PENDING", db_default="PENDING")
    assigned_shop = models.ForeignKey(PartnerShop, on_delete=models.DO_NOTHING, blank=True, null=True)
    assigned_technician_id = models.IntegerField(blank=True, null=True)
    assigned_mechanic_name = models.TextField(default="", db_default="", blank=True, null=True)
    accepted_at = models.TextField(default="", db_default="", blank=True, null=True)
    completed_repair_at = models.TextField(default="", db_default="", blank=True, null=True)
    invoice_number = models.TextField(default="", db_default="", blank=True, null=True)
    warranty_days = models.IntegerField(default=3, db_default=3)
    warranty_expires_at = models.TextField(default="", db_default="", blank=True, null=True)
    warranty_terms = models.TextField(default="", db_default="", blank=True, null=True)
    rating_score = models.IntegerField(blank=True, null=True)
    rating_comment = models.TextField(default="", db_default="", blank=True, null=True)
    rated_at = models.TextField(default="", db_default="", blank=True, null=True)
    is_review_public = models.IntegerField(default=1, db_default=1)
    status = models.TextField(default="SEARCHING_WORKSHOP", db_default="SEARCHING_WORKSHOP")
    created_at = models.TextField()
    updated_at = models.TextField()
    booking_source = models.TextField(default="WEB", db_default="WEB")
    whatsapp_phone = models.TextField(default="", db_default="", blank=True, null=True)
    preferred_shop_id = models.IntegerField(blank=True, null=True)
    marketplace_disclaimer_accepted = models.IntegerField(default=0, db_default=0)
    sos_response_deadline = models.TextField(default="", db_default="", blank=True, null=True)
    rejected_shop_ids_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    rejection_reason = models.TextField(default="", db_default="", blank=True, null=True)
    proposed_date = models.TextField(default="", db_default="", blank=True, null=True)
    proposed_slot = models.TextField(default="", db_default="", blank=True, null=True)
    proposal_note = models.TextField(default="", db_default="", blank=True, null=True)
    appointment_status = models.TextField(default="", db_default="", blank=True, null=True)
    commission_rate_snapshot = models.FloatField(blank=True, null=True)
    commission_base_snapshot = models.TextField(default="", db_default="", blank=True, null=True)
    workshop_reply = models.TextField(default="", db_default="", blank=True, null=True)
    workshop_replied_at = models.TextField(default="", db_default="", blank=True, null=True)
    payment_receiver = models.TextField(default="WORKSHOP", db_default="WORKSHOP")
    parts_supplied_by = models.TextField(default="WORKSHOP", db_default="WORKSHOP")
    old_parts_returned = models.IntegerField(default=0, db_default=0)
    transferred_to_workshop = models.IntegerField(default=0, db_default=0)
    customer_issue_flag = models.TextField(default="", db_default="", blank=True, null=True)

    class Meta:
        db_table = "bookings"
        indexes = [
            models.Index(fields=["status"], name="idx_bookings_status"),
            models.Index(fields=["user_id"], name="idx_bookings_user"),
            models.Index(fields=["assigned_shop"], name="idx_bookings_shop"),
            models.Index(fields=["assigned_shop", "status"], name="idx_b_shop_status"),
            models.Index(fields=["customer_phone"], name="idx_bookings_phone"),
            models.Index(fields=["preferred_shop_id"], name="idx_bookings_pref_shop"),
            models.Index(fields=["created_at"], name="idx_bookings_created"),
        ]

    def __str__(self):
        return f"{self.booking_code} ({self.status})"


class BookingIssue(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    problem_id = models.TextField()
    problem_name_snapshot = models.TextField()
    problem_name_bn_snapshot = models.TextField(default="", db_default="", blank=True, null=True)
    customer_description = models.TextField(default="", db_default="", blank=True, null=True)
    estimated_price_snapshot = models.IntegerField(default=0, db_default=0)
    created_at = models.TextField()

    class Meta:
        db_table = "booking_issues"
        indexes = [
            models.Index(fields=["booking"], name="idx_issues_booking"),
        ]


class DiagnosisReport(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    shop_id = models.IntegerField()
    outcome_type = models.TextField()
    findings = models.TextField()
    checks_performed = models.TextField()
    recommended_work = models.TextField()
    required_parts = models.TextField(default="", db_default="", blank=True, null=True)
    estimated_repair_cost = models.IntegerField(default=0, db_default=0)
    required_equipment = models.TextField(default="", db_default="", blank=True, null=True)
    next_diagnostic_step = models.TextField(default="", db_default="", blank=True, null=True)
    photo_paths_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "diagnosis_reports"
        indexes = [
            models.Index(fields=["booking"], name="idx_diag_booking"),
        ]


class AdditionalVisitRequest(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    shop_id = models.IntegerField()
    quotation_version_id = models.IntegerField(blank=True, null=True)
    reason_category = models.TextField()
    fault_party = models.TextField(default="GENUINE_PARTS_OR_EQUIPMENT", db_default="GENUINE_PARTS_OR_EQUIPMENT")
    required_parts_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    parts_total = models.IntegerField(default=0, db_default=0)
    additional_labor = models.IntegerField(default=0, db_default=0)
    additional_transport_fee = models.IntegerField(default=0, db_default=0)
    towing_transfer_fee = models.IntegerField(default=0, db_default=0)
    expected_return_slot = models.TextField()
    explanation = models.TextField()
    status = models.TextField(default="PENDING_CUSTOMER", db_default="PENDING_CUSTOMER")
    customer_choice = models.TextField(default="", db_default="", blank=True, null=True)
    customer_note = models.TextField(default="", db_default="", blank=True, null=True)
    responded_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "additional_visit_requests"
        indexes = [
            models.Index(fields=["booking"], name="idx_secvisit_booking"),
        ]


class BookingStatusHistory(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    from_status = models.TextField(default="", db_default="", blank=True, null=True)
    to_status = models.TextField()
    changed_by_user_id = models.IntegerField(blank=True, null=True)
    changed_by_role = models.TextField()
    changed_by_name = models.TextField(default="", db_default="", blank=True, null=True)
    note = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "booking_status_history"
        indexes = [
            models.Index(fields=["booking"], name="idx_hist_booking"),
        ]


class QuotationVersion(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    version_num = models.IntegerField()
    previous_total = models.IntegerField(default=0, db_default=0)
    visit_fee = models.IntegerField(default=0, db_default=0)
    diagnosis_fee = models.IntegerField(default=0, db_default=0)
    additional_visit_fee = models.IntegerField(default=0, db_default=0)
    parts_cost = models.IntegerField(default=0, db_default=0)
    labor_cost = models.IntegerField(default=0, db_default=0)
    inspection_charge = models.IntegerField(default=0, db_default=0)
    other_charges = models.IntegerField(default=0, db_default=0)
    membership_discount = models.IntegerField(default=0, db_default=0)
    voucher_discount = models.IntegerField(default=0, db_default=0)
    new_total = models.IntegerField(default=0, db_default=0)
    reason = models.TextField(default="", db_default="", blank=True, null=True)
    status = models.TextField(default="ESTIMATE", db_default="ESTIMATE")
    created_by_user_id = models.IntegerField(blank=True, null=True)
    created_by_role = models.TextField()
    created_by_name = models.TextField(default="", db_default="", blank=True, null=True)
    customer_action_by = models.IntegerField(blank=True, null=True)
    customer_action_at = models.TextField(default="", db_default="", blank=True, null=True)
    customer_note = models.TextField(default="", db_default="", blank=True, null=True)
    customer_consent_accepted = models.IntegerField(default=0, db_default=0)
    created_at = models.TextField()

    class Meta:
        db_table = "quotation_versions"
        indexes = [
            models.Index(fields=["booking"], name="idx_quotes_booking"),
        ]


class QuotationItem(models.Model):
    quotation_version = models.ForeignKey(QuotationVersion, on_delete=models.CASCADE)
    item_type = models.TextField()
    description = models.TextField()
    quantity = models.IntegerField(default=1, db_default=1)
    unit_price = models.IntegerField(default=0, db_default=0)
    amount = models.IntegerField(default=0, db_default=0)

    class Meta:
        db_table = "quotation_items"
        indexes = [
            models.Index(fields=["quotation_version"], name="idx_qitems_qv"),
        ]


class WorkPhoto(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    photo_type = models.TextField()
    file_path = models.TextField()
    uploaded_by_user_id = models.IntegerField(blank=True, null=True)
    uploaded_by_role = models.TextField()
    caption = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "work_photos"
        indexes = [
            models.Index(fields=["booking"], name="idx_photos_booking"),
        ]


class Payment(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    invoice_number = models.TextField()
    payment_method = models.TextField()
    transaction_ref = models.TextField(default="", db_default="", blank=True, null=True)
    amount = models.IntegerField()
    status = models.TextField(default="PAYMENT_VERIFICATION_PENDING", db_default="PAYMENT_VERIFICATION_PENDING")
    submitted_by_user_id = models.IntegerField(blank=True, null=True)
    verified_by_admin_id = models.IntegerField(blank=True, null=True)
    verification_note = models.TextField(default="", db_default="", blank=True, null=True)
    verified_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "payments"
        indexes = [
            models.Index(fields=["booking"], name="idx_payments_booking"),
            models.Index(fields=["status"], name="idx_pay_status"),
        ]


class Refund(models.Model):
    payment_id = models.IntegerField(blank=True, null=True)
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    amount = models.IntegerField()
    reason = models.TextField()
    status = models.TextField(default="REFUND_PENDING", db_default="REFUND_PENDING")
    processed_by_admin_id = models.IntegerField(blank=True, null=True)
    processed_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "refunds"


class WorkshopSettlement(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE)
    shop = models.ForeignKey(PartnerShop, on_delete=models.DO_NOTHING)
    gross_amount = models.IntegerField()
    platform_commission = models.IntegerField()
    net_shop_payout = models.IntegerField()
    status = models.TextField(default="PENDING", db_default="PENDING")
    payout_reference = models.TextField(default="", db_default="", blank=True, null=True)
    settled_by_admin_id = models.IntegerField(blank=True, null=True)
    settled_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "workshop_settlements"
        indexes = [
            models.Index(fields=["status"], name="idx_ws_status"),
        ]


class Complaint(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    user_id = models.IntegerField(blank=True, null=True)
    category = models.TextField()
    description = models.TextField()
    status = models.TextField(default="OPEN", db_default="OPEN")
    admin_resolution = models.TextField(default="", db_default="", blank=True, null=True)
    resolved_by_admin_id = models.IntegerField(blank=True, null=True)
    resolved_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "complaints"
        indexes = [
            models.Index(fields=["booking"], name="idx_complaints_booking"),
            models.Index(fields=["status"], name="idx_comp_status"),
        ]


class WarrantyClaim(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    user_id = models.IntegerField(blank=True, null=True)
    issue_description = models.TextField()
    status = models.TextField(default="SUBMITTED", db_default="SUBMITTED")
    admin_note = models.TextField(default="", db_default="", blank=True, null=True)
    resolved_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "warranty_claims"
        indexes = [
            models.Index(fields=["booking"], name="idx_wclaims_booking"),
            models.Index(fields=["status"], name="idx_wc_status"),
        ]


class Ad(models.Model):
    badge = models.TextField()
    title = models.TextField()
    subtitle = models.TextField()
    cta_text = models.TextField(default="Book Now", db_default="Book Now")
    target_filter = models.TextField(default="all", db_default="all")
    bg_style = models.TextField(default="slate", db_default="slate")
    is_active = models.IntegerField(default=1, db_default=1)
    created_at = models.TextField()

    class Meta:
        db_table = "ads"
        indexes = [
            models.Index(fields=["is_active"], name="idx_ad_active"),
        ]


class Voucher(models.Model):
    code = models.TextField(unique=True)
    discount_type = models.TextField(default="flat", db_default="flat")
    discount_value = models.IntegerField(default=0, db_default=0)
    max_discount = models.IntegerField(default=0, db_default=0)
    usage_limit = models.IntegerField(default=0, db_default=0)
    per_user_limit = models.IntegerField(default=1, db_default=1)
    used_count = models.IntegerField(default=0, db_default=0)
    min_bill = models.IntegerField(default=0, db_default=0)
    expires_at = models.TextField(default="", db_default="", blank=True, null=True)
    description = models.TextField(default="", db_default="", blank=True, null=True)
    is_active = models.IntegerField(default=1, db_default=1)
    created_at = models.TextField()

    class Meta:
        db_table = "vouchers"


class VoucherRedemption(models.Model):
    voucher = models.ForeignKey(Voucher, on_delete=models.CASCADE)
    user_id = models.IntegerField(blank=True, null=True)
    phone_norm = models.TextField(default="", db_default="", blank=True, null=True)
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    discount_applied = models.IntegerField(default=0, db_default=0)
    created_at = models.TextField()

    class Meta:
        db_table = "voucher_redemptions"


class MembershipSubscription(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    plan_id = models.TextField()
    amount = models.IntegerField(default=0, db_default=0)
    payment_method = models.TextField(default="bKash_Manual", db_default="bKash_Manual")
    sender_phone = models.TextField(default="", db_default="", blank=True, null=True)
    transaction_ref = models.TextField(default="", db_default="", blank=True, null=True)
    status = models.TextField(default="PENDING_VERIFICATION", db_default="PENDING_VERIFICATION")
    admin_note = models.TextField(default="", db_default="", blank=True, null=True)
    reviewed_by_admin_id = models.IntegerField(blank=True, null=True)
    reviewed_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "membership_subscriptions"
        indexes = [
            models.Index(fields=["user"], name="idx_memsub_user"),
            models.Index(fields=["status"], name="idx_ms_status"),
        ]


class AuditLog(models.Model):
    actor_user_id = models.IntegerField(blank=True, null=True)
    actor_role = models.TextField()
    actor_name = models.TextField(default="", db_default="", blank=True, null=True)
    action = models.TextField()
    target_type = models.TextField()
    target_id = models.TextField()
    details = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "audit_logs"


class MediaFile(models.Model):
    filename = models.TextField(primary_key=True)
    mime_type = models.TextField()
    data_b64 = models.TextField()
    created_at = models.TextField()

    class Meta:
        db_table = "media_files"


class PasswordResetCode(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    phone = models.TextField()
    code_hash = models.TextField()
    expires_at = models.TextField()
    used = models.IntegerField(default=0, db_default=0)
    attempts = models.IntegerField(default=0, db_default=0)
    issued_by_admin_id = models.IntegerField(blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "password_reset_codes"


class WorkshopCommissionPayment(models.Model):
    shop = models.ForeignKey(PartnerShop, on_delete=models.CASCADE)
    amount = models.IntegerField()
    payment_method = models.TextField(default="bKash", db_default="bKash")
    reference = models.TextField(default="", db_default="", blank=True, null=True)
    note = models.TextField(default="", db_default="", blank=True, null=True)
    recorded_by_admin_id = models.IntegerField(blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "workshop_commission_payments"
        indexes = [
            models.Index(fields=["shop"], name="idx_commpay_shop"),
        ]


class EmailOtpCode(models.Model):
    email = models.TextField()
    purpose = models.TextField(default="verify", db_default="verify")
    code_hash = models.TextField()
    expires_at = models.TextField()
    used = models.IntegerField(default=0, db_default=0)
    attempts = models.IntegerField(default=0, db_default=0)
    created_at = models.TextField()

    class Meta:
        db_table = "email_otp_codes"


class VehicleHandover(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE)
    shop = models.ForeignKey(PartnerShop, on_delete=models.DO_NOTHING)
    odometer_km = models.IntegerField(blank=True, null=True)
    fuel_level = models.TextField(default="", db_default="", blank=True, null=True)
    existing_damage = models.TextField(default="", db_default="", blank=True, null=True)
    visible_condition = models.TextField(default="", db_default="", blank=True, null=True)
    accessories_keys = models.TextField(default="", db_default="", blank=True, null=True)
    test_drive_authorized = models.IntegerField(default=0, db_default=0)
    customer_acknowledged = models.IntegerField(default=0, db_default=0)
    customer_acknowledged_at = models.TextField(default="", db_default="", blank=True, null=True)
    handover_photo_paths_json = models.TextField(default="[]", db_default="[]", blank=True, null=True)
    return_odometer_km = models.IntegerField(blank=True, null=True)
    return_condition = models.TextField(default="", db_default="", blank=True, null=True)
    returned_at = models.TextField(default="", db_default="", blank=True, null=True)
    created_at = models.TextField()
    updated_at = models.TextField()

    class Meta:
        db_table = "vehicle_handovers"
        indexes = [
            models.Index(fields=["booking"], name="idx_handover_booking"),
        ]


class Notification(models.Model):
    user_id = models.IntegerField(blank=True, null=True)
    role = models.TextField(default="customer", db_default="customer")
    shop_id = models.IntegerField(blank=True, null=True)
    booking_code = models.TextField(default="", db_default="", blank=True, null=True)
    category = models.TextField(default="booking", db_default="booking")
    title = models.TextField()
    message = models.TextField()
    is_read = models.IntegerField(default=0, db_default=0)
    created_at = models.TextField()

    class Meta:
        db_table = "notifications"
        indexes = [
            models.Index(fields=["user_id", "is_read"], name="idx_notif_user"),
            models.Index(fields=["shop_id", "is_read"], name="idx_notif_shop"),
            models.Index(fields=["role", "is_read"], name="idx_notif_role_read"),
        ]


class BlockedPhone(models.Model):
    phone = models.TextField(primary_key=True)
    reason = models.TextField(default="", db_default="", blank=True, null=True)
    blocked_by_admin_id = models.IntegerField(blank=True, null=True)
    created_at = models.TextField()

    class Meta:
        db_table = "blocked_phones"


class BookingMessage(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    sender_user_id = models.IntegerField(blank=True, null=True)
    sender_role = models.TextField()
    sender_name = models.TextField()
    message = models.TextField()
    created_at = models.TextField()

    class Meta:
        db_table = "booking_messages"
        indexes = [
            models.Index(fields=["booking"], name="idx_bmsg_booking"),
        ]
