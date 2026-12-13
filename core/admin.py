from django.contrib import admin
from core.models import (
    BlockedPhone,
    Booking,
    BookingMessage,
    PartnerShop,
    Payment,
    ServiceCatalog,
    User,
    VehicleProfile,
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("id", "username", "name", "phone", "role", "membership_plan", "email_verified")
    search_fields = ("username", "name", "phone", "email")
    list_filter = ("role", "membership_plan")


@admin.register(PartnerShop)
class PartnerShopAdmin(admin.ModelAdmin):
    list_display = ("id", "shop_name", "zone", "verification_status", "is_online", "allow_custom_pricing")
    search_fields = ("shop_name", "owner_name", "phone")
    list_filter = ("zone", "verification_status", "is_online")


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("booking_code", "customer_name", "service_mode", "vehicle_type", "status", "payment_status")
    search_fields = ("booking_code", "customer_name", "customer_phone")
    list_filter = ("service_mode", "status", "payment_status")


admin.site.register(VehicleProfile)
admin.site.register(ServiceCatalog)
admin.site.register(Payment)
admin.site.register(BlockedPhone)
admin.site.register(BookingMessage)
