import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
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
    PaymentBatch,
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
    if payment and payment.transfer_batches.filter(state__in=PaymentBatch.ACTIVE_STATES).exists():
        messages.error(request, "Шилжүүлгийн хүсэлт шийдвэрлэгдэж байгаа тул энэ ачааны мэдээллийг одоогоор өөрчлөх боломжгүй.")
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
def company_reports(request):
    company = _owned_company(request)
    if company is None:
        return redirect("dashboard")
    if not company.is_active or not company.is_approved:
        messages.error(request, "Компани идэвхжээгүй тул тайланг харах боломжгүй.")
        return redirect("dashboard")

    today = timezone.localdate()
    default_start = today.replace(day=1)
    raw_start = request.GET.get("start_date", "")
    raw_end = request.GET.get("end_date", "")
    start_date = parse_date(raw_start) if raw_start else default_start
    end_date = parse_date(raw_end) if raw_end else today
    date_error = ""
    if start_date is None or end_date is None:
        date_error = "Огноог YYYY-MM-DD хэлбэрээр оруулна уу."
        start_date, end_date = default_start, today
    elif start_date > end_date:
        date_error = "Эхлэх огноо дуусах огнооноос хойш байж болохгүй."
        start_date, end_date = default_start, today

    packages = (
        company.packages.filter(created_at__date__gte=start_date, created_at__date__lte=end_date)
        .select_related("tariff")
        .prefetch_related("payment")
        .order_by("-created_at")
    )
    package_totals = packages.aggregate(
        count=Count("pk"),
        weight=Sum("weight_kg"),
        billed=Sum("shipping_price"),
    )
    company_payments = ShipmentPayment.objects.filter(package__company=company)
    paid_amount = company_payments.filter(
        state=ShipmentPayment.State.PAID,
        paid_at__date__gte=start_date,
        paid_at__date__lte=end_date,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    pending_amount = company_payments.filter(
        state=ShipmentPayment.State.PENDING,
        package__created_at__date__gte=start_date,
        package__created_at__date__lte=end_date,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

    if request.GET.get("format") == "csv" and not date_error:
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="cargohub-report-{start_date.isoformat()}-{end_date.isoformat()}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow([
            "Бүртгэсэн огноо", "Tracking дугаар", "Хүлээн авагч", "Ачааны нэр", "Тоо ширхэг",
            "Жин (кг)", "Тариф", "Тээврийн төлбөр (₮)", "Ачааны төлөв", "Төлбөрийн төлөв", "Төлсөн огноо",
        ])
        status_labels = dict(CargoPackage.Status.choices)
        payment_labels = dict(ShipmentPayment.State.choices)
        for package in packages:
            try:
                payment = package.payment
            except ShipmentPayment.DoesNotExist:
                payment = None
            cells = [
                timezone.localtime(package.created_at).strftime("%Y-%m-%d %H:%M"),
                package.tracking_number,
                package.recipient_name,
                package.description,
                package.quantity,
                package.weight_kg,
                package.tariff_name_snapshot,
                package.shipping_price,
                status_labels.get(package.status, package.status),
                payment_labels.get(payment.state, "Бүртгэлгүй") if payment else "Бүртгэлгүй",
                timezone.localtime(payment.paid_at).strftime("%Y-%m-%d %H:%M") if payment and payment.paid_at else "",
            ]
            writer.writerow([
                f"'{value}" if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
                for value in cells
            ])
        return response

    status_counts = dict(packages.values_list("status").annotate(total=Count("pk")))
    status_summary = [
        {"label": label, "count": status_counts.get(value, 0)}
        for value, label in CargoPackage.Status.choices
        if status_counts.get(value, 0)
    ]
    return render(request, "cargo/company_reports.html", {
        "company": company,
        "packages": packages,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "date_error": date_error,
        "total_packages": package_totals["count"] or 0,
        "total_weight": package_totals["weight"] or Decimal("0"),
        "billed_total": package_totals["billed"] or Decimal("0"),
        "paid_total": paid_amount,
        "pending_total": pending_amount,
        "status_summary": status_summary,
    })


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
    if payment.transfer_batches.filter(state__in=PaymentBatch.ACTIVE_STATES).exists():
        messages.error(request, "Энэ төлбөр шилжүүлгийн хүсэлтэд холбогдсон байна. Хүсэлтийг эхлээд шийдвэрлэнэ үү.")
        return redirect("company_packages")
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


@login_required
def company_payment_batches(request):
    company = _owned_company(request)
    if company is None:
        return redirect("dashboard")
    if not company.is_active or not company.is_approved:
        messages.error(request, "Компани идэвхгүй байна.")
        return redirect("dashboard")
    batches = (
        PaymentBatch.objects.filter(company=company)
        .select_related("customer__user")
        .prefetch_related("payments__package")
        .order_by("-created_at")
    )
    return render(request, "cargo/company_payment_batches.html", {
        "company": company,
        "batches": batches,
    })


@login_required
@require_POST
def payment_batch_review(request, batch_id):
    company = _owned_company(request)
    if company is None or not company.is_active or not company.is_approved:
        return redirect("dashboard")
    batch = get_object_or_404(PaymentBatch, pk=batch_id, company=company)
    action = request.POST.get("action")
    if batch.state != PaymentBatch.State.SUBMITTED:
        messages.error(request, "Зөвхөн баталгаажуулах хүсэлт илгээсэн шилжүүлгийг шийдвэрлэнэ.")
        return redirect("company_payment_batches")

    with transaction.atomic():
        batch = PaymentBatch.objects.select_for_update().get(pk=batch.pk, company=company)
        if batch.state != PaymentBatch.State.SUBMITTED:
            messages.error(request, "Энэ хүсэлтийг аль хэдийн шийдвэрлэсэн байна.")
            return redirect("company_payment_batches")
        now = timezone.now()
        if action == "confirm":
            payments = list(batch.payments.select_for_update().select_related("package"))
            if not payments or any(
                payment.state != ShipmentPayment.State.PENDING or payment.package.company_id != company.pk
                for payment in payments
            ):
                messages.error(request, "Энэ хүсэлтийн ачааны төлбөр өөрчлөгдсөн байна. Баталгаажуулах боломжгүй.")
                return redirect("company_payment_batches")
            ShipmentPayment.objects.filter(pk__in=[payment.pk for payment in payments]).update(
                state=ShipmentPayment.State.PAID,
                paid_at=now,
            )
            batch.state = PaymentBatch.State.CONFIRMED
            batch.resolution_note = "Банкны шилжүүлэг баталгаажсан."
            action_name = "payment_batch.confirmed"
            success_text = f"{batch.reference} шилжүүлгийг баталгаажууллаа."
        elif action == "reject":
            batch.state = PaymentBatch.State.REJECTED
            batch.resolution_note = request.POST.get("resolution_note", "").strip()[:300] or "Гүйлгээ баталгаажаагүй."
            action_name = "payment_batch.rejected"
            success_text = f"{batch.reference} хүсэлтэд татгалзсан хариу өглөө."
        else:
            messages.error(request, "Үйлдэл буруу байна.")
            return redirect("company_payment_batches")

        batch.resolved_at = now
        batch.save(update_fields=["state", "resolution_note", "resolved_at"])
        Notification.objects.create(
            user=batch.customer.user,
            text=(
                f"{batch.reference} дугаартай {batch.amount} ₮ шилжүүлгийг {company.name} баталгаажууллаа."
                if action == "confirm"
                else f"{batch.reference} дугаартай шилжүүлгийг {company.name} баталгаажуулсангүй: {batch.resolution_note}"
            )[:300],
        )
        AuditLog.objects.create(
            actor=request.user,
            action=action_name,
            object_type="PaymentBatch",
            object_id=str(batch.pk),
            details={"reference": batch.reference, "amount": str(batch.amount)},
        )
    messages.success(request, success_text)
    return redirect("company_payment_batches")
