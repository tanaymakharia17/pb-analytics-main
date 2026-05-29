"""URL routes for the django-ingest service. Ingest-only — no query, no admin."""
from django.urls import path

from analytics.views import healthz_ingest, ingest, ingest_noop

urlpatterns = [
    path("v1/ingest", ingest, name="ingest"),
    path("v1/noop", ingest_noop, name="ingest_noop"),
    path("healthz", healthz_ingest, name="healthz"),
]
