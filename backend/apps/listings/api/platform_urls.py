from django.urls import path

from . import platform_views as views

urlpatterns = [
    path("offers", views.OfferQueueView.as_view()),
    path("offers/<uuid:offer_id>", views.OfferDetailView.as_view()),
    path("offers/<uuid:offer_id>/publish", views.OfferPublishView.as_view()),
    path("offers/<uuid:offer_id>/refuse", views.OfferRefuseView.as_view()),
    path("catalogue", views.CatalogueView.as_view()),
    path("catalogue/categories", views.OfferCategoriesView.as_view()),
    path("catalogue/categories/<int:item_id>", views.OfferCategoryDetailView.as_view()),
    path("catalogue/terms", views.ModerationTermsView.as_view()),
    path("catalogue/terms/<int:item_id>", views.ModerationTermDetailView.as_view()),
]
