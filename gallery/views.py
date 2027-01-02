import json
from uuid import UUID
from functools import wraps

from django.core.exceptions import ValidationError, PermissionDenied
from django.http import FileResponse, Http404, JsonResponse, HttpResponse
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt

from identity.models import AccountType, PersonalAccount
from institution.models import InstitutionProfile
from identity.permissions import require_authentication
from identity.workspace_context import resolve_active_workspace

from .models import GalleryAlbum, GalleryMedia
from .services import (
    create_album,
    delete_album,
    delete_photo,
    move_photos,
    delete_photos,
    update_album,
    get_gallery,
    get_album_photos,
    upload_photo,
    update_photo,
)


def api_errors(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except (GalleryAlbum.DoesNotExist, GalleryMedia.DoesNotExist):
            return JsonResponse({"detail": "Not found."}, status=404)
        except PermissionDenied:
            return JsonResponse({"detail": "Permission denied."}, status=403)
        except (ValidationError, ValueError) as exc:
            return JsonResponse({"detail": str(exc)}, status=400)
    return wrapped




def read_json(request):
    data = json.loads(request.body or b"{}")
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    return data






@csrf_exempt
@require_authentication
@require_http_methods(["POST"])
@api_errors
def photo_bulk_delete(request):
    owner, error = resolve_active_workspace(request)

    if error:
        return error

    data = read_json(request)

    deleted_count = delete_photos(
        owner,
        data.get("photo_ids"),
    )

    return JsonResponse({
        "deleted": deleted_count,
    })


@csrf_exempt
@require_authentication
@api_errors
@require_http_methods(["POST"])
def photo_bulk_move(request):
    owner, error = resolve_active_workspace(request)

    if error:
        return error

    data = read_json(request)

    photos = move_photos(
        owner,
        data.get("photo_ids"),
        data.get("album_id"),
    )

    return JsonResponse({
        "photos": [serialize_photo(photo) for photo in photos],
    })


def serialize_album(album):
    return {
        "id": album.id,
        "name": album.name,
        "description": album.description,
        "privacy": album.privacy,
        "created_at": album.created_at.isoformat(),
    }


def serialize_photo(photo):
    return {
        "id": photo.id,
        "album_id": photo.album_id,
        "caption": photo.caption,
        "privacy": photo.privacy,
        "image_url": f"/api/gallery/photos/{photo.id}/file/",
        "created_at": photo.created_at.isoformat(),
    }


def serialize_gallery(data):
    return {
        "albums": [serialize_album(a) for a in data["albums"]],
        "photos": [serialize_photo(p) for p in data["media"]],
    }


def target_profile_account(account_type, profile_id):
    profile_models = {
        "personal": PersonalAccount,
        "institution": InstitutionProfile,
    }

    model = profile_models.get(account_type)

    if model is None:
        raise Http404

    if profile_id.isdigit():
        profiles = model.objects.filter(id=int(profile_id))
    else:
        try:
            user_id = UUID(profile_id)
        except (ValueError, TypeError, AttributeError):
            raise Http404

        profiles = model.objects.filter(
            identity__user_id=user_id
        )

    if account_type == "institution":
        profiles = profiles.filter(is_active=True)

    profile = profiles.first()

    if profile is None:
        raise Http404

    return AccountType.objects.filter(
        identity=profile.identity,
        account_type=account_type,
        is_active=True,
        identity__is_active=True,
    ).first()


@require_authentication
@require_http_methods(["GET"])
@api_errors
def profile_gallery(request, account_type, profile_id):
    viewer, error = resolve_active_workspace(request)

    if error:
        return error

    owner = target_profile_account(account_type, profile_id)

    if owner is None:
        raise Http404

    return JsonResponse(
        serialize_gallery(get_gallery(owner, viewer))
    )


def target_account(account_type, account_id):
    return AccountType.objects.filter(
        id=account_id,
        account_type=account_type,
        is_active=True,
        identity__is_active=True,
    ).first()


@require_authentication
@require_http_methods(["GET"])
@api_errors
def my_gallery(request):
    owner, error = resolve_active_workspace(request)
    if error:
        return error
    return JsonResponse(serialize_gallery(get_gallery(owner, owner)))


@require_authentication
@require_http_methods(["GET"])
@api_errors
def account_gallery(request, account_type, account_id):
    viewer, error = resolve_active_workspace(request)
    if error:
        return error

    owner = target_account(account_type, account_id)
    if owner is None:
        raise Http404

    return JsonResponse(serialize_gallery(get_gallery(owner, viewer)))


@require_authentication
@require_http_methods(["GET"])
@api_errors
def album_photos(request, album_id, account_type=None, account_id=None):
    owner, error = resolve_active_workspace(request)
    if error:
        return error

    viewer = owner

    if account_type is not None:
        owner = target_account(account_type, account_id)
        if owner is None:
            raise Http404

    photos = get_album_photos(owner, album_id, viewer)
    return JsonResponse({"photos": [serialize_photo(p) for p in photos]})


@csrf_exempt
@require_authentication
@require_http_methods(["POST"])
@api_errors
def album_create(request):
    owner, error = resolve_active_workspace(request)
    if error:
        return error

    data = read_json(request)
    album = create_album(
        owner,
        name=data.get("name", ""),
        description=data.get("description", ""),
        privacy=data.get("privacy", "public"),
    )
    return JsonResponse(serialize_album(album), status=201)


@csrf_exempt
@require_authentication
@require_http_methods(["PATCH"])
@api_errors
def album_update(request, album_id):
    owner, error = resolve_active_workspace(request)
    if error:
        return error

    data = read_json(request)
    album = update_album(
        owner,
        album_id,
        name=data.get("name"),
        description=data.get("description"),
        privacy=data.get("privacy"),
    )
    return JsonResponse(serialize_album(album))


@csrf_exempt
@require_authentication
@require_http_methods(["POST"])
@api_errors
def photo_upload(request):
    owner, error = resolve_active_workspace(request)
    if error:
        return error

    if "file" not in request.FILES:
        return JsonResponse({"detail": "Image required."}, status=400)

    album_id = request.POST.get("album_id") or None

    photo = upload_photo(
        owner,
        request.FILES["file"],
        album_id=album_id,
        caption=request.POST.get("caption", ""),
        privacy=request.POST.get("privacy", "public"),
    )
    return JsonResponse(serialize_photo(photo), status=201)


@csrf_exempt
@require_authentication
@require_http_methods(["PATCH"])
@api_errors
def photo_update(request, photo_id):
    owner, error = resolve_active_workspace(request)
    if error:
        return error

    data = read_json(request)
    photo = update_photo(
        owner,
        photo_id,
        caption=data.get("caption"),
        privacy=data.get("privacy"),
    )
    return JsonResponse(serialize_photo(photo))


@require_authentication
@require_http_methods(["GET"])
def photo_file(request, photo_id):
    viewer, error = resolve_active_workspace(request)
    if error:
        return error

    photo = GalleryMedia.objects.select_related(
        "owner", "album"
    ).filter(id=photo_id).first()

    if photo is None:
        raise Http404

    if photo.owner_id != viewer.id:
        visible = get_gallery(photo.owner, viewer)["media"].filter(
            id=photo.id
        ).exists()

        if not visible:
            raise Http404

    try:
        response = FileResponse(photo.file.open("rb"))
    except (FileNotFoundError, OSError):
        raise Http404

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response



@csrf_exempt
@require_authentication
@require_http_methods(["DELETE"])
@api_errors
def album_delete(request, album_id):
    owner, error = resolve_active_workspace(request)
    if error:
        return error

    delete_album(owner, album_id)

    return HttpResponse(status=204)


@csrf_exempt
@require_authentication
@require_http_methods(["DELETE"])
@api_errors
def photo_delete(request, photo_id):
    owner, error = resolve_active_workspace(request)
    if error:
        return error

    delete_photo(owner, photo_id)

    return HttpResponse(status=204)
