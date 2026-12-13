"""Unmanaged Django ORM models mirroring MECH's 33 SQLite / Neon PostgreSQL tables."""
from django.db import models


class User(models.Model):
    name = models.TextField()
    phone = models.TextField()
    email = models.TextField(default="", blank=True)
    email_verified = models.IntegerField(default=0)
    default_zone = models.TextField(default="bashundhara")
    default_address = models.TextField(default="", blank=True)
    username = models.TextField(unique=True)
    role = models.TextField(default="customer")
    shop_id = models.IntegerField(null=True, blank=True)
    membership_plan = models.TextField(default="free")
    is_suspended = models.IntegerField(default=0)
    created_at = models.TextField()

    class Meta:
        managed = False
        db_table = "users"

    def __str__(self):
        return f"{self.username} ({self.role})"


class PartnerShop(models.Model):
    shop_name = models.TextField()
    owner_name = models.TextField()
    phone = models.TextField()
    zone = models.TextField()
    address = models.TextField()
    supports_car = models.IntegerField(default=1)
    supports_bike = models.IntegerField(default=1)
    supports_sos = models.IntegerField(default=1)
    supports_home = models.IntegerField(default=1)
    supports_in_workshop = models.IntegerField(default=1)
    is_available = models.IntegerField(default=1)
    is_online = models.IntegerField(default=0)
    is_suspended = models.IntegerField(default=0)
    verification_status = models.TextField(default="UNVERIFIED")
    allow_custom_pricing = models.IntegerField(default=0)
    snooze_until = models.TextField(default="", blank=True)
    bkash_number = models.TextField(default="", blank=True)
    nagad_number = models.TextField(default="", blank=True)
    created_at = models.TextField()

    class Meta:
        managed = False
        db_table = "partner_shops"

    def __str__(self):
        return f"{self.shop_name} ({self.zone})"


class VehicleProfile(models.Model):
    user_id = models.IntegerField()
    vehicle_type = models.TextField()
    brand_model = models.TextField()
    plate_number = models.TextField(default="", blank=True)
    year = models.TextField(default="", blank=True)
    odometer_km = models.IntegerField(default=0)
    photo_path = models.TextField(default="", blank=True)
    fuel_type = models.TextField(default="", blank=True)
    transmission = models.TextField(default="", blank=True)
    engine_cc = models.TextField(default="", blank=True)
    next_oil_km = models.IntegerField(default=0)
    tax_token_expiry = models.TextField(default="", blank=True)
    fitness_expiry = models.TextField(default="", blank=True)
    created_at = models.TextField()

    class Meta:
        managed = False
        db_table = "vehicle_profiles"

    def __str__(self):
        return f"{self.brand_model} ({self.plate_number or self.vehicle_type})"


class ServiceCatalog(models.Model):
    id = models.TextField(primary_key=True)
    vehicle = models.TextField()
    category_label = models.TextField()
    title = models.TextField()
    title_bn = models.TextField()
    price = models.IntegerField()
    required_capability = models.TextField(default="general_repair")
    warranty_days = models.IntegerField(default=3)
    is_active = models.IntegerField(default=1)

    class Meta:
        managed = False
        db_table = "service_catalog"

    def __str__(self):
        return f"{self.title} ({self.vehicle} - ৳{self.price})"


class Booking(models.Model):
    user_id = models.IntegerField(null=True, blank=True)
    booking_code = models.TextField(unique=True)
    customer_name = models.TextField()
    customer_phone = models.TextField()
    zone = models.TextField()
    service_mode = models.TextField()
    vehicle_type = models.TextField()
    vehicle_model = models.TextField(default="", blank=True)
    issue_category = models.TextField()
    address_text = models.TextField()
    status = models.TextField(default="REQUESTED")
    repair_status = models.TextField(default="NOT_STARTED")
    payment_status = models.TextField(default="PAYMENT_PENDING")
    assigned_shop_id = models.IntegerField(null=True, blank=True)
    parts_supplied_by = models.TextField(default="workshop")
    created_at = models.TextField()
    updated_at = models.TextField()

    class Meta:
        managed = False
        db_table = "bookings"

    def __str__(self):
        return f"{self.booking_code} ({self.status})"


class Payment(models.Model):
    booking_id = models.IntegerField()
    invoice_number = models.TextField()
    payment_method = models.TextField()
    transaction_ref = models.TextField(default="", blank=True)
    amount = models.IntegerField()
    status = models.TextField()
    created_at = models.TextField()

    class Meta:
        managed = False
        db_table = "payments"


class BlockedPhone(models.Model):
    phone = models.TextField(primary_key=True)
    reason = models.TextField(default="", blank=True)
    created_at = models.TextField()

    class Meta:
        managed = False
        db_table = "blocked_phones"


class BookingMessage(models.Model):
    booking_id = models.IntegerField()
    sender_role = models.TextField()
    sender_name = models.TextField()
    message = models.TextField()
    created_at = models.TextField()

    class Meta:
        managed = False
        db_table = "booking_messages"
