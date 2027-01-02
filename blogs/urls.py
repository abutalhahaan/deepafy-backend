from django.urls import path

from . import views
from . import part_views


urlpatterns = [
    path(
        "categories/",
        views.blog_category_list,
        name="blog-category-list",
    ),

    path(
        "<int:blog_id>/cover/",
        views.blog_cover_file,
        name="blog-cover-file",
    ),

    path(
        "<int:blog_id>/parts/",
        part_views.blog_part_list_create,
        name="blog-part-list-create",
    ),
    path(
        "<int:blog_id>/parts/reorder/",
        part_views.blog_part_reorder,
        name="blog-part-reorder",
    ),
    path(
        "<int:blog_id>/parts/<int:part_id>/share/",
        part_views.blog_part_activity_share,
        name="blog-part-activity-share",
    ),
    path(
        "<int:blog_id>/parts/<int:part_id>/",
        part_views.blog_part_detail,
        name="blog-part-detail",
    ),

    path(
        "",
        views.blog_list_create,
        name="blog-list-create",
    ),
    path(
        "<int:blog_id>/share/",
        views.blog_activity_share,
        name="blog-activity-share",
    ),

    path(
        "<int:blog_id>/",
        views.blog_detail,
        name="blog-detail",
    ),
]
