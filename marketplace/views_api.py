"""Django API View Entry Points for Admin & Fallback Routes."""
from django.views.decorators.csrf import csrf_exempt
from marketplace.django_handler import DjangoMechHandler


def _dispatch(request):
    return DjangoMechHandler(request).dispatch()


@csrf_exempt
def admin_api_view(request, **_kwargs):
    return _dispatch(request)


@csrf_exempt
def api_fallback_view(request, **_kwargs):
    return _dispatch(request)
