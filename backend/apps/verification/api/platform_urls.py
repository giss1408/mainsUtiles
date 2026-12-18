from django.urls import path

from . import platform_views as views

urlpatterns = [
    path("verifications/identities", views.IdentityQueueView.as_view()),
    path("verifications/identities/<uuid:record_id>", views.IdentityDetailView.as_view()),
    path("verifications/identities/<uuid:record_id>/confirm", views.IdentityConfirmView.as_view()),
    path("verifications/identities/<uuid:record_id>/refuse", views.IdentityRefuseView.as_view()),
    path(
        "verifications/identities/<uuid:record_id>/photos/<uuid:photo_id>",
        views.IdentityPhotoView.as_view(),
    ),
    path("verifications/addresses", views.AddressQueueView.as_view()),
    path("verifications/addresses/<uuid:record_id>", views.AddressDetailView.as_view()),
    path("verifications/addresses/<uuid:record_id>/confirm", views.AddressConfirmView.as_view()),
    path("verifications/addresses/<uuid:record_id>/refuse", views.AddressRefuseView.as_view()),
    path(
        "verifications/addresses/<uuid:record_id>/photos/<uuid:photo_id>",
        views.AddressPhotoView.as_view(),
    ),
]
