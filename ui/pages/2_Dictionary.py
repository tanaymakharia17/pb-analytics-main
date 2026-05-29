"""
Event Dictionary page — themed with the warm design system.

Reduced clutter: create form moves into a tabs interface so it's there but
not in the way. Filter row is more breathable. Detail panel uses a card
with proper sectioning instead of dense columns.
"""
import json
import re
import uuid

import pandas as pd
import streamlit as st

from lib.api_client import (
    APIError,
    create_event,
    deprecate_event,
    get_event,
    list_events,
    list_teams,
)
from lib.components import (
    badge,
    callout,
    empty_state,
    metric_card,
    page_header,
)
from lib.sidebar import render_sidebar
from lib.theme import get_theme

st.set_page_config(
    page_title="Event Dictionary — PagarBook Analytics",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",
)

filters = render_sidebar()
t = get_theme()

page_header(
    title="📚 Event Dictionary",
    subtitle=(
        "Every tracked event in PagarBook with its description, owner team, "
        "JSON schema, and sample payload. PMs can add new events without an "
        "engineering ticket."
    ),
)

# ────────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────────

def _toast(msg: str, icon: str = "✅"):
    try:
        st.toast(msg, icon=icon)
    except Exception:  # noqa: BLE001
        pass


def _generate_sample_from_schema(schema: dict) -> dict:
    if not isinstance(schema, dict):
        return {}
    sample: dict = {}
    props = schema.get("properties") or {}
    for name, spec in props.items():
        sample[name] = _sample_for_type(spec)
    return sample


def _sample_for_type(spec: dict):
    if not isinstance(spec, dict):
        return None
    if "enum" in spec and isinstance(spec["enum"], list) and spec["enum"]:
        return spec["enum"][0]
    typ = spec.get("type", "string")
    if isinstance(typ, list):
        typ = next((x for x in typ if x != "null"), "string")
    if typ == "string":
        return "example"
    if typ == "integer":
        return 0
    if typ == "number":
        return 0.0
    if typ == "boolean":
        return False
    if typ == "array":
        return []
    if typ == "object":
        return _generate_sample_from_schema(spec)
    return None


def _status_kind(status: str) -> str:
    return {
        "active": "success",
        "deprecated": "neutral",
        "planned": "info",
    }.get(status, "neutral")


# ────────────────────────────────────────────────────────────────────────────
# Schema builder helpers — supports nested objects up to MAX_DEPTH levels deep
# ────────────────────────────────────────────────────────────────────────────

FIELD_NAME_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
BUILDER_TYPES = ["string", "integer", "number", "boolean", "array", "object"]
ARRAY_ITEM_TYPES = ["string", "integer", "number", "boolean", "object"]
MAX_DEPTH = 2   # root = 0, children = 1, grandchildren = 2 (cannot nest further)


def _new_field() -> dict:
    return {
        "uid": str(uuid.uuid4()),   # stable widget key across rerenders
        "name": "",
        "type": "string",
        "required": False,
        "description": "",
        "enum_raw": "",
        "item_type": "string",      # only used when type == 'array'
        "children": [],             # only used for 'object' or 'array' of 'object'
    }


def _init_schema_builder_state() -> None:
    if "sb_fields" not in st.session_state:
        st.session_state["sb_fields"] = [_new_field()]
    if "sb_additional" not in st.session_state:
        st.session_state["sb_additional"] = True


def _reset_schema_builder() -> None:
    st.session_state["sb_fields"] = [_new_field()]
    st.session_state["sb_additional"] = True
    for k in list(st.session_state.keys()):
        if k.startswith("sb_"):
            del st.session_state[k]


def _build_properties(fields: list[dict]) -> tuple[dict, list[str]]:
    """Recursively serialize a field list into (properties dict, required list)."""
    properties: dict = {}
    required: list[str] = []
    for f in fields:
        name = (f.get("name") or "").strip()
        if not name:
            continue
        t = f.get("type", "string")
        prop: dict = {"type": t}
        desc = (f.get("description") or "").strip()
        if desc:
            prop["description"] = desc

        if t == "string":
            enum_raw = (f.get("enum_raw") or "").strip()
            if enum_raw:
                values = [v.strip() for v in enum_raw.split(",") if v.strip()]
                if values:
                    prop["enum"] = values
        elif t == "object":
            child_props, child_req = _build_properties(f.get("children") or [])
            prop["properties"] = child_props
            prop["required"] = child_req
            prop["additionalProperties"] = False
        elif t == "array":
            item_type = f.get("item_type", "string")
            if item_type == "object":
                child_props, child_req = _build_properties(f.get("children") or [])
                prop["items"] = {
                    "type": "object",
                    "properties": child_props,
                    "required": child_req,
                    "additionalProperties": False,
                }
            else:
                prop["items"] = {"type": item_type}

        properties[name] = prop
        if f.get("required"):
            required.append(name)
    return properties, required


def _builder_to_schema(fields: list[dict], additional: bool) -> dict:
    props, req = _build_properties(fields)
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "properties": props,
        "required": req,
        "additionalProperties": additional,
    }


def _validate_builder(fields: list[dict], scope: str = "") -> list[str]:
    """Recursively validate builder state. `scope` is a human-readable
    path like 'address > city' used in error messages."""
    errors: list[str] = []
    non_empty = [f for f in fields if (f.get("name") or "").strip()]
    if not non_empty and not scope:
        errors.append("Add at least one field with a name")
        return errors
    seen: set[str] = set()
    for idx, f in enumerate(fields, start=1):
        name = (f.get("name") or "").strip()
        if not name:
            continue
        label = f"{scope} > {name}" if scope else f"Field #{idx} `{name}`"
        if not FIELD_NAME_RE.match(name):
            errors.append(f"{label}: name must be snake_case")
        if name in seen:
            errors.append(f"{label}: duplicate field name")
        seen.add(name)
        # Recurse into nested objects / array-of-object
        t = f.get("type", "string")
        nests = (t == "object") or (t == "array" and f.get("item_type") == "object")
        if nests:
            child_errors = _validate_builder(f.get("children") or [], scope=label)
            errors.extend(child_errors)
    return errors


def _sample_from_builder(fields: list[dict]) -> dict:
    """Recursive sample payload generator."""
    sample: dict = {}
    for f in fields:
        name = (f.get("name") or "").strip()
        if not name:
            continue
        t = f.get("type", "string")
        if t == "string":
            enum_raw = (f.get("enum_raw") or "").strip()
            if enum_raw:
                values = [v.strip() for v in enum_raw.split(",") if v.strip()]
                sample[name] = values[0] if values else "example"
            else:
                sample[name] = "example"
        elif t == "integer":
            sample[name] = 0
        elif t == "number":
            sample[name] = 0.0
        elif t == "boolean":
            sample[name] = False
        elif t == "object":
            sample[name] = _sample_from_builder(f.get("children") or [])
        elif t == "array":
            item_type = f.get("item_type", "string")
            if item_type == "object":
                sample[name] = [_sample_from_builder(f.get("children") or [])]
            elif item_type == "integer":
                sample[name] = [0]
            elif item_type == "number":
                sample[name] = [0.0]
            elif item_type == "boolean":
                sample[name] = [False]
            else:
                sample[name] = ["example"]
        else:
            sample[name] = None
    return sample


def _render_builder_rows(fields: list[dict], depth: int) -> None:
    """Recursively render a list of builder field rows. Uses each field's
    stable `uid` as the widget key prefix so state survives re-renders
    even when fields are added/removed/reordered."""
    remove_indexes: list[int] = []
    for i, field in enumerate(fields):
        uid = field.setdefault("uid", str(uuid.uuid4()))
        with st.container(border=True):
            # Row 1: name, type, required, remove
            c_name, c_type, c_req, c_rm = st.columns([3, 2, 1, 1])
            with c_name:
                field["name"] = st.text_input(
                    "Field name",
                    value=field.get("name", ""),
                    key=f"sb_name_{uid}",
                    placeholder="e.g. amount_minor",
                )
            with c_type:
                current_type = field.get("type", "string")
                if current_type not in BUILDER_TYPES:
                    current_type = "string"
                field["type"] = st.selectbox(
                    "Type",
                    BUILDER_TYPES,
                    index=BUILDER_TYPES.index(current_type),
                    key=f"sb_type_{uid}",
                )
            with c_req:
                st.caption("Required")
                field["required"] = st.checkbox(
                    " ",
                    value=field.get("required", False),
                    key=f"sb_req_{uid}",
                    label_visibility="collapsed",
                )
            with c_rm:
                st.caption("\u00A0")
                if st.button(
                    "✕",
                    key=f"sb_rm_{uid}",
                    use_container_width=True,
                    help="Remove this field",
                ):
                    remove_indexes.append(i)

            # Row 2: description
            field["description"] = st.text_input(
                "Description (optional)",
                value=field.get("description", ""),
                key=f"sb_desc_{uid}",
                placeholder="What does this field represent?",
            )

            # Row 3: type-specific options
            t = field["type"]
            if t == "string":
                field["enum_raw"] = st.text_input(
                    "Allowed values (optional, comma-separated)",
                    value=field.get("enum_raw", ""),
                    key=f"sb_enum_{uid}",
                    placeholder="e.g. INR, BDT — leave blank for any string",
                )
            elif t == "array":
                current_item = field.get("item_type", "string")
                if current_item not in ARRAY_ITEM_TYPES:
                    current_item = "string"
                field["item_type"] = st.selectbox(
                    "Array of",
                    ARRAY_ITEM_TYPES,
                    index=ARRAY_ITEM_TYPES.index(current_item),
                    key=f"sb_item_type_{uid}",
                    help="Type of each element inside the array.",
                )

            # Nested children: object or array-of-object
            nests = (t == "object") or (t == "array" and field.get("item_type") == "object")
            if nests:
                if depth >= MAX_DEPTH:
                    callout(
                        f"Max nesting depth ({MAX_DEPTH}) reached. "
                        f"This {t} will be saved as an empty "
                        f"{'object' if t == 'object' else 'array of objects'}.",
                        kind="warning",
                        icon="⚠",
                    )
                else:
                    st.markdown(
                        "<div style='margin: 0.3rem 0 0.2rem 0;'>"
                        "<small style='color:#8791A0;font-weight:600;text-transform:uppercase;"
                        "letter-spacing:0.05em;'>↳ Nested fields</small></div>",
                        unsafe_allow_html=True,
                    )
                    if not isinstance(field.get("children"), list):
                        field["children"] = []
                    _render_builder_rows(field["children"], depth + 1)
                    if st.button(
                        "➕ Add nested field",
                        key=f"sb_add_child_{uid}",
                    ):
                        field["children"].append(_new_field())
                        st.rerun()

    if remove_indexes:
        for i in sorted(remove_indexes, reverse=True):
            fields.pop(i)
        st.rerun()


# ────────────────────────────────────────────────────────────────────────────
# Top stats row
# ────────────────────────────────────────────────────────────────────────────

try:
    full = list_events(statuses=["active", "deprecated", "planned"], limit=500)
    full_events = full.get("events", [])
    total = full.get("total", 0)
    active_count = sum(1 for e in full_events if e.get("status") == "active")
    deprecated_count = sum(1 for e in full_events if e.get("status") == "deprecated")
except Exception:  # noqa: BLE001
    total = active_count = deprecated_count = 0

try:
    teams_options = list_teams()
except Exception:  # noqa: BLE001
    teams_options = []

stat_cols = st.columns(4)
with stat_cols[0]:
    metric_card("Total events", f"{total:,}")
with stat_cols[1]:
    metric_card("Active", f"{active_count:,}", delta_kind="up")
with stat_cols[2]:
    metric_card("Deprecated", f"{deprecated_count:,}", delta_kind="flat")
with stat_cols[3]:
    metric_card("Owner teams", f"{len(teams_options):,}")

st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)

# ────────────────────────────────────────────────────────────────────────────
# Tabs: Browse vs Create new
# ────────────────────────────────────────────────────────────────────────────

tab_browse, tab_create = st.tabs(["🔍 Browse", "➕ Create new event"])

# ── Browse tab ────────────────────────────────────────────────────────────
with tab_browse:
    with st.container(border=True):
        st.markdown("#### Filters")
        fcols = st.columns([2, 2, 2, 4])
        with fcols[0]:
            selected_teams = st.multiselect("Owner team", teams_options, key="filter_teams")
        with fcols[1]:
            selected_sources = st.multiselect(
                "Source", ["server", "client"], key="filter_sources"
            )
        with fcols[2]:
            selected_statuses = st.multiselect(
                "Status",
                ["active", "deprecated", "planned"],
                key="filter_statuses",
            )
        with fcols[3]:
            search_query = st.text_input(
                "Search name or description",
                placeholder="🔍 Type to filter...",
                key="filter_search",
                label_visibility="collapsed",
            )

    # Fetch filtered list
    try:
        result = list_events(
            q=search_query.strip(),
            teams=selected_teams or None,
            sources=selected_sources or None,
            statuses=selected_statuses or None,
            limit=500,
        )
        events = result.get("events", [])
        filtered_total = result.get("total", 0)
    except APIError as exc:
        callout(f"Failed to load events — HTTP {exc.status}", kind="danger")
        events, filtered_total = [], 0
    except Exception as exc:  # noqa: BLE001
        callout(f"Failed to reach API: {exc}", kind="danger")
        events, filtered_total = [], 0

    st.caption(
        f"Showing **{len(events)}** of **{filtered_total}** events matching your filters."
    )

    if events:
        with st.container(border=True):
            df_rows = []
            for e in events:
                df_rows.append({
                    "Name": e["name"],
                    "Description": e["description"],
                    "Source": e["source"],
                    "Owner team": e["owner_team"],
                    "Status": e["status"],
                    "Tags": ", ".join(e.get("tags", [])),
                })
            df = pd.DataFrame(df_rows)
            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Name": st.column_config.TextColumn("Name", width="medium"),
                    "Description": st.column_config.TextColumn("Description", width="large"),
                    "Source": st.column_config.TextColumn("Source", width="small"),
                    "Owner team": st.column_config.TextColumn("Team", width="small"),
                    "Status": st.column_config.TextColumn("Status", width="small"),
                    "Tags": st.column_config.TextColumn("Tags", width="medium"),
                },
            )
    else:
        empty_state(
            icon="🔍",
            title="No events match these filters",
            message="Try clearing some filters or change the search query.",
        )

    # ── Detail panel ──────────────────────────────────────────────────────
    if events:
        st.markdown("<div style='height: 1.25rem;'></div>", unsafe_allow_html=True)

        name_options = [e["name"] for e in events]
        selected_name = st.selectbox(
            "Pick an event to inspect",
            options=name_options,
            key="detail_select",
        )

        try:
            detail = get_event(selected_name)
        except APIError as exc:
            callout(f"Failed to load detail — HTTP {exc.status}", kind="danger")
            detail = None
        except Exception as exc:  # noqa: BLE001
            callout(f"Failed to load detail: {exc}", kind="danger")
            detail = None

        if detail:
            with st.container(border=True):
                # Header
                head_l, head_r = st.columns([5, 2])
                with head_l:
                    st.markdown(f"### `{detail['name']}`")
                    st.caption(detail.get("description", ""))
                    badges_html = " ".join([
                        badge(detail.get("source", ""), "info"),
                        badge(f"team: {detail.get('owner_team', '')}", "neutral"),
                        badge(detail.get("status", ""), _status_kind(detail.get("status", ""))),
                    ])
                    st.markdown(badges_html, unsafe_allow_html=True)
                with head_r:
                    if detail.get("status") == "deprecated":
                        st.caption("_already deprecated_")
                    else:
                        confirm_key = f"deprecate_confirm_{detail['name']}"
                        if st.session_state.get(confirm_key):
                            if st.button(
                                "⚠️ Click again to confirm",
                                key=f"deprecate_commit_{detail['name']}",
                                type="primary",
                                use_container_width=True,
                            ):
                                try:
                                    deprecate_event(detail["name"])
                                    _toast(f"Deprecated: {detail['name']}", icon="🗑️")
                                    st.session_state.pop(confirm_key, None)
                                    st.rerun()
                                except APIError as exc:
                                    callout(f"Deprecate failed — HTTP {exc.status}", kind="danger")
                        else:
                            if st.button(
                                "🗑️ Deprecate",
                                key=f"deprecate_init_{detail['name']}",
                                use_container_width=True,
                            ):
                                st.session_state[confirm_key] = True
                                st.rerun()

                st.markdown("<div style='height: 1rem;'></div>", unsafe_allow_html=True)

                # Schema + sample
                schema_col, sample_col = st.columns(2, gap="large")
                with schema_col:
                    st.markdown("**JSON Schema**")
                    schema_obj = (detail.get("schema") or {}).get("json_schema")
                    if schema_obj:
                        st.code(json.dumps(schema_obj, indent=2), language="json")
                    else:
                        st.caption("_no schema registered_")
                with sample_col:
                    st.markdown("**Sample payload**")
                    sample = detail.get("sample_payload")
                    if sample:
                        st.code(json.dumps(sample, indent=2), language="json")
                    else:
                        st.caption("_no sample payload_")

# ── Create tab ────────────────────────────────────────────────────────────
with tab_create:
    st.caption(
        "Add a new event to the catalog. PMs can do this directly without "
        "an engineering ticket. The schema and sample payload are validated "
        "before being saved."
    )

    with st.container(border=True):
        c1, c2 = st.columns([2, 1])
        with c1:
            new_name = st.text_input(
                "Event name *",
                placeholder="e.g. billing.invoice_generated",
                help="Format: `domain.action_name` (lowercase + underscores, exactly one dot).",
                key="create_name",
            )
            new_description = st.text_area(
                "Description *",
                placeholder="What does this event represent? When is it fired?",
                height=80,
                key="create_description",
            )
            new_tags = st.text_input(
                "Tags",
                placeholder="comma-separated, e.g. finance, invoice",
                key="create_tags",
            )
        with c2:
            new_source = st.radio(
                "Source",
                options=["server", "client"],
                horizontal=True,
                key="create_source",
            )
            new_status = st.radio(
                "Status",
                options=["active", "planned"],
                horizontal=True,
                key="create_status",
                help=(
                    "• active — ready to fire and queryable.\n"
                    "• planned — catalogued but not yet wired up in code.\n\n"
                    "Deprecate an event later from the Browse tab."
                ),
            )
            team_options = ["— pick existing —"] + teams_options + ["+ Add new team..."]
            team_choice = st.selectbox("Owner team", team_options, key="create_team_choice")
            new_team_name = ""
            if team_choice == "+ Add new team...":
                new_team_name = st.text_input("New team name", key="create_team_new")
                owner_team_value = new_team_name.strip()
            elif team_choice == "— pick existing —":
                owner_team_value = ""
            else:
                owner_team_value = team_choice

    # ── Schema builder (form, supports nested objects up to 2 levels) ────
    _init_schema_builder_state()

    with st.container(border=True):
        header_cols = st.columns([5, 2])
        with header_cols[0]:
            st.markdown("**Event properties** — define the fields this event carries")
            st.caption(
                "Each row is one field in the event's `properties` object. "
                "Pick type `object` or `array of object` to nest fields inside. "
                f"Nesting is allowed up to {MAX_DEPTH} levels deep."
            )
        with header_cols[1]:
            if st.button("↺ Reset", key="sb_reset_btn", use_container_width=True):
                _reset_schema_builder()
                st.rerun()

        fields = st.session_state["sb_fields"]
        _render_builder_rows(fields, depth=0)

        # Top-level add-field button
        if st.button("➕ Add field", key="sb_add_field"):
            fields.append(_new_field())
            st.rerun()

        st.markdown("<div style='height: 0.5rem;'></div>", unsafe_allow_html=True)

        # Global knobs
        st.session_state["sb_additional"] = st.checkbox(
            "Allow additional properties not listed above (lenient mode)",
            value=st.session_state["sb_additional"],
            key="sb_additional_cb",
            help=(
                "If enabled, events may contain extra fields beyond what's "
                "listed above — they'll still be accepted. Disable for a "
                "strict contract that rejects unknown fields."
            ),
        )

    # Validate + build schema object
    builder_errors = _validate_builder(fields)
    schema_obj_built = _builder_to_schema(fields, st.session_state["sb_additional"])

    if builder_errors:
        for e in builder_errors:
            callout(e, kind="warning", icon="⚠")

    # Live preview
    with st.expander("📄 Generated JSON Schema (read-only preview)", expanded=False):
        st.code(json.dumps(schema_obj_built, indent=2), language="json")

    # ── Sample payload ───────────────────────────────────────────────────
    with st.container(border=True):
        sample_head = st.columns([5, 2])
        with sample_head[0]:
            st.markdown("**Sample payload** — what a real event looks like")
            st.caption("Shown in the Dictionary detail panel. Auto-generated from your fields.")
        with sample_head[1]:
            if st.button(
                "⚙️ Generate from fields",
                key="btn_gen_sample",
                use_container_width=True,
            ):
                gen = _sample_from_builder(fields)
                st.session_state["create_sample_text"] = json.dumps(gen, indent=2)
                st.rerun()
        sample_text = st.text_area(
            "Sample payload",
            value=st.session_state.get("create_sample_text", ""),
            height=140,
            key="create_sample_text_widget",
            label_visibility="collapsed",
            placeholder='{"field_name": "example value"}',
        )

    submit_disabled = bool(builder_errors)
    submit = st.button(
        "✅ Create event",
        type="primary",
        key="btn_create_event",
        disabled=submit_disabled,
        help=(
            "Fix the schema builder errors above to enable."
            if submit_disabled else None
        ),
    )
    if submit and not submit_disabled:
        errors = []
        if not new_name.strip():
            errors.append("Event name is required")
        if not new_description.strip():
            errors.append("Description is required")
        if not owner_team_value:
            errors.append("Owner team is required")

        # Schema comes from the builder, already validated
        schema_obj = _builder_to_schema(fields, st.session_state["sb_additional"])

        # Optional sample payload
        sample_obj = None
        if sample_text.strip():
            try:
                sample_obj = json.loads(sample_text)
                if not isinstance(sample_obj, dict):
                    errors.append("Sample payload must be a JSON object")
                    sample_obj = None
            except json.JSONDecodeError as exc:
                errors.append(f"Sample payload is not valid JSON: {exc}")

        tags_list = [t.strip() for t in (new_tags or "").split(",") if t.strip()]

        if errors:
            for e in errors:
                callout(e, kind="danger", icon="⚠")
        else:
            payload = {
                "name": new_name.strip(),
                "description": new_description.strip(),
                "source": new_source,
                "owner_team": owner_team_value,
                "tags": tags_list,
                "status": new_status,
                "json_schema": schema_obj,
            }
            if sample_obj is not None:
                payload["sample_payload"] = sample_obj
            try:
                created = create_event(payload)
                _toast(f"Created event: {created.get('name')}", icon="✅")
                for key in [
                    "create_name", "create_description", "create_tags",
                    "create_team_new", "create_sample_text",
                ]:
                    st.session_state.pop(key, None)
                _reset_schema_builder()
                st.rerun()
            except APIError as exc:
                msg = exc.body
                if isinstance(msg, dict) and "errors" in msg:
                    for e in msg["errors"]:
                        callout(e, kind="danger", icon="⚠")
                else:
                    callout(f"HTTP {exc.status}: {msg}", kind="danger")
            except Exception as exc:  # noqa: BLE001
                callout(f"Failed to create event: {exc}", kind="danger")
