from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from .models import User

def role_required(*roles):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.user.is_superuser or request.user.role in roles:
                return view(request, *args, **kwargs)
            messages.error(request, "Танд энэ үйлдлийг хийх эрх алга.")
            return redirect("dashboard")
        return wrapped
    return decorator

def company_for(user):
    return user.company_profile

def customer_for(user):
    return user.customer_profile
