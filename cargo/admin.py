from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (
    AuditLog,
    CargoCompany,
    CargoPackage,
    CargoStatusHistory,
    CompanyCustomer,
    Conversation,
    Customer,
    EmailVerificationCode,
    Message,
    Notification,
    PaymentBatch,
    ShipmentPayment,
    Tariff,
    User,
)


@admin.register(User)
class CargoUserAdmin(UserAdmin):
    ordering = ("email",)
    list_display = ("email", "role", "email_verified", "is_active", "is_staff")
    list_filter = ("role", "email_verified", "is_active")
    search_fields = ("email", "first_name", "last_name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Хувийн мэдээлэл", {"fields": ("first_name", "last_name")}),
        ("Эрхийн тохиргоо", {"fields": ("role", "email_verified", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Огноо", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),)
    filter_horizontal = ("groups", "user_permissions")


@admin.register(CargoCompany)
class CargoCompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "registration_number", "owner", "is_approved", "is_active", "created_at")
    list_filter = ("is_approved", "is_active")
    search_fields = ("name", "registration_number", "owner__email")
    actions = ("approve_companies", "suspend_companies")

    @admin.action(description="Сонгосон компаниудыг зөвшөөрөх")
    def approve_companies(self, request, queryset):
        queryset.update(is_approved=True, is_active=True)

    @admin.action(description="Сонгосон компаниудыг түр зогсоох")
    def suspend_companies(self, request, queryset):
        queryset.update(is_active=False)


@admin.register(CargoPackage)
class CargoPackageAdmin(admin.ModelAdmin):
    list_display = ("tracking_number", "company", "customer", "weight_kg", "shipping_price", "status", "created_at")
    list_filter = ("company", "status", "created_at")
    search_fields = ("tracking_number", "description", "customer__user__email")
    readonly_fields = ("tracking_number", "tariff_name_snapshot", "tariff_price_snapshot", "shipping_price", "created_at", "updated_at")


@admin.register(Tariff)
class TariffAdmin(admin.ModelAdmin):
    list_display = ("name", "company", "method", "price_per_kg", "is_active")
    list_filter = ("company", "is_active", "method")


@admin.register(ShipmentPayment)
class ShipmentPaymentAdmin(admin.ModelAdmin):
    list_display = ("package", "amount", "state", "paid_at")
    list_filter = ("state",)
    search_fields = ("package__tracking_number",)


@admin.register(PaymentBatch)
class PaymentBatchAdmin(admin.ModelAdmin):
    list_display = ("reference", "company", "customer", "amount", "state", "created_at", "resolved_at")
    list_filter = ("state", "company", "created_at")
    search_fields = ("reference", "customer__user__email", "company__name", "transfer_reference")
    readonly_fields = ("reference", "amount", "created_at", "submitted_at", "resolved_at")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "actor", "object_type", "object_id", "created_at")
    list_filter = ("action", "object_type", "created_at")
    search_fields = ("actor__email", "object_id", "action")
    readonly_fields = ("actor", "action", "object_type", "object_id", "details", "created_at")


admin.site.register((Customer, CompanyCustomer, CargoStatusHistory, Conversation, Message, Notification, EmailVerificationCode))
