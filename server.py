"""Minimal entrypoint shim: delegates to Gunicorn on Linux/Render or Django runserver locally."""
import os
import shutil
import sys


def main():
    host = os.environ.get("HOST", "0.0.0.0")
    port = str(os.environ.get("PORT", "8080"))
    threads = str(max(4, int(os.environ.get("WEB_THREADS", "8") or "8")))
    gunicorn_bin = shutil.which("gunicorn")
    if os.name != "nt" and gunicorn_bin:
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
                threads,
                "--keep-alive",
                "65",
                "--timeout",
                "60",
            ],
        )
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mech_project.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line([sys.argv[0], "runserver", f"{host}:{port}"])


if __name__ == "__main__":
    main()
