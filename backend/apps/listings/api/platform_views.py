"""SSO-protected offer moderation and catalogue APIs for the browser console."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.api.errors import error_response
from apps.accounts.permissions import HasStaffPermission
from apps.accounts.platform_permissions import IsPlatformAdmin, require_fresh_proof
from apps.accounts.platform_sso import PlatformAdminAuthentication
from apps.audit.services import record
from apps.listings.models import ModerationTerm, Offer, OfferCategory
from apps.listings.services import moderation
from apps.listings.services.moderation import ModerationError

FLAG_TEXT = {
    "pay_high": "Rémunération très au-dessus de la catégorie.",
    "pay_low": "Rémunération en dessous de la catégorie.",
    "contact_details": "Numéro de téléphone ou e-mail dans la précision.",
    "appearance": "Mention de l'âge, du genre ou de l'apparence.",
    "travel": "Mention de voyage, de logement ou de l'étranger.",
    "empty_home": "Indique que le domicile sera vide.",
    "off_platform": "Propose un contact hors de l'application.",
    "first_offer": "Première offre de ce compte.",
}


class PlatformView(APIView):
    authentication_classes = [PlatformAdminAuthentication]
    permission_classes = [IsPlatformAdmin]


class OfferQueuePagination(PageNumberPagination):
    page_size = 20


class OfferFilterSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=["in_review", "all", *(value for value, _ in Offer.Status.choices)], required=False
    )


class RefuseOfferSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


class OfferCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = OfferCategory
        fields = [
            "id",
            "name",
            "duties",
            "durations_minutes",
            "suggested_pay_min",
            "suggested_pay_max",
            "active",
            "position",
        ]


class ModerationTermSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModerationTerm
        fields = ["id", "text", "kind"]


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "conflict"
    default_code = "conflict"


def _no_store(response):
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _offer_data(offer):
    return {
        "id": str(offer.pk),
        "phone": offer.author.phone,
        "category_name": offer.category_name or offer.category.name,
        "duties": offer.duties,
        "starts_at": offer.starts_at,
        "duration_minutes": offer.duration_minutes,
        "pay_xof": offer.pay_xof,
        "note": offer.note,
        "commune": offer.commune,
        "quartier": offer.quartier,
        "status": offer.status,
        "flags": offer.flags,
        "flag_texts": [FLAG_TEXT.get(flag, flag) for flag in offer.flags],
        "reason": offer.reason,
        "sent_at": offer.sent_at,
        "created_at": offer.created_at,
    }


def _offer_status_filter(request):
    serializer = OfferFilterSerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    selected = serializer.validated_data.get("status", "in_review")
    if selected == "all":
        return None
    return selected


class OfferQueueView(PlatformView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("listings.view_offer")]

    def get(self, request):
        selected = _offer_status_filter(request)
        offers = Offer.objects.select_related("author", "category").order_by("sent_at", "created_at")
        if selected is not None:
            offers = offers.filter(status=selected)
        paginator = OfferQueuePagination()
        page = paginator.paginate_queryset(offers, request, view=self)
        return _no_store(paginator.get_paginated_response([_offer_data(offer) for offer in page]))


class OfferDetailView(PlatformView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("listings.view_offer")]

    def get(self, request, offer_id):
        require_fresh_proof(request)
        offer = get_object_or_404(Offer.objects.select_related("author", "category"), pk=offer_id)
        return _no_store(Response(_offer_data(offer)))


class OfferActionView(PlatformView):
    permission_classes = [IsPlatformAdmin, HasStaffPermission("listings.moderate_offer")]
    action = ""

    def post(self, request, offer_id):
        require_fresh_proof(request)
        offer = get_object_or_404(Offer.objects.select_related("author", "category"), pk=offer_id)
        try:
            if self.action == "publish":
                moderation.publish(offer, staff=request.user)
            else:
                serializer = RefuseOfferSerializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                moderation.refuse(
                    offer, staff=request.user, reason=serializer.validated_data["reason"]
                )
        except ModerationError as exc:
            return error_response(exc.code)
        return _no_store(Response(_offer_data(offer)))


class OfferPublishView(OfferActionView):
    action = "publish"


class OfferRefuseView(OfferActionView):
    action = "refuse"


class CatalogueView(PlatformView):
    permission_classes = [
        IsPlatformAdmin,
        HasStaffPermission("listings.view_offercategory"),
        HasStaffPermission("listings.view_moderationterm"),
    ]

    def get(self, request):
        categories = OfferCategory.objects.order_by("position", "name")
        terms = ModerationTerm.objects.order_by("kind", "text")
        return Response({
            "categories": OfferCategorySerializer(categories, many=True).data,
            "terms": ModerationTermSerializer(terms, many=True).data,
            "term_kinds": [{"value": value, "label": label} for value, label in ModerationTerm.Kind.choices],
        })


class _CatalogueActions(PlatformView):
    model = None
    serializer_class = None

    def _require(self, request, action):
        from rest_framework.exceptions import PermissionDenied

        if not request.user.has_perm(f"listings.{action}_{self.model._meta.model_name}"):
            raise PermissionDenied("forbidden")

    def _save(self, request, instance=None):
        action = "change" if instance else "add"
        self._require(request, action)
        serializer = self.serializer_class(instance, data=request.data, partial=instance is not None)
        serializer.is_valid(raise_exception=True)
        if instance and not serializer.validated_data:
            raise serializers.ValidationError("At least one field is required.")
        if instance:
            for field, value in serializer.validated_data.items():
                setattr(instance, field, value)
            obj = instance
        else:
            obj = self.model(**serializer.validated_data)
        try:
            with transaction.atomic():
                obj.full_clean()
                obj.save()
                record(
                    request.user,
                    f"catalogue.{action}",
                    obj,
                    fields=serializer.validated_data,
                )
        except ValidationError as exc:
            raise serializers.ValidationError(exc.message_dict or exc.messages) from exc
        except IntegrityError as exc:
            raise Conflict("duplicate_catalogue_entry") from exc
        code = status.HTTP_201_CREATED if action == "add" else status.HTTP_200_OK
        return Response(self.serializer_class(obj).data, status=code)

    def _delete(self, request, obj):
        self._require(request, "delete")
        try:
            with transaction.atomic():
                record(request.user, "catalogue.deleted", obj)
                obj.delete()
        except ProtectedError as exc:
            raise Conflict("catalogue_item_in_use") from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class OfferCategoriesView(_CatalogueActions):
    model = OfferCategory
    serializer_class = OfferCategorySerializer

    def post(self, request):
        require_fresh_proof(request)
        return self._save(request)


class OfferCategoryDetailView(_CatalogueActions):
    model = OfferCategory
    serializer_class = OfferCategorySerializer

    def patch(self, request, item_id):
        require_fresh_proof(request)
        return self._save(request, get_object_or_404(self.model, pk=item_id))

    def delete(self, request, item_id):
        require_fresh_proof(request)
        return self._delete(request, get_object_or_404(self.model, pk=item_id))


class ModerationTermsView(_CatalogueActions):
    model = ModerationTerm
    serializer_class = ModerationTermSerializer

    def post(self, request):
        require_fresh_proof(request)
        return self._save(request)


class ModerationTermDetailView(_CatalogueActions):
    model = ModerationTerm
    serializer_class = ModerationTermSerializer

    def patch(self, request, item_id):
        require_fresh_proof(request)
        return self._save(request, get_object_or_404(self.model, pk=item_id))

    def delete(self, request, item_id):
        require_fresh_proof(request)
        return self._delete(request, get_object_or_404(self.model, pk=item_id))
