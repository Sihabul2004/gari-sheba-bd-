import os
import sys
from django.apps import AppConfig
from django.db.backends.signals import connection_created


def _apply_sqlite_connection_pragmas(sender, connection, **kwargs):
    if getattr(connection, "vendor", None) != "sqlite":
        return
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.execute("PRAGMA temp_store = MEMORY")
        cursor.execute("PRAGMA cache_size = -16000")
        cursor.execute("PRAGMA mmap_size = 67108864")
        cursor.execute("PRAGMA busy_timeout = 10000")


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "MECH Core Domain & Database"

    def ready(self):
        connection_created.connect(
            _apply_sqlite_connection_pragmas,
            dispatch_uid="mech_sqlite_connection_pragmas",
        )
        # Skip automatic DDL bootstrap during offline/migration management commands
        if len(sys.argv) >= 2 and sys.argv[1] in ("collectstatic", "makemigrations", "migrate", "showmigrations", "inspectdb", "check"):
            return
        from core.db import DATA_DIR, init_db
        os.makedirs(DATA_DIR, exist_ok=True)
        init_db()
