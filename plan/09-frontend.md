---
name: Frontend
description: Streamlit multi-page app with Plotly charts, themed to PagarBook palette, consuming django-query via HTTP.
type: plan
status: locked
---

# 09 — Frontend

The v1 frontend is a **Streamlit multi-page app** that lives in `ui/`, runs locally throughout both weeks of the build, and talks to `django-query` (port 8001) over HTTP. Charts are rendered with Plotly. Filter state lives in `st.query_params` so URLs are shareable.

This is a pragmatic choice for a solo, Python-first, 2-week build. Streamlit ships dashboards faster than React for a Django developer, has first-class Plotly integration, and keeps the whole stack in one language. The trade-off is aesthetic: Streamlit's page chrome (sidebar nav, widget styling, top banner) does not match `test_analytics.html` pixel-for-pixel. Accepted in exchange for build speed.

## Stack

| Area | Choice |
|---|---|
| Framework | Streamlit (multi-page app) |
| Language | Python |
| Charts | Plotly (via `st.plotly_chart`) |
| HTTP client | `requests` wrapped in `ui/lib/api_client.py` |
| Auth | Google SSO via a redirect handoff to `django-query` |
| State | `st.query_params` for filter state, `st.session_state` for auth JWT |
| Theming | `.streamlit/config.toml` with PagarBook colors ported from `test_analytics.html` CSS tokens |
| Autorefresh | `streamlit-autorefresh` for the live system-status sidebar |

## Layout

```
┌─────────────────────────────────────────────────────────┐
│ Streamlit chrome:                                       │
│ ┌────────┐                                              │
│ │Sidebar │ Page body                                    │
│ │--------│                                              │
│ │Country │                                              │
│ │Range   │                                              │
│ │--------│                                              │
│ │Nav:    │                                              │
│ │ Overv. │                                              │
│ │ Dict.  │                                              │
│ │ Trend  │                                              │
│ │ Funnel │                                              │
│ │--------│                                              │
│ │Status: │                                              │
│ │ingest  │                                              │
│ │lag     │                                              │
│ │cache   │                                              │
│ └────────┘                                              │
└─────────────────────────────────────────────────────────┘
```

The sidebar is Streamlit's native sidebar, containing the global filter bar at the top, the multi-page nav in the middle (Streamlit renders this from the `pages/` directory), and the system-status block at the bottom (visible on every page).

## Pages

All pages read from `django-query` via `ui/lib/api_client.py`. All require a JWT in `st.session_state`.

### Overview (`ui/pages/1_Overview.py`)
- `st.metric` cards: total volume, distinct events, avg daily, server share
- Plotly horizontal bar chart: top 8 events by volume
- Plotly donut: server vs client split
- Plotly bar chart: volume by team
- Hooked to `GET /api/v1/panels/overview`

### Event Dictionary (`ui/pages/2_Dictionary.py`)
- Filter controls: team, source, status, search
- `st.dataframe` listing the 38 events with column config
- Event selection via `st.selectbox` → expander showing description, JSON schema, sample payload
- Hooked to `GET /api/v1/events` and `GET /api/v1/events/:name`

### Trend (`ui/pages/3_Trend.py`)
- Event multi-select (up to 5)
- Plotly multi-series line chart with unified hover and gradient fills (styled via `ui/lib/charts.py`)
- Per-series KPI cards below the chart (total, delta %)
- Auto-selects `mv_events_daily` vs `mv_events_hourly_7d` via the `grain` param based on the active range
- Hooked to `GET /api/v1/panels/trend`

### Funnel (`ui/pages/4_Funnel.py`)
- Step picker — ordered sequence of `st.selectbox` widgets (since `st.multiselect` doesn't preserve order cleanly)
- Window days slider (default 7)
- Plotly horizontal bars showing users per step, scaled to step 1
- Conversion + drop-off counts as annotations on the chart
- Headline overall conversion card
- Hooked to `GET /api/v1/panels/funnel`

## State model

- **Filter state lives in `st.query_params`.** Hook `ui/lib/filters.py` reads/writes the query string. Changing a filter updates the URL, which makes every dashboard view a shareable link.
- **Auth state lives in `st.session_state['jwt']`.** Written once after the SSO redirect handoff, read on every API call.
- **No global store.** Streamlit's page-reload model makes React-style stores unnecessary.
- **Cache.** `@st.cache_data(ttl=60)` decorates the API client methods to avoid hammering `django-query` on incidental re-renders.

## Auth flow (Google SSO, local only)

Google SSO targets `django-query` on port 8001. `django-ingest` (port 8000) stays bearer-token-only.

1. User opens `localhost:8501` → Streamlit checks `st.session_state` for a JWT.
2. No JWT → render a "Log in with Google" button.
3. Click → redirect to `http://localhost:8001/accounts/google/login/?next=http://localhost:8001/auth/streamlit-callback/`.
4. `django-query` runs `django-allauth`'s Google OAuth flow. Domain lock via custom adapter in `analytics/adapters.py`.
5. On success, `django-query` session is established. `/auth/streamlit-callback/` issues a short-lived JWT signed with `SECRET_KEY` and redirects to `http://localhost:8501/?jwt=<token>`.
6. Streamlit reads `st.query_params['jwt']`, stores it in `st.session_state`, removes it from the URL.
7. Every subsequent API call sends `Authorization: Bearer <jwt>`.

**Fallback.** If the redirect handoff is flaky, `ui/lib/auth.py` also supports a "paste your JWT here" input field. The user opens `localhost:8001/auth/jwt/` in a browser tab, copies the token, pastes it into Streamlit. Ugly but unblocks demos.

**On AWS.** The Week 2 deploy uses bearer-token auth, not Google SSO. A dev-mode toggle in `ui/lib/auth.py` switches to a plain bearer-token input when `PB_API_BASE` points at the EC2 instance.

## System status sidebar

`ui/lib/status.py` renders a block at the bottom of the sidebar, visible on every page. It polls `GET /api/v1/admin/status` every 10 seconds via `streamlit-autorefresh` and displays:

- **Ingest rate** (events/sec, last 60s)
- **Writer lag** (seconds behind head of Kafka)
- **Cache hit rate** (last 5 minutes)
- **Kafka consumer lag** (for `events.raw`)

Each metric is color-coded green/yellow/red based on thresholds. This sidebar is the "wow moment" during the pitch — the PM watches the counters tick up as load_gen fires events.

## Loading / empty / error states

Every page handles four states explicitly:

- **Loading.** `st.spinner("Fetching data…")` during API calls.
- **Empty.** Plain-language message when filters return zero rows: *"No events match these filters for IN in the last 7 days. Try expanding the range to 30 days."*
- **Error.** Compact error card with the request ID from the API response. Copy-to-clipboard button for the request ID so you can correlate with server logs.
- **Partial.** If one data source fails (e.g., the top-events call) while another succeeds (KPIs), show what you have with an inline warning.

## Theming

`ui/.streamlit/config.toml` carries the PagarBook palette:

```toml
[theme]
primaryColor = "#10b981"
backgroundColor = "#0f172a"
secondaryBackgroundColor = "#1e293b"
textColor = "#e2e8f0"
font = "sans serif"
```

Plotly chart helpers in `ui/lib/charts.py` use the same palette for bars, lines, and donuts so panels feel visually consistent with Streamlit's chrome.

## Performance

- **Cold load** (`make up` → first panel render): ~3–5 seconds, most of it Streamlit import time.
- **Warm panel change**: < 500 ms (cached API responses).
- **Cold panel change** (bust cache via filter tweak): 50–300 ms for `django-query` round trip, plus Streamlit's re-render overhead.
- **Autorefresh every 10s** causes a minor flicker on the status sidebar. Acceptable.

## Testing

- **Manual smoke** — `make up` → walk through every page, change every filter. Done every session end.
- **No unit tests** — Streamlit scripts don't have clean unit-test boundaries, and the 2-week budget doesn't accommodate building them. Risk accepted.
- **Cold-boot rehearsal** (Session 8 and Session 14) — `make down` → reboot laptop → `make up` → full walkthrough. This is the real test.

## What we are not building

- No Next.js, no React, no separate frontend service
- No custom design system or component library
- No dark/light theme toggle (single theme for the prototype)
- No mobile responsive layout (desktop only)
- No accessibility beyond Streamlit's defaults
- No real-time websocket updates (autorefresh polling is fine)
- No Streamlit Cloud deployment — stays local in both weeks
