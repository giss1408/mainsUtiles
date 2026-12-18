from django.urls import include, path

urlpatterns = [
    path(
        "admin/petitgombo/",
        include("apps.accounts.api.platform_urls"),
    ),
    path(
        "admin/petitgombo/",
        include("apps.verification.api.platform_urls"),
    ),
    path(
        "admin/petitgombo/",
        include("apps.listings.api.platform_urls"),
    ),
    path("", include("apps.accounts.api.urls")),
    path("staff/", include("apps.accounts.api.staff_urls")),
    path("", include("apps.verification.api.urls")),
    path("", include("apps.listings.api.urls")),
]
