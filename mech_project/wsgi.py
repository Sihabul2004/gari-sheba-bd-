"""WSGI config for MECH Django project (used by Gunicorn on Render & server.py)."""
import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mech_project.settings")
application = get_wsgi_application()
