from django.db import transaction

from cargo.models import AuditLog, CargoPackage, CargoStatusHistory, Notification


@transaction.atomic
def change_package_status(*, package, status, location, note, actor):
    """Change a package state and persist the timeline and notice together."""
    old_status = package.status
    package.status = status
    package.current_location = location
    package.save(update_fields=["status", "current_location", "updated_at"])
    if status != old_status or location or note:
        CargoStatusHistory.objects.create(package=package, status=status, location=location, note=note)
    if package.customer_id:
        Notification.objects.create(
            user=package.customer.user,
            text=f"{package.tracking_number} ачааны төлөв шинэчлэгдлээ.",
        )
    AuditLog.objects.create(
        actor=actor, action="package.status_updated", object_type="CargoPackage",
        object_id=str(package.pk), details={"from": old_status, "to": status, "location": location},
    )
