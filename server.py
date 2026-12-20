"""MECH Django WSGI Server Launcher (Persistent ThreadPool for warm DB connections)."""
from concurrent.futures import ThreadPoolExecutor
import os
import threading
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mech_project.settings")

from mech_project.wsgi import application  # noqa: E402


def _ensure_django_system_tables():
    """Ensure auth/session/migration tables exist on pre-Django databases using --fake-initial."""
    from django.core.management import call_command
    from django.db import connection, connections

    existing = set(connection.introspection.table_names())
    if "auth_user" not in existing or "django_session" not in existing or "django_migrations" not in existing:
        print("Bootstrapping Django auth/session tables with migrate --fake-initial...")
        call_command("migrate", fake_initial=True, interactive=False, verbosity=1)
    connections.close_all()


class _PooledWSGIServer(WSGIServer):
    """Reuses a fixed pool of worker threads so Django thread-local DB connections stay warm."""

    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, server_address, RequestHandlerClass, max_workers=12):
        super().__init__(server_address, RequestHandlerClass)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="mech-wsgi")

    def process_request_thread(self, request, client_address):
        from django.db import close_old_connections

        try:
            close_old_connections()
            self.finish_request(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)

    def process_request(self, request, client_address):
        self._pool.submit(self.process_request_thread, request, client_address)

    def server_close(self):
        super().server_close()
        self._pool.shutdown(wait=False)


def _prewarm_worker_pool(server, count=6):
    """Warm DB connections across WSGI & read pools plus public hot caches right after boot."""

    def _warm_all():
        barrier = threading.Barrier(count)

        def _warm_one():
            try:
                barrier.wait(timeout=4.0)
            except Exception:
                pass
            try:
                from django.db import close_old_connections, connection
                close_old_connections()
                connection.ensure_connection()
            except Exception:
                pass

        futs = [server._pool.submit(_warm_one) for _ in range(count)]
        for f in futs:
            try:
                f.result(timeout=10)
            except Exception:
                pass
        try:
            from core.services import prewarm_db_read_pool
            prewarm_db_read_pool()
        except Exception:
            pass
        try:
            from django.test import RequestFactory
            from marketplace.views_public import home_bootstrap_view
            rf = RequestFactory()
            req = rf.get("/api/bootstrap")
            req.session = {}
            home_bootstrap_view(req)
        except Exception:
            pass

    threading.Thread(target=_warm_all, daemon=True).start()


class _MechWSGIRequestHandler(WSGIRequestHandler):
    server_version = "MECH"
    sys_version = ""

    def version_string(self):
        return "MECH"

    def address_string(self):
        return self.client_address[0]

    def log_message(self, format, *args):
        pass


def main():
    import shutil

    _ensure_django_system_tables()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    workers = max(4, int(os.environ.get("WEB_THREADS", "16") or "16"))

    # On Linux/Render, prefer Gunicorn (HTTP/1.1 persistent keep-alive + gthread pool)
    gunicorn_bin = shutil.which("gunicorn")
    if os.name != "nt" and gunicorn_bin and os.environ.get("MECH_FORCE_WSGIREF") != "1":
        print(f"Starting Gunicorn HTTP/1.1 keep-alive server on {host}:{port} (threads={workers})...")
        os.execvp(
            gunicorn_bin,
            [
                gunicorn_bin,
                "mech_project.wsgi:application",
                "--bind",
                f"{host}:{port}",
                "--workers",
                "1",
                "--threads",
                str(workers),
                "--keep-alive",
                "65",
                "--timeout",
                "60",
            ],
        )

    server = _PooledWSGIServer((host, port), _MechWSGIRequestHandler, max_workers=workers)
    server.set_app(application)
    _prewarm_worker_pool(server, count=min(6, workers))
    print(f"MECH Django server listening on http://{host}:{port} (persistent pool={workers})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
