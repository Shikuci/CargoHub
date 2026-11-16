from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import User, CargoCompany, CargoPackage, Tariff, Message, Customer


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

class SignupForm(UserCreationForm):
    first_name = forms.CharField(label="Нэр", max_length=150)
    last_name = forms.CharField(label="Овог", max_length=150, required=False)
    email = forms.EmailField(label="Имэйл")
    phone = forms.CharField(label="Утас", max_length=40, required=False)
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Энэ имэйлээр өмнө нь бүртгүүлсэн байна.")
        return email

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)

class CompanySignupForm(SignupForm):
    company_name = forms.CharField(label="Компанийн нэр", max_length=200)
    registration_number = forms.CharField(label="Улсын бүртгэлийн дугаар", max_length=60)
    phone = forms.CharField(label="Утас", max_length=40)
    address = forms.CharField(label="Хаяг", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_form_classes(self)

class PackageForm(forms.ModelForm):
    class Meta:
        model = CargoPackage
        fields = ("customer", "tariff", "description", "quantity", "weight_kg", "dimensions", "estimated_delivery")
        labels = {"customer":"Хэрэглэгч", "tariff":"Тариф", "description":"Ачааны нэр / тайлбар", "quantity":"Тоо ширхэг", "weight_kg":"Жин (кг)", "dimensions":"Хэмжээ", "estimated_delivery":"Тооцсон хүрэх өдөр"}
        widgets = {"estimated_delivery": forms.DateInput(attrs={"type":"date"})}

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        if company is not None:
            self.fields["customer"].queryset = Customer.objects.filter(companies=company).select_related("user")
            self.fields["tariff"].queryset = Tariff.objects.filter(company=company, is_active=True)
        add_form_classes(self)

class TariffForm(forms.ModelForm):
    class Meta:
        model = Tariff
        fields = ("name", "method", "price_per_kg", "is_active")
        labels = {"name":"Тарифын нэр", "method":"Тээврийн төрөл", "price_per_kg":"1 кг үнэ (₮)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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
