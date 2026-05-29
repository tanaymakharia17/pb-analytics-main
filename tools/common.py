"""
Shared seed/load-gen primitives.

Loads the 151-event catalog from Postgres (the source of truth since the
Amplitude import), generates schema-compliant dummy properties for each
event, and applies a realistic time-shape profile per section.

Used by both:
  - tools/load_gen.py       — HTTP-path smoke test via django-ingest
  - tools/bulk_seed.py      — direct ClickHouse insert for bulk fills

Section profiles are tuned to match real PagarBook usage:
  - attendance fires in sharp shift-change peaks
  - payment/reports/subscription spike at month boundaries
  - help/support stays inside business hours
  - profile events are rare one-offs
  - growth trend 0.65 -> 1.00 across the time range
  - Sunday -60%, Saturday -20%, weekday base
  - Gaussian ±10% noise + occasional festival dip days
"""
from __future__ import annotations

import json
import math
import os
import random
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import psycopg


# ── Env helpers (shared by both tools) ─────────────────────────────────────

def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def load_dotenv() -> None:
    env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())


load_dotenv()

POSTGRES_HOST = _env("POSTGRES_HOST_LOCAL", "localhost")
POSTGRES_PORT = int(_env("POSTGRES_PORT", "5432"))
POSTGRES_DB = _env("POSTGRES_DB", "pb_analytics")
POSTGRES_USER = _env("POSTGRES_USER", "pb_user")
POSTGRES_PASSWORD = _env("POSTGRES_PASSWORD", "pb_dev_password")


# ── Catalog loader ─────────────────────────────────────────────────────────

@dataclass
class CatalogEntry:
    name: str
    namespace: str        # e.g. "auth", "staff_details"
    owner_team: str
    json_schema: dict
    property_factory: callable  # () -> dict

    def gen_properties(self) -> dict:
        return self.property_factory()


def load_catalog() -> dict[str, CatalogEntry]:
    """Return {event_name: CatalogEntry}. Includes a compiled property factory
    for each event, generated from its strict JSON schema."""
    sql = """
        SELECT c.name, c.tags, c.owner_team, s.json_schema
        FROM events_catalog c
        JOIN event_schemas s ON s.event_id = c.id AND s.is_active
        WHERE c.status = 'active'
        ORDER BY c.name
    """
    with psycopg.connect(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        dbname=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
        connect_timeout=5,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()

    out: dict[str, CatalogEntry] = {}
    for name, tags, owner_team, schema in rows:
        namespace = (tags or name.split(".", 1)[0] or "misc").strip()
        out[name] = CatalogEntry(
            name=name,
            namespace=namespace,
            owner_team=owner_team or "",
            json_schema=schema or {},
            property_factory=_compile_factory(schema or {}),
        )
    return out


# ── Schema-compliant property generator ────────────────────────────────────

_UTM_CAMPAIGNS = ["spring_2024", "summer_launch", "diwali_2024", "staff_referral", "free_trial"]
_UTM_MEDIUMS = ["email", "cpc", "organic", "social", "referral"]
_UTM_SOURCES = ["google", "facebook", "linkedin", "direct", "instagram", "whatsapp"]
_UTM_CONTENT = ["banner_top", "cta_primary", "carousel_1", "footer_link", "blog_inline"]

_BUSINESS_NAMES = [
    "Sharma Traders", "Kumar Enterprises", "Patel Industries",
    "Gupta Textiles", "Rao Logistics", "Singh Motors",
    "Iyer Fresh Mart", "Verma Constructions", "Reddy Supermart",
    "Khan Electronics", "Das Pharma", "Mehta Jewellers",
]
_USER_NAMES = ["Rahul", "Priya", "Amit", "Sneha", "Rohit", "Pooja",
               "Vikas", "Anita", "Suresh", "Divya", "Arjun", "Kavita"]
_SHIFT_HOURS = ["8", "9", "10", "12"]
_MONTH_TYPES = ["monthly", "weekly", "hourly", "daily"]
_CYCLES = ["current", "previous", "custom"]
_STATUSES = ["success", "pending", "failed"]
_APPROVAL_STATUSES = ["approved", "pending", "none"]

_COMMON_FIELD_GEN: dict[str, callable] = {
    "phone":              lambda: f"9{random.randint(100000000, 999999999)}",
    "business_id":        lambda: str(random.randint(10000, 999999)),
    "business_name":      lambda: random.choice(_BUSINESS_NAMES),
    "user_name":          lambda: random.choice(_USER_NAMES),
    "no_of_staff":        lambda: random.randint(2, 250),
    "staff_count":        lambda: random.randint(2, 500),
    "month_type":         lambda: random.choice(_MONTH_TYPES),
    "shift_hours":        lambda: random.choice(_SHIFT_HOURS),
    "is_signup":          lambda: random.choice(["yes", "no"]),
    "cycle":              lambda: random.choice(_CYCLES),
    "payment_logs":       lambda: random.randint(1, 200),
    "total_payment_amount": lambda: str(random.randint(1000, 5000000)),
    "total_payment_count":  lambda: random.randint(1, 400),
    "bulk_id":            lambda: f"bulk_{random.randint(10000, 99999)}",
    "status":             lambda: random.choice(_STATUSES),
    "utm_campaign":       lambda: random.choice(_UTM_CAMPAIGNS),
    "utm_medium":         lambda: random.choice(_UTM_MEDIUMS),
    "utm_source":         lambda: random.choice(_UTM_SOURCES),
    "utm_content":        lambda: random.choice(_UTM_CONTENT),
    "loaned_staff_count": lambda: random.randint(1, 80),
    "approval_status":    lambda: random.choice(_APPROVAL_STATUSES),
    "overall_balance":    lambda: str(random.randint(-500000, 2000000)),
    "option_selected":    lambda: random.choice(["Yes", "No"]),
}


def _value_for_field(field_name: str, subschema: dict) -> object:
    # Enum always wins (strict schemas rely on it)
    enum = subschema.get("enum")
    if enum:
        return random.choice(enum)

    t = subschema.get("type", "string")
    if t == "string":
        gen = _COMMON_FIELD_GEN.get(field_name)
        if gen is not None:
            return gen()
        return f"val_{random.randint(1000, 9999)}"
    if t == "integer":
        return random.randint(1, 1000)
    if t == "number":
        return round(random.uniform(0, 1000), 2)
    if t == "boolean":
        return random.random() < 0.5
    if t == "array":
        return []
    if t == "object":
        return {}
    return None


def _compile_factory(schema: dict) -> callable:
    """Build a fast property-factory closure for a given JSON schema.
    Returns a function that produces a dict satisfying the schema
    (respects enum, covers all 'required' fields, no extras)."""
    props = schema.get("properties", {}) or {}
    required = schema.get("required", []) or []
    # Pre-bake the closure bindings so each call is a tight loop
    required_items = [(k, props.get(k, {})) for k in required]

    def factory() -> dict:
        out = {}
        for k, sub in required_items:
            out[k] = _value_for_field(k, sub)
        return out

    return factory


# ── Section time-shape profile ─────────────────────────────────────────────

@dataclass
class SectionProfile:
    rate_per_event: float
    hod: str      # "shift_peak" | "business" | "strict_business" | "morning_heavy" | "flat"
    dow: str      # "work" | "flat"
    monthly: str  # "flat" | "boundary_spike"


# Tuned so total daily base ≈ 250k/day across the 151 events. The actual
# target total (e.g. 160M over 200 days = 800k/day) is hit by multiplying
# every rate by a single scale factor at runtime.
SECTION_PROFILES: dict[str, SectionProfile] = {
    "attendance":    SectionProfile(rate_per_event=8000, hod="shift_peak",      dow="work", monthly="flat"),
    "staff_details": SectionProfile(rate_per_event=1500, hod="business",        dow="work", monthly="flat"),
    "staff":         SectionProfile(rate_per_event=1100, hod="business",        dow="work", monthly="flat"),
    "auth":          SectionProfile(rate_per_event=4200, hod="morning_heavy",   dow="work", monthly="flat"),
    "payment":       SectionProfile(rate_per_event=550,  hod="business",        dow="work", monthly="boundary_spike"),
    "reports":       SectionProfile(rate_per_event=320,  hod="business",        dow="work", monthly="boundary_spike"),
    "cashbook":      SectionProfile(rate_per_event=700,  hod="business",        dow="work", monthly="flat"),
    "help":          SectionProfile(rate_per_event=180,  hod="strict_business", dow="work", monthly="flat"),
    "subscription":  SectionProfile(rate_per_event=110,  hod="business",        dow="flat", monthly="boundary_spike"),
    "profile":       SectionProfile(rate_per_event=140,  hod="business",        dow="work", monthly="flat"),
    "demographics":  SectionProfile(rate_per_event=35,   hod="business",        dow="work", monthly="flat"),
}


# Hour-of-day weights (sum doesn't matter — used as relative weights)
_HOD_PROFILES = {
    "shift_peak": [
        0.05, 0.02, 0.02, 0.02, 0.05, 0.15,   # 0-5
        0.40, 1.40, 3.80, 5.20, 4.40, 2.80,   # 6-11  SHARP morning punch-in
        1.50, 1.10, 1.20, 1.50, 2.30, 4.10,   # 12-17 afternoon ramp
        5.00, 3.70, 1.80, 0.80, 0.30, 0.10,   # 18-23 SHARP evening punch-out
    ],
    "business": [
        0.05, 0.03, 0.02, 0.02, 0.05, 0.10,
        0.25, 0.60, 1.40, 2.40, 2.60, 2.40,   # 9-11 peak
        1.60, 1.10, 1.80, 2.10, 2.30, 2.40,   # 12-17 steady
        2.10, 1.60, 1.00, 0.50, 0.25, 0.10,
    ],
    "morning_heavy": [
        0.10, 0.05, 0.03, 0.03, 0.05, 0.15,
        0.60, 1.80, 3.20, 3.00, 2.40, 1.70,   # peaks at 8-11 (logins)
        1.20, 1.00, 0.90, 0.90, 1.10, 1.30,
        1.10, 0.80, 0.50, 0.30, 0.20, 0.15,
    ],
    "strict_business": [
        0.00, 0.00, 0.00, 0.00, 0.00, 0.00,
        0.00, 0.00, 0.10, 0.40, 1.20, 1.60,
        1.20, 0.60, 1.20, 1.50, 1.60, 1.30,
        0.10, 0.00, 0.00, 0.00, 0.00, 0.00,
    ],
    "flat": [1.0] * 24,
}


def weighted_hour(hod: str) -> int:
    weights = _HOD_PROFILES[hod]
    return random.choices(range(24), weights=weights, k=1)[0]


def dow_modifier(dow: str, d: date) -> float:
    if dow == "flat":
        return 1.0
    wd = d.weekday()  # 0=Mon..6=Sun
    if wd == 6:
        return 0.40   # Sunday -60%
    if wd == 5:
        return 0.80   # Saturday -20%
    return 1.10       # weekdays get a small boost so total balances


def monthly_modifier(profile: SectionProfile, d: date) -> float:
    if profile.monthly == "flat":
        return 1.0
    dom = d.day
    if profile.monthly == "boundary_spike":
        # 6x spike days 25-31 and 1-3
        if dom >= 25 or dom <= 3:
            return 6.0
        return 0.45
    return 1.0


def growth_factor(d: date, newest: date, span_days: int) -> float:
    """Linear ramp 0.65 → 1.00 from oldest to newest."""
    if span_days <= 0:
        return 1.0
    days_ago = (newest - d).days
    progress = max(0.0, 1.0 - (days_ago / span_days))
    return 0.65 + 0.35 * progress


def festival_dip(d: date, rng: random.Random) -> float:
    """Small chance a given day is a 'festival' with traffic down 40%.
    Deterministic per-date so the same date always behaves the same way."""
    # Use the date ordinal as the deterministic seed for festival selection
    local = random.Random(d.toordinal() * 31 + 7)
    if local.random() < 0.03:   # ~3% of days
        return 0.60
    return 1.0


def section_of(event_name: str) -> str:
    return event_name.split(".", 1)[0]


def expected_daily_count(event_name: str, d: date, newest: date, span_days: int, rate_scale: float) -> int:
    section = section_of(event_name)
    profile = SECTION_PROFILES.get(section)
    if profile is None:
        return 0
    base = profile.rate_per_event * rate_scale
    mod = (
        base
        * dow_modifier(profile.dow, d)
        * monthly_modifier(profile, d)
        * growth_factor(d, newest, span_days)
        * festival_dip(d, random)
    )
    noise = max(0.0, random.gauss(1.0, 0.10))
    return max(0, int(round(mod * noise)))


# ── Funnel completer cohorts (match the 11 SavedFunnel rows) ──────────────

FUNNEL_COHORTS = [
    {
        "name": "New User Onboarding",
        "steps": [
            "auth.visited_login_page",
            "auth.entered_mobile_number",
            "auth.entered_otp",
            "auth.entered_business_details",
            "auth.entered_business_config",
        ],
        "starters_per_day": 900,
        "conversions": [0.75, 0.85, 0.70, 0.85],  # 5 steps -> 4 transitions
        "user_id_base": 3_000_000,
        "max_step_gap_minutes": 30,
    },
    {
        "name": "Chatbot Engagement",
        "steps": [
            "help.clicked_chatbot_help",
            "help.clicked_video",
            "help.clicked_book_a_demo",
            "help.booked_a_demo",
        ],
        "starters_per_day": 120,
        "conversions": [0.55, 0.40, 0.30],
        "user_id_base": 3_100_000,
        "max_step_gap_minutes": 20,
    },
    {
        "name": "Cross Platform Feature Usage",
        "steps": [
            "staff_details.viewed_staff_details",
            "staff_details.marked_attendance",
            "staff.added_new_staff",
            "profile.viewed_profile",
        ],
        "starters_per_day": 1800,
        "conversions": [0.65, 0.28, 0.18],
        "user_id_base": 3_200_000,
        "max_step_gap_minutes": 60 * 24 * 3,  # 3-day window
    },
    {
        "name": "Subscription Purchase",
        "steps": [
            "subscription.viewed_subscription_tab",
            "subscription.clicked_make_payment_for_subscription",
            "subscription.made_payment_subscription",
        ],
        "starters_per_day": 85,
        "conversions": [0.42, 0.55],
        "user_id_base": 3_300_000,
        "max_step_gap_minutes": 60 * 24 * 7,   # 7-day window
    },
    {
        "name": "Add Staff (Single)",
        "steps": [
            "staff.clicked_add_staff",
            "staff.clicked_add_1_staff",
            "staff.entered_new_staff_contact",
            "staff.selected_staff_type",
            "staff.entered_salary_details",
            "staff.added_new_staff",
        ],
        "starters_per_day": 550,
        "conversions": [0.80, 0.92, 0.90, 0.88, 0.78],
        "user_id_base": 3_400_000,
        "max_step_gap_minutes": 15,
    },
    {
        "name": "Add Staff (Bulk)",
        "steps": [
            "staff.clicked_add_staff",
            "staff.clicked_add_bulk_staff",
            "staff.clicked_add_bulk_account_details",
            "staff.saved_bulk_account_details",
            "staff.added_new_staff",
        ],
        "starters_per_day": 110,
        "conversions": [0.35, 0.75, 0.82, 0.68],
        "user_id_base": 3_500_000,
        "max_step_gap_minutes": 45,
    },
    {
        "name": "Add Loan for Staff",
        "steps": [
            "staff.clicked_staff_details",
            "staff_details.viewed_staff_details",
            "staff_details.clicked_loan_entry",
            "staff_details.clicked_enter_loan",
            "staff_details.saved_loan",
        ],
        "starters_per_day": 240,
        "conversions": [0.95, 0.22, 0.85, 0.90],
        "user_id_base": 3_600_000,
        "max_step_gap_minutes": 10,
    },
    {
        "name": "Attendance Deep-Dive",
        "steps": [
            "attendance.viewed_attendance_overview",
            "staff_details.viewed_staff_details",
            "staff_details.viewed_staff_attendance_section",
            "staff_details.marked_attendance",
        ],
        "starters_per_day": 2200,
        "conversions": [0.55, 0.70, 0.60],
        "user_id_base": 3_700_000,
        "max_step_gap_minutes": 8,
    },
    {
        "name": "Cashbook Entry",
        "steps": [
            "cashbook.clicked_open_cashbook",
            "cashbook.clicked_add_cashbook_entry",
            "cashbook.saved_cashbook_expense",
        ],
        "starters_per_day": 650,
        "conversions": [0.30, 0.85],
        "user_id_base": 3_800_000,
        "max_step_gap_minutes": 12,
    },
    {
        "name": "Bulk Payment Setup",
        "steps": [
            "payment.viewed_online_payment_tab",
            "payment.clicked_add_account_details",
            "payment.saved_account_details",
            "payment.clicked_pay_now_bulk_online",
            "payment.completed_bulk_online_payment",
        ],
        "starters_per_day": 280,
        "conversions": [0.40, 0.80, 0.55, 0.70],
        "user_id_base": 3_900_000,
        "max_step_gap_minutes": 60,
    },
    {
        "name": "Support Funnel",
        "steps": [
            "help.viewed_help_tab",
            "help.clicked_get_help",
            "help.clicked_book_a_demo",
            "help.booked_a_demo",
        ],
        "starters_per_day": 180,
        "conversions": [0.55, 0.22, 0.38],
        "user_id_base": 4_000_000,
        "max_step_gap_minutes": 20,
    },
]


# ── Shared constants ──────────────────────────────────────────────────────

COUNTRY_WEIGHTS = [("IN", 0.70), ("BD", 0.30)]
APP_VERSIONS = ["7.2.3", "7.3.0", "7.3.1"]
DEFAULT_SOURCE = "web"       # All 151 catalog events are web-tracked
RANDOM_USER_POOL = 2_000_000 # user_1 .. user_2_000_000 for random traffic


def random_country() -> str:
    return random.choices([c for c, _ in COUNTRY_WEIGHTS], weights=[w for _, w in COUNTRY_WEIGHTS], k=1)[0]


def random_user_id() -> str:
    return f"user_{random.randint(1, RANDOM_USER_POOL)}"


def random_app_version() -> str:
    return random.choice(APP_VERSIONS)


def random_session_id() -> str:
    return f"sess_{random.getrandbits(48):x}"


def random_event_id() -> uuid.UUID:
    return uuid.uuid4()
