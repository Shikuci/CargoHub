import re
from contextlib import redirect_stdout
from decimal import Decimal
from io import StringIO

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    CargoCompany,
    CargoPackage,
    CompanyCustomer,
    Customer,
    Notification,
    ShipmentPayment,
    Tariff,
    User,
)


class CargoWorkflowTests(TestCase):
    def setUp(self):
        self.customer_user = User.objects.create_user("customer@example.com", "Safe-pass-123!")
        self.customer = Customer.objects.create(user=self.customer_user)
        self.company_user = User.objects.create_user(
            "owner@example.com", "Safe-pass-123!", role=User.Role.COMPANY
        )
        self.company = CargoCompany.objects.create(
            owner=self.company_user,
            name="Номин Карго",
            registration_number="C-001",
            phone="99000000",
            is_approved=True,
        )
        CompanyCustomer.objects.create(company=self.company, customer=self.customer)
        self.tariff = Tariff.objects.create(
            company=self.company, name="Агаар", method="Агаарын", price_per_kg=Decimal("15000")
        )

    def make_package(self, *, company=None, customer=None, tariff=None):
        return CargoPackage.objects.create(
            company=company or self.company,
            customer=customer or self.customer,
            tariff=tariff or self.tariff,
            description="Ном",
            weight_kg=Decimal("2.00"),
        )

    def test_tariff_update_does_not_change_old_shipment_price(self):
        package = self.make_package()
        self.tariff.price_per_kg = Decimal("20000")
        self.tariff.save()
        package.refresh_from_db()
        self.assertEqual(package.shipping_price, Decimal("30000.00"))
        self.assertEqual(package.tariff_price_snapshot, Decimal("15000.00"))

    def test_initial_status_has_a_timeline_event(self):
        package = self.make_package()
        self.assertEqual(package.history.count(), 1)
        self.assertEqual(package.history.first().status, CargoPackage.Status.REGISTERED)

    def test_customer_cannot_view_another_customers_tracking_result(self):
        package = self.make_package()
        stranger = Customer.objects.create(
            user=User.objects.create_user("stranger@example.com", "Safe-pass-123!")
        )
        self.client.force_login(stranger.user)
        response = self.client.get(reverse("tracking"), {"tracking_number": package.tracking_number})
        self.assertIsNone(response.context["package"])

    def test_guest_home_is_public_and_logged_in_customer_uses_customer_dashboard(self):
        guest_response = self.client.get(reverse("home"))
        self.assertEqual(guest_response.status_code, 200)
        self.assertTemplateUsed(guest_response, "cargo/home.html")
        self.client.force_login(self.customer_user)
        home_response = self.client.get(reverse("home"))
        self.assertRedirects(home_response, reverse("dashboard"))
        dashboard_response = self.client.get(reverse("dashboard"))
        self.assertTemplateUsed(dashboard_response, "cargo/dashboard_customer.html")

    def test_customer_dashboard_combines_packages_from_multiple_companies(self):
        first = self.make_package()
        other_user = User.objects.create_user("second-owner@example.com", "Safe-pass-123!", role=User.Role.COMPANY)
        other_company = CargoCompany.objects.create(
            owner=other_user, name="Хөх Тэнгэр Карго", registration_number="C-004", phone="99004444", is_approved=True
        )
        other_tariff = Tariff.objects.create(company=other_company, name="Газрын", price_per_kg=Decimal("8000"))
        self.customer.companies.add(other_company)
        second = self.make_package(company=other_company, tariff=other_tariff)
        self.client.force_login(self.customer_user)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, first.tracking_number)
        self.assertContains(response, second.tracking_number)
        self.assertContains(response, other_company.name)

    def test_customer_and_company_can_exchange_messages(self):
        self.client.force_login(self.customer_user)
        response = self.client.post(reverse("conversation_start"), {
            "company": self.company.pk, "package": "", "body": "Ачааны талаар асуух зүйл байна.",
        })
        conversation = self.company.conversations.get(customer=self.customer)
        self.assertRedirects(response, reverse("conversation_detail", args=[conversation.pk]))
        self.client.force_login(self.company_user)
        response = self.client.post(reverse("conversation_detail", args=[conversation.pk]), {"body": "Танд тусалъя."})
        self.assertRedirects(response, reverse("conversation_detail", args=[conversation.pk]))
        self.client.force_login(self.customer_user)
        response = self.client.get(reverse("conversation_detail", args=[conversation.pk]))
        self.assertContains(response, "Танд тусалъя.")

    def test_admin_gets_admin_dashboard(self):
        admin = User.objects.create_superuser("admin@example.com", "Safe-pass-123!")
        self.client.force_login(admin)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "cargo/dashboard_admin.html")

    def test_company_dashboard_only_shows_its_own_packages(self):
        self.make_package()
        other_user = User.objects.create_user("other@example.com", "Safe-pass-123!", role=User.Role.COMPANY)
        other_company = CargoCompany.objects.create(
            owner=other_user, name="Өөр Карго", registration_number="C-002", phone="99112233", is_approved=True
        )
        other_tariff = Tariff.objects.create(company=other_company, name="Газрын", price_per_kg=Decimal("8000"))
        other_company.customers.add(self.customer)
        other_package = self.make_package(company=other_company, tariff=other_tariff)
        self.client.force_login(self.company_user)
        response = self.client.get(reverse("company_packages"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.company.name)
        self.assertNotContains(response, other_package.tracking_number)
        response = self.client.post(
            reverse("package_status", args=[other_package.pk]),
            {"status": CargoPackage.Status.DELIVERED},
        )
        self.assertEqual(response.status_code, 404)

    def test_admin_can_approve_company_from_dashboard_action(self):
        admin = User.objects.create_superuser("admin@example.com", "Safe-pass-123!")
        waiting_user = User.objects.create_user("waiting@example.com", "Safe-pass-123!", role=User.Role.COMPANY, email_verified=True)
        waiting = CargoCompany.objects.create(
            owner=waiting_user, name="Шинэ Карго", registration_number="C-003", phone="99009900"
        )
        self.client.force_login(admin)
        response = self.client.post(reverse("company_approval", args=[waiting.pk]), {"action": "approve"})
        self.assertRedirects(response, reverse("dashboard"))
        waiting.refresh_from_db()
        self.assertTrue(waiting.is_approved)
        self.assertTrue(waiting.is_active)

    def test_signup_requires_email_code_before_login(self):
        response = self.client.post(reverse("signup"), {
            "first_name": "Тест", "last_name": "Хэрэглэгч", "email": "new@example.com",
            "phone": "99119911", "password1": "GoodPass-938!", "password2": "GoodPass-938!",
            f"company_{self.company.pk}": "on",
        })
        self.assertRedirects(response, reverse("verify_email"))
        user = User.objects.get(email="new@example.com")
        self.assertTrue(user.customer_profile.companies.filter(pk=self.company.pk).exists())
        self.assertFalse(user.is_active)
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(self.client.login(username="new@example.com", password="GoodPass-938!"))
        code = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)
        response = self.client.post(reverse("verify_email"), {"email": user.email, "code": code})
        self.assertRedirects(response, reverse("login"))
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertTrue(user.email_verified)
        self.assertTrue(self.client.login(username="new@example.com", password="GoodPass-938!"))

    def test_company_registration_verifies_email_but_waits_for_admin_approval(self):
        response = self.client.post(reverse("company_signup"), {
            "first_name": "Карго", "last_name": "Эзэн", "email": "cargo-new@example.com",
            "phone": "99118822", "address": "Улаанбаатар", "company_name": "Шинэ Карго",
            "registration_number": "REG-100", "password1": "GoodPass-938!", "password2": "GoodPass-938!",
        })
        self.assertRedirects(response, reverse("verify_email"))
        user = User.objects.get(email="cargo-new@example.com")
        company = CargoCompany.objects.get(owner=user)
        self.assertFalse(company.is_approved)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        self.client.post(reverse("verify_email"), {"email": user.email, "code": code})
        user.refresh_from_db()
        company.refresh_from_db()
        self.assertTrue(user.email_verified)
        self.assertTrue(user.is_active)
        self.assertFalse(company.is_approved)

    def test_customer_can_update_own_profile(self):
        self.client.force_login(self.customer_user)
        response = self.client.post(reverse("profile"), {
            "first_name": "Шинэ",
            "last_name": "Нэр",
            "phone": "+976 9911-2233",
        })
        self.assertRedirects(response, reverse("profile"))
        self.customer_user.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual(self.customer_user.first_name, "Шинэ")
        self.assertEqual(self.customer.phone, "+976 9911-2233")
        self.assertEqual(self.customer.normalized_phone, "97699112233")

    def test_company_can_register_an_external_recipient_without_account(self):
        self.client.force_login(self.company_user)
        response = self.client.post(reverse("package_create"), {
            "recipient_name": "External recipient",
            "recipient_email": "",
            "recipient_phone": "88112233",
            "tariff": self.tariff.pk,
            "description": "External order",
            "quantity": 1,
            "weight_kg": "2.00",
            "dimensions": "",
            "estimated_delivery": "",
        })
        self.assertRedirects(response, reverse("company_packages"))
        package = CargoPackage.objects.get(description="External order")
        self.assertIsNone(package.customer)
        self.assertEqual(package.recipient_name, "External recipient")
        self.assertTrue(ShipmentPayment.objects.filter(package=package).exists())
        self.assertEqual(Notification.objects.count(), 0)

    def test_company_package_form_links_a_recipient_by_email(self):
        self.client.force_login(self.company_user)
        response = self.client.post(reverse("package_create"), {
            "recipient_name": "Existing customer",
            "recipient_email": self.customer_user.email,
            "recipient_phone": "",
            "tariff": self.tariff.pk,
            "description": "Matched order",
            "quantity": 1,
            "weight_kg": "1.00",
            "dimensions": "",
            "estimated_delivery": "",
        })
        self.assertRedirects(response, reverse("company_packages"))
        package = CargoPackage.objects.get(description="Matched order")
        self.assertEqual(package.customer, self.customer)
        self.assertEqual(Notification.objects.filter(user=self.customer_user).count(), 1)

    def test_custom_admin_pages_render_and_are_not_open_to_customers(self):
        admin = User.objects.create_superuser("admin@example.com", "Safe-pass-123!")
        self.client.force_login(admin)
        pages = (
            "admin_companies",
            "admin_users",
            "admin_packages",
            "admin_tariffs",
            "admin_payments",
            "admin_activity",
        )
        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(reverse(page))
                self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("admin_tariff_update", args=[self.tariff.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "cargo/admin_layout.html")
        self.client.force_login(self.customer_user)
        self.assertEqual(self.client.get(reverse("admin_companies")).status_code, 403)

    @override_settings(DEBUG=True, EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend")
    def test_local_console_mode_shows_signup_code_on_verification_page(self):
        with redirect_stdout(StringIO()):
            response = self.client.post(reverse("signup"), {
                "first_name": "Локал", "email": "local@example.com",
                "password1": "GoodPass-938!", "password2": "GoodPass-938!",
            })
        self.assertRedirects(response, reverse("verify_email"))
        response = self.client.get(reverse("verify_email"))
        self.assertRegex(response.context["dev_verification_code"], r"^\d{6}$")
