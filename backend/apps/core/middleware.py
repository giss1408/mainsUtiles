from django.http import HttpResponse
from django.utils.cache import patch_vary_headers


class ConsoleCorsMiddleware:
    """Allow the configured browser console origins to call the bearer-token API."""

    methods = "GET, POST, PATCH, PUT, DELETE, OPTIONS"
    headers = "Authorization, Content-Type"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get("Origin")
        if request.method == "OPTIONS" and request.headers.get("Access-Control-Request-Method"):
            requested_method = request.headers["Access-Control-Request-Method"]
            if origin not in self._origins() or requested_method not in self.methods.split(", "):
                return HttpResponse(status=403)
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)

        if request.path.startswith("/api/v1/admin/petitgombo/"):
            response["Cache-Control"] = "no-store"
            response["Pragma"] = "no-cache"
        if origin in self._origins():
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Methods"] = self.methods
            response["Access-Control-Allow-Headers"] = self.headers
            response["Access-Control-Max-Age"] = "600"
        patch_vary_headers(response, ("Origin",))
        return response

    @staticmethod
    def _origins():
        from django.conf import settings

        return settings.CONSOLE_CORS_ORIGINS
