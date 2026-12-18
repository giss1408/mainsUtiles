from django.db import connection
from django.http import JsonResponse


def healthz(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})


def readyz(request):
    """Readiness for monitoring: 503 when the database does not answer.

    Names the dependency, never the error.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # noqa: BLE001  (any failure means "not ready")
        return JsonResponse({"status": "degraded", "checks": {"db": "down"}}, status=503)
    return JsonResponse({"status": "ok", "checks": {"db": "ok"}})
