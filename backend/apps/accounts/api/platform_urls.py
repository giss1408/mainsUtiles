from django.urls import path

from . import platform_views as views

urlpatterns = [
    path("enrolments", views.PlatformEnrolmentQueueView.as_view()),
    path("enrolments/<uuid:id>", views.PlatformEnrolmentDetailView.as_view()),
    path("enrolments/<uuid:id>/approve", views.PlatformEnrolmentApproveView.as_view()),
    path("enrolments/<uuid:id>/refuse", views.PlatformEnrolmentRefuseView.as_view()),
    path("enrolments/<uuid:id>/hold", views.PlatformEnrolmentHoldView.as_view()),
    path("enrolments/<uuid:id>/send", views.PlatformEnrolmentSendView.as_view()),
    path("staff", views.StaffAccountsView.as_view()),
    path("staff/<uuid:user_id>", views.StaffAccountDetailView.as_view()),
    path("staff-devices", views.StaffDevicesView.as_view()),
    path("staff-devices/<uuid:device_id>/activate", views.StaffDeviceActivateView.as_view()),
    path("staff-devices/<uuid:device_id>/revoke", views.StaffDeviceRevokeView.as_view()),
]
