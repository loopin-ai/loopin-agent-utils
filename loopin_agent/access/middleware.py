"""Checks each request under the protected prefixes against the permission its view declares."""
import logging

from django.conf import settings
from django.http import JsonResponse

from .catalogue import Rule
from .client import AccessClient, AccessRefused, AccessUnavailable
from .fields import current_access

logger = logging.getLogger(__name__)


class AccessMiddleware:
    """Default deny: an untagged view under the prefixes is refused. For a tagged one it asks the
    access service (through the client's cache), sets `request.access`, and lets the request through
    only if the user's company has every feature the view needs (@requires_feature) and the user holds
    every permission it needs.

    Put it after the CORS middleware, which answers preflight requests before they get here."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.conf = settings.LOOPIN_AGENT
        self.client = AccessClient(self.conf['URL'], self.conf['AGENT_KEY'])

    def __call__(self, request):
        token = current_access.set(None)  # has_feature and setting_value read this request's answer
        try:
            response = self.get_response(request)
        finally:
            current_access.reset(token)
        if response.status_code >= 400:
            # The action did not happen, so give back any grant use spent for it.
            for token, grant_id in getattr(request, 'loopin_spent', ()):
                try:
                    self.client.release(token, grant_id)
                except (AccessRefused, AccessUnavailable) as e:
                    logger.warning('Could not release grant %s: %s', grant_id, e)
        return response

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
            request.loopin_client = self.client  # for spend()
            current_access.set(access)
        except AccessRefused as e:
            return self.refuse(e.status, e.code, e.detail)
        except AccessUnavailable as e:
            return self.refuse(503, 'access_unavailable', str(e))

        needs = Rule.of(view_func, request.method, 'loopin_features')
        off = [key for key in (needs.features if needs else ()) if key not in access.features]
        if off:
            return self.refuse(403, 'feature_off', 'Your company does not have this.', feature=off[0])

        missing = [code for code in rule.codes if code not in access.permissions]
        if not missing:
            return None

        # Permissions the user does not hold can be covered by temporary grants, but only all or none.
        uncovered = [code for code in missing if code not in access.grants]
        if uncovered:
            return self.refuse(403, 'permission_denied', 'You do not have permission to do that.',
                               permission=uncovered[0], requestable=uncovered[0] in access.requestable)
        request.loopin_spent = []  # (token, grant id); released in __call__ if the response is an error
        for code in missing:
            try:
                grant = self.client.consume(parts[1], code)
            except AccessRefused as e:
                if e.code == 'no_grant':
                    return self.refuse(403, 'permission_denied', 'You do not have permission to do that.',
                                       permission=code, requestable=code in access.requestable)
                return self.refuse(e.status, e.code, e.detail)
            except AccessUnavailable as e:
                return self.refuse(503, 'access_unavailable', str(e))
            request.loopin_spent.append((parts[1], grant['id']))
        return None

