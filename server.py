"""MECH Django WSGI Server Launcher (Local Dev, Windows/Linux & Automated Test Runner)."""
import os
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mech_project.settings")

from mech_project.wsgi import application  # noqa: E402


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True


class _MechWSGIRequestHandler(WSGIRequestHandler):
    server_version = "MECH"
    sys_version = ""

    def version_string(self):
        return "MECH"

    def log_message(self, format, *args):
        pass


def main():
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    server = _ThreadingWSGIServer((host, port), _MechWSGIRequestHandler)
    server.set_app(application)
    print(f"MECH Django server listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
