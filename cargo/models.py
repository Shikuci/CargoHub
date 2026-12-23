import secrets
from decimal import Decimal

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone


def normalize_phone(value):
    return "".join(character for character in (value or "") if character.isdigit())


def canonical_phone(value):
    digits = normalize_phone(value)
    if digits.startswith("00976") and len(digits) == 13:
        digits = digits[2:]
    if digits.startswith("976") and len(digits) == 11:
        return digits[3:]
    return digits


def phone_candidates(value):
    normalized = canonical_phone(value)
    if not normalized:
        return set()
    candidates = {normalized, normalize_phone(value)}
    if len(normalized) == 8:
        candidates.add(f"976{normalized}")
        candidates.add(f"00976{normalized}")
    return candidates


def phone_is_in_use(value, *, excluding_user_id=None):
    candidates = phone_candidates(value)
    if not candidates:
        return False
    customer_ids = Customer.objects.filter(normalized_phone__in=candidates).values_list("user_id", flat=True)
    company_ids = CargoCompany.objects.filter(normalized_phone__in=candidates).values_list("owner_id", flat=True)
    claimed_ids = User.objects.filter(phone_normalized__in=candidates).values_list("pk", flat=True)
    user_ids = set(customer_ids) | set(company_ids) | set(claimed_ids)
    if excluding_user_id is not None:
        user_ids.discard(excluding_user_id)
    return bool(user_ids)


def validate_image_size(image):
    if image.size > 10 * 1024 * 1024:
        raise ValidationError("Зургийн хэмжээ 10 МБ-аас бага байх ёстой.")


IMAGE_VALIDATORS = [
    FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "webp"]),
    validate_image_size,
]


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("Имэйл хаяг шаардлагатай.")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        extra_fields["role"] = User.Role.ADMIN
        if not extra_fields["is_staff"] or not extra_fields["is_superuser"]:
            raise ValueError("Супер хэрэглэгч staff болон superuser эрхтэй байх ёстой.")
        return self.create_user(email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Админ"
        COMPANY = "company", "Карго компани"
        CUSTOMER = "customer", "Хэрэглэгч"

    username = None
    email = models.EmailField(unique=True)
    phone_normalized = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.CUSTOMER)
    email_verified = models.BooleanField(default=False)
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    class Meta(AbstractUser.Meta):
        constraints = [models.UniqueConstraint(Lower("email"), name="user_email_ci_unique")]

    def __str__(self):
        return self.email


class EmailVerificationCode(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="email_verification")
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Имэйл баталгаажуулах код · {self.user_id}"


class CargoCompany(models.Model):
    owner = models.OneToOneField(User, on_delete=models.PROTECT, related_name="company_profile")
    name = models.CharField(max_length=200)
    registration_number = models.CharField(max_length=60, unique=True)
    phone = models.CharField(max_length=40)
    normalized_phone = models.CharField(max_length=40, blank=True, db_index=True)
    address = models.CharField(max_length=255, blank=True)
    warehouse_address = models.TextField(blank=True)
    bank_name = models.CharField(max_length=100, blank=True)
    bank_account_name = models.CharField(max_length=150, blank=True)
    bank_account_number = models.CharField(max_length=60, blank=True)
    profile_image = models.ImageField(upload_to="companies/profiles/", blank=True, validators=IMAGE_VALIDATORS)
    is_approved = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        self.normalized_phone = normalize_phone(self.phone)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"normalized_phone"}
        with transaction.atomic():
            super().save(*args, **kwargs)
            User.objects.filter(pk=self.owner_id).update(phone_normalized=canonical_phone(self.phone) or None)

    def __str__(self):
        return self.name


class Customer(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="customer_profile")
    phone = models.CharField(max_length=40, blank=True)
    normalized_phone = models.CharField(max_length=40, blank=True, db_index=True)
    profile_image = models.ImageField(upload_to="customers/profiles/", blank=True, validators=IMAGE_VALIDATORS)
    companies = models.ManyToManyField(CargoCompany, through="CompanyCustomer", related_name="customers")

    def save(self, *args, **kwargs):
        self.normalized_phone = normalize_phone(self.phone)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"normalized_phone"}
        with transaction.atomic():
            super().save(*args, **kwargs)
            User.objects.filter(pk=self.user_id).update(phone_normalized=canonical_phone(self.phone) or None)

    def __str__(self):
        return self.user.get_full_name() or self.user.email


class CompanyCustomer(models.Model):
    company = models.ForeignKey(CargoCompany, on_delete=models.CASCADE, related_name="memberships")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="memberships")
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "customer"], name="unique_company_customer")]
        ordering = ["-joined_at"]


class CargoReview(models.Model):
    company = models.ForeignKey(CargoCompany, on_delete=models.CASCADE, related_name="reviews")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="cargo_reviews")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    body = models.TextField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "customer"], name="unique_customer_company_review"),
            models.CheckConstraint(condition=Q(rating__gte=1, rating__lte=5), name="cargo_review_rating_1_to_5"),
        ]
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.company} · {self.rating}/5"


class Tariff(models.Model):
    company = models.ForeignKey(CargoCompany, on_delete=models.CASCADE, related_name="tariffs")
    name = models.CharField(max_length=100)
    method = models.CharField(max_length=40, default="Агаарын тээвэр")
    price_per_kg = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.company}: {self.name}"


class CargoPackage(models.Model):
    class Status(models.TextChoices):
        REGISTERED = "registered", "Бүртгэгдсэн"
        WAREHOUSE = "warehouse", "Агуулахад ирсэн"
        PROCESSING = "processing", "Боловсруулж байна"
        TRANSIT = "transit", "Тээвэрлэлтэд"
        MONGOLIA = "mongolia", "Монголд ирсэн"
        CUSTOMS = "customs", "Гаалийн бүрдүүлэлт"
        DELIVERY = "delivery", "Хүргэлтэд гарсан"
        DELIVERED = "delivered", "Хүлээлгэн өгсөн"
        CANCELLED = "cancelled", "Цуцалсан"

    company = models.ForeignKey(CargoCompany, on_delete=models.PROTECT, related_name="packages")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.PROTECT, related_name="packages")
    tariff = models.ForeignKey(Tariff, on_delete=models.PROTECT, related_name="packages")
    tracking_number = models.CharField(max_length=24, unique=True, db_index=True, blank=True)
    recipient_name = models.CharField(max_length=150, blank=True)
    recipient_email = models.EmailField(blank=True)
    recipient_phone = models.CharField(max_length=40, blank=True)
    description = models.CharField(max_length=240)
    image = models.ImageField(upload_to="packages/", blank=True, validators=IMAGE_VALIDATORS)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    weight_kg = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    dimensions = models.CharField(max_length=100, blank=True)
    tariff_name_snapshot = models.CharField(max_length=100)
    tariff_price_snapshot = models.DecimalField(max_digits=12, decimal_places=2)
    shipping_price = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.REGISTERED)
    current_location = models.CharField(max_length=160, blank=True)
    estimated_delivery = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["company", "status"]),
            models.Index(fields=["customer", "created_at"]),
        ]

    def clean(self):
        if self.tariff_id and self.company_id and self.tariff.company_id != self.company_id:
            raise ValidationError({"tariff": "Өөр компанийн тариф сонгох боломжгүй."})
        if self.customer_id and self.company_id and not CompanyCustomer.objects.filter(company_id=self.company_id, customer_id=self.customer_id).exists():
            raise ValidationError({"customer": "Энэ хэрэглэгч танай компанид холбогдоогүй байна."})

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        if is_new:
            if not self.tracking_number:
                for _ in range(5):
                    candidate = f"CH{timezone.now():%y%m%d}{secrets.token_hex(4).upper()}"
                    if not type(self).objects.filter(tracking_number=candidate).exists():
                        self.tracking_number = candidate
                        break
                if not self.tracking_number:
                    raise RuntimeError("Давтагдашгүй tracking дугаар үүсгэж чадсангүй.")
            self.tariff_name_snapshot = self.tariff.name
            self.tariff_price_snapshot = self.tariff.price_per_kg
            self.shipping_price = (self.weight_kg * self.tariff_price_snapshot).quantize(Decimal("0.01"))
            self.full_clean(exclude=["tracking_number"])
        super().save(*args, **kwargs)
        if is_new:
            CargoStatusHistory.objects.create(package=self, status=self.status, note="Ачаа бүртгэгдлээ")

    def __str__(self):
        return self.tracking_number


class CargoStatusHistory(models.Model):
    package = models.ForeignKey(CargoPackage, on_delete=models.CASCADE, related_name="history")
    status = models.CharField(max_length=16, choices=CargoPackage.Status.choices)
    location = models.CharField(max_length=160, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class ShipmentPayment(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "Төлөгдөөгүй"
        PAID = "paid", "Төлөгдсөн"
        REFUNDED = "refunded", "Буцаасан"

    package = models.OneToOneField(CargoPackage, on_delete=models.CASCADE, related_name="payment")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    state = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)


class PaymentBatch(models.Model):
    class State(models.TextChoices):
        AWAITING_TRANSFER = "awaiting_transfer", "Шилжүүлэг хүлээгдэж байна"
        SUBMITTED = "submitted", "Баталгаажуулах хүсэлт"
        CONFIRMED = "confirmed", "Баталгаажсан"
        REJECTED = "rejected", "Татгалзсан"
        CANCELLED = "cancelled", "Цуцалсан"

    ACTIVE_STATES = (State.AWAITING_TRANSFER, State.SUBMITTED)

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="payment_batches")
    company = models.ForeignKey(CargoCompany, on_delete=models.PROTECT, related_name="payment_batches")
    payments = models.ManyToManyField(ShipmentPayment, related_name="transfer_batches")
    reference = models.CharField(max_length=24, unique=True, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    bank_name = models.CharField(max_length=100)
    bank_account_name = models.CharField(max_length=150)
    bank_account_number = models.CharField(max_length=60)
    qr_token = models.CharField(max_length=255, blank=True)
    qr_image = models.TextField(blank=True)
    qr_text = models.TextField(blank=True)
    state = models.CharField(max_length=20, choices=State.choices, default=State.AWAITING_TRANSFER)
    transfer_reference = models.CharField(max_length=120, blank=True)
    resolution_note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference:
            for _ in range(5):
                candidate = f"CHP{timezone.now():%y%m%d}{secrets.token_hex(4).upper()}"
                if not type(self).objects.filter(reference=candidate).exists():
                    self.reference = candidate
                    break
            if not self.reference:
                raise RuntimeError("Давтагдаагүй төлбөрийн дугаар үүсгэж чадсангүй.")
        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference


class Conversation(models.Model):
    company = models.ForeignKey(CargoCompany, on_delete=models.CASCADE, related_name="conversations")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="conversations")
    package = models.ForeignKey(CargoPackage, null=True, blank=True, on_delete=models.SET_NULL, related_name="conversations")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "customer", "package"], name="unique_conversation_context"),
            models.UniqueConstraint(
                fields=["company", "customer"],
                condition=Q(package__isnull=True),
                name="unique_general_conversation",
            ),
        ]
        ordering = ["-created_at"]


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.PROTECT, related_name="sent_cargo_messages")
    body = models.TextField(max_length=3000)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    text = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class AuditLog(models.Model):
    actor = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="audit_events")
    action = models.CharField(max_length=120)
    object_type = models.CharField(max_length=80)
    object_id = models.CharField(max_length=80)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
