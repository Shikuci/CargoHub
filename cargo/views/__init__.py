"""Web views grouped by user journey and role."""

from .accounts import EmailLoginView, home, signup, company_signup, verify_email, resend_code, profile
from .admin import (
    admin_activity,
    admin_companies,
    admin_packages,
    admin_package_status,
    admin_payments,
    admin_payment_update,
    admin_tariffs,
    admin_tariff_update,
    admin_user_status,
    admin_users,
    company_approval,
    dashboard_admin,
)
from .company import (dashboard_company, package_create, package_edit, package_status, company_packages,
                      tariff_list, tariff_update, company_customers, payment_update,
                      company_payment_batches, payment_batch_review, company_reports)
from .customer import (dashboard_customer, join_company, payment_batch_start, payment_batch, payment_batch_check,
                       payment_batch_submit, payment_batch_cancel)
from .directory import company_directory, company_public_profile, review_company
from .tracking import tracking
from .messaging import (
    conversations,
    conversation_detail,
    conversation_start,
    chat_widget_list,
    chat_widget_start,
    chat_widget_thread,
    chat_widget_send,
)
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
