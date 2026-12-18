"""Platform-authenticated API for the petitGombo browser back office."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.api import staff_views
from apps.accounts.models import Device, Role
from apps.accounts.platform_permissions import IsPlatformAdmin, require_fresh_proof
from apps.accounts.platform_sso import PlatformAdminAuthentication
from apps.accounts.services import staff_auth
from apps.audit.services import record

User = get_user_model()
STAFF_GROUPS = ("enrolment_agent", "verification_agent", "offer_moderator", "catalogue_manager")


class StaffCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(min_length=8, max_length=200, trim_whitespace=False, write_only=True)
    groups = serializers.ListField(child=serializers.ChoiceField(choices=STAFF_GROUPS), allow_empty=True)


class StaffUpdateSerializer(serializers.Serializer):
    is_active = serializers.BooleanField(required=False)
    groups = serializers.ListField(
        child=serializers.ChoiceField(choices=STAFF_GROUPS), required=False, allow_empty=True
    )
    password = serializers.CharField(
        min_length=8, max_length=200, trim_whitespace=False, required=False, write_only=True
    )


class PlatformAdminView(APIView):
    authentication_classes = [PlatformAdminAuthentication]
    permission_classes = [IsPlatformAdmin]


class PlatformEnrolmentQueueView(staff_views.EnrolmentQueueView):
    authentication_classes = [PlatformAdminAuthentication]
    permission_classes = [IsPlatformAdmin, staff_views.CanReview]


class PlatformEnrolmentDetailView(staff_views.EnrolmentDetailView):
    authentication_classes = [PlatformAdminAuthentication]
    permission_classes = [IsPlatformAdmin, staff_views.CanReview]


class _PlatformEnrolmentAction:
    authentication_classes = [PlatformAdminAuthentication]
    permission_classes = [IsPlatformAdmin, staff_views.CanReview]

    def post(self, request, id):
        require_fresh_proof(request)
        return super().post(request, id)


class PlatformEnrolmentApproveView(_PlatformEnrolmentAction, staff_views.EnrolmentApproveView):
    pass


class PlatformEnrolmentRefuseView(_PlatformEnrolmentAction, staff_views.EnrolmentRefuseView):
    pass


class PlatformEnrolmentHoldView(_PlatformEnrolmentAction, staff_views.EnrolmentHoldView):
    pass


class PlatformEnrolmentSendView(staff_views.EnrolmentSendView):
    authentication_classes = [PlatformAdminAuthentication]
    permission_classes = [IsPlatformAdmin, staff_views.CanSend]

    def post(self, request, id):
        require_fresh_proof(request)
        return super().post(request, id)


class StaffAccountsView(PlatformAdminView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        users = User.objects.filter(
            role=Role.STAFF, auth_user_id__isnull=True, is_superuser=False
        ).prefetch_related("groups").order_by("username")
        paginator = PageNumberPagination()
        paginator.page_size = 100
        page = paginator.paginate_queryset(users, request, view=self)
        data = [
            {
                "id": str(user.pk),
                "username": user.username,
                "is_active": user.is_active,
                "groups": sorted(user.groups.values_list("name", flat=True)),
            }
            for user in page
        ]
        return paginator.get_paginated_response(data)

    def post(self, request):
        require_fresh_proof(request)
        serializer = StaffCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        username = data["username"].strip()
        if not username:
            raise serializers.ValidationError({"username": "This field may not be blank."})
        if User.objects.filter(username__iexact=username).exists():
            return Response({"error": "username_taken"}, status=status.HTTP_409_CONFLICT)
        candidate = User(username=username, role=Role.STAFF, is_staff=True)
        try:
            validate_password(data["password"], user=candidate)
        except ValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        groups = list(Group.objects.filter(name__in=data["groups"]))
        try:
            with transaction.atomic():
                candidate.set_password(data["password"])
                candidate.save()
                candidate.groups.set(groups)
                record(request.user, "staff.created", candidate, groups=sorted(data["groups"]))
        except IntegrityError as exc:
            raise APIException("staff_create_failed") from exc
        return Response(_staff_data(candidate), status=status.HTTP_201_CREATED)


class StaffAccountDetailView(PlatformAdminView):
    permission_classes = [IsPlatformAdmin]

    def patch(self, request, user_id):
        require_fresh_proof(request)
        serializer = StaffUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if not serializer.validated_data:
            raise serializers.ValidationError("At least one field is required.")
        user = get_object_or_404(
            User, pk=user_id, role=Role.STAFF, auth_user_id__isnull=True, is_superuser=False
        )
        data = serializer.validated_data
        if "password" in data:
            try:
                validate_password(data["password"], user=user)
            except ValidationError as exc:
                raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        with transaction.atomic():
            if "is_active" in data:
                user.is_active = data["is_active"]
                user.save(update_fields=["is_active"])
            if "groups" in data:
                user.groups.set(Group.objects.filter(name__in=data["groups"]))
            if "password" in data:
                user.set_password(data["password"])
                user.save(update_fields=["password"])
            record(
                request.user,
                "staff.updated",
                user,
                groups=sorted(user.groups.values_list("name", flat=True)),
                active=user.is_active,
            )
        return Response(_staff_data(user))


def _staff_data(user):
    return {
        "id": str(user.pk),
        "username": user.username,
        "is_active": user.is_active,
        "groups": sorted(user.groups.values_list("name", flat=True)),
    }


class StaffDevicesView(PlatformAdminView):
    permission_classes = [IsPlatformAdmin, staff_views.HasStaffPermission("accounts.manage_staff_devices")]

    def get(self, request):
        devices = Device.objects.filter(user__role=Role.STAFF).select_related("user").order_by("-enrolled_at")
        paginator = PageNumberPagination()
        paginator.page_size = 100
        page = paginator.paginate_queryset(devices, request, view=self)
        return paginator.get_paginated_response([_device_data(device) for device in page])


class StaffDeviceActionView(PlatformAdminView):
    permission_classes = [IsPlatformAdmin, staff_views.HasStaffPermission("accounts.manage_staff_devices")]
    action = None

    def post(self, request, device_id):
        require_fresh_proof(request)
        device = get_object_or_404(Device.objects.select_related("user"), pk=device_id, user__role=Role.STAFF)
        try:
            getattr(staff_auth, self.action)(device, admin=request.user)
        except staff_auth.AuthError as exc:
            return Response({"error": exc.code}, status=status.HTTP_409_CONFLICT)
        return Response(_device_data(device))


class StaffDeviceActivateView(StaffDeviceActionView):
    action = "activate_device"


class StaffDeviceRevokeView(StaffDeviceActionView):
    action = "revoke_device"


def _device_data(device):
    return {
        "id": str(device.pk),
        "username": device.user.username,
        "device_model": device.model,
        "platform": device.platform,
        "status": device.status,
        "enrolled_at": device.enrolled_at,
        "revoked_at": device.revoked_at,
    }
