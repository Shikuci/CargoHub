"""Server-side Bank3 QR integration."""
import hashlib
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache


API_ROOT = "https://tusul-bank.onrender.com/api"


class Bank3Error(Exception):
    pass


def _post(path, payload, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        f"{API_ROOT}/{path}/",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 401:
            if token:
                cache.delete("bank3_session_token")
            phase = {
                "login": "нэвтрэх",
                "account": "дансны эрх авах",
                "qr": "QR",
            }.get(path, path)
            raise Bank3Error(
                f"Bank3-ийн {phase} хүсэлт 401 буцаалаа. "
                "Энэ нь нэвтрэх мэдээлэл буруу гэдгийг дангаараа батлахгүй."
            ) from exc
        raise Bank3Error(f"Bank3 хүсэлт амжилтгүй боллоо (HTTP {exc.code}).") from exc
    except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        raise Bank3Error("Bank3 үйлчилгээтэй холбогдож чадсангүй. Дахин оролдоно уу.") from exc
    if not isinstance(result, dict) or result.get("resultCode") != 200:
        raise Bank3Error("Bank3 хүсэлтийг амжилттай боловсруулсангүй.")
    return result.get("data") or []


def _session_token():
    if not all((settings.BANK3_EMAIL, settings.BANK3_PASSWORD, settings.BANK3_ACCOUNT_ID)):
        raise Bank3Error("Bank3 төлбөрийн тохиргоо хийгдээгүй байна.")
    cached = cache.get("bank3_session_token")
    if cached:
        return cached
    rows = _post("login", {
        "action": "login",
        "email": settings.BANK3_EMAIL,
        "passwordhash": hashlib.sha256(settings.BANK3_PASSWORD.encode("utf-8")).hexdigest(),
    })
    token = rows[0].get("session_token") if rows else None
    if not token:
        raise Bank3Error("Bank3 нэвтрэлт амжилтгүй боллоо.")
    cache.set("bank3_session_token", token, timeout=240)
    return token


def _account_token(session_token):
    rows = _post("account", {
        "action": "getAccountNumber",
        "account_id": int(settings.BANK3_ACCOUNT_ID),
    }, session_token)
    token = rows[0].get("account_token") if rows else None
    if not token:
        raise Bank3Error("Bank3 дансны мэдээлэл олдсонгүй.")
    return token


def create_qr(batch):
    session = _session_token()
    rows = _post("qr", {
        "action": "createQR",
        "account_id": int(settings.BANK3_ACCOUNT_ID),
        "account_token": _account_token(session),
        "amount": f"{batch.amount:.2f}",
        "description": f"CargoHub {batch.reference}",
    }, session)
    if not rows or not rows[0].get("qr_token") or not rows[0].get("qr_image"):
        raise Bank3Error("Bank3 QR мэдээлэл буцаасангүй.")
    return rows[0]


def is_qr_paid(batch):
    rows = _post("qr", {
        "action": "getQRDetails",
        "account_id": int(settings.BANK3_ACCOUNT_ID),
        "qr_token": batch.qr_token,
    }, _session_token())
    return bool(rows and rows[0].get("is_paid"))
