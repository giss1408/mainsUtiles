"""SSO-protected review endpoints for the browser console."""

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.api.errors import error_response
from apps.accounts.permissions import HasStaffPermission
from apps.accounts.platform_permissions import IsPlatformAdmin, require_fresh_proof
from apps.accounts.platform_sso import PlatformAdminAuthentication
from apps.verification.models import UNDECIDED, AddressProof, HomeLocation, IdentityVerification, Status
from apps.verification.services import review
from apps.verification.services.encryption import decrypt_text
from apps.verification.services.submissions import VerificationError, location_coordinates
from apps.verification.services.tiers import current_record


class ReviewFilterSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=["pending", "all", *(value for value, _ in Status.choices)], required=False
    )


class IdentityDecisionSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    date_of_birth = serializers.DateField()
    document_number = serializers.CharField(max_length=80)
    document_expires_on = serializers.DateField()


class AddressDecisionSerializer(serializers.Serializer):
    holder_name = serializers.CharField(max_length=150)
    reference_number = serializers.CharField(max_length=100)
    issued_on = serializers.DateField()
    name_matches = serializers.BooleanField()
    address_consistent = serializers.BooleanField()
    location_id = serializers.UUIDField()


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)
    refuse_location = serializers.BooleanField(required=False, default=False)


class PlatformReviewView(APIView):
    authentication_classes = [PlatformAdminAuthentication]
    permission_classes = [IsPlatformAdmin]


class ReviewQueuePagination(PageNumberPagination):
    page_size = 20


def _no_store(response):
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _status_filter(request):
    serializer = ReviewFilterSerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    selected = serializer.validated_data.get("status", "pending")
    if selected == "all":
        return None
    if selected == "pending":
        return UNDECIDED
    return (selected,)


def _error(exc):
    if exc.code == "forbidden":
        return Response({"error": exc.code}, status=status.HTTP_403_FORBIDDEN)
    if exc.code == "invalid_state":
        return Response({"error": exc.code}, status=status.HTTP_409_CONFLICT)
    return error_response(exc.code)


def _review_base(record):
    return {
        "id": str(record.pk),
        "phone": record.user.phone,
        "status": record.status,
        "flags": record.flags,
        "reason": record.reason,
        "created_at": record.created_at,
    }


class IdentityQueueView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]

    def get(self, request):
        statuses = _status_filter(request)
        records = IdentityVerification.objects.select_related("user").order_by("created_at")
        if statuses is not None:
            records = records.filter(status__in=statuses)
        paginator = ReviewQueuePagination()
        page = paginator.paginate_queryset(records, request, view=self)
        response = paginator.get_paginated_response([
            {
                **_review_base(record),
                "document_type": record.document_type,
            }
            for record in page
        ])
        return _no_store(response)


class AddressQueueView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]

    def get(self, request):
        statuses = _status_filter(request)
        records = AddressProof.objects.select_related("user").order_by("created_at")
        if statuses is not None:
            records = records.filter(status__in=statuses)
        paginator = ReviewQueuePagination()
        page = paginator.paginate_queryset(records, request, view=self)
        response = paginator.get_paginated_response([
            {
                **_review_base(record),
                "document_type": record.document_type,
                "commune": record.commune,
                "quartier": record.quartier,
            }
            for record in page
        ])
        return _no_store(response)


class IdentityDetailView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]

    def get(self, request, record_id):
        require_fresh_proof(request)
        record = get_object_or_404(
            IdentityVerification.objects.select_related("user", "front", "back", "selfie"), pk=record_id
        )
        try:
            review.open_for_review(record, staff=request.user)
            review.record_view(record, staff=request.user)
        except VerificationError as exc:
            return _error(exc)
        return _no_store(Response({
            **_review_base(record),
            "document_type": record.document_type,
            "photos": [
                {"id": str(photo.pk), "kind": photo.kind, "label": photo.get_kind_display()}
                for photo in (record.front, record.back, record.selfie)
            ],
        }))


class AddressDetailView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]

    def get(self, request, record_id):
        require_fresh_proof(request)
        record = get_object_or_404(
            AddressProof.objects.select_related("user", "photo"), pk=record_id
        )
        try:
            review.open_for_review(record, staff=request.user)
            review.record_view(record, staff=request.user)
        except VerificationError as exc:
            return _error(exc)

        identity = current_record(IdentityVerification, record.user)
        position = None
        location = current_record(HomeLocation, record.user)
        if location is not None and location.status in (*UNDECIDED, Status.CONFIRMED):
            lat, lng = location_coordinates(location)
            position = {
                "id": str(location.pk) if location.status in UNDECIDED else "",
                "lat": str(lat),
                "lng": str(lng),
                "accuracy_m": location.accuracy_m,
                "mock": location.mock_location,
                "map_url": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lng}#map=17/{lat}/{lng}",
            }
        return _no_store(Response({
            **_review_base(record),
            "document_type": record.document_type,
            "commune": record.commune,
            "quartier": record.quartier,
            "photo": {"id": str(record.photo.pk), "kind": record.photo.kind},
            "identity_name": (
                decrypt_text(identity.full_name)
                if identity is not None and identity.status == Status.CONFIRMED
                else None
            ),
            "position": position,
        }))


class IdentityConfirmView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]
    def post(self, request, record_id):
        require_fresh_proof(request)
        record = get_object_or_404(IdentityVerification, pk=record_id)
        serializer = IdentityDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            review.confirm_identity(record, staff=request.user, **serializer.validated_data)
        except VerificationError as exc:
            return _error(exc)
        return _no_store(Response(_review_base(record)))


class IdentityRefuseView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]

    def post(self, request, record_id):
        require_fresh_proof(request)
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = get_object_or_404(IdentityVerification, pk=record_id)
        try:
            review.refuse_identity(record, staff=request.user, reason=serializer.validated_data["reason"])
        except VerificationError as exc:
            return _error(exc)
        return _no_store(Response(_review_base(record)))


class AddressConfirmView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]

    def post(self, request, record_id):
        require_fresh_proof(request)
        serializer = AddressDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = get_object_or_404(AddressProof, pk=record_id)
        try:
            review.confirm_address(record, staff=request.user, **serializer.validated_data)
        except VerificationError as exc:
            return _error(exc)
        return _no_store(Response(_review_base(record)))


class AddressRefuseView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.review_verification")]

    def post(self, request, record_id):
        require_fresh_proof(request)
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = get_object_or_404(AddressProof, pk=record_id)
        try:
            review.refuse_address(
                record,
                staff=request.user,
                reason=serializer.validated_data["reason"],
                refuse_location=serializer.validated_data["refuse_location"],
            )
        except VerificationError as exc:
            return _error(exc)
        return _no_store(Response(_review_base(record)))


class IdentityPhotoView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.view_verification_photo")]

    def get(self, request, record_id, photo_id):
        require_fresh_proof(request)
        record = get_object_or_404(
            IdentityVerification.objects.select_related("front", "back", "selfie"), pk=record_id
        )
        photo = next(
            (item for item in (record.front, record.back, record.selfie) if item.pk == photo_id), None
        )
        if photo is None:
            raise Http404
        return self._response(photo, request.user)

    @staticmethod
    def _response(photo, staff):
        try:
            data = review.read_photo(photo, staff=staff)
        except VerificationError as exc:
            return _error(exc)
        response = HttpResponse(data, content_type="image/jpeg")
        response["X-Content-Type-Options"] = "nosniff"
        return _no_store(response)


class AddressPhotoView(PlatformReviewView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("verification.view_verification_photo")]

    def get(self, request, record_id, photo_id):
        require_fresh_proof(request)
        record = get_object_or_404(
            AddressProof.objects.select_related("photo"), pk=record_id, photo_id=photo_id
        )
        return IdentityPhotoView._response(record.photo, request.user)
