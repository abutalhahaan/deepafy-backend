import json

from django.db import transaction
from django.db.models import Q
from django.utils.html import escape
from django.http import JsonResponse, FileResponse, Http404
from django.views.decorators.csrf import csrf_exempt

from companies.models import Country, AdministrativeLocation
from identity.models import PersonalAccount
from identity.permissions import get_authenticated_identity
from identity.workspace_context import resolve_active_workspace

from activity.models import Activity
from activity.services import (
    resolve_active_activity_account,
    get_activity_publisher_filter,
)

from gallery.models import GalleryMedia
from identity.models import AccountType

from .models import Blog, BlogMedia, BlogCategory
from .access import resolve_blog_access, get_blog_owner_filter, get_blog_owner_location, is_blog_owner, resolve_blog_profile_owner


def get_personal_account(request):
    identity = get_authenticated_identity(request)

    if identity is None:
        return None, JsonResponse(
            {"detail": "Authentication required."},
            status=401,
        )

    workspace, error = resolve_active_workspace(request)

    if error:
        return None, error

    if workspace.account_type != "personal":
        return None, JsonResponse(
            {"detail": "Personal workspace required."},
            status=403,
        )

    account = PersonalAccount.objects.filter(
        identity=identity,
    ).first()

    if account is None:
        return None, JsonResponse(
            {"detail": "Personal account not found."},
            status=404,
        )

    return account, None


def get_blog_access(request):
    return resolve_blog_access(request)


def serialize_blog_category(category):
    return {
        "id": category.id,
        "name": category.name,
        "slug": category.slug,
        "parent_id": category.parent_id,
    }


def serialize_blog(blog):
    return {
        "id": blog.id,
        "category_ids": [c.id for c in blog.categories.all()],
        "categories": [
            serialize_blog_category(c)
            for c in blog.categories.all()
        ],
        "category_id": blog.category_id,
        "category": (
            serialize_blog_category(blog.category)
            if blog.category_id else None
        ),
        "title": blog.title,
        "content": blog.content,
        "visibility": blog.visibility,
        "countries": [
            {
                "id": country.id,
                "name": country.name,
            }
            for country in sorted(
                blog.countries.all(),
                key=lambda item: item.name,
            )
        ],
        "country_ids": list(
            blog.countries.values_list("id", flat=True)
        ),
        "country_id": blog.country_id,
        "country_name": (
            blog.country.name if blog.country_id else None
        ),
        "location_id": blog.location_id,
        "location_name": (
            blog.location.name if blog.location_id else None
        ),
        "author_id": blog.author_id,
        "activity_id": blog.activity_id,
        "cover_image_id": blog.cover_image_id,
        "media_ids": list(
            blog.media_items.values_list("media_id", flat=True)
        ),
        "is_published": blog.is_published,
        "scheduled_at": (
            blog.scheduled_at.isoformat()
            if blog.scheduled_at else None
        ),
        "published_at": (
            blog.published_at.isoformat()
            if blog.published_at else None
        ),
        "created_at": blog.created_at.isoformat(),
        "updated_at": blog.updated_at.isoformat(),
    }


def sync_blog_activity(blog, request):
    from blogs.services import sync_blog_activity as sync_service

    return sync_service(blog)



@csrf_exempt
def blog_activity_share(request, blog_id):
    from blogs.services import prepare_blog_activity
    from core.services.publishing import apply_publish_state

    if request.method != "POST":
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    access, error = get_blog_access(request)

    if error:
        return error

    data = read_json(request)

    if data is None:
        return JsonResponse(
            {"detail": "Invalid JSON."},
            status=400,
        )

    allowed = {"is_published", "scheduled_at"}

    if set(data) - allowed:
        return JsonResponse(
            {"detail": "Invalid publishing fields."},
            status=400,
        )

    if not data:
        data = {"is_published": True}

    with transaction.atomic():
        blog = Blog.objects.select_for_update().filter(
            get_blog_owner_filter(access),
            id=blog_id,
        ).first()

        if blog is None:
            return JsonResponse(
                {"detail": "Blog not found."},
                status=404,
            )

        created = blog.activity_id is None
        activity = prepare_blog_activity(blog)

        error = apply_publish_state(activity, data)

        if error:
            return JsonResponse(
                {"detail": error},
                status=400,
            )

        activity.save()

        if created:
            blog.activity = activity
            blog.save(update_fields=["activity"])

    return JsonResponse(
        {
            "id": activity.id,
            "blog_id": blog.id,
            "is_published": activity.is_published,
            "scheduled_at": activity.scheduled_at,
            "published_at": activity.published_at,
        },
        status=201 if created else 200,
    )


def visible_blogs(access):
    if isinstance(access, dict):
        owner_filter = get_blog_owner_filter(access)
        country_id, location = get_blog_owner_location(access)
    else:
        owner_filter = Q(author=access)
        country_id = access.present_country_id
        location = access.present_location

    visibility_filter = owner_filter | Q(
        visibility=Blog.Visibility.PUBLIC,
        is_published=True,
    )

    if country_id:
        local_access = Q(
            visibility=Blog.Visibility.LOCAL,
            is_published=True,
            location__isnull=True,
        ) & (
            Q(country_id=country_id)
            | Q(countries__id=country_id)
        )

        if location and location.country_id == country_id:
            ancestor_ids = []
            visited = set()

            while location and location.id not in visited:
                visited.add(location.id)
                ancestor_ids.append(location.id)
                location = location.parent

            local_access |= Q(
                visibility=Blog.Visibility.LOCAL,
                is_published=True,
                country_id=country_id,
                location_id__in=ancestor_ids,
            )

        visibility_filter |= local_access

    return Blog.objects.filter(visibility_filter).select_related(
        "country",
        "location",
        "category",
        "owner_content_type",
    ).prefetch_related(
        "countries",
        "categories",
    ).distinct()


def read_json(request):
    try:
        data = json.loads(request.body)

        if not isinstance(data, dict):
            raise ValueError

        return data

    except (ValueError, TypeError):
        return None



def validate_blog_media(blog, data, access=None):
    if isinstance(access, dict):
        workspace = access["workspace"]
    else:
        if blog.author is None:
            return "Blog owner workspace not found."

        workspace = AccountType.objects.filter(
            identity=blog.author.identity,
            account_type=AccountType.Type.PERSONAL,
            is_active=True,
        ).first()

    if workspace is None:
        return "Blog owner workspace not found."

    cover_id = data.get("cover_image_id", blog.cover_image_id)

    if cover_id is not None:
        if type(cover_id) is not int or cover_id < 1:
            return "Invalid cover image ID."

    media_ids = data.get("media_ids")

    if media_ids is not None:
        if (
            not isinstance(media_ids, list)
            or len(media_ids) > 100
            or any(type(i) is not int or i < 1 for i in media_ids)
            or len(set(media_ids)) != len(media_ids)
        ):
            return "Select up to 100 unique valid images."

    ids = set(media_ids or [])

    if cover_id:
        ids.add(cover_id)

    owned_ids = set(
        GalleryMedia.objects.filter(
            owner=workspace,
            id__in=ids,
        ).values_list("id", flat=True)
    )

    if owned_ids != ids:
        return "Only your own gallery images can be attached."

    blog.cover_image_id = cover_id
    blog._new_media_ids = media_ids

    return None


def save_blog_countries(blog):
    country_ids = getattr(blog, "_new_country_ids", None)

    if country_ids is not None:
        blog.countries.set(country_ids)


def save_blog_categories(blog):
    category_ids = getattr(blog, "_new_category_ids", None)

    if category_ids is not None:
        blog.categories.set(category_ids)


def save_blog_media(blog):
    media_ids = getattr(blog, "_new_media_ids", None)

    if media_ids is None:
        return

    blog.media_items.all().delete()

    BlogMedia.objects.bulk_create([
        BlogMedia(
            blog=blog,
            media_id=media_id,
            position=position,
        )
        for position, media_id in enumerate(media_ids)
    ])


def apply_blog_data(blog, data, access=None):
    allowed_fields = {
        "title",
        "content",
        "visibility",
        "category_id",
        "category_ids",
        "country_id",
        "country_ids",
        "location_id",
        "is_published",
        "scheduled_at",
        "cover_image_id",
        "media_ids",
    }

    unknown = set(data) - allowed_fields

    if unknown:
        return f"Unsupported fields: {', '.join(sorted(unknown))}"

    title = data.get("title", blog.title)
    content = data.get("content", blog.content)
    visibility = data.get("visibility", blog.visibility)
    published = data.get("is_published", blog.is_published)

    if not isinstance(title, str) or not title.strip():
        return "Title is required."

    if len(title) > 255:
        return "Title cannot exceed 255 characters."

    if not isinstance(content, str):
        return "Invalid content."

    if visibility not in Blog.Visibility.values:
        return "Invalid visibility."

    if type(published) is not bool:
        return "is_published must be true or false."

    country = None
    location = None
    country_ids = []

    if visibility == Blog.Visibility.LOCAL:

        if "country_ids" in data:
            country_ids = data["country_ids"]

            if not isinstance(country_ids, list):
                return "country_ids must be a list."

            if not country_ids:
                return "At least one country is required."

            if any(
                type(value) is not int or value < 1
                for value in country_ids
            ):
                return "Invalid country ID."

            if len(country_ids) != len(set(country_ids)):
                return "Duplicate countries are not allowed."

            countries = Country.objects.filter(
                id__in=country_ids,
                is_active=True,
            ).in_bulk()

            if len(countries) != len(country_ids):
                return "Invalid country."

            if data.get("location_id") is not None:
                return "Location is not supported with country_ids."

            country = countries[country_ids[0]]

        elif "country_id" in data or "location_id" in data:
            country_id = data.get(
                "country_id",
                blog.country_id,
            )

            location_id = data.get(
                "location_id",
                blog.location_id,
            )

            if type(country_id) is not int:
                return "Country is required for Local visibility."

            country = Country.objects.filter(
                id=country_id,
                is_active=True,
            ).first()

            if country is None:
                return "Invalid country."

            country_ids = [country.id]

            if location_id is not None:
                if type(location_id) is not int:
                    return "Invalid location ID."

                location = AdministrativeLocation.objects.filter(
                    id=location_id,
                    country=country,
                    is_active=True,
                    level__is_active=True,
                ).first()

                if location is None:
                    return "Location does not match the country."

        else:
            country = blog.country
            location = blog.location

            if blog.pk:
                country_ids = list(
                    blog.countries.values_list("id", flat=True)
                )

            if not country_ids and country:
                country_ids = [country.id]

            if not country_ids:
                return "Country is required for Local visibility."

    if "category_ids" in data or "category_id" in data:
        if "category_ids" in data:
            category_ids = data["category_ids"]
        else:
            category_id = data["category_id"]
            category_ids = [] if category_id is None else [category_id]

        if not isinstance(category_ids, list):
            return "category_ids must be a list."

        if any(type(value) is not int or value < 1 for value in category_ids):
            return "Invalid category ID."

        if len(category_ids) != len(set(category_ids)):
            return "Duplicate categories are not allowed."

        valid_ids = set(BlogCategory.objects.filter(
            id__in=category_ids,
            is_active=True,
        ).values_list("id", flat=True))

        if valid_ids != set(category_ids):
            return "Invalid or inactive category."

        blog._new_category_ids = category_ids
        blog.category_id = category_ids[0] if category_ids else None

    blog._new_country_ids = country_ids

    blog.title = title.strip()
    blog.content = content
    blog.visibility = visibility
    blog.country = country
    blog.location = location
    blog.is_published = published

    media_error = validate_blog_media(blog, data, access)

    if media_error:
        return media_error

    from blogs.services import apply_blog_publish_state

    publish_error = apply_blog_publish_state(blog, data)

    if publish_error:
        return publish_error

    return None


def blog_cover_file(request, blog_id):
    if request.method != "GET":
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    access, error = get_blog_access(request)

    if error:
        return error

    blog = visible_blogs(access).select_related(
        "cover_image"
    ).filter(id=blog_id).first()

    if blog is None or blog.cover_image is None:
        raise Http404

    try:
        response = FileResponse(
            blog.cover_image.file.open("rb")
        )
    except (FileNotFoundError, OSError):
        raise Http404

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"

    return response


def blog_category_list(request):
    access, error = get_blog_access(request)

    if error:
        return error

    if request.method != "GET":
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    categories = BlogCategory.objects.filter(
        is_active=True,
    ).order_by("sort_order", "name", "id")

    return JsonResponse({
        "results": [
            serialize_blog_category(category)
            for category in categories
        ],
    })


@csrf_exempt
def blog_list_create(request):
    access, error = get_blog_access(request)

    if error:
        return error

    if request.method == "GET":
        blogs = visible_blogs(access)

        owner_user_id = request.GET.get("owner_user_id")
        owner_account_type = request.GET.get("owner_account_type")

        if owner_user_id is not None or owner_account_type is not None:
            if not owner_user_id or owner_account_type not in ("personal", "institution"):
                return JsonResponse(
                    {"detail": "Both owner_user_id and a valid owner_account_type are required."},
                    status=400,
                )

            target_owner = resolve_blog_profile_owner(
                owner_user_id,
                owner_account_type,
            )

            if target_owner is None:
                blogs = blogs.none()
            else:
                from django.contrib.contenttypes.models import ContentType
                blogs = blogs.filter(
                    owner_content_type=ContentType.objects.get_for_model(target_owner),
                    owner_object_id=target_owner.pk,
                )

        author_id = request.GET.get("author_id")

        if author_id:
            if not author_id.isdigit() or int(author_id) < 1:
                return JsonResponse(
                    {"detail": "Invalid author_id."},
                    status=400,
                )
            blogs = blogs.filter(author_id=int(author_id))

        category_id = request.GET.get("category_id")

        if category_id is not None:
            if not category_id.isdigit() or int(category_id) < 1:
                return JsonResponse(
                    {"detail": "Invalid category_id."},
                    status=400,
                )
            blogs = blogs.filter(
                categories__id=int(category_id),
            ).distinct()

        return JsonResponse({
            "results": [
                serialize_blog(blog)
                for blog in blogs[:100]
            ],
        })

    if request.method == "POST":
        data = read_json(request)

        if data is None:
            return JsonResponse(
                {"detail": "Invalid JSON."},
                status=400,
            )

        blog = Blog(
            author=(
                access["account"]
                if access["account_type"] == "personal"
                else None
            ),
            owner_content_type=access["content_type"],
            owner_object_id=access["owner_object_id"],
        )

        validation_error = apply_blog_data(blog, data, access)

        if validation_error:
            return JsonResponse(
                {"detail": validation_error},
                status=400,
            )

        with transaction.atomic():
            blog.save()
            save_blog_categories(blog)
            save_blog_countries(blog)
            save_blog_media(blog)
            sync_blog_activity(blog, request)

        return JsonResponse(
            serialize_blog(blog),
            status=201,
        )

    return JsonResponse(
        {"detail": "Method not allowed."},
        status=405,
    )


@csrf_exempt
def blog_detail(request, blog_id):
    access, error = get_blog_access(request)

    if error:
        return error

    if request.method == "GET":
        blog = visible_blogs(access).filter(
            id=blog_id,
        ).first()
    else:
        blog = Blog.objects.filter(
            get_blog_owner_filter(access),
            id=blog_id,
        ).first()

    if blog is None:
        return JsonResponse(
            {"detail": "Blog not found."},
            status=404,
        )

    if request.method == "GET":
        return JsonResponse(serialize_blog(blog))

    if request.method == "PATCH":
        data = read_json(request)

        if data is None:
            return JsonResponse(
                {"detail": "Invalid JSON."},
                status=400,
            )

        with transaction.atomic():
            blog = Blog.objects.select_for_update().filter(
                get_blog_owner_filter(access),
                id=blog.id,
            ).first()

            if blog is None:
                return JsonResponse(
                    {"detail": "Blog not found."},
                    status=404,
                )

            validation_error = apply_blog_data(blog, data, access)

            if validation_error:
                return JsonResponse(
                    {"detail": validation_error},
                    status=400,
                )

            blog.save()
            save_blog_categories(blog)
            save_blog_countries(blog)
            save_blog_media(blog)
            sync_blog_activity(blog, request)

        return JsonResponse(serialize_blog(blog))

    if request.method == "DELETE":
        with transaction.atomic():
            blog = Blog.objects.select_for_update().filter(
                get_blog_owner_filter(access),
                id=blog.id,
            ).first()

            if blog is None:
                return JsonResponse(
                    {"detail": "Blog not found."},
                    status=404,
                )

            activity = blog.activity
            blog.delete()

            if activity:
                activity.delete()

        return JsonResponse({
            "detail": "Blog deleted successfully.",
        })

    return JsonResponse(
        {"detail": "Method not allowed."},
        status=405,
    )
