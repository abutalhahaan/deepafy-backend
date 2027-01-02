from django.contrib import admin
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/gallery/", include("gallery.urls")),
    path("api/blogs/", include("blogs.urls")),

    path(
        "api/categories/",
        include("category_engine.urls"),
    ),

    path(
        "api/organizations/",
        include("companies.urls"),
    ),

    path(
        "api/identity/",
        include("identity.urls"),
    ),

    path(
        "api/institution/",
        include("institution.urls"),
    ),

    path(
        "api/homepage/",
        include("homepage.urls"),
    ),

    path(
        "api/jobs/",
        include("jobs.urls"),
    ),

    path(
        "api/core/",
        include("core.urls"),
    ),

    path(
        "api/notifications/",
        include("notifications.urls"),
    ),

    path(
        "api/activity/",
        include("activity.urls"),
    ),

    path(
        "api/security/",
        include("security.urls"),
    ),
]


if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )