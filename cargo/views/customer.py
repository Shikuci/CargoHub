from decimal import Decimal
from django.conf import settings
from django.http import JsonResponse

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Avg, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from cargo.models import AuditLog, CargoCompany, Customer, Notification, PaymentBatch, ShipmentPayment, User
from cargo.services.bank3 import Bank3Error, create_qr, is_qr_paid


@login_required
def dashboard_customer(request):
    if request.user.role != User.Role.CUSTOMER:
        return redirect("dashboard")
    customer = get_object_or_404(Customer.objects.prefetch_related("companies"), user=request.user)
    packages = customer.packages.select_related("company", "tariff", "payment").prefetch_related("history")
    payment_groups = {}
    unpaid_payments = (
        ShipmentPayment.objects.filter(package__customer=customer, state=ShipmentPayment.State.PENDING)
        .select_related("package__company")
        .prefetch_related("transfer_batches")
        .order_by("package__company__name", "package__created_at")
    )
    for payment in unpaid_payments:
        active_batch = next(
            (batch for batch in payment.transfer_batches.all() if batch.state in PaymentBatch.ACTIVE_STATES),
            None,
        )
        company = payment.package.company
        group = payment_groups.setdefault(company.pk, {"company": company, "items": [], "total": Decimal("0")})
        group["items"].append({"payment": payment, "active_batch": active_batch})
        if active_batch is None:
            group["total"] += payment.amount
    context = {
        "customer": customer,
        "packages": packages,
        "total_packages": packages.count(),
        "unpaid_count": unpaid_payments.count(),
        "payment_groups": list(payment_groups.values()),
        "bank3_configured": bool(settings.BANK3_EMAIL and settings.BANK3_PASSWORD and settings.BANK3_ACCOUNT_ID),
        "available_companies": CargoCompany.objects.filter(is_active=True, is_approved=True)
            .annotate(average_rating=Avg("reviews__rating"), review_count=Count("reviews"))
            .exclude(customers=customer)
            .order_by("-review_count", "-average_rating", "name"),
    }
    return render(request, "cargo/dashboard_customer.html", context)


@login_required
@require_POST
def payment_batch_start(request):
    if request.user.role != User.Role.CUSTOMER:
        return redirect("dashboard")
    customer = get_object_or_404(Customer, user=request.user)
    raw_ids = request.POST.getlist("payment_ids")
    try:
        payment_ids = list(dict.fromkeys(int(value) for value in raw_ids))
    except (TypeError, ValueError):
        payment_ids = []
    if not payment_ids:
        messages.error(request, "Төлөх ачаануудаа сонгоно уу.")
        return redirect("dashboard")

    with transaction.atomic():
        payments = list(
            ShipmentPayment.objects.select_for_update()
            .filter(pk__in=payment_ids, package__customer=customer)
            .select_related("package__company")
            .order_by("pk")
        )
        if len(payments) != len(payment_ids) or any(payment.state != ShipmentPayment.State.PENDING for payment in payments):
            messages.error(request, "Сонгосон ачааны төлбөр олдсонгүй эсвэл төлөгдсөн байна. Жагсаалтаа шинэчилнэ үү.")
            return redirect("dashboard")
        company_ids = {payment.package.company_id for payment in payments}
        if len(company_ids) != 1:
            messages.error(request, "Нэг удаагийн шилжүүлэгт нэг компанийн ачааг сонгоно уу.")
            return redirect("dashboard")
        company = payments[0].package.company
        if not company.is_active or not company.is_approved:
            messages.error(request, "Энэ компанид одоогоор төлбөрийн хүсэлт илгээх боломжгүй.")
            return redirect("dashboard")
        if PaymentBatch.objects.filter(payments__in=payments, state__in=PaymentBatch.ACTIVE_STATES).exists():
            messages.error(request, "Сонгосон ачааны төлбөр баталгаажуулах явцад байна.")
            return redirect("dashboard")

        amount = sum((payment.amount for payment in payments), Decimal("0"))
        batch = PaymentBatch.objects.create(
            customer=customer,
            company=company,
            amount=amount,
            bank_name=company.bank_name,
            bank_account_name=company.bank_account_name,
            bank_account_number=company.bank_account_number,
        )
        batch.payments.set(payments)
        AuditLog.objects.create(
            actor=request.user,
            action="payment_batch.created",
            object_type="PaymentBatch",
            object_id=str(batch.pk),
            details={"reference": batch.reference, "payment_count": len(payments), "amount": str(amount)},
        )
    try:
        qr = create_qr(batch)
    except Bank3Error as exc:
        batch.state = PaymentBatch.State.CANCELLED
        batch.resolution_note = str(exc)
        batch.resolved_at = timezone.now()
        batch.save(update_fields=["state", "resolution_note", "resolved_at"])
        messages.error(request, str(exc))
        return redirect("dashboard")
    batch.qr_token = qr["qr_token"]
    batch.qr_image = qr["qr_image"]
    batch.qr_text = qr.get("qrtext", "")
    batch.save(update_fields=["qr_token", "qr_image", "qr_text"])
    return redirect("payment_batch", batch_id=batch.pk)


@login_required
def payment_batch(request, batch_id):
    if request.user.role != User.Role.CUSTOMER:
        return redirect("dashboard")
    batch = get_object_or_404(
        PaymentBatch.objects.select_related("company", "customer__user").prefetch_related("payments__package"),
        pk=batch_id,
        customer__user=request.user,
    )
    return render(request, "cargo/payment_batch.html", {
        "batch": batch,
        "payments": batch.payments.all(),
        "bank3_configured": bool(settings.BANK3_EMAIL and settings.BANK3_PASSWORD and settings.BANK3_ACCOUNT_ID),
    })


@login_required
@require_POST
def payment_batch_check(request, batch_id):
    if request.user.role != User.Role.CUSTOMER:
        return JsonResponse({"error": "forbidden"}, status=403)
    batch = get_object_or_404(PaymentBatch, pk=batch_id, customer__user=request.user)
    if batch.state == PaymentBatch.State.CONFIRMED:
        return JsonResponse({"paid": True})
    if batch.state != PaymentBatch.State.AWAITING_TRANSFER or not batch.qr_token:
        return JsonResponse({"paid": False, "finished": True})
    try:
        paid = is_qr_paid(batch)
    except Bank3Error:
        return JsonResponse({"paid": False, "retry": True}, status=503)
    if paid:
        with transaction.atomic():
            batch = PaymentBatch.objects.select_for_update().get(pk=batch.pk)
            if batch.state == PaymentBatch.State.AWAITING_TRANSFER:
                now = timezone.now()
                payments = list(batch.payments.select_for_update())
                ShipmentPayment.objects.filter(pk__in=[p.pk for p in payments]).update(
                    state=ShipmentPayment.State.PAID, paid_at=now,
                )
                batch.state = PaymentBatch.State.CONFIRMED
                batch.resolved_at = now
                batch.resolution_note = "Bank3 QR төлбөр автоматаар баталгаажсан."
                batch.save(update_fields=["state", "resolved_at", "resolution_note"])
                Notification.objects.create(
                    user=batch.customer.user,
                    text=f"{batch.reference} дугаартай {batch.amount} ₮ төлбөр Bank3-аар амжилттай төлөгдлөө.",
                )
                AuditLog.objects.create(
                    actor=request.user, action="payment_batch.bank3_paid", object_type="PaymentBatch",
                    object_id=str(batch.pk), details={"reference": batch.reference, "amount": str(batch.amount)},
                )
    return JsonResponse({"paid": bool(paid)})


@login_required
@require_POST
def payment_batch_submit(request, batch_id):
    if request.user.role != User.Role.CUSTOMER:
        return redirect("dashboard")
    with transaction.atomic():
        batch = get_object_or_404(PaymentBatch.objects.select_for_update(), pk=batch_id, customer__user=request.user)
        if batch.qr_token:
            messages.info(request, "QR төлбөрийн төлөв банкнаас автоматаар баталгаажна.")
            return redirect("payment_batch", batch_id=batch.pk)
        if batch.state != PaymentBatch.State.AWAITING_TRANSFER:
            messages.error(request, "Энэ шилжүүлгийн хүсэлт илгээх боломжгүй төлөвт байна.")
            return redirect("payment_batch", batch_id=batch.pk)
        batch.state = PaymentBatch.State.SUBMITTED
        batch.submitted_at = timezone.now()
        batch.transfer_reference = request.POST.get("transfer_reference", "").strip()[:120]
        batch.save(update_fields=["state", "submitted_at", "transfer_reference"])
        Notification.objects.create(
            user=batch.company.owner,
            text=f"{batch.reference} дугаартай банкны шилжүүлгийн {batch.amount} ₮ хүсэлт баталгаажуулахыг хүлээж байна.",
        )
        AuditLog.objects.create(
            actor=request.user,
            action="payment_batch.submitted",
            object_type="PaymentBatch",
            object_id=str(batch.pk),
            details={"reference": batch.reference},
        )
    messages.success(request, "Шилжүүлгийн мэдээллийг компанид илгээлээ. Баталгаажуулсны дараа төлбөр төлөгдсөн болно.")
    return redirect("payment_batch", batch_id=batch.pk)


@login_required
@require_POST
def payment_batch_cancel(request, batch_id):
    if request.user.role != User.Role.CUSTOMER:
        return redirect("dashboard")
    with transaction.atomic():
        batch = get_object_or_404(
            PaymentBatch.objects.select_for_update(), pk=batch_id, customer__user=request.user,
        )
        if batch.state == PaymentBatch.State.AWAITING_TRANSFER:
            batch.state = PaymentBatch.State.CANCELLED
            batch.resolved_at = timezone.now()
            batch.save(update_fields=["state", "resolved_at"])
            messages.success(request, "Payment request cancelled. You can select shipments again.")
        else:
            messages.error(request, "This payment request cannot be cancelled in its current state.")
    return redirect("dashboard")


@login_required
@require_POST
def join_company(request, company_id):
    if request.user.role != User.Role.CUSTOMER:
        messages.error(request, "Зөвхөн хэрэглэгч карго компанид холбогдоно.")
        return redirect("dashboard")
    company = get_object_or_404(CargoCompany, pk=company_id, is_active=True, is_approved=True)
    customer = get_object_or_404(Customer, user=request.user)
    customer.companies.add(company)
    messages.success(request, f"{company.name} үйлчилгээ таны жагсаалтад нэмэгдлээ.")
    return redirect("dashboard")
