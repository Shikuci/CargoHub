"""Web views grouped by user journey and role."""

from .accounts import EmailLoginView, home, signup, company_signup, verify_email, resend_code
from .admin import dashboard_admin, company_approval
from .company import (dashboard_company, package_create, package_edit, package_status, company_packages,
                      tariff_list, tariff_update, company_customers, payment_update)
from .customer import dashboard_customer, join_company
from .tracking import tracking
from .messaging import conversations, conversation_detail, conversation_start
from .notifications import notification_list


def dashboard(request):
    from django.contrib.auth.decorators import login_required
    from django.shortcuts import redirect
    from cargo.models import User

    if not request.user.is_authenticated:
        return redirect("login")
    if request.user.is_superuser or request.user.role == User.Role.ADMIN:
        return dashboard_admin(request)
    if request.user.role == User.Role.COMPANY:
        return dashboard_company(request)
    return dashboard_customer(request)
