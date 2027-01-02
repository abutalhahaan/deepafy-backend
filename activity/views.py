from core.services.part_media import prefetch_part_media
from django.db import transaction
import json

from django.http import JsonResponse
from django.db import IntegrityError, models, transaction
from django.db.models import Prefetch
from django.contrib.contenttypes.models import ContentType
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from identity.models import PersonalAccount, ProfessionalAccount
from identity.workspace_context import resolve_active_workspace
from institution.models import InstitutionProfile
from identity.permissions import (
    is_owner,
    permission_denied,
    require_authentication,
)

from .models import ActivityPart, Activity, ActivityAppearance, ActivityComment, ActivityDefaultAppearance, ActivityLike, ActivitySave
from core.services.html_sanitizer import sanitize_html
from core.services.image_processor import process_image
from core.services.feature_access import get_feature_access
from notifications.services import create_notification
from .part_views import serialize_part
from .services import (
    ActivityAccountError,
    resolve_active_activity_account,
    get_activity_publisher_filter,
    get_activity_actor_filter,
    get_activity_account_author,
    get_activity_operator,
)


def _serialize_activity_comment_author(comment):
    if comment.actor is not None:
        model_name = comment.actor_content_type.model
        account_types = {
            "personalaccount": "personal",
            "institutionprofile": "institution",
            "professionalaccount": "professional",
        }
        account_type = account_types.get(model_name)
        if account_type:
            return get_activity_account_author(
                comment.actor,
                account_type,
            )

    if comment.personal_account_id:
        return get_activity_account_author(
            comment.personal_account,
            "personal",
        )

    if comment.institution_id:
        return get_activity_account_author(
            comment.institution,
            "institution",
        )

    return {
        "id": 0,
        "display_name": "Unknown",
        "username": None,
        "profile_photo": "",
        "first_name": "",
        "last_name": "",
    }


def _serialize_activity_comment_operator(comment):
    if comment.created_by_id:
        return get_activity_operator(comment.created_by)
    return None


def _get_activity_default_appearance():
    return ActivityDefaultAppearance.objects.order_by("id").first()


def _notify_activity_comment_participants(*, activity, comment, actor_user):
    recipients = set()

    publisher = activity.publisher
    if publisher is not None and hasattr(publisher, "identity"):
        recipients.add(publisher.identity)

    if comment.parent_id is None:
        participants = ActivityComment.objects.filter(
            activity=activity,
        ).select_related(
            "personal_account__identity",
            "institution__identity",
            "actor_content_type",
        )
    else:
        participants = ActivityComment.objects.filter(
            models.Q(id=comment.parent_id)
            | models.Q(parent_id=comment.parent_id)
        ).select_related(
            "personal_account__identity",
            "institution__identity",
            "actor_content_type",
        )

    for participant in participants:
        participant_actor = participant.actor

        if participant_actor is not None and hasattr(
            participant_actor,
            "identity",
        ):
            recipients.add(participant_actor.identity)
        elif participant.personal_account_id:
            recipients.add(participant.personal_account.identity)
        elif participant.institution_id:
            recipients.add(participant.institution.identity)

    recipients.discard(actor_user)

    if comment.parent_id is None:
        notification_type = "activity_comment"
        title = "New Comment on Your Activity"
        message = "Someone commented on an activity."
    else:
        notification_type = "activity_comment_reply"
        title = "New Reply on Activity Comment"
        message = "Someone replied to an activity comment."

    action_url = f"/activity?activity={activity.id}&comment={comment.id}"

    for recipient in recipients:
        create_notification(
            user=recipient,
            category="activity",
            notification_type=notification_type,
            title=title,
            message=message,
            source="activity",
            action_url=action_url,
            priority="normal",
        )


@csrf_exempt
@require_http_methods(["POST"])
@require_authentication
def activity_create(request):
    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"detail": "Invalid JSON."}, status=400)

    activity_type = str(data.get("activity_type", "")).strip()
    content = sanitize_html(str(data.get("content", "")).strip())
    category = str(data.get("category", "personal")).strip()

    if not activity_type:
        return JsonResponse(
            {"detail": "Activity type is required."},
            status=400,
        )

    if category not in {
        choice.value for choice in Activity.ActivityCategory
    }:
        return JsonResponse(
            {"detail": "Invalid activity category."},
            status=400,
        )

    identity = request.authenticated_identity

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    try:
        gallery_photos = _resolve_activity_gallery_photos(
            data, resolved, identity
        )
    except GallerySharePermissionError as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=403,
        )
    except ValueError as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=400,
        )

    gallery_media = (
        gallery_photos[0]
        if gallery_photos
        else None
    )

    from core.services.publishing import apply_publish_state

    publish_state = Activity(is_published=True)
    publish_error = apply_publish_state(publish_state, data)

    if publish_error:
        return JsonResponse(
            {"detail": publish_error},
            status=400,
        )

    with transaction.atomic():
        activity = Activity.objects.create(
            gallery_media=gallery_media,
            **resolved["legacy_fields"],
            **get_activity_publisher_filter(resolved),
            created_by=identity,
            category=category,
            activity_type=activity_type,
            is_published=publish_state.is_published,
            scheduled_at=publish_state.scheduled_at,
            published_at=publish_state.published_at,
            content=content,
        )

        activity.gallery_media_items.set(
            gallery_photos
        )

    author = get_activity_account_author(
        resolved["account"],
        resolved["account_type"],
    )

    return JsonResponse(
        {
            "id": activity.id,
            "personal_account_id": activity.personal_account_id,
            "institution_id": activity.institution_id,
            "author": author,
            "operator": get_activity_operator(identity),
            "category": activity.category,
            "activity_type": activity.activity_type,
            "content": activity.content,
            "gallery_photo": _activity_gallery_photo(activity),
            "gallery_photos": _activity_gallery_photos(activity),
            "liked": False,
            "like_count": 0,
            "comment_count": 0,
            "is_published": activity.is_published,
            "scheduled_at": activity.scheduled_at,
            "published_at": activity.published_at,
            "created_at": activity.created_at,
            "updated_at": activity.updated_at,
        },
        status=201,
    )


class GallerySharePermissionError(Exception):
    pass


def _resolve_activity_gallery_photos(data, resolved, identity):
    from identity.models import AccountType
    from gallery.services import get_gallery

    ids = data.get("gallery_media_ids")

    if ids is None:
        single = data.get("gallery_media_id")

        if single is None:
            return []

        if isinstance(single, bool):
            raise ValueError("Invalid gallery photo ID.")

        try:
            ids = [int(single)]
        except (TypeError, ValueError):
            raise ValueError("Invalid gallery photo ID.")

    if not isinstance(ids, list):
        raise ValueError("Invalid gallery photo list.")

    if not ids:
        return []

    if (
        len(ids) > 100
        or any(
            isinstance(item, bool)
            or not isinstance(item, int)
            or item < 1
            for item in ids
        )
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("Select 1 to 100 valid photos.")

    if resolved["account_type"] not in {
        "personal",
        "institution",
    }:
        raise GallerySharePermissionError("Gallery sharing is unavailable.")

    owner = AccountType.objects.filter(
        identity=identity,
        account_type=resolved["account_type"],
        is_active=True,
    ).first()

    if owner is None:
        raise GallerySharePermissionError("Gallery account not found.")

    visible = get_gallery(owner)["media"].filter(
        pk__in=ids
    )

    photos = {photo.pk: photo for photo in visible}

    if len(photos) != len(ids):
        raise GallerySharePermissionError(
            "Only your public gallery photos can be shared."
        )

    return [photos[photo_id] for photo_id in ids]


def _activity_gallery_photos(activity):
    from gallery.services import get_gallery

    photos = list(
        activity.gallery_media_items.select_related(
            "owner", "album"
        ).order_by("pk")
    )

    if not photos and activity.gallery_media_id:
        photo = activity.gallery_media
        if photo is not None:
            photos = [photo]

    result = []

    for photo in photos:
        visible = get_gallery(photo.owner)["media"].filter(
            pk=photo.pk
        ).exists()

        if visible:
            result.append({
                "id": photo.pk,
                "caption": photo.caption,
                "image_url": f"/api/gallery/photos/{photo.pk}/file/",
            })

    return result


def _activity_gallery_photo(activity):
    photos = _activity_gallery_photos(activity)
    return photos[0] if photos else None


def _serialize_activity_share_preview(activity):
    original = activity.shared_from
    if original is None or not original.is_published:
        return None

    publisher = original.publisher
    author = None

    if publisher is not None and original.publisher_content_type_id:
        account_types = {
            "personalaccount": "personal",
            "institutionprofile": "institution",
            "professionalaccount": "professional",
        }
        account_type = account_types.get(original.publisher_content_type.model)
        if account_type:
            author = get_activity_account_author(publisher, account_type)

    if author is None and original.personal_account_id:
        author = get_activity_account_author(original.personal_account, "personal")
    elif author is None and original.institution_id:
        author = get_activity_account_author(original.institution, "institution")

    if author is None:
        return None

    operator = (
        get_activity_operator(original.created_by)
        if original.created_by_id
        else None
    )
    author["operator"] = operator

    return {
        "id": original.id,
        "author": author,
        "operator": operator,
        "category": original.category,
        "activity_type": original.activity_type,
        "content": original.content,
        "gallery_photo": _activity_gallery_photo(original),
        "gallery_photos": _activity_gallery_photos(original),
        "created_at": original.created_at,
        "like_count": ActivityLike.objects.filter(activity=original).count(),
        "comment_count": ActivityComment.objects.filter(activity=original).count(),
        "share_count": Activity.objects.filter(
            shared_from_id=original.id,
            is_published=True,
        ).count(),
    }


@csrf_exempt
@require_http_methods(["GET"])
@require_authentication
def activity_feed(request):
    identity = request.authenticated_identity

    try:
        resolved_actor = resolve_active_activity_account(request)
        actor_filter = get_activity_actor_filter(resolved_actor)
    except ActivityAccountError:
        actor_filter = None

    activities = (
        Activity.objects.filter(is_published=True).exclude(shared_from__isnull=False, shared_from__is_published=False)
        .select_related(
            "personal_account__identity",
            "institution__identity",
            "publisher_content_type",
            "created_by",
            "shared_from__publisher_content_type",
            "shared_from__created_by",
            "shared_from__personal_account__identity",
            "shared_from__institution__identity",
        )
        .order_by("-created_at")[:20]
    )

    return _serialize_activity_feed(activities, actor_filter)



@csrf_exempt
@require_http_methods(["GET"])
@require_authentication
def my_activity_list(request):
    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    filter_type = request.GET.get("filter", "").strip().lower()
    actor_filter = get_activity_actor_filter(resolved)

    if filter_type == "likes":
        activity_ids = list(
            ActivityLike.objects.filter(**actor_filter)
            .order_by("-created_at", "-pk")
            .values_list("activity_id", flat=True)[:100]
        )
    elif filter_type == "comments":
        activity_ids = list(
            ActivityComment.objects.filter(**actor_filter)
            .order_by("-created_at", "-pk")
            .values_list("activity_id", flat=True)[:100]
        )
    elif filter_type == "shares":
        activity_ids = list(
            Activity.objects.filter(
                **get_activity_publisher_filter(resolved),
                shared_from__isnull=False,
                is_published=True,
            )
            .order_by("-created_at", "-pk")
            .values_list("pk", flat=True)[:100]
        )
    else:
        return JsonResponse(
            {"detail": "Invalid activity filter."},
            status=400,
        )

    activity_ids = list(dict.fromkeys(activity_ids))
    if not activity_ids:
        return JsonResponse({"results": [], "has_more": False})

    activities = Activity.objects.filter(
        pk__in=activity_ids,
        is_published=True,
    ).exclude(
        shared_from__isnull=False,
        shared_from__is_published=False,
    ).select_related(
        "personal_account__identity",
        "institution__identity",
        "publisher_content_type",
        "created_by",
        "shared_from__publisher_content_type",
        "shared_from__created_by",
        "shared_from__personal_account__identity",
        "shared_from__institution__identity",
    ).order_by(
        models.Case(
            *[
                models.When(pk=pk, then=position)
                for position, pk in enumerate(activity_ids)
            ],
            output_field=models.IntegerField(),
        )
    )

    response = _serialize_activity_feed(activities, actor_filter)
    data = json.loads(response.content)
    data["has_more"] = False
    return JsonResponse(data)


def _serialize_activity_feed(activities, actor_filter):
    activities = list(activities)
    saved_ids = set()

    if actor_filter and activities:
        saved_ids = set(
            ActivitySave.objects.filter(
                **actor_filter,
                target_content_type=ContentType.objects.get_for_model(
                    Activity,
                    for_concrete_model=False,
                ),
                target_object_id__in=[
                    str(activity.pk) for activity in activities
                ],
            ).values_list("target_object_id", flat=True)
        )

    published_parts = {}

    parts = prefetch_part_media(
        ActivityPart.objects.filter(
        activity_id__in=[activity.id for activity in activities],
        status=ActivityPart.Status.PUBLISHED,
    ).order_by("position", "id")
    )

    for part in parts:
        published_parts.setdefault(
            part.activity_id, []
        ).append(serialize_part(part))

    results = []

    for activity in activities:
        publisher = activity.publisher
        author = None

        if publisher is not None:
            model_name = activity.publisher_content_type.model
            account_types = {
                "personalaccount": "personal",
                "institutionprofile": "institution",
                "professionalaccount": "professional",
            }
            account_type = account_types.get(model_name)

            if account_type:
                author = get_activity_account_author(
                    publisher,
                    account_type,
                )

        if author is None and activity.personal_account_id:
            author = get_activity_account_author(
                activity.personal_account,
                "personal",
            )
        elif author is None and activity.institution_id:
            author = get_activity_account_author(
                activity.institution,
                "institution",
            )

        if author is None:
            continue

        operator = (
            get_activity_operator(activity.created_by)
            if activity.created_by_id
            else None
        )
        author["operator"] = operator

        liked = (
            ActivityLike.objects.filter(
                activity=activity,
                **actor_filter,
            ).exists()
            if actor_filter
            else False
        )

        results.append({
            "id": activity.id,
            "personal_account_id": activity.personal_account_id,
            "institution_id": activity.institution_id,
            "author": author,
            "operator": operator,
            "category": activity.category,
            "activity_type": activity.activity_type,
            "content": activity.content,
            "parts": published_parts.get(activity.id, []),
            "gallery_photo": _activity_gallery_photo(activity),
            "gallery_photos": _activity_gallery_photos(activity),
            "liked": liked,
            "saved": str(activity.pk) in saved_ids,
            "like_count": ActivityLike.objects.filter(
                activity=activity
            ).count(),
            "comment_count": ActivityComment.objects.filter(
                activity=activity
            ).count(),
            "share_count": Activity.objects.filter(
                shared_from_id=activity.id, is_published=True
            ).count(),
            "shared_from": _serialize_activity_share_preview(activity),
            "is_published": activity.is_published,
            "created_at": activity.created_at,
            "updated_at": activity.updated_at,
        })

    return JsonResponse({"results": results})


@csrf_exempt
@require_http_methods(["GET", "POST"])
@require_authentication
def activity_comments(request, activity_id):
    try:
        activity = Activity.objects.get(
            id=activity_id,
            is_published=True,
        )
    except Activity.DoesNotExist:
        return JsonResponse(
            {"detail": "Activity not found."},
            status=404,
        )

    if request.method == "GET":
        comments = ActivityComment.objects.filter(
            activity=activity,
            parent__isnull=True,
        ).select_related(
            "personal_account",
            "personal_account__identity",
            "institution",
            "institution__identity",
            "actor_content_type",
            "created_by",
        ).prefetch_related(
            Prefetch(
                "replies",
                queryset=ActivityComment.objects.select_related(
                    "personal_account",
                    "personal_account__identity",
                    "institution",
                    "institution__identity",
                    "actor_content_type",
                    "created_by",
                ),
            )
        )

        return JsonResponse(
            {
                "results": [
                    {
                        "id": comment.id,
                        "activity_id": comment.activity_id,
                        "parent_id": comment.parent_id,
                        "content": comment.content,
                        "created_at": comment.created_at,
                        "updated_at": comment.updated_at,
                        "author": _serialize_activity_comment_author(comment),
                        "operator": _serialize_activity_comment_operator(comment),
                        "replies": [
                            {
                                "id": reply.id,
                                "activity_id": reply.activity_id,
                                "parent_id": reply.parent_id,
                                "content": reply.content,
                                "created_at": reply.created_at,
                                "updated_at": reply.updated_at,
                                "author": _serialize_activity_comment_author(reply),
                                "operator": _serialize_activity_comment_operator(reply),
                            }
                            for reply in comment.replies.all()
                        ],
                    }
                    for comment in comments
                ],
                "comment_count": ActivityComment.objects.filter(
                    activity=activity
                ).count(),
            }
        )

    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse(
            {"detail": "Invalid JSON."},
            status=400,
        )

    content = sanitize_html(
        str(data.get("content", "")).strip()
    )

    if not content or content == "<p></p>":
        return JsonResponse(
            {"detail": "Comment content is required."},
            status=400,
        )

    parent_id = data.get("parent_id")
    parent = None

    if parent_id is not None:
        try:
            parent = ActivityComment.objects.get(
                id=int(parent_id),
                activity=activity,
            )
        except (ActivityComment.DoesNotExist, ValueError, TypeError):
            return JsonResponse(
                {"detail": "Parent comment not found."},
                status=404,
            )

    identity = request.authenticated_identity

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    comment = ActivityComment.objects.create(
        activity=activity,
        **resolved["legacy_fields"],
        **get_activity_actor_filter(resolved),
        created_by=identity,
        parent=parent,
        content=content,
    )

    _notify_activity_comment_participants(
        activity=activity,
        comment=comment,
        actor_user=identity,
    )

    author = get_activity_account_author(
        resolved["account"],
        resolved["account_type"],
    )

    return JsonResponse(
        {
            "id": comment.id,
            "activity_id": comment.activity_id,
            "parent_id": comment.parent_id,
            "content": comment.content,
            "created_at": comment.created_at,
            "updated_at": comment.updated_at,
            "author": author,
            "operator": _serialize_activity_comment_operator(comment),
            "replies": [],
        },
        status=201,
    )


@csrf_exempt
@require_http_methods(["POST"])
@require_authentication
def activity_like(request, activity_id):
    try:
        activity = Activity.objects.get(
            id=activity_id,
            is_published=True,
        )
    except Activity.DoesNotExist:
        return JsonResponse(
            {"detail": "Activity not found."},
            status=404,
        )

    identity = request.authenticated_identity

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    actor_filter = get_activity_actor_filter(resolved)

    like = ActivityLike.objects.filter(
        activity=activity,
        **actor_filter,
    ).first()

    if like:
        like.delete()
        liked = False
    else:
        ActivityLike.objects.create(
            activity=activity,
            **actor_filter,
            personal_account=resolved["legacy_fields"]["personal_account"],
            created_by=identity,
        )
        liked = True

    like_count = ActivityLike.objects.filter(
        activity=activity
    ).count()

    return JsonResponse(
        {
            "activity_id": activity.id,
            "liked": liked,
            "like_count": like_count,
        }
    )


@csrf_exempt
@require_http_methods(["POST", "DELETE"])
@require_authentication
def activity_share(request, activity_id):
    identity = request.authenticated_identity

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    if request.method == "POST":
        try:
            original = Activity.objects.get(
                id=activity_id,
                is_published=True,
            )
        except Activity.DoesNotExist:
            return JsonResponse({"detail": "Activity not found."}, status=404)

        try:
            data = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"detail": "Invalid JSON."}, status=400)

        share_note = sanitize_html(str(data.get("content", "")).strip())

        try:
            with transaction.atomic():
                shared_activity = Activity.objects.create(
                    **resolved["legacy_fields"],
                    **get_activity_publisher_filter(resolved),
                    created_by=identity,
                    shared_from=original,
                    category=original.category,
                    activity_type="share",
                    content=share_note,
                    is_published=True,
                )
        except IntegrityError:
            return JsonResponse(
                {"detail": "This account has already shared this post."},
                status=409,
            )

        return JsonResponse(
            {
                "id": shared_activity.id,
                "activity_id": shared_activity.id,
                "shared_from_id": original.id,
                "share_count": Activity.objects.filter(
                    shared_from=original,
                    is_published=True,
                ).count(),
                "author": get_activity_account_author(
                    resolved["account"],
                    resolved["account_type"],
                ),
                "operator": get_activity_operator(identity),
                "content": shared_activity.content,
            },
            status=201,
        )

    try:
        shared_activity = Activity.objects.get(
            id=activity_id,
            shared_from__isnull=False,
        )
    except Activity.DoesNotExist:
        return JsonResponse({"detail": "Shared activity not found."}, status=404)

    publisher_filter = get_activity_publisher_filter(resolved)
    if (
        shared_activity.publisher_content_type_id != publisher_filter["publisher_content_type"].id
        or shared_activity.publisher_object_id != publisher_filter["publisher_object_id"]
    ):
        return JsonResponse(
            {"detail": "You can only delete shares published by your active account."},
            status=403,
        )

    original_id = shared_activity.shared_from_id
    shared_activity.delete()

    return JsonResponse(
        {
            "deleted": True,
            "activity_id": activity_id,
            "original_activity_id": original_id,
            "share_count": Activity.objects.filter(
                shared_from_id=original_id,
                is_published=True,
            ).count(),
        }
    )


@csrf_exempt
@require_http_methods(["GET"])
@require_authentication
def activity_appearance(request):
    workspace, error = resolve_active_workspace(request)
    if error:
        return error

    appearance = ActivityAppearance.objects.filter(
        account_type=workspace,
    ).first()

    default_appearance = _get_activity_default_appearance()

    if appearance:
        background_color = (
            appearance.background_color
            or (
                default_appearance.background_color
                if default_appearance and default_appearance.is_enabled
                else "#F5F8FC"
            )
        )
        wallpaper = (
            appearance.wallpaper.url
            if appearance.wallpaper
            else (
                default_appearance.wallpaper.url
                if default_appearance and default_appearance.is_enabled and default_appearance.wallpaper
                else ""
            )
        )
        appearance_id = appearance.id
        created_at = appearance.created_at
        updated_at = appearance.updated_at
        personal_account_id = appearance.personal_account_id
    else:
        background_color = (
            default_appearance.background_color
            if default_appearance and default_appearance.is_enabled
            else "#F5F8FC"
        )
        wallpaper = (
            default_appearance.wallpaper.url
            if default_appearance and default_appearance.is_enabled and default_appearance.wallpaper
            else ""
        )
        appearance_id = None
        created_at = None
        updated_at = None
        personal_account_id = None

    return JsonResponse({
        "id": appearance_id,
        "personal_account_id": personal_account_id,
        "account_type_id": workspace.id,
        "account_type": workspace.account_type,
        "background_color": background_color,
        "wallpaper": wallpaper,
        "created_at": created_at,
        "updated_at": updated_at,
    })


@csrf_exempt
@require_http_methods(["PUT"])
@require_authentication
def activity_background_color_update(request):
    workspace, error = resolve_active_workspace(request)
    if error:
        return error

    access = get_feature_access(request, "activity_background_color", workspace=workspace)

    if access["access"] == "error":
        return JsonResponse(
            {"detail": access["detail"]},
            status=access.get("status_code") or 400,
        )

    if access["access"] == "locked":
        return JsonResponse(
            {
                "detail": "This feature is not available for the current account.",
                "feature_key": "activity_background_color",
            },
            status=403,
        )

    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"detail": "Invalid JSON."}, status=400)

    background_color = str(data.get("background_color", "")).strip()

    if not background_color:
        return JsonResponse(
            {"detail": "background_color is required."},
            status=400,
        )

    if not background_color.startswith("#") or len(background_color) not in {4, 7}:
        return JsonResponse(
            {"detail": "Invalid background color."},
            status=400,
        )

    try:
        int(background_color[1:], 16)
    except ValueError:
        return JsonResponse(
            {"detail": "Invalid background color."},
            status=400,
        )

    appearance, _ = ActivityAppearance.objects.get_or_create(
        account_type=workspace,
    )

    appearance.background_color = background_color.upper()
    appearance.save(update_fields=["background_color", "updated_at"])

    return JsonResponse({
        "id": appearance.id,
        "personal_account_id": appearance.personal_account_id,
        "account_type_id": workspace.id,
        "account_type": workspace.account_type,
        "background_color": appearance.background_color,
        "wallpaper": appearance.wallpaper.url if appearance.wallpaper else "",
        "updated_at": appearance.updated_at,
    })


@csrf_exempt
@require_http_methods(["POST"])
@require_authentication
def activity_wallpaper_update(request):
    workspace, error = resolve_active_workspace(request)
    if error:
        return error

    access = get_feature_access(request, "activity_wallpaper", workspace=workspace)

    if access["access"] == "error":
        return JsonResponse(
            {"detail": access["detail"]},
            status=access.get("status_code") or 400,
        )

    if access["access"] == "locked":
        return JsonResponse(
            {
                "detail": "This feature is not available for the current account.",
                "feature_key": "activity_wallpaper",
            },
            status=403,
        )

    if "wallpaper" not in request.FILES:
        return JsonResponse(
            {"detail": "wallpaper is required."},
            status=400,
        )

    try:
        processed_wallpaper = process_image(
            request.FILES["wallpaper"],
            preset="background",
        )
    except ValueError as error:
        return JsonResponse({"detail": str(error)}, status=400)

    appearance, _ = ActivityAppearance.objects.get_or_create(
        account_type=workspace,
    )

    old_wallpaper = appearance.wallpaper.name if appearance.wallpaper else None

    appearance.wallpaper = processed_wallpaper
    appearance.save(update_fields=["wallpaper", "updated_at"])

    if old_wallpaper:
        appearance.wallpaper.storage.delete(old_wallpaper)

    return JsonResponse({
        "id": appearance.id,
        "personal_account_id": appearance.personal_account_id,
        "account_type_id": workspace.id,
        "account_type": workspace.account_type,
        "background_color": appearance.background_color,
        "wallpaper": appearance.wallpaper.url if appearance.wallpaper else "",
        "updated_at": appearance.updated_at,
    })


@csrf_exempt
@require_http_methods(["POST"])
@require_authentication
def institution_activity_create(request):
    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"detail": "Invalid JSON."}, status=400)

    activity_type = str(data.get("activity_type", "")).strip()
    content = sanitize_html(str(data.get("content", "")).strip())
    category = str(data.get("category", "education")).strip()

    if not activity_type:
        return JsonResponse(
            {"detail": "Activity type is required."},
            status=400,
        )

    if category not in {
        choice.value for choice in Activity.ActivityCategory
    }:
        return JsonResponse(
            {"detail": "Invalid activity category."},
            status=400,
        )

    identity = request.authenticated_identity

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    if resolved["account_type"] != "institution":
        return JsonResponse(
            {"detail": "An active primary Institution Account is required."},
            status=403,
        )

    institution = resolved["account"]

    try:
        gallery_photos = _resolve_activity_gallery_photos(
            data, resolved, identity
        )
    except GallerySharePermissionError as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=403,
        )
    except ValueError as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=400,
        )

    gallery_media = (
        gallery_photos[0]
        if gallery_photos
        else None
    )

    from core.services.publishing import apply_publish_state

    publish_state = Activity(is_published=True)
    publish_error = apply_publish_state(publish_state, data)

    if publish_error:
        return JsonResponse(
            {"detail": publish_error},
            status=400,
        )

    with transaction.atomic():
        activity = Activity.objects.create(
            **resolved["legacy_fields"],
            **get_activity_publisher_filter(resolved),
            created_by=identity,
            gallery_media=gallery_media,
            category=category,
            activity_type=activity_type,
            is_published=publish_state.is_published,
            scheduled_at=publish_state.scheduled_at,
            published_at=publish_state.published_at,
            content=content,
        )

        activity.gallery_media_items.set(
            gallery_photos
        )

    return JsonResponse(
        {
            "id": activity.id,
            "personal_account_id": activity.personal_account_id,
            "institution_id": activity.institution_id,
            "author": get_activity_account_author(
                institution,
                resolved["account_type"],
            ),
            "operator": get_activity_operator(identity),
            "category": activity.category,
            "activity_type": activity.activity_type,
            "content": activity.content,
            "gallery_photo": _activity_gallery_photo(activity),
            "gallery_photos": _activity_gallery_photos(activity),
            "liked": False,
            "like_count": 0,
            "comment_count": 0,
            "is_published": activity.is_published,
            "scheduled_at": activity.scheduled_at,
            "published_at": activity.published_at,
            "created_at": activity.created_at,
            "updated_at": activity.updated_at,
        },
        status=201,
    )


@csrf_exempt
@require_http_methods(["GET"])
@require_authentication
def account_activity_profile_feed(request, account_type, username):
    account_models = {
        "personal": PersonalAccount,
        "professional": ProfessionalAccount,
        "institution": InstitutionProfile,
    }
    account_model = account_models.get(account_type)
    if account_model is None:
        return JsonResponse({"detail": "Unsupported account type."}, status=400)

    account_query = account_model.objects.filter(is_active=True)
    if account_type == "personal":
        account = account_query.filter(username=username).first()
    else:
        account = account_query.select_related("identity").filter(
            identity__username=username
        ).first()

    if account is None:
        return JsonResponse({"detail": "Account not found."}, status=404)

    publisher_content_type = ContentType.objects.get_for_model(
        account,
        for_concrete_model=False,
    )

    try:
        resolved_actor = resolve_active_activity_account(request)
        actor_filter = get_activity_actor_filter(resolved_actor)
    except ActivityAccountError:
        actor_filter = None

    activities = Activity.objects.filter(
        publisher_content_type=publisher_content_type,
        publisher_object_id=str(account.pk),
        is_published=True,
    ).exclude(
        shared_from__isnull=False,
        shared_from__is_published=False,
    ).select_related(
        "publisher_content_type",
        "created_by",
        "personal_account__identity",
        "institution__identity",
        "shared_from__publisher_content_type",
        "shared_from__created_by",
        "shared_from__personal_account__identity",
        "shared_from__institution__identity",
    ).order_by("-created_at")[:20]

    results = []
    for activity in activities:
        author = get_activity_account_author(account, account_type)
        operator = (
            get_activity_operator(activity.created_by)
            if activity.created_by_id
            else None
        )
        author["operator"] = operator

        liked = (
            ActivityLike.objects.filter(
                activity=activity,
                **actor_filter,
            ).exists()
            if actor_filter
            else False
        )

        results.append({
            "id": activity.id,
            "personal_account_id": activity.personal_account_id,
            "institution_id": activity.institution_id,
            "author": author,
            "operator": operator,
            "category": activity.category,
            "activity_type": activity.activity_type,
            "content": activity.content,
            "gallery_photo": _activity_gallery_photo(activity),
            "gallery_photos": _activity_gallery_photos(activity),
            "liked": liked,
            "like_count": ActivityLike.objects.filter(activity=activity).count(),
            "comment_count": ActivityComment.objects.filter(activity=activity).count(),
            "share_count": Activity.objects.filter(
                shared_from_id=activity.id, is_published=True
            ).count(),
            "shared_from": _serialize_activity_share_preview(activity),
            "is_published": activity.is_published,
            "created_at": activity.created_at,
            "updated_at": activity.updated_at,
        })

    return JsonResponse({"results": results})


@csrf_exempt
@require_http_methods(["GET"])
@require_authentication
def institution_activity_feed(request, username):
    identity = request.authenticated_identity

    try:
        resolved_actor = resolve_active_activity_account(request)
        actor_filter = get_activity_actor_filter(resolved_actor)
    except ActivityAccountError:
        actor_filter = None

    activities = Activity.objects.filter(
        institution__identity__username=username,
        institution__is_active=True,
        is_published=True,
    ).exclude(
        shared_from__isnull=False,
        shared_from__is_published=False,
    ).select_related(
        "institution__identity",
        "publisher_content_type",
        "created_by",
        "shared_from__publisher_content_type",
        "shared_from__created_by",
        "shared_from__personal_account__identity",
        "shared_from__institution__identity",
    ).order_by("-created_at")[:20]

    results = []

    for activity in activities:
        publisher = activity.publisher
        author = None

        if publisher is not None:
            model_name = activity.publisher_content_type.model
            account_types = {
                "personalaccount": "personal",
                "institutionprofile": "institution",
                "professionalaccount": "professional",
            }
            account_type = account_types.get(model_name)

            if account_type:
                author = get_activity_account_author(
                    publisher,
                    account_type,
                )

        if author is None and activity.institution_id:
            author = get_activity_account_author(
                activity.institution,
                "institution",
            )

        if author is None:
            continue

        operator = (
            get_activity_operator(activity.created_by)
            if activity.created_by_id
            else None
        )
        author["operator"] = operator

        liked = (
            ActivityLike.objects.filter(
                activity=activity,
                **actor_filter,
            ).exists()
            if actor_filter
            else False
        )

        results.append({
            "id": activity.id,
            "personal_account_id": activity.personal_account_id,
            "institution_id": activity.institution_id,
            "author": author,
            "operator": operator,
            "category": activity.category,
            "activity_type": activity.activity_type,
            "content": activity.content,
            "gallery_photo": _activity_gallery_photo(activity),
            "gallery_photos": _activity_gallery_photos(activity),
            "liked": liked,
            "like_count": ActivityLike.objects.filter(
                activity=activity
            ).count(),
            "comment_count": ActivityComment.objects.filter(
                activity=activity
            ).count(),
            "share_count": Activity.objects.filter(
                shared_from_id=activity.id, is_published=True
            ).count(),
            "shared_from": _serialize_activity_share_preview(activity),
            "is_published": activity.is_published,
            "created_at": activity.created_at,
            "updated_at": activity.updated_at,
        })

    return JsonResponse({"results": results})



from .models import ActivitySave


@csrf_exempt
@require_http_methods(["GET", "PUT", "DELETE"])
@require_authentication
def activity_save(request, activity_id):
    try:
        activity = Activity.objects.get(
            id=activity_id,
            is_published=True,
        )
    except Activity.DoesNotExist:
        return JsonResponse(
            {"detail": "Activity not found."},
            status=404,
        )

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    target_type = ContentType.objects.get_for_model(
        Activity,
        for_concrete_model=False,
    )

    filters = {
        "actor_content_type": resolved["content_type"],
        "actor_object_id": resolved["object_id"],
        "target_content_type": target_type,
        "target_object_id": str(activity.pk),
    }

    if request.method == "PUT":
        ActivitySave.objects.get_or_create(
            **filters,
            defaults={
                "created_by": resolved["identity"],
            },
        )
        saved = True

    elif request.method == "DELETE":
        ActivitySave.objects.filter(**filters).delete()
        saved = False

    else:
        saved = ActivitySave.objects.filter(**filters).exists()

    return JsonResponse({
        "activity_id": activity.id,
        "saved": saved,
    })



@csrf_exempt
@require_http_methods(["GET"])
@require_authentication
def saved_activity_list(request):
    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse({"detail": str(exc)}, status=403)

    target_type = ContentType.objects.get_for_model(
        Activity,
        for_concrete_model=False,
    )

    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        return JsonResponse({"detail": "Invalid page."}, status=400)

    page_size = 100

    saved_records = ActivitySave.objects.filter(
        actor_content_type=resolved["content_type"],
        actor_object_id=resolved["object_id"],
        target_content_type=target_type,
    ).order_by("-created_at", "-pk")

    saved_ids = list(
        saved_records.values_list("target_object_id", flat=True)[
            (page - 1) * page_size : page * page_size + 1
        ]
    )

    has_more = len(saved_ids) > page_size
    saved_ids = saved_ids[:page_size]

    valid_ids = [
        int(value) for value in saved_ids
        if value.isascii()
        and value.isdigit()
        and len(value) <= 19
        and int(value) <= 9223372036854775807
    ]

    activities = Activity.objects.filter(
        pk__in=valid_ids,
        is_published=True,
    ).exclude(
        shared_from__isnull=False,
        shared_from__is_published=False,
    ).select_related(
        "personal_account__identity",
        "institution__identity",
        "publisher_content_type",
        "created_by",
        "shared_from__publisher_content_type",
        "shared_from__created_by",
        "shared_from__personal_account__identity",
        "shared_from__institution__identity",
    ).order_by(
        models.Case(
            *[
                models.When(pk=pk, then=position)
                for position, pk in enumerate(valid_ids)
            ],
            output_field=models.IntegerField(),
        )
    )

    response = _serialize_activity_feed(
        activities,
        get_activity_actor_filter(resolved),
    )

    data = json.loads(response.content)
    data["page"] = page
    data["has_more"] = has_more

    return JsonResponse(data)


@csrf_exempt
@require_http_methods(["PATCH"])
@require_authentication
def activity_publishing_update(request, activity_id):
    from blogs.models import Blog
    from core.services.publishing import apply_publish_state

    if request.method != "PATCH":
        return JsonResponse(
            {"detail": "Method not allowed."},
            status=405,
        )

    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {"detail": "Invalid JSON."},
            status=400,
        )

    if not isinstance(data, dict):
        return JsonResponse(
            {"detail": "Invalid request data."},
            status=400,
        )

    allowed = {"is_published", "scheduled_at"}

    if not data or set(data) - allowed:
        return JsonResponse(
            {"detail": "Invalid publishing fields."},
            status=400,
        )

    try:
        resolved = resolve_active_activity_account(request)
    except ActivityAccountError as exc:
        return JsonResponse(
            {"detail": str(exc)},
            status=403,
        )

    with transaction.atomic():
        activity = Activity.objects.select_for_update().filter(
            id=activity_id,
            **get_activity_publisher_filter(resolved),
        ).first()

        if activity is None:
            return JsonResponse(
                {"detail": "Activity not found."},
                status=404,
            )

        error = apply_publish_state(activity, data)

        if error:
            return JsonResponse(
                {"detail": error},
                status=400,
            )

        activity.save(update_fields=[
            "is_published",
            "scheduled_at",
            "published_at",
            "updated_at",
        ])

    return JsonResponse({
        "id": activity.id,
        "is_published": activity.is_published,
        "scheduled_at": activity.scheduled_at,
        "published_at": activity.published_at,
    })
