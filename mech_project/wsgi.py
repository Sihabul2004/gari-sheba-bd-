"""WSGI config for MECH Django project (used by Gunicorn on Render & server.py)."""
import os
import sys
import threading

from django.core.wsgi import get_wsgi_application
from django.urls import get_resolver

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mech_project.settings")
application = get_wsgi_application()

# Eagerly import all URLs and view modules on the main thread before worker threads serve traffic
# (prevents Python _ModuleLock concurrent import deadlocks under multi-threaded Gunicorn gthread).
_ = get_resolver().url_patterns


def _warm_runtime_caches_async():
    try:
        from core.services import prewarm_db_read_pool

        prewarm_db_read_pool()
    except Exception:
        pass
    try:
        from django.test import RequestFactory
        from marketplace.views_public import build_home_bootstrap_dict

        rf = RequestFactory()
        req = rf.get("/")
        req.session = {}
        build_home_bootstrap_dict(req)
    except Exception:
        pass


if "test" not in sys.argv:
    threading.Thread(target=_warm_runtime_caches_async, daemon=True).start()
