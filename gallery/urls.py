from django.urls import path
from . import views


urlpatterns = [
    path(
        "photos/bulk-delete/",
        views.photo_bulk_delete,
        name="gallery-photo-bulk-delete",
    ),

    path(
        "photos/bulk-move/",
        views.photo_bulk_move,
        name="gallery-photo-bulk-move",
    ),

    path(
        "profiles/<str:account_type>/<int:profile_id>/",
        views.profile_gallery,
        name="gallery-profile",
    ),

    path("", views.my_gallery, name="gallery-mine"),

    path(
        "accounts/<str:account_type>/<int:account_id>/",
        views.account_gallery,
        name="gallery-account",
    ),

    path(
        "albums/",
        views.album_create,
        name="gallery-album-create",
    ),

    path(
        "albums/<int:album_id>/",
        views.album_update,
        name="gallery-album-update",
    ),

    path(
        "albums/<int:album_id>/photos/",
        views.album_photos,
        name="gallery-album-photos",
    ),

    path(
        "photos/",
        views.photo_upload,
        name="gallery-photo-upload",
    ),

    path(
        "photos/<int:photo_id>/",
        views.photo_update,
        name="gallery-photo-update",
    ),

    path(
        "photos/<int:photo_id>/file/",
        views.photo_file,
        name="gallery-photo-file",
    ),
]


urlpatterns += [
    path(
        "accounts/<str:account_type>/<int:account_id>/albums/<int:album_id>/photos/",
        views.album_photos,
        name="account_album_photos",
    ),
]



urlpatterns += [
    path(
        "albums/<int:album_id>/delete/",
        views.album_delete,
        name="gallery-album-delete",
    ),
    path(
        "photos/<int:photo_id>/delete/",
        views.photo_delete,
        name="gallery-photo-delete",
    ),
]
