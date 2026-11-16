from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cargo.models import AuditLog, CargoCompany, CargoPackage, Customer, ShipmentPayment, User


def _is_admin(user):
    return user.is_authenticated and (user.is_superuser or user.role == User.Role.ADMIN)


@login_required
def dashboard_admin(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    packages = CargoPackage.objects.select_related("company", "customer__user").order_by("-created_at")
    context = {
        "company_count": CargoCompany.objects.count(),
        "pending_companies": CargoCompany.objects.filter(is_approved=False, is_active=True).order_by("created_at"),
        "active_companies": CargoCompany.objects.filter(is_approved=True, is_active=True).order_by("name"),
        "suspended_companies": CargoCompany.objects.filter(is_active=False).order_by("name"),
        "customer_count": Customer.objects.count(),
        "package_count": packages.count(),
        "unpaid_count": ShipmentPayment.objects.filter(state=ShipmentPayment.State.PENDING).count(),
        "revenue": packages.aggregate(total=Sum("shipping_price"))["total"] or 0,
        "packages": packages[:12],
        "activity": AuditLog.objects.select_related("actor")[:10],
    }
    return render(request, "cargo/dashboard_admin.html", context)


@login_required
@require_POST
def company_approval(request, company_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden("Админы эрх шаардлагатай.")
    company = get_object_or_404(CargoCompany, pk=company_id)
    action = request.POST.get("action")
    if action == "approve":
        if not company.owner.email_verified:
            messages.error(request, "Компани эзэмшигч имэйлээ баталгаажуулсны дараа зөвшөөрнө.")
            return redirect("dashboard")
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
        return redirect("dashboard")
    company.save(update_fields=["is_approved", "is_active"])
    AuditLog.objects.create(actor=request.user, action=f"company.{action}", object_type="CargoCompany", object_id=str(company.pk))
    messages.success(request, message)
    return redirect("dashboard")
