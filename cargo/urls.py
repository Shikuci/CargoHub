from django.urls import path
from django.contrib.auth.views import (
    LogoutView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("accounts/signup/", views.signup, name="signup"),
    path("companies/signup/", views.company_signup, name="company_signup"),
    path("accounts/login/", views.EmailLoginView.as_view(), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("accounts/password-reset/", PasswordResetView.as_view(
        template_name="cargo/password_reset_form.html",
        email_template_name="cargo/password_reset_email.txt",
        subject_template_name="cargo/password_reset_subject.txt",
        success_url="/accounts/password-reset/done/",
    ), name="password_reset"),
    path("accounts/password-reset/done/", PasswordResetDoneView.as_view(template_name="cargo/password_reset_done.html"), name="password_reset_done"),
    path("accounts/reset/<uidb64>/<token>/", PasswordResetConfirmView.as_view(template_name="cargo/password_reset_confirm.html"), name="password_reset_confirm"),
    path("accounts/reset/complete/", PasswordResetCompleteView.as_view(template_name="cargo/password_reset_complete.html"), name="password_reset_complete"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("companies/<int:company_id>/join/", views.join_company, name="join_company"),
    path("tracking/", views.tracking, name="tracking"),
    path("accounts/verify-email/", views.verify_email, name="verify_email"),
    path("accounts/resend-code/", views.resend_code, name="resend_code"),
    path("company/packages/", views.company_packages, name="company_packages"),
    path("packages/add/", views.package_create, name="package_create"),
    path("packages/<int:package_id>/edit/", views.package_edit, name="package_edit"),
    path("packages/<int:package_id>/status/", views.package_status, name="package_status"),
    path("packages/<int:package_id>/payment/", views.payment_update, name="payment_update"),
    path("company/customers/", views.company_customers, name="company_customers"),
    path("tariffs/", views.tariff_list, name="tariffs"),
    path("tariffs/<int:tariff_id>/edit/", views.tariff_update, name="tariff_update"),
    path("messages/", views.conversations, name="conversations"),
    path("messages/new/", views.conversation_start, name="conversation_start"),
    path("messages/<int:conversation_id>/", views.conversation_detail, name="conversation_detail"),
    path("notifications/", views.notification_list, name="notifications"),
    path("control/companies/<int:company_id>/approval/", views.company_approval, name="company_approval"),
]
