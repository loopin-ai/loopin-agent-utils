"""Checks each request under the protected prefixes against the permission its view declares."""
import logging

from django.conf import settings
from django.http import JsonResponse

from .catalogue import Rule
from .client import AccessClient, AccessRefused, AccessUnavailable

logger = logging.getLogger(__name__)


class AccessMiddleware:
    """Default deny: an untagged view under the prefixes is refused. For a tagged one it asks the
    access service (through the client's cache), sets `request.access`, and lets the request through
    only if the user holds every permission the view needs.

    Put it after the CORS middleware, which answers preflight requests before they get here."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.conf = settings.LOOPIN_AGENT
        self.client = AccessClient(self.conf['URL'], self.conf['AGENT_KEY'])

    def __call__(self, request):
        return self.get_response(request)

    @staticmethod
    def refuse(status, code, message, **extra):
        return JsonResponse({'error': message, 'code': code, **extra}, status=status)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.path.startswith(tuple(self.conf['PREFIXES'])):
            return None
        rule = Rule.of(view_func, request.method)
        if rule is None:
            logger.error('%s %s declares no permission', request.method, request.path)
            return self.refuse(403, 'permission_not_declared', 'This endpoint has no declared permission.')
        if rule.public:
            return None

        parts = request.META.get('HTTP_AUTHORIZATION', '').split()
        if len(parts) != 2 or parts[0].lower() != 'bearer':
            return self.refuse(401, 'invalid_token', 'Sign in required.')
        try:
            access = self.client.get_access(parts[1])
            request.access = access
        except AccessRefused as e:
            return self.refuse(e.status, e.code, e.detail)
        except AccessUnavailable as e:
            return self.refuse(503, 'access_unavailable', str(e))

        missing = rule.missing(access)
        if missing:
            return self.refuse(403, 'permission_denied', 'You do not have permission to do that.', permission=missing[0])
        return None

