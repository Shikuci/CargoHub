from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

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
