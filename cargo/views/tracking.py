from django.shortcuts import render

from cargo.models import CargoPackage, User


def tracking(request):
    number = request.GET.get("tracking_number", "").strip().upper()
    package = None
    if number:
        packages = CargoPackage.objects.select_related("company", "customer__user", "tariff").prefetch_related("history")
        package = packages.filter(tracking_number=number).first()
        if package and request.user.is_authenticated:
            if request.user.role == User.Role.CUSTOMER and (
                package.customer_id is None or package.customer.user_id != request.user.pk
            ):
                package = None
            elif request.user.role == User.Role.COMPANY and package.company.owner_id != request.user.pk:
                package = None
    return render(request, "cargo/tracking.html", {"number": number, "package": package, "not_found": bool(number and package is None)})
