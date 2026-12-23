from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cargo.forms import AdminTariffForm, AdminUserCreateForm
from cargo.models import (
    AuditLog,
    CargoCompany,
    CargoPackage,
    Customer,
    Message,
    Notification,
    PaymentBatch,
    ShipmentPayment,
    Tariff,
    User,
)
from cargo.services.packages import change_package_status


def _is_admin(user):
    return user.is_authenticated and (user.is_superuser or user.role == User.Role.ADMIN)


def _deny_non_admin(request):
    return not _is_admin(request.user)


@login_required
def dashboard_admin(request):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    packages = CargoPackage.objects.select_related("company", "customer__user").order_by("-created_at")
    context = {
        "company_count": CargoCompany.objects.count(),
        "pending_companies": CargoCompany.objects.filter(is_approved=False, is_active=True).select_related("owner").order_by("created_at"),
        "active_companies": CargoCompany.objects.filter(is_approved=True, is_active=True).select_related("owner").order_by("name"),
        "suspended_companies": CargoCompany.objects.filter(is_active=False).select_related("owner").order_by("name"),
        "customer_count": Customer.objects.count(),
        "user_count": User.objects.count(),
        "package_count": packages.count(),
        "unpaid_count": ShipmentPayment.objects.filter(state=ShipmentPayment.State.PENDING).count(),
        "revenue": packages.aggregate(total=Sum("shipping_price"))["total"] or 0,
        "packages": packages[:12],
        "activity": AuditLog.objects.select_related("actor")[:10],
    }
    return render(request, "cargo/dashboard_admin.html", context)


@login_required
def admin_companies(request):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    companies = CargoCompany.objects.select_related("owner").order_by("is_approved", "name")
    query = request.GET.get("q", "").strip()
    if query:
        companies = companies.filter(
            Q(name__icontains=query)
            | Q(registration_number__icontains=query)
            | Q(owner__email__icontains=query)
        )
    return render(request, "cargo/admin_companies.html", {
        "companies": companies,
        "query": query,
    })


@login_required
def admin_users(request):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    create_form = AdminUserCreateForm()
    if request.method == "POST":
        if not request.user.is_superuser:
            return HttpResponseForbidden("Шинэ админ үүсгэхэд супер админы эрх шаардлагатай.")
        create_form = AdminUserCreateForm(request.POST)
        if create_form.is_valid():
            user = create_form.save()
            AuditLog.objects.create(
                actor=request.user,
                action="admin.user_created",
                object_type="User",
                object_id=str(user.pk),
            )
            messages.success(request, f"{user.email} админаар бүртгэгдлээ.")
            return redirect("admin_users")

    users = User.objects.order_by("-date_joined")
    query = request.GET.get("q", "").strip()
    role = request.GET.get("role", "").strip()
    if query:
        users = users.filter(
            Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
        )
    if role in User.Role.values:
        users = users.filter(role=role)
    return render(request, "cargo/admin_users.html", {
        "users": users[:200],
        "query": query,
        "selected_role": role,
        "role_choices": User.Role.choices,
        "create_form": create_form,
    })


@login_required
@require_POST
def admin_user_status(request, user_id):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    target = get_object_or_404(User, pk=user_id)
    action = request.POST.get("action")
    if target.pk == request.user.pk or (target.is_superuser and not request.user.is_superuser):
        return HttpResponseForbidden("Энэ хэрэглэгчийн эрхийг өөрчлөх боломжгүй.")
    if action not in {"activate", "deactivate"}:
        messages.error(request, "Хэрэглэгчийн үйлдэл буруу байна.")
        return redirect("admin_users")
    if action == "deactivate" and target.is_superuser:
        active_admins = User.objects.filter(is_superuser=True, is_active=True).count()
        if active_admins <= 1:
            messages.error(request, "Сүүлчийн идэвхтэй супер админыг идэвхгүй болгож болохгүй.")
            return redirect("admin_users")
    target.is_active = action == "activate"
    target.save(update_fields=["is_active"])
    AuditLog.objects.create(
        actor=request.user,
        action=f"user.{action}d",
        object_type="User",
        object_id=str(target.pk),
    )
    messages.success(request, f"{target.email} хэрэглэгчийн төлөв шинэчлэгдлээ.")
    return redirect("admin_users")


@login_required
def admin_packages(request):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    packages = CargoPackage.objects.select_related("company", "customer__user", "tariff").order_by("-created_at")
    query = request.GET.get("q", "").strip()
    if query:
        packages = packages.filter(
            Q(tracking_number__icontains=query)
            | Q(description__icontains=query)
            | Q(recipient_name__icontains=query)
            | Q(recipient_email__icontains=query)
            | Q(recipient_phone__icontains=query)
            | Q(company__name__icontains=query)
        )
    return render(request, "cargo/admin_packages.html", {
        "packages": packages[:200],
        "query": query,
        "status_choices": CargoPackage.Status.choices,
    })


@login_required
@require_POST
def admin_package_status(request, package_id):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    package = get_object_or_404(CargoPackage, pk=package_id)
    status = request.POST.get("status", "")
    if status not in CargoPackage.Status.values:
        messages.error(request, "Ачааны төлөв буруу байна.")
        return redirect("admin_packages")
    change_package_status(
        package=package,
        status=status,
        location=request.POST.get("location", "").strip()[:160],
        note=request.POST.get("note", "").strip()[:300],
        actor=request.user,
    )
    messages.success(request, f"{package.tracking_number} ачааны төлөв шинэчлэгдлээ.")
    return redirect("admin_packages")


@login_required
def admin_tariffs(request):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    form = AdminTariffForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        tariff = form.save()
        AuditLog.objects.create(
            actor=request.user,
            action="admin.tariff_created",
            object_type="Tariff",
            object_id=str(tariff.pk),
        )
        messages.success(request, "Тариф хадгалагдлаа.")
        return redirect("admin_tariffs")
    tariffs = Tariff.objects.select_related("company").order_by("company__name", "name")
    return render(request, "cargo/admin_tariffs.html", {"form": form, "tariffs": tariffs})


@login_required
def admin_tariff_update(request, tariff_id):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    tariff = get_object_or_404(Tariff, pk=tariff_id)
    form = AdminTariffForm(request.POST or None, instance=tariff)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditLog.objects.create(
            actor=request.user,
            action="admin.tariff_updated",
            object_type="Tariff",
            object_id=str(tariff.pk),
        )
        messages.success(request, "Тариф шинэчлэгдлээ.")
        return redirect("admin_tariffs")
    return render(request, "cargo/form_page.html", {
        "form": form,
        "title": "Админ · тариф засах",
        "submit_label": "Өөрчлөлт хадгалах",
        "base_template": "cargo/admin_layout.html",
    })


@login_required
def admin_payments(request):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    payments = ShipmentPayment.objects.select_related(
        "package__company",
        "package__customer__user",
    ).order_by("-created_at")
    query = request.GET.get("q", "").strip()
    if query:
        payments = payments.filter(
            Q(package__tracking_number__icontains=query)
            | Q(package__company__name__icontains=query)
            | Q(package__recipient_name__icontains=query)
        )
    return render(request, "cargo/admin_payments.html", {
        "payments": payments[:200],
        "query": query,
        "state_choices": ShipmentPayment.State.choices,
    })


@login_required
@require_POST
def admin_payment_update(request, payment_id):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    payment = get_object_or_404(ShipmentPayment, pk=payment_id)
    if payment.transfer_batches.filter(state__in=PaymentBatch.ACTIVE_STATES).exists():
        messages.error(request, "Энэ төлбөр шилжүүлгийн хүсэлтэд холбогдсон тул хүсэлт шийдвэрлэгдэх хүртэл төлөвийг өөрчлөх боломжгүй.")
        return redirect("admin_payments")
    state = request.POST.get("state", "")
    if state not in ShipmentPayment.State.values:
        messages.error(request, "Төлбөрийн төлөв буруу байна.")
        return redirect("admin_payments")
    payment.state = state
    payment.save(update_fields=["state"])
    AuditLog.objects.create(
        actor=request.user,
        action="admin.payment_updated",
        object_type="ShipmentPayment",
        object_id=str(payment.pk),
        details={"state": state},
    )
    messages.success(request, "Төлбөрийн төлөв хадгалагдлаа.")
    return redirect("admin_payments")


@login_required
def admin_activity(request):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    return render(request, "cargo/admin_activity.html", {
        "activity": AuditLog.objects.select_related("actor").order_by("-created_at")[:300],
        "message_count": Message.objects.count(),
        "notification_count": Notification.objects.count(),
    })


@login_required
@require_POST
def company_approval(request, company_id):
    if _deny_non_admin(request):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    company = get_object_or_404(CargoCompany, pk=company_id)
    return_to = request.POST.get("return_to")
    redirect_name = return_to if return_to in {"dashboard", "admin_companies"} else "dashboard"
    action = request.POST.get("action")
    if action == "approve":
        if not company.owner.email_verified:
            messages.error(request, "Компани эзэмшигч имэйлээ баталгаажуулсны дараа зөвшөөрнө.")
            return redirect(redirect_name)
        company.is_approved = True
        company.is_active = True
        message = f"{company.name} компанийг зөвшөөрлөө."
    elif action == "suspend":
        company.is_active = False
        message = f"{company.name} компанийг түр зогсоолоо."
    elif action == "restore":
        company.is_active = True
        message = f"{company.name} компанийг дахин идэвхжүүллээ."
    else:
        messages.error(request, "Үйлдэл тодорхойгүй байна.")
        return redirect(redirect_name)
    company.save(update_fields=["is_approved", "is_active"])
    AuditLog.objects.create(
        actor=request.user,
        action=f"company.{action}",
        object_type="CargoCompany",
        object_id=str(company.pk),
    )
    messages.success(request, message)
    return redirect(redirect_name)
