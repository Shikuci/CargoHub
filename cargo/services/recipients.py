from django.core.exceptions import ValidationError

from cargo.models import Customer, normalize_phone


def match_recipient_customer(*, email="", phone=""):
    matches = {}
    normalized_email = (email or "").strip().lower()
    normalized_number = normalize_phone(phone)

    if normalized_email:
        customer = (
            Customer.objects.select_related("user")
            .filter(user__email__iexact=normalized_email)
            .first()
        )
        if customer:
            matches[customer.pk] = customer

    if normalized_number:
        phone_matches = list(
            Customer.objects.select_related("user")
            .filter(normalized_phone=normalized_number)[:2]
        )
        if len(phone_matches) > 1:
            raise ValidationError("Энэ утасны дугаарт олон хэрэглэгч таарч байна. Имэйлээр ялгана уу.")
        if phone_matches:
            matches[phone_matches[0].pk] = phone_matches[0]

    if len(matches) > 1:
        raise ValidationError("Имэйл болон утас өөр өөр хэрэглэгчид таарч байна. Мэдээллээ шалгана уу.")
    return next(iter(matches.values()), None)
