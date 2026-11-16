from cargo.models import Notification


def navigation(request):
    if not request.user.is_authenticated:
        return {"unread_notifications": 0}
    return {"unread_notifications": Notification.objects.filter(user=request.user, read_at__isnull=True).count()}
