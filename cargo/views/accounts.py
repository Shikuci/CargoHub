from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from cargo.forms import CompanySignupForm, EmailCodeForm, EmailResendForm, SignupForm
from cargo.models import CargoCompany, Customer, User
from cargo.services.accounts import issue_email_code, verify_email_code


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    companies = CargoCompany.objects.filter(is_active=True, is_approved=True).order_by("name")
    return render(request, "cargo/home.html", {"companies": companies})


class EmailLoginView(LoginView):
    template_name = "cargo/login.html"
    redirect_authenticated_user = True


def _register(request, form_class, *, role):
    form = form_class(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save(commit=False)
                user.role = role
                user.is_active = False
                user.email_verified = False
                user.save()
                if role == User.Role.CUSTOMER:
                    customer = Customer.objects.create(user=user, phone=form.cleaned_data.get("phone", ""))
                    company_ids = [
                        int(key.split("_", 1)[1])
                        for key, value in request.POST.items()
                        if key.startswith("company_")
                        and value == "on"
                        and key.split("_", 1)[1].isdigit()
                    ]
                    if company_ids:
                        customer.companies.add(*CargoCompany.objects.filter(pk__in=company_ids, is_active=True, is_approved=True))
                else:
                    CargoCompany.objects.create(
                        owner=user,
                        name=form.cleaned_data["company_name"].strip(),
                        registration_number=form.cleaned_data["registration_number"].strip(),
                        phone=form.cleaned_data["phone"].strip(),
                        address=form.cleaned_data["address"].strip(),
                    )
                dev_code = issue_email_code(user)
        except IntegrityError:
            form.add_error(None, "Энэ имэйл эсвэл бүртгэлийн дугаар өмнө нь бүртгэгдсэн байна.")
        else:
            request.session["pending_verification_email"] = user.email
            if dev_code:
                request.session["dev_verification_code"] = dev_code
            else:
                request.session.pop("dev_verification_code", None)
            messages.info(request, "Имэйл баталгаажуулах код илгээлээ. 10 минутын дотор оруулна уу.")
            return redirect("verify_email")
    context = {"form": form, "title": "Хэрэглэгчээр бүртгүүлэх" if role == User.Role.CUSTOMER else "Карго компани бүртгүүлэх"}
    if role == User.Role.CUSTOMER:
        context["companies"] = CargoCompany.objects.filter(is_active=True, is_approved=True).order_by("name")
    return render(request, "cargo/form_page.html", context)


def signup(request):
    return _register(request, SignupForm, role=User.Role.CUSTOMER)


def company_signup(request):
    return _register(request, CompanySignupForm, role=User.Role.COMPANY)


@require_http_methods(["GET", "POST"])
def verify_email(request):
    initial_email = request.session.get("pending_verification_email", "")
    form = EmailCodeForm(request.POST or None, initial={"email": initial_email})
    if request.method == "POST" and form.is_valid():
        user = get_object_or_404(User, email__iexact=form.cleaned_data["email"])
        if user.is_active and user.email_verified:
            messages.success(request, "Энэ имэйл аль хэдийн баталгаажсан байна. Нэвтэрнэ үү.")
            return redirect("login")
        ok, message = verify_email_code(user, form.cleaned_data["code"])
        (messages.success if ok else messages.error)(request, message)
        if ok:
            request.session.pop("pending_verification_email", None)
            request.session.pop("dev_verification_code", None)
            return redirect("login")
    return render(request, "cargo/form_page.html", {
        "form": form,
        "title": "Имэйл баталгаажуулах",
        "submit_label": "Баталгаажуулах",
        "show_resend": True,
        "dev_verification_code": request.session.get("dev_verification_code") if request.session.get("pending_verification_email") else None,
    })


def resend_code(request):
    form = EmailResendForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.filter(email__iexact=form.cleaned_data["email"], is_active=False).first()
        if user:
            dev_code = issue_email_code(user)
            request.session["pending_verification_email"] = user.email
            if dev_code:
                request.session["dev_verification_code"] = dev_code
            else:
                request.session.pop("dev_verification_code", None)
        messages.info(request, "Хэрэв баталгаажаагүй бүртгэл байвал шинэ код илгээлээ.")
        return redirect("verify_email")
    return render(request, "cargo/form_page.html", {"form": form, "title": "Шинэ код авах", "submit_label": "Код илгээх"})
