from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .models import (
    CargoCompany,
    CargoPackage,
    CargoReview,
    Customer,
    Message,
    Tariff,
    User,
    normalize_phone,
    phone_candidates,
    phone_is_in_use,
)
from cargo.services.recipients import match_recipient_customer


def add_form_classes(form):
    for field in form.fields.values():
        if isinstance(field.widget, forms.CheckboxInput):
            field.widget.attrs.setdefault("class", "form-check-input")
        elif isinstance(field.widget, forms.Select):
            field.widget.attrs.setdefault("class", "form-select")
        else:
            field.widget.attrs.setdefault("class", "form-control")
        field.widget.attrs.setdefault("placeholder", field.label)
    return form


class EmailOrPhoneAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Имэйл эсвэл утас"
        self.fields["username"].widget.attrs.update({
            "placeholder": "Имэйл эсвэл утасны дугаар",
            "autocomplete": "username",
        })

    def clean_username(self):
        identifier = (self.cleaned_data.get("username") or "").strip()
        if not identifier:
            return identifier
        if "@" in identifier:
            return User.objects.filter(email__iexact=identifier).values_list("email", flat=True).first() or identifier.lower()
        if any(character.isalpha() for character in identifier):
            return identifier

        candidates = phone_candidates(identifier)
        if not candidates:
            return identifier
        matching_user_ids = set(Customer.objects.filter(
            normalized_phone__in=candidates,
        ).values_list("user_id", flat=True))
        matching_user_ids.update(CargoCompany.objects.filter(
            normalized_phone__in=candidates,
        ).values_list("owner_id", flat=True))
        matching_user_ids.update(User.objects.filter(
            phone_normalized__in=candidates,
        ).values_list("pk", flat=True))
        if len(matching_user_ids) != 1:
            return identifier
        return User.objects.filter(pk=matching_user_ids.pop()).values_list("email", flat=True).first() or identifier

class SignupForm(UserCreationForm):
    first_name = forms.CharField(label="Нэр", max_length=150)
    last_name = forms.CharField(label="Овог", max_length=150, required=False)
    email = forms.EmailField(label="Имэйл")
    phone = forms.CharField(label="Утас", max_length=40, required=False)
    profile_image = forms.ImageField(label="Профайл зураг", required=False, widget=forms.ClearableFileInput(attrs={"accept": "image/*"}))
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Энэ имэйлээр өмнө нь бүртгүүлсэн байна.")
        return email

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if phone and (any(character.isalpha() for character in phone) or not normalize_phone(phone)):
            raise forms.ValidationError("Утасны дугаараа зөв оруулна уу.")
        if phone and phone_is_in_use(phone):
            raise forms.ValidationError("Энэ утасны дугаар өөр бүртгэлд ашиглагдсан байна.")
        return phone

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)

class CompanySignupForm(SignupForm):
    profile_image = forms.ImageField(label="Компанийн зураг / лого", required=False, widget=forms.ClearableFileInput(attrs={"accept": "image/*"}))
    company_name = forms.CharField(label="Компанийн нэр", max_length=200)
    registration_number = forms.CharField(label="Улсын бүртгэлийн дугаар", max_length=60)
    phone = forms.CharField(label="Утас", max_length=40)
    address = forms.CharField(label="Хаяг", required=False)
    warehouse_address = forms.CharField(
        label="Гадаад агуулахын хаяг",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)

class PackageForm(forms.ModelForm):
    class Meta:
        model = CargoPackage
        fields = (
            "recipient_name",
            "recipient_email",
            "recipient_phone",
            "tariff",
            "description",
            "image",
            "quantity",
            "weight_kg",
            "dimensions",
            "estimated_delivery",
        )
        labels = {
            "recipient_name": "Хүлээн авагчийн нэр",
            "recipient_email": "Хүлээн авагчийн имэйл",
            "recipient_phone": "Хүлээн авагчийн утас",
            "tariff": "Тариф",
            "description": "Ачааны нэр / тайлбар",
            "image": "Ачааны зураг",
            "quantity": "Тоо ширхэг",
            "weight_kg": "Жин (кг)",
            "dimensions": "Хэмжээ",
            "estimated_delivery": "Тооцсон хүрэх өдөр",
        }
        widgets = {
            "estimated_delivery": forms.DateInput(attrs={"type": "date"}),
            "image": forms.ClearableFileInput(attrs={"accept": "image/*"}),
        }

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.matched_customer = None
        if self.instance and self.instance.pk and self.instance.customer_id:
            customer = self.instance.customer
            if not self.initial.get("recipient_name"):
                self.initial["recipient_name"] = customer.user.get_full_name() or customer.user.email
            if not self.initial.get("recipient_email"):
                self.initial["recipient_email"] = customer.user.email
            if not self.initial.get("recipient_phone"):
                self.initial["recipient_phone"] = customer.phone
        if company is not None:
            self.fields["tariff"].queryset = Tariff.objects.filter(company=company, is_active=True)
        add_form_classes(self)

    def clean(self):
        cleaned_data = super().clean()
        name = (cleaned_data.get("recipient_name") or "").strip()
        email = (cleaned_data.get("recipient_email") or "").strip().lower()
        phone = (cleaned_data.get("recipient_phone") or "").strip()
        if not name:
            self.add_error("recipient_name", "Хүлээн авагчийн нэрийг оруулна уу.")
        if not email and not phone:
            raise ValidationError("Хүлээн авагчийн имэйл эсвэл утасны дугаараас дор хаяж нэгийг оруулна уу.")
        if phone and not any(character.isdigit() for character in phone):
            self.add_error("recipient_phone", "Утасны дугаар тоо агуулсан байх ёстой.")
        if email or phone:
            try:
                self.matched_customer = match_recipient_customer(email=email, phone=phone)
            except ValidationError as error:
                raise ValidationError(error.messages) from error
        return cleaned_data


class UserProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name")
        labels = {"first_name": "Нэр", "last_name": "Овог"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)


class CustomerProfileForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ("phone", "profile_image")
        labels = {"phone": "Утас", "profile_image": "Профайл зураг"}
        widgets = {"profile_image": forms.ClearableFileInput(attrs={"accept": "image/*"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if phone and (any(character.isalpha() for character in phone) or not normalize_phone(phone)):
            raise forms.ValidationError("Утасны дугаараа зөв оруулна уу.")
        if phone and phone_is_in_use(phone, excluding_user_id=self.instance.user_id):
            raise forms.ValidationError("Энэ утасны дугаар өөр бүртгэлд ашиглагдсан байна.")
        return phone


class CompanyProfileForm(forms.ModelForm):
    class Meta:
        model = CargoCompany
        fields = (
            "name", "registration_number", "phone", "address", "warehouse_address", "profile_image",
            "bank_name", "bank_account_name", "bank_account_number",
        )
        labels = {
            "name": "Компанийн нэр",
            "registration_number": "Улсын бүртгэлийн дугаар",
            "phone": "Утас",
            "address": "Оффисын хаяг",
            "warehouse_address": "Гадаад агуулахын хаяг",
            "profile_image": "Компанийн зураг / лого",
            "bank_name": "Банкны нэр",
            "bank_account_name": "Данс эзэмшигчийн нэр",
            "bank_account_number": "Банкны дансны дугаар",
        }
        widgets = {
            "warehouse_address": forms.Textarea(attrs={"rows": 3}),
            "profile_image": forms.ClearableFileInput(attrs={"accept": "image/*"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if phone and (any(character.isalpha() for character in phone) or not normalize_phone(phone)):
            raise forms.ValidationError("Утасны дугаараа зөв оруулна уу.")
        if phone and phone_is_in_use(phone, excluding_user_id=self.instance.owner_id):
            raise forms.ValidationError("Энэ утасны дугаар өөр бүртгэлд ашиглагдсан байна.")
        return phone


class CargoReviewForm(forms.ModelForm):
    rating = forms.TypedChoiceField(
        label="Үнэлгээ",
        coerce=int,
        choices=[(value, "★") for value in range(1, 6)],
        widget=forms.RadioSelect(attrs={"class": "star-rating-control"}),
    )

    class Meta:
        model = CargoReview
        fields = ("rating", "body")
        labels = {"body": "Сэтгэгдэл"}
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "placeholder": "Үйлчилгээний талаар сэтгэгдлээ бичнэ үү (заавал биш)"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["body"].required = False
        add_form_classes(self)


class AdminUserCreateForm(forms.Form):
    first_name = forms.CharField(label="Нэр", max_length=150)
    last_name = forms.CharField(label="Овог", max_length=150, required=False)
    email = forms.EmailField(label="Имэйл")
    password = forms.CharField(label="Нууц үг", widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Энэ имэйлээр өмнө нь бүртгүүлсэн байна.")
        return email

    def clean_password(self):
        password = self.cleaned_data["password"]
        user = User(
            email=self.cleaned_data.get("email", ""),
            first_name=self.cleaned_data.get("first_name", ""),
            last_name=self.cleaned_data.get("last_name", ""),
        )
        validate_password(password, user=user)
        return password

    def save(self):
        return User.objects.create_superuser(
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password"],
            first_name=self.cleaned_data["first_name"],
            last_name=self.cleaned_data["last_name"],
            email_verified=True,
        )


class TariffForm(forms.ModelForm):
    class Meta:
        model = Tariff
        fields = ("name", "method", "price_per_kg", "is_active")
        labels = {"name":"Тарифын нэр", "method":"Тээврийн төрөл", "price_per_kg":"1 кг үнэ (₮)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)


class AdminTariffForm(TariffForm):
    class Meta(TariffForm.Meta):
        fields = ("company",) + TariffForm.Meta.fields
        labels = {**TariffForm.Meta.labels, "company": "Карго компани"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["company"].queryset = CargoCompany.objects.order_by("name")
        add_form_classes(self)


class MessageForm(forms.ModelForm):
    class Meta:
        model = Message
        fields = ("body",)
        labels = {"body":"Зурвас"}
        widgets = {"body":forms.Textarea(attrs={"rows":3, "placeholder":"Зурвасаа бичнэ үү"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)


class EmailCodeForm(forms.Form):
    email = forms.EmailField(label="Бүртгүүлсэн имэйл")
    code = forms.RegexField(r"^\d{6}$", label="6 оронтой код", max_length=6, min_length=6)


class EmailResendForm(forms.Form):
    email = forms.EmailField(label="Бүртгүүлсэн имэйл")


class ConversationStartForm(forms.Form):
    company = forms.ModelChoiceField(queryset=CargoCompany.objects.none(), label="Карго компани")
    package = forms.ModelChoiceField(queryset=CargoPackage.objects.none(), label="Ачаа (заавал биш)", required=False)
    body = forms.CharField(label="Эхний зурвас", max_length=3000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, customer=None, **kwargs):
        super().__init__(*args, **kwargs)
        if customer is not None:
            self.fields["company"].queryset = customer.companies.order_by("name")
            self.fields["package"].queryset = customer.packages.order_by("-created_at")
        add_form_classes(self)
