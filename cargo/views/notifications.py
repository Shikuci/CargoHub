from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

from cargo.models import Notification


@login_required
def notification_list(request):
    notifications = Notification.objects.filter(user=request.user)
    notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
    return render(request, "cargo/notifications.html", {"notifications": notifications})
