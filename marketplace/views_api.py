"""Django API View Entry Points for Public, Auth, Customer, Workshop & Admin Routes."""
from django.views.decorators.csrf import csrf_exempt
from marketplace.django_handler import DjangoMechHandler


def _dispatch(request):
    return DjangoMechHandler(request).dispatch()


@csrf_exempt
def public_api_view(request, **_kwargs):
    return _dispatch(request)


@csrf_exempt
def auth_api_view(request, **_kwargs):
    return _dispatch(request)


@csrf_exempt
def customer_api_view(request, **_kwargs):
    return _dispatch(request)


@csrf_exempt
def booking_api_view(request, **_kwargs):
    return _dispatch(request)


@csrf_exempt
def workshop_api_view(request, **_kwargs):
    return _dispatch(request)


@csrf_exempt
def admin_api_view(request, **_kwargs):
    return _dispatch(request)


@csrf_exempt
def api_fallback_view(request, **_kwargs):
    return _dispatch(request)
