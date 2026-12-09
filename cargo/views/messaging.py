from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from cargo.forms import ConversationStartForm, MessageForm
from cargo.models import CargoCompany, CargoPackage, Conversation, Customer, Message, Notification, User


@login_required
def conversations(request):
    if request.user.role == User.Role.CUSTOMER:
        owner = get_object_or_404(Customer, user=request.user)
        qs = Conversation.objects.filter(customer=owner)
    elif request.user.role == User.Role.COMPANY:
        owner = get_object_or_404(CargoCompany, owner=request.user)
        if not owner.is_active or not owner.is_approved:
            messages.error(request, "Компани идэвхжсэний дараа харилцагчтай холбогдоно.")
            return redirect("dashboard")
        qs = Conversation.objects.filter(company=owner)
    else:
        return HttpResponseForbidden("Энэ хэсэг хэрэглэгч болон карго компанид зориулагдсан.")
    qs = qs.select_related("company", "customer__user", "package").prefetch_related("messages")
    return render(request, "cargo/conversations.html", {"conversations": qs, "is_customer": request.user.role == User.Role.CUSTOMER})


@login_required
def conversation_start(request):
    if request.user.role != User.Role.CUSTOMER:
        return HttpResponseForbidden("Зөвхөн хэрэглэгч шинэ харилцан яриа эхлүүлнэ.")
    customer = get_object_or_404(Customer, user=request.user)
    form = ConversationStartForm(request.POST or None, customer=customer)
    if request.method == "POST" and form.is_valid():
        company = form.cleaned_data["company"]
        package = form.cleaned_data["package"]
        if package and (package.customer_id != customer.pk or package.company_id != company.pk):
            form.add_error("package", "Сонгосон ачаа энэ хэрэглэгч болон компанид хамаарахгүй.")
        else:
            with transaction.atomic():
                conversation, _ = Conversation.objects.get_or_create(
                    company=company, customer=customer, package=package
                )
                Message.objects.create(conversation=conversation, sender=request.user, body=form.cleaned_data["body"])
            Notification.objects.create(user=company.owner, text=f"{customer} шинэ зурвас илгээлээ.")
            messages.success(request, "Зурвас карго компанид илгээгдлээ.")
            return redirect("conversation_detail", conversation_id=conversation.pk)
    return render(request, "cargo/form_page.html", {"form": form, "title": "Карго компанид зурвас илгээх", "submit_label": "Илгээх"})


def _visible_conversation(request, conversation_id):
    base = Conversation.objects.select_related("company", "customer__user", "package")
    if request.user.role == User.Role.CUSTOMER:
        return get_object_or_404(base, pk=conversation_id, customer__user=request.user)
    if request.user.role == User.Role.COMPANY:
        return get_object_or_404(base, pk=conversation_id, company__owner=request.user)
    return None


@login_required
def conversation_detail(request, conversation_id):
    conversation = _visible_conversation(request, conversation_id)
    if conversation is None:
        return HttpResponseForbidden("Энэ харилцан ярианд хандах эрхгүй.")
    incoming = conversation.messages.exclude(sender=request.user).filter(read_at__isnull=True)
    incoming.update(read_at=timezone.now())
    form = MessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        Message.objects.create(conversation=conversation, sender=request.user, body=form.cleaned_data["body"])
        other_user = conversation.company.owner if request.user.role == User.Role.CUSTOMER else conversation.customer.user
        Notification.objects.create(user=other_user, text=f"{request.user.email} шинэ зурвас илгээлээ.")
        return redirect("conversation_detail", conversation_id=conversation.pk)
    return render(request, "cargo/conversation_detail.html", {"conversation": conversation, "form": form})


def _image_url(image_field):
    if not image_field:
        return ""
    try:
        return image_field.url
    except ValueError:
        return ""


def _widget_conversation_data(conversation, user):
    messages_for_chat = list(conversation.messages.all())
    last_message = messages_for_chat[-1] if messages_for_chat else None
    unread_count = sum(
        1 for item in messages_for_chat
        if item.sender_id != user.pk and item.read_at is None
    )
    if user.role == User.Role.CUSTOMER:
        title = conversation.company.name
        avatar = _image_url(conversation.company.profile_image)
        initial = title[:1].upper()
    else:
        title = conversation.customer.user.get_full_name() or conversation.customer.user.email
        avatar = _image_url(conversation.customer.profile_image)
        initial = title[:1].upper()
    subtitle = f"Ачаа · {conversation.package.tracking_number}" if conversation.package else "Ерөнхий чат"
    return {
        "id": conversation.pk,
        "title": title,
        "subtitle": subtitle,
        "avatar": avatar,
        "initial": initial,
        "preview": last_message.body if last_message else "Чатаа эхлүүлээрэй",
        "updated": last_message.created_at.isoformat() if last_message else conversation.created_at.isoformat(),
        "unread": unread_count,
    }


@login_required
@require_GET
def chat_widget_list(request):
    if request.user.role == User.Role.CUSTOMER:
        customer = get_object_or_404(Customer, user=request.user)
        conversations_qs = Conversation.objects.filter(customer=customer)
        companies = customer.companies.filter(is_active=True, is_approved=True).order_by("name")
        can_start = True
        company_choices = [{
            "id": company.pk,
            "name": company.name,
            "image": _image_url(company.profile_image),
        } for company in companies]
    elif request.user.role == User.Role.COMPANY:
        company = get_object_or_404(CargoCompany, owner=request.user)
        if not company.is_active or not company.is_approved:
            return JsonResponse({"error": "Компани идэвхжсэний дараа мессеж ашиглана."}, status=403)
        conversations_qs = Conversation.objects.filter(company=company)
        can_start = False
        company_choices = []
    else:
        return JsonResponse({"error": "Мессеж зөвхөн хэрэглэгч болон карго компанид зориулагдсан."}, status=403)

    conversations = conversations_qs.select_related(
        "company", "customer__user", "package"
    ).prefetch_related("messages")
    rows = [_widget_conversation_data(conversation, request.user) for conversation in conversations]
    rows.sort(key=lambda row: row["updated"], reverse=True)
    return JsonResponse({
        "conversations": rows,
        "companies": company_choices,
        "can_start": can_start,
        "unread_count": sum(row["unread"] for row in rows),
    })


@login_required
@require_POST
def chat_widget_start(request):
    if request.user.role != User.Role.CUSTOMER:
        return JsonResponse({"error": "Зөвхөн хэрэглэгч компани руу шинэ чат эхлүүлнэ."}, status=403)
    try:
        company_id = int(request.POST.get("company_id", ""))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Карго компаниа сонгоно уу."}, status=400)
    customer = get_object_or_404(Customer, user=request.user)
    company = get_object_or_404(
        CargoCompany,
        pk=company_id,
        customers=customer,
        is_active=True,
        is_approved=True,
    )
    conversation, created = Conversation.objects.get_or_create(
        company=company,
        customer=customer,
        package=None,
    )
    conversation = Conversation.objects.select_related(
        "company", "customer__user", "package"
    ).prefetch_related("messages").get(pk=conversation.pk)
    return JsonResponse({
        "conversation": _widget_conversation_data(conversation, request.user),
        "created": created,
    }, status=201 if created else 200)


@login_required
@require_GET
def chat_widget_thread(request, conversation_id):
    conversation = _visible_conversation(request, conversation_id)
    if conversation is None:
        return JsonResponse({"error": "Энэ харилцан ярианд хандах эрхгүй."}, status=403)
    conversation.messages.exclude(sender=request.user).filter(read_at__isnull=True).update(read_at=timezone.now())
    messages_data = [{
        "id": item.pk,
        "body": item.body,
        "mine": item.sender_id == request.user.pk,
        "sender": "Та" if item.sender_id == request.user.pk else (item.sender.get_full_name() or item.sender.email),
        "created": timezone.localtime(item.created_at).strftime("%m-%d %H:%M"),
    } for item in conversation.messages.select_related("sender").order_by("created_at")]
    return JsonResponse({
        "conversation": _widget_conversation_data(conversation, request.user),
        "messages": messages_data,
    })


@login_required
@require_POST
def chat_widget_send(request, conversation_id):
    conversation = _visible_conversation(request, conversation_id)
    if conversation is None:
        return JsonResponse({"error": "Энэ харилцан ярианд хандах эрхгүй."}, status=403)
    form = MessageForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"error": "Зурвасаа шалгаад дахин илгээнэ үү."}, status=400)
    message = Message.objects.create(
        conversation=conversation,
        sender=request.user,
        body=form.cleaned_data["body"],
    )
    other_user = conversation.company.owner if request.user.role == User.Role.CUSTOMER else conversation.customer.user
    Notification.objects.create(user=other_user, text=f"{request.user.email} шинэ зурвас илгээлээ.")
    return JsonResponse({"message": {
        "id": message.pk,
        "body": message.body,
        "mine": True,
        "sender": "Та",
        "created": timezone.localtime(message.created_at).strftime("%m-%d %H:%M"),
    }})
