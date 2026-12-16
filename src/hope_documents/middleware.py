import logging
from collections.abc import Callable

from django.http import HttpRequest, HttpResponseBase, HttpResponseRedirect

from hope_documents.exceptions import FlowTimeoutError

logger = logging.getLogger(__name__)


class AdminCspMiddleware:
    """Strip 'unsafe-eval' from CSP headers on non-admin responses.

    The base CSP config includes 'unsafe-eval' in default-src because the
    Django/Unfold admin requires it. This middleware removes it for every
    non-admin path so the rest of the app runs under a stricter policy.
    """

    _EVAL = "'unsafe-eval'"
    _HEADERS = ("Content-Security-Policy", "Content-Security-Policy-Report-Only")

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        response = self.get_response(request)
        if not request.path.startswith("/admin/"):
            for header in self._HEADERS:
                if header in response:
                    response[header] = " ".join(t for t in response[header].split() if t != self._EVAL)
        return response


class ExceptionHandlerMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        return self.get_response(request)

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponseRedirect | None:
        if isinstance(exception, FlowTimeoutError):
            logger.warning(f"Object not found for request: {request.path}")
            return HttpResponseRedirect("/")
        return None
