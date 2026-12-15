"""Django API Fallback Route (Deleted in Phase 4 Cleanup)."""
from django.views.decorators.csrf import csrf_exempt
from marketplace.django_handler import DjangoMechHandler


def _dispatch(request):
    return DjangoMechHandler(request).dispatch()


@csrf_exempt
def api_fallback_view(request, **_kwargs):
    return _dispatch(request)
