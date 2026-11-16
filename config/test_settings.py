from .settings import *

# Isolated, disposable database used only by the automated test suite.
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
