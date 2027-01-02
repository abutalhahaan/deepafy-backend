from django.urls import path

from . import views, part_views
from .dashboard_views import central_dashboard_engagement


from .views import activity_publishing_update

urlpatterns = [
    path("<int:activity_id>/publishing/", activity_publishing_update),
    path(
        "<int:activity_id>/parts/",
        part_views.activity_part_list_create,
        name="activity-part-list-create",
    ),
    path(
        "<int:activity_id>/parts/reorder/",
        part_views.activity_part_reorder,
        name="activity-part-reorder",
    ),
    path(
        "<int:activity_id>/parts/<int:part_id>/",
        part_views.activity_part_detail,
        name="activity-part-detail",
    ),

    path(
        "dashboard/engagement/",
        central_dashboard_engagement,
        name="central-dashboard-engagement",
    ),
    path(
        "appearance/",
        views.activity_appearance,
        name="activity-appearance",
    ),
    path(
        "appearance/background-color/",
        views.activity_background_color_update,
        name="activity-background-color-update",
    ),
    path(
        "appearance/wallpaper/",
        views.activity_wallpaper_update,
        name="activity-wallpaper-update",
    ),
    path(
        "",
        views.activity_feed,
        name="activity-feed",
    ),
    path(
        "saved/",
        views.saved_activity_list,
        name="saved-activity-list",
    ),
    path(
        "my/",
        views.my_activity_list,
        name="my-activity-list",
    ),
    path(
        "create/",
        views.activity_create,
        name="activity-create",
    ),
    path(
        "institution/create/",
        views.institution_activity_create,
        name="institution-activity-create",
    ),
    path(
        "institution/<str:username>/",
        views.institution_activity_feed,
        name="institution-activity-feed",
    ),
    path(
        "profile/<str:account_type>/<str:username>/",
        views.account_activity_profile_feed,
        name="account-activity-profile-feed",
    ),
    path(
        "<int:activity_id>/share/",
        views.activity_share,
        name="activity-share",
    ),
    path(
        "<int:activity_id>/comments/",
        views.activity_comments,
        name="activity-comments",
    ),
    path(
        "<int:activity_id>/save/",
        views.activity_save,
        name="activity-save",
    ),
    path(
        "<int:activity_id>/like/",
        views.activity_like,
        name="activity-like",
    ),
]
