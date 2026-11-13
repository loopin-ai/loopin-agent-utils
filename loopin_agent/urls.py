from django.http import JsonResponse
from django.urls import path

from . import public


@public
def health(request):
    return JsonResponse({'status': 'ok'})


urlpatterns = [
    path('health/', health),
]
