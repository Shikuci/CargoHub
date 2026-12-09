from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from cargo.forms import PackageForm, TariffForm
from cargo.models import (
    AuditLog,
    CargoCompany,
    CargoPackage,
    CompanyCustomer,
    Customer,
    Notification,
    ShipmentPayment,
    Tariff,
    User,
)
from cargo.services.packages import change_package_status


def _owned_company(request):
    if request.user.role != User.Role.COMPANY:
        return None
    return CargoCompany.objects.filter(owner=request.user).first()


@login_required
def dashboard_company(request):
    if request.user.role != User.Role.COMPANY:
        return redirect("dashboard")
    company = get_object_or_404(CargoCompany, owner=request.user)
    if not company.is_active:
        return render(request, "cargo/dashboard_company_pending.html", {"company": company, "suspended": True})
    if not company.is_approved:
        return render(request, "cargo/dashboard_company_pending.html", {"company": company, "suspended": False})
    packages = company.packages.select_related("customer__user", "tariff").order_by("-created_at")
    context = {
        "company": company,
        "packages": packages[:15],
        "total_packages": packages.count(),
        "active_packages": packages.exclude(status__in=[CargoPackage.Status.DELIVERED, CargoPackage.Status.CANCELLED]).count(),
        "customer_count": company.customers.count(),
        "revenue": packages.aggregate(total=Sum("shipping_price"))["total"] or Decimal("0"),
    }
    return render(request, "cargo/dashboard_company.html", context)


@login_required
def package_create(request):
    company = _owned_company(request)
    if company is None:
        return redirect("dashboard")
    if not company.is_active or not company.is_approved:
        messages.error(request, "Компани тань идэвхжээгүй байна.")
        return redirect("dashboard")
    form = PackageForm(request.POST or None, request.FILES or None, company=company)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            package = form.save(commit=False)
            package.company = company
            package.customer = form.matched_customer
            if package.customer:
                CompanyCustomer.objects.get_or_create(company=company, customer=package.customer)
            package.save()
            ShipmentPayment.objects.create(package=package, amount=package.shipping_price)
            if package.customer:
                Notification.objects.create(
                    user=package.customer.user,
                    text=f"Танд {company.name}-д шинэ ачаа бүртгэгдлээ: {package.tracking_number}",
                )
            AuditLog.objects.create(actor=request.user, action="package.created", object_type="CargoPackage", object_id=str(package.pk))
        if package.customer:
            messages.success(request, f"Ачаа хэрэглэгчтэй холбогдлоо. Tracking дугаар: {package.tracking_number}")
        else:
            messages.success(request, f"Хэрэглэгчийн account олдсонгүй; гадаад захиалга хадгалагдлаа. Tracking дугаар: {package.tracking_number}")
        return redirect("company_packages")
    return render(request, "cargo/form_page.html", {"form": form, "title": "Шинэ ачаа бүртгэх", "submit_label": "Ачаа бүртгэх"})


@login_required
def package_edit(request, package_id):
    company = _owned_company(request)
    if company is None or not company.is_active or not company.is_approved:
        return redirect("dashboard")
    package = get_object_or_404(CargoPackage, pk=package_id, company=company)
    try:
        payment = package.payment
    except ShipmentPayment.DoesNotExist:
        payment = None
    if payment and payment.state != ShipmentPayment.State.PENDING:
        messages.error(request, "Төлбөр баталгаажсан ачааны үнийг өөрчлөх боломжгүй.")
        return redirect("company_packages")
    form = PackageForm(request.POST or None, request.FILES or None, instance=package, company=company)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            previous_customer_id = package.customer_id
            updated = form.save(commit=False)
            updated.customer = form.matched_customer
            if updated.customer:
                CompanyCustomer.objects.get_or_create(company=company, customer=updated.customer)
            updated.tariff_name_snapshot = updated.tariff.name
            updated.tariff_price_snapshot = updated.tariff.price_per_kg
            updated.shipping_price = (updated.weight_kg * updated.tariff_price_snapshot).quantize(Decimal("0.01"))
            updated.save()
            if payment:
                payment.amount = updated.shipping_price
                payment.save(update_fields=["amount"])
            if updated.customer and updated.customer_id != previous_customer_id:
                Notification.objects.create(
                    user=updated.customer.user,
                    text=f"Танд {company.name}-д ачаа холбогдлоо: {updated.tracking_number}",
                )
            AuditLog.objects.create(
                actor=request.user, action="package.edited", object_type="CargoPackage",
                object_id=str(package.pk), details={"tracking_number": package.tracking_number},
            )
        messages.success(request, "Ачааны мэдээлэл хадгалагдлаа.")
        return redirect("company_packages")
    return render(request, "cargo/form_page.html", {"form": form, "title": "Ачааны мэдээлэл засах", "submit_label": "Өөрчлөлт хадгалах"})


@login_required
@require_POST
def package_status(request, package_id):
    company = _owned_company(request)
    if company is None or not company.is_active or not company.is_approved:
        return redirect("dashboard")
    package = get_object_or_404(CargoPackage, pk=package_id, company=company)
    status = request.POST.get("status", "")
    if status not in CargoPackage.Status.values:
        messages.error(request, "Ачааны төлөвөө жагсаалтаас сонгоно уу.")
    else:
        change_package_status(
            package=package, status=status,
            location=request.POST.get("location", "").strip()[:160],
            note=request.POST.get("note", "").strip()[:300], actor=request.user,
        )
        messages.success(request, "Ачааны явц хадгалагдлаа.")
    return redirect("company_packages")


@login_required
def company_packages(request):
    company = _owned_company(request)
    if company is None:
        return redirect("dashboard")
    if not company.is_active or not company.is_approved:
        messages.error(request, "Компани идэвхжээгүй тул ачааны жагсаалтыг харах боломжгүй.")
        return redirect("dashboard")
    packages = company.packages.select_related("customer__user", "tariff").order_by("-created_at")
    query = request.GET.get("q", "").strip()
    if query:
        packages = packages.filter(Q(tracking_number__icontains=query) | Q(description__icontains=query))
    return render(request, "cargo/company_packages.html", {"company": company, "packages": packages[:100], "query": query, "status_choices": CargoPackage.Status.choices})


@login_required
def company_customers(request):
    company = _owned_company(request)
    if company is None:
        return redirect("dashboard")
    if not company.is_active or not company.is_approved:
        return redirect("dashboard")
    customers = Customer.objects.filter(companies=company).select_related("user").order_by("user__first_name", "user__email")
    return render(request, "cargo/company_customers.html", {"company": company, "customers": customers})


@login_required
def tariff_list(request):
    company = _owned_company(request)
    if company is None:
        return redirect("dashboard")
    if not company.is_active or not company.is_approved:
        messages.error(request, "Компани баталгаажсаны дараа тариф тохируулна.")
        return redirect("dashboard")
    form = TariffForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        tariff = form.save(commit=False)
        tariff.company = company
        tariff.save()
        messages.success(request, "Шинэ тариф хадгалагдлаа.")
        return redirect("tariffs")
    return render(request, "cargo/tariffs.html", {"form": form, "tariffs": company.tariffs.order_by("-is_active", "name"), "company": company})


@login_required
def tariff_update(request, tariff_id):
    company = _owned_company(request)
    if company is None:
        return redirect("dashboard")
    if not company.is_active or not company.is_approved:
        return redirect("dashboard")
    tariff = get_object_or_404(Tariff, pk=tariff_id, company=company)
    form = TariffForm(request.POST or None, instance=tariff)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Тариф шинэчлэгдлээ. Өмнөх ачааны үнэ өөрчлөгдөөгүй.")
        return redirect("tariffs")
    return render(request, "cargo/form_page.html", {"form": form, "title": "Тариф засах", "submit_label": "Өөрчлөлт хадгалах"})


@login_required
@require_POST
def payment_update(request, package_id):
    company = _owned_company(request)
    if company is None or not company.is_approved or not company.is_active:
        return redirect("dashboard")
    payment = get_object_or_404(ShipmentPayment, package__pk=package_id, package__company=company)
    new_state = request.POST.get("state")
    if new_state not in ShipmentPayment.State.values:
        messages.error(request, "Төлбөрийн төлөв буруу байна.")
    else:
        payment.state = new_state
        payment.paid_at = timezone.now() if new_state == ShipmentPayment.State.PAID else None
        payment.save(update_fields=["state", "paid_at"])
        AuditLog.objects.create(actor=request.user, action="payment.status_updated", object_type="ShipmentPayment", object_id=str(payment.pk), details={"state": new_state})
        messages.success(request, "Төлбөрийн төлөв шинэчлэгдлээ.")
    return redirect("company_packages")
