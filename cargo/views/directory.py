from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cargo.forms import CargoReviewForm
from cargo.models import CargoCompany, CargoReview, Customer, User


def company_directory(request):
    companies = CargoCompany.objects.filter(is_active=True, is_approved=True).annotate(
        average_rating=Avg("reviews__rating"),
        review_count=Count("reviews"),
    )
    query = request.GET.get("q", "").strip()
    if query:
        companies = companies.filter(name__icontains=query)
    return render(request, "cargo/company_directory.html", {
        "companies": companies.order_by("-review_count", "-average_rating", "name"),
        "query": query,
    })


def company_public_profile(request, company_id):
    company = get_object_or_404(
        CargoCompany.objects.annotate(
            average_rating=Avg("reviews__rating"),
            review_count=Count("reviews"),
        ),
        pk=company_id,
        is_active=True,
        is_approved=True,
    )
    is_member = False
    review = None
    review_form = None
    if request.user.is_authenticated and request.user.role == User.Role.CUSTOMER:
        customer = Customer.objects.filter(user=request.user).first()
        if customer:
            is_member = customer.companies.filter(pk=company.pk).exists()
            if is_member:
                review = CargoReview.objects.filter(company=company, customer=customer).first()
                review_form = CargoReviewForm(instance=review)
    return render(request, "cargo/company_profile.html", {
        "company": company,
        "is_member": is_member,
        "review": review,
        "review_form": review_form,
        "reviews": company.reviews.select_related("customer__user").all()[:20],
    })


@login_required
@require_POST
def review_company(request, company_id):
    if request.user.role != User.Role.CUSTOMER:
        messages.error(request, "Зөвхөн хэрэглэгч карго компанид үнэлгээ өгнө.")
        return redirect("company_public_profile", company_id=company_id)

    company = get_object_or_404(CargoCompany, pk=company_id, is_active=True, is_approved=True)
    customer = get_object_or_404(Customer, user=request.user)
    if not customer.companies.filter(pk=company.pk).exists():
        messages.error(request, "Үнэлгээ өгөхийн өмнө энэ компанитай холбогдоно уу.")
        return redirect("company_public_profile", company_id=company.pk)

    review = CargoReview.objects.filter(company=company, customer=customer).first()
    form = CargoReviewForm(request.POST, instance=review)
    if form.is_valid():
        saved_review = form.save(commit=False)
        saved_review.company = company
        saved_review.customer = customer
        saved_review.save()
        messages.success(request, "Таны үнэлгээ хадгалагдлаа.")
        return redirect("company_public_profile", company_id=company.pk)

    company = CargoCompany.objects.annotate(
        average_rating=Avg("reviews__rating"),
        review_count=Count("reviews"),
    ).get(pk=company.pk)
    messages.error(request, "Үнэлгээ болон сэтгэгдлээ шалгаад дахин илгээнэ үү.")
    return render(request, "cargo/company_profile.html", {
        "company": company,
        "is_member": True,
        "review": review,
        "review_form": form,
        "reviews": company.reviews.select_related("customer__user").all()[:20],
    })
