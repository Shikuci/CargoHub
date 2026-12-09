from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from cargo.forms import (
    CompanyProfileForm,
    CompanySignupForm,
    CustomerProfileForm,
    EmailOrPhoneAuthenticationForm,
    EmailCodeForm,
    EmailResendForm,
    SignupForm,
    UserProfileForm,
)
from cargo.models import CargoCompany, CargoPackage, Customer, User, phone_is_in_use
from cargo.services.accounts import issue_email_code, verify_email_code


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    companies = (
        CargoCompany.objects.filter(is_active=True, is_approved=True)
        .annotate(average_rating=Avg("reviews__rating"), review_count=Count("reviews"))
        .order_by("-review_count", "-average_rating", "name")
    )
    return render(request, "cargo/home.html", {
        "companies": companies[:8],
        "metrics": {
            "customer_count": Customer.objects.filter(user__is_active=True).count(),
            "company_count": CargoCompany.objects.filter(is_active=True, is_approved=True).count(),
            "delivered_count": CargoPackage.objects.filter(status=CargoPackage.Status.DELIVERED).count(),
        },
    })


class EmailLoginView(LoginView):
    template_name = "cargo/login.html"
    authentication_form = EmailOrPhoneAuthenticationForm
    redirect_authenticated_user = True


def _register(request, form_class, *, role):
    form = form_class(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save(commit=False)
                user.role = role
                user.is_active = False
                user.email_verified = False
                user.save()
                if role == User.Role.CUSTOMER:
                    Customer.objects.create(
                        user=user,
                        phone=form.cleaned_data.get("phone", ""),
                        profile_image=form.cleaned_data.get("profile_image"),
                    )
                else:
                    CargoCompany.objects.create(
                        owner=user,
                        name=form.cleaned_data["company_name"].strip(),
                        registration_number=form.cleaned_data["registration_number"].strip(),
                        phone=form.cleaned_data["phone"].strip(),
                        address=form.cleaned_data["address"].strip(),
                        warehouse_address=form.cleaned_data["warehouse_address"].strip(),
                        profile_image=form.cleaned_data.get("profile_image"),
                    )
                dev_code = issue_email_code(user)
        except IntegrityError:
            form.add_error(None, "Имэйл, утас эсвэл улсын бүртгэлийн дугаар давхардаж байна.")
        else:
            request.session["pending_verification_email"] = user.email
            if dev_code:
                request.session["dev_verification_code"] = dev_code
            else:
                request.session.pop("dev_verification_code", None)
            messages.info(request, "Имэйл баталгаажуулах код илгээлээ. 10 минутын дотор оруулна уу.")
            return redirect("verify_email")
    context = {"form": form, "title": "Хэрэглэгчээр бүртгүүлэх" if role == User.Role.CUSTOMER else "Карго компани бүртгүүлэх"}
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


@require_http_methods(["GET", "POST"])
def profile(request):
    if not request.user.is_authenticated:
        return redirect("login")

    edit_mode = request.method == "POST" or request.GET.get("edit") == "1"
    user_form = UserProfileForm(request.POST or None, instance=request.user)
    if request.user.role == User.Role.CUSTOMER:
        profile_object = get_object_or_404(Customer, user=request.user)
        profile_form = CustomerProfileForm(request.POST or None, request.FILES or None, instance=profile_object)
    elif request.user.role == User.Role.COMPANY:
        profile_object = get_object_or_404(CargoCompany, owner=request.user)
        profile_form = CompanyProfileForm(request.POST or None, request.FILES or None, instance=profile_object)
    else:
        profile_object = None
        profile_form = None

    if request.method == "POST":
        user_is_valid = user_form.is_valid()
        profile_is_valid = profile_form is None or profile_form.is_valid()
        forms_valid = user_is_valid and profile_is_valid
        if forms_valid:
            try:
                with transaction.atomic():
                    user_form.save()
                    if profile_form is not None:
                        profile_form.save()
            except IntegrityError:
                if profile_form is not None and "phone" in profile_form.fields:
                    profile_form.add_error("phone", "Энэ утасны дугаар өөр бүртгэлд ашиглагдсан байна.")
                else:
                    user_form.add_error(None, "Профайлын мэдээллийг хадгалахад давхардал илэрлээ.")
            else:
                messages.success(request, "Профайлын мэдээлэл хадгалагдлаа.")
                return redirect("profile")

    phone_conflict = bool(
        profile_object
        and getattr(profile_object, "phone", "")
        and phone_is_in_use(profile_object.phone, excluding_user_id=request.user.pk)
    )

    return render(request, "cargo/profile.html", {
        "user_form": user_form,
        "profile_form": profile_form,
        "profile_object": profile_object,
        "edit_mode": edit_mode,
        "phone_conflict": phone_conflict,
    })
