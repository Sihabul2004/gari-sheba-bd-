"""WSGI config for MECH Django project (100% POSIX fork-safe for Gunicorn --preload & gthread)."""
import os
import sys
import threading

from django.core.wsgi import get_wsgi_application
from django.db import connections
from django.urls import get_resolver

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mech_project.settings")
_django_app = get_wsgi_application()

# Eagerly import all URLs and view modules on the main thread before worker threads serve traffic
_ = get_resolver().url_patterns
# Close any startup DB connections before Gunicorn forks worker processes
connections.close_all()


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


class _ForkSafeWSGIApp:
    """Starts background pool/cache pre-warming inside the actual post-fork worker PID."""

    def __init__(self, inner):
        self._inner = inner
        self._warmed_pid = None
        self._lock = threading.Lock()
        if hasattr(os, "register_at_fork"):
            os.register_at_fork(after_in_child=self._on_child_fork)

    def _on_child_fork(self):
        self._warmed_pid = None
        self._lock = threading.Lock()
        try:
            connections.close_all()
        except Exception:
            pass

    def _ensure_worker_warm(self):
        if "test" in sys.argv:
            return
        pid = os.getpid()
        if self._warmed_pid != pid:
            with self._lock:
                if self._warmed_pid != pid:
                    self._warmed_pid = pid
                    threading.Thread(target=_warm_runtime_caches_async, daemon=True).start()

    def __call__(self, environ, start_response):
        self._ensure_worker_warm()
        return self._inner(environ, start_response)


application = _ForkSafeWSGIApp(_django_app)
