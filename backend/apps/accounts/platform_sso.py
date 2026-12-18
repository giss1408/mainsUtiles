"""Authentication for the platform-admin API. Local staff-device JWTs are not accepted here."""

import uuid
from functools import lru_cache

import httpx
from django.conf import settings
from django.contrib.auth.models import Group
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import APIException, AuthenticationFailed

try:
    from regisse_kit.sso import SsoError, SsoVerifier
except ImportError:  # SSO is unavailable in standalone backend images; the API fails closed.

    class SsoError(Exception):
        pass

    SsoVerifier = None

from apps.accounts.models import Role, User

GROUP_NAME = "petitgombo_platform_admin"


class AuthUnavailable(APIException):
    status_code = 503
    default_detail = "auth_unavailable"
    default_code = "auth_unavailable"


@lru_cache
def verifier():
    if SsoVerifier is None:
        raise AuthUnavailable("sso_kit_missing")
    return SsoVerifier(
        issuer=settings.SSO_ISSUER,
        audience=settings.SSO_AUDIENCE,
        jwks_fetch=_fetch_jwks,
    )


def _fetch_jwks():
    response = httpx.get(settings.SSO_JWKS_URL, timeout=5)
    response.raise_for_status()
    return response.json()


def _active_session(token: str, principal) -> bool:
    response = httpx.post(
        f"{settings.SSO_AUTH_URL.rstrip('/')}/v1/introspect",
        json={"token": token},
        headers={"X-Service-Key": settings.SSO_SERVICE_KEY},
        timeout=3,
    )
    response.raise_for_status()
    claims = response.json()
    return bool(
        claims.get("active")
        and claims.get("sub") == principal.sub
        and claims.get("aud") == settings.SSO_AUDIENCE
        and claims.get("app") == "admin"
        and claims.get("role") == "platform_admin"
        and isinstance(claims.get("amr"), list)
        and "totp" in claims["amr"]
        and claims.get("auth_time") == principal.auth_time
        and not claims.get("must_change_password")
    )


def _local_actor(principal):
    try:
        auth_user_id = uuid.UUID(principal.sub)
    except (ValueError, TypeError, AttributeError) as exc:
        raise AuthenticationFailed("invalid_token") from exc

    actor, _ = User.objects.get_or_create(
        auth_user_id=auth_user_id,
        defaults={
            "username": f"platform-{auth_user_id.hex}",
            "role": Role.STAFF,
            "is_staff": True,
            "is_superuser": False,
        },
    )
    if actor.role != Role.STAFF or not actor.is_staff or not actor.is_active or actor.is_superuser:
        raise AuthenticationFailed("invalid_staff_link")
    try:
        group = Group.objects.get(name=GROUP_NAME)
    except Group.DoesNotExist as exc:
        raise AuthUnavailable("platform_admin_permissions_missing") from exc
    if not actor.groups.filter(pk=group.pk).exists() or actor.groups.count() != 1:
        actor.groups.set([group])
    return actor


class PlatformAdminAuthentication(BaseAuthentication):
    """Verify audience, role, app, TOTP and live session before mapping to a local audit actor."""

    def authenticate_header(self, request):
        return "Bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if parts[0].lower() != b"bearer" or len(parts) != 2:
            raise AuthenticationFailed("invalid_token")
        if not settings.SSO_ENABLED:
            raise AuthUnavailable("sso_not_configured")
        try:
            token = parts[1].decode("ascii")
            principal = verifier().verify(token)
            if (
                principal.role != "platform_admin"
                or principal.app != "admin"
                or not isinstance(principal.amr, list)
                or "totp" not in principal.amr
                or principal.must_change_password
            ):
                raise AuthenticationFailed("invalid_token")
            if not _active_session(token, principal):
                raise AuthenticationFailed("session_inactive")
        except AuthenticationFailed:
            raise
        except (SsoError, httpx.HTTPError, ValueError, UnicodeDecodeError) as exc:
            if isinstance(exc, httpx.HTTPError):
                raise AuthUnavailable() from exc
            raise AuthenticationFailed("invalid_token") from exc
        return _local_actor(principal), principal
