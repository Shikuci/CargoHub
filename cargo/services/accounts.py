import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

from cargo.models import EmailVerificationCode


def issue_email_code(user):
    """Issue and email a short-lived, hashed one-time registration code."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    EmailVerificationCode.objects.update_or_create(
        user=user,
        defaults={"code_hash": make_password(code), "expires_at": timezone.now() + timedelta(minutes=10), "attempts": 0},
    )
    send_mail(
        subject="CargoHub имэйл баталгаажуулах код",
        message=f"Таны баталгаажуулах код: {code}\nКод 10 минутын дараа хүчингүй болно.",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
    # In local development, surface the console-backend code in the verification
    # page as well, so signup can be tested without a mail server.
    if settings.DEBUG and settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend":
        return code
    return None


def verify_email_code(user, code):
    try:
        verification = user.email_verification
    except EmailVerificationCode.DoesNotExist:
        return False, "Баталгаажуулах код олдсонгүй. Дахин код авна уу."
    if verification.expires_at <= timezone.now():
        verification.delete()
        return False, "Кодын хугацаа дууссан. Шинэ код авна уу."
    if verification.attempts >= 5:
        verification.delete()
        return False, "Олон удаа буруу оруулсан тул шинэ код авна уу."
    verification.attempts += 1
    verification.save(update_fields=["attempts"])
    if not check_password(code, verification.code_hash):
        return False, "Код буруу байна. Дахин шалгана уу."
    user.is_active = True
    user.email_verified = True
    user.save(update_fields=["is_active", "email_verified"])
    verification.delete()
    return True, "Имэйл баталгаажлаа. Одоо нэвтэрч болно."
