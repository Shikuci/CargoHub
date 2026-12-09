from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cargo.models import CargoCompany, Customer, ShipmentPayment, User


@login_required
def dashboard_customer(request):
    if request.user.role != User.Role.CUSTOMER:
        return redirect("dashboard")
    customer = get_object_or_404(Customer.objects.prefetch_related("companies"), user=request.user)
    packages = customer.packages.select_related("company", "tariff").prefetch_related("history")
    context = {
        "customer": customer,
        "packages": packages,
        "total_packages": packages.count(),
        "unpaid_count": ShipmentPayment.objects.filter(package__customer=customer, state=ShipmentPayment.State.PENDING).count(),
        "available_companies": CargoCompany.objects.filter(is_active=True, is_approved=True)
            .annotate(average_rating=Avg("reviews__rating"), review_count=Count("reviews"))
            .exclude(customers=customer)
            .order_by("-review_count", "-average_rating", "name"),
    }
    return render(request, "cargo/dashboard_customer.html", context)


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
