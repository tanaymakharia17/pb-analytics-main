"""ASGI entry point for the django-query container."""
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "api.settings")
os.environ["DJANGO_URLCONF"] = "api.urls_query"

from django.conf import settings  # noqa: E402

settings.ROOT_URLCONF = "api.urls_query"

from django.core.asgi import get_asgi_application  # noqa: E402

application = get_asgi_application()
