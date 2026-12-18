import uuid
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from apps.accounts.models import Device, User
from apps.accounts.platform_sso import GROUP_NAME, PlatformAdminAuthentication
from apps.audit.models import AdminAction
from apps.listings.models import Offer, OfferCategory
from apps.verification.models import IdentityVerification, VerificationPhoto

pytestmark = pytest.mark.django_db

PETITGOMBO = "/api/v1/admin/petitgombo"


class PlatformPrincipal:
    role = "platform_admin"
    app = "admin"
    amr = ["pwd", "totp"]
    must_change_password = False

    def __init__(self):
        self.auth_time = int(timezone.now().timestamp())

    def require_step_up(self, *, max_age_seconds, amr):
        assert max_age_seconds == 300
        assert amr == "totp"


@pytest.fixture
def platform_admin(db):
    user = User.objects.create_user(
        username="platform-admin",
        password="not-used",
        role="staff",
        is_staff=True,
        auth_user_id=uuid.uuid4(),
    )
    user.groups.add(Group.objects.get(name=GROUP_NAME))
    return user


@pytest.fixture
def platform_client(api_client, platform_admin):
    api_client.force_authenticate(user=platform_admin, token=PlatformPrincipal())
    return api_client


def test_sso_authentication_links_a_non_superuser_platform_actor(
    monkeypatch, settings, platform_admin
):
    settings.SSO_ENABLED = True
    principal = SimpleNamespace(
        sub=str(platform_admin.auth_user_id),
        role="platform_admin",
        app="admin",
        amr=["pwd", "totp"],
        must_change_password=False,
        auth_time=int(timezone.now().timestamp()),
    )

    class Verifier:
        def verify(self, token):
            assert token == "signed-token"
            return principal

    monkeypatch.setattr("apps.accounts.platform_sso.verifier", lambda: Verifier())
    monkeypatch.setattr("apps.accounts.platform_sso._active_session", lambda token, value: True)
    request = APIRequestFactory().get(
        f"{PETITGOMBO}/staff", HTTP_AUTHORIZATION="Bearer signed-token"
    )

    actor, verified = PlatformAdminAuthentication().authenticate(request)

    assert actor.pk == platform_admin.pk
    assert verified is principal
    assert not actor.is_superuser
    assert list(actor.groups.values_list("name", flat=True)) == [GROUP_NAME]


def test_sso_rejects_a_non_admin_principal(monkeypatch, settings, platform_admin):
    settings.SSO_ENABLED = True
    principal = SimpleNamespace(
        sub=str(platform_admin.auth_user_id),
        role="operator",
        app="admin",
        amr=["pwd", "totp"],
        must_change_password=False,
        auth_time=int(timezone.now().timestamp()),
    )

    class Verifier:
        def verify(self, token):
            return principal

    monkeypatch.setattr("apps.accounts.platform_sso.verifier", lambda: Verifier())
    request = APIRequestFactory().get(
        f"{PETITGOMBO}/staff", HTTP_AUTHORIZATION="Bearer signed-token"
    )

    from rest_framework.exceptions import AuthenticationFailed

    with pytest.raises(AuthenticationFailed):
        PlatformAdminAuthentication().authenticate(request)


def test_platform_staff_update_is_atomic_when_password_validation_fails(platform_client, staff_user):
    response = platform_client.patch(
        f"{PETITGOMBO}/staff/{staff_user.pk}",
        {"is_active": False, "groups": ["offer_moderator"], "password": "password123"},
        format="json",
    )

    staff_user.refresh_from_db()
    assert response.status_code == 400
    assert staff_user.is_active
    assert list(staff_user.groups.values_list("name", flat=True)) == ["enrolment_agent"]
    assert not AdminAction.objects.filter(action="staff.updated").exists()


def test_platform_admin_can_activate_a_local_staff_device(
    platform_client, platform_admin, staff_user
):
    device = Device.objects.create(
        id=uuid.uuid4(),
        user=staff_user,
        public_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        model="Test Phone",
        platform="android",
        status=Device.Status.PENDING,
    )

    response = platform_client.post(f"{PETITGOMBO}/staff-devices/{device.pk}/activate", {}, format="json")

    device.refresh_from_db()
    assert response.status_code == 200
    assert device.status == Device.Status.ACTIVE
    assert AdminAction.objects.filter(action="staff_device.activate", actor=platform_admin).exists()


def test_review_queues_are_paginated_and_never_cached(platform_client):
    now = timezone.now()
    for index in range(21):
        user = User.objects.create_user(
            username=f"householder-{index}",
            role="householder",
            phone=f"+225070000{index:04}",
        )
        photos = [
            VerificationPhoto.objects.create(
                owner=user,
                kind=kind,
                storage_name=f"{uuid.uuid4()}.bin",
                sha256=f"{index:064x}",
                captured_at=now,
            )
            for kind in ("id_front", "id_back", "selfie")
        ]
        IdentityVerification.objects.create(
            user=user,
            front=photos[0],
            back=photos[1],
            selfie=photos[2],
            document_type="cni",
        )

    first = platform_client.get(f"{PETITGOMBO}/verifications/identities?status=all")
    second = platform_client.get(f"{PETITGOMBO}/verifications/identities?status=all&page=2")

    assert first.status_code == 200
    assert first.json()["count"] == 21
    assert len(first.json()["results"]) == 20
    assert first.json()["next"]
    assert len(second.json()["results"]) == 1
    assert second.json()["next"] is None
    assert "no-store" in first["Cache-Control"]


def test_offer_queue_is_paginated_and_never_cached(platform_client):
    author = User.objects.create_user(username="offer-author", role="householder", phone="+2250700009999")
    category = OfferCategory.objects.first()
    now = timezone.now()
    for _ in range(21):
        Offer.objects.create(
            author=author,
            category=category,
            category_name=category.name,
            starts_at=now,
            duration_minutes=60,
            pay_xof=1000,
            status=Offer.Status.IN_REVIEW,
            sent_at=now,
        )

    first = platform_client.get(f"{PETITGOMBO}/offers?status=in_review")
    second = platform_client.get(f"{PETITGOMBO}/offers?status=in_review&page=2")

    assert first.status_code == 200
    assert first.json()["count"] == 21
    assert len(first.json()["results"]) == 20
    assert first.json()["next"]
    assert len(second.json()["results"]) == 1
    assert second.json()["next"] is None
    assert "no-store" in first["Cache-Control"]


def test_platform_cors_allows_only_configured_console_origins(api_client, settings):
    settings.CONSOLE_CORS_ORIGINS = ["https://console.example"]
    allowed = api_client.options(
        f"{PETITGOMBO}/staff",
        HTTP_ORIGIN="https://console.example",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization",
    )
    denied = api_client.options(
        f"{PETITGOMBO}/staff",
        HTTP_ORIGIN="https://attacker.example",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )

    assert allowed.status_code == 204
    assert allowed["Access-Control-Allow-Origin"] == "https://console.example"
    assert allowed["Access-Control-Allow-Headers"] == "Authorization, Content-Type"
    assert denied.status_code == 403
