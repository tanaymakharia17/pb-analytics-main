"""
Catalog + auth models for PagarBook Event Analytics.

Owned by django-query (which serves admin) but readable by django-ingest
(for AppToken auth lookups). Both services share this codebase.
"""
import hashlib
import secrets

from django.db import models


class AppToken(models.Model):
    """Bearer tokens used by ingest clients (load_gen, real apps).
    Stored hashed; the plaintext is shown once at creation time only.
    """
    name = models.CharField(max_length=64, unique=True)
    token_hash = models.CharField(max_length=128, unique=True, db_index=True)
    platform = models.CharField(
        max_length=16,
        choices=[
            ("server", "server"),
            ("android", "android"),
            ("ios", "ios"),
            ("web", "web"),
        ],
        default="server",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "app_tokens"

    def __str__(self) -> str:
        return f"{self.name} ({self.platform})"

    @staticmethod
    def hash_token(plaintext: str) -> str:
        """Hash a plaintext token using SHA-256."""
        return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()

    @classmethod
    def generate(cls) -> str:
        """Generate a new random plaintext token (URL-safe, 32 bytes)."""
        return secrets.token_urlsafe(32)


class EventCatalog(models.Model):
    """Registry of every known event. Ingest accepts only events whose name
    exists here (for source=server) — see ingest view for the policy.
    """
    name = models.CharField(max_length=80, unique=True, db_index=True)
    description = models.TextField()
    source = models.CharField(
        max_length=16,
        choices=[
            ("server", "server"),
            ("client", "client"),
        ],
    )
    owner_team = models.CharField(max_length=64)
    tags = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=[
            ("planned", "planned"),
            ("active", "active"),
            ("deprecated", "deprecated"),
        ],
        default="active",
    )
    sample_payload = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "events_catalog"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class EventSchema(models.Model):
    """Versioned JSON Schema for an event's `properties` field.
    The writer fetches the latest active schema per event and uses it
    to validate incoming events.
    """
    event = models.ForeignKey(
        EventCatalog,
        on_delete=models.CASCADE,
        related_name="schemas",
    )
    version = models.PositiveIntegerField(default=1)
    json_schema = models.JSONField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "event_schemas"
        unique_together = [("event", "version")]
        ordering = ["event", "-version"]

    def __str__(self) -> str:
        return f"{self.event.name} v{self.version}"


class SavedFunnel(models.Model):
    """A user-defined funnel with an ordered list of event names.

    PMs create these from the Funnel page in Streamlit. The funnel compute
    endpoint runs ClickHouse's windowFunnel() against the raw events table
    to produce per-step user counts.
    """
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True, default="")
    steps = models.JSONField()  # ordered list of event_name strings
    window_days = models.PositiveIntegerField(default=7)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "saved_funnels"
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return self.name
