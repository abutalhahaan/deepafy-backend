import json

from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import AdministrativeLocation, Company, Country, LocationLevel


@require_http_methods(["GET"])
def country_list(request):
    countries = (
        Country.objects
        .filter(is_active=True)
        .order_by("name")
    )

    return JsonResponse(
        {
            "count": countries.count(),
            "results": [
                {
                    "id": country.id,
                    "name": country.name,
                    "code": country.code,
                    "phone_code": country.phone_code,
                }
                for country in countries
            ],
        }
    )


@require_http_methods(["GET"])
def location_level_list(request):
    country_code = request.GET.get("country")

    if not country_code:
        return JsonResponse(
            {"detail": "country is required."},
            status=400,
        )

    try:
        country = Country.objects.get(
            code=country_code,
            is_active=True,
        )
    except Country.DoesNotExist:
        return JsonResponse(
            {"detail": "Country not found."},
            status=404,
        )

    levels = (
        LocationLevel.objects
        .filter(
            country=country,
            is_active=True,
        )
        .order_by("level")
    )

    return JsonResponse(
        {
            "country": country.code,
            "results": [
                {
                    "id": level.id,
                    "code": level.code,
                    "name": level.name,
                    "level": level.level,
                }
                for level in levels
            ],
        }
    )


def administrative_location_list(request):
    country_code = request.GET.get("country")
    level_code = request.GET.get("level")
    parent_id = request.GET.get("parent")

    if not country_code or not level_code:
        return JsonResponse(
            {
                "detail": "country and level are required."
            },
            status=400,
        )

    try:
        country = Country.objects.get(
            code=country_code,
            is_active=True,
        )
    except Country.DoesNotExist:
        return JsonResponse(
            {
                "detail": "Country not found."
            },
            status=404,
        )

    try:
        level = LocationLevel.objects.get(
            country=country,
            code=level_code,
            is_active=True,
        )
    except LocationLevel.DoesNotExist:
        return JsonResponse(
            {
                "detail": "Location level not found."
            },
            status=404,
        )

    locations = AdministrativeLocation.objects.filter(
        country=country,
        level=level,
        is_active=True,
    )

    if parent_id:
        try:
            parent_location = AdministrativeLocation.objects.get(
                location_id=parent_id,
                country=country,
                is_active=True,
            )
        except AdministrativeLocation.DoesNotExist:
            return JsonResponse(
                {
                    "detail": "Parent location not found."
                },
                status=404,
            )

        locations = locations.filter(
            parent_id=parent_location.id,
        )
    elif level.level > 1:
        locations = locations.filter(
            parent__isnull=False,
        )

    locations = locations.order_by(
        "sort_order",
        "name",
    )

    return JsonResponse(
        {
            "count": locations.count(),
            "results": [
                {
                    "id": location.id,
                    "location_id": str(location.location_id),
                    "name": location.name,
                    "code": location.code,
                    "parent_id": location.parent_id,
                }
                for location in locations
            ],
        }
    )


def _company_data(company):
    return {
        "id": company.id,
        "company_id": str(company.company_id),
        "cguid": f"CGUID-{company.pk:06d}",
        "name": company.name,
        "company_type": company.company_type,
        "country": company.country,
        "business_email": company.business_email,
        "business_mobile_number": (
            company.business_mobile_number
        ),
        "registered_address": company.registered_address,
        "primary_contact_person": (
            company.primary_contact_person
        ),
        "created_at": company.created_at.isoformat(),
        "updated_at": company.updated_at.isoformat(),
    }


@require_http_methods(["GET"])
def company_list(request):
    companies = Company.objects.all().order_by("name")

    return JsonResponse(
        {
            "count": companies.count(),
            "results": [
                _company_data(company)
                for company in companies
            ],
        }
    )


@require_http_methods(["GET"])
def company_detail(request, company_id):
    try:
        company = Company.objects.get(
            id=company_id
        )
    except Company.DoesNotExist:
        return JsonResponse(
            {"detail": "Company not found."},
            status=404,
        )

    return JsonResponse(
        _company_data(company)
    )


@csrf_exempt
@require_http_methods(["POST"])
def company_create(request):
    try:
        data = json.loads(request.body or "{}")

        company = Company.objects.create(
            name=data.get("name", ""),
            company_type=data.get(
                "company_type",
                "",
            ),
            country=data.get(
                "country",
                "",
            ),
            business_email=data.get(
                "business_email",
                "",
            ),
            business_mobile_number=data.get(
                "business_mobile_number",
                "",
            ),
            registered_address=data.get(
                "registered_address",
                "",
            ),
            primary_contact_person=data.get(
                "primary_contact_person",
                "",
            ),
        )

        return JsonResponse(
            _company_data(company),
            status=201,
        )

    except (
        ValidationError,
        ValueError,
        TypeError,
    ) as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=400,
        )


@csrf_exempt
@require_http_methods(["PATCH"])
def company_update(request, company_id):
    try:
        company = Company.objects.get(
            id=company_id
        )
    except Company.DoesNotExist:
        return JsonResponse(
            {"detail": "Company not found."},
            status=404,
        )

    try:
        data = json.loads(request.body or "{}")

        allowed_fields = {
            "name",
            "company_type",
            "country",
            "business_email",
            "business_mobile_number",
            "registered_address",
            "primary_contact_person",
        }

        for field in allowed_fields:
            if field in data:
                setattr(
                    company,
                    field,
                    data[field],
                )

        company.save()

        return JsonResponse(
            _company_data(company)
        )

    except (
        ValidationError,
        ValueError,
        TypeError,
    ) as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=400,
        )


@csrf_exempt
@require_http_methods(["DELETE"])
def company_delete(request, company_id):
    try:
        company = Company.objects.get(
            id=company_id
        )
    except Company.DoesNotExist:
        return JsonResponse(
            {"detail": "Company not found."},
            status=404,
        )

    company.delete()

    return JsonResponse(
        {
            "detail": (
                "Company deleted successfully."
            )
        }
    )