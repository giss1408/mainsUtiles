from rest_framework.permissions import BasePermission

from apps.accounts.platform_sso import SsoError


class IsPlatformAdmin(BasePermission):
    """Only a live platform SSO principal may use this browser back-office API."""

    def has_permission(self, request, view):
        principal = getattr(request, "auth", None)
        user = getattr(request, "user", None)
        return bool(
            principal
            and principal.role == "platform_admin"
            and principal.app == "admin"
            and user
            and user.is_authenticated
            and user.role == "staff"
            and user.is_staff
        )


def require_fresh_proof(request, max_age_seconds=300):
    from rest_framework.exceptions import PermissionDenied

    try:
        request.auth.require_step_up(max_age_seconds=max_age_seconds, amr="totp")
    except SsoError as exc:
        if exc.code == "step_up_required":
            raise PermissionDenied("step_up_required") from exc
        raise
