from django.http import JsonResponse
from django.urls import path
from django.views.decorators.cache import never_cache

from . import public, signed_in


@public
def health(request):
    return JsonResponse({'status': 'ok'})


@signed_in
@never_cache
def access(request):
    """What the signed-in user may do here, for the agent's own frontend. The same answer the service
    gives, with the permissions and requestable codes as sorted lists."""
    a = request.access
    return JsonResponse({'user': a.user, 'company': a.company, 'role': a.role, 'is_company_admin': a.is_company_admin,
                         'permissions': sorted(a.permissions), 'requestable': sorted(a.requestable),
                         'grants': a.grants, 'expires_at': a.expires_at,
                         'features': sorted(a.features), 'settings': a.settings})


urlpatterns = [
    path('health/', health),
    path('access/', access),
]
