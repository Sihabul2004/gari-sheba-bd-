import os
import sys
from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "MECH Core Domain & Database"

    def ready(self):
        # Skip automatic DDL bootstrap during offline/migration management commands
        if len(sys.argv) >= 2 and sys.argv[1] in ("collectstatic", "makemigrations", "migrate", "showmigrations", "inspectdb", "check"):
            return
        from core.db import DATA_DIR, init_db
        os.makedirs(DATA_DIR, exist_ok=True)
        init_db()
