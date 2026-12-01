"""Build A2UI v1.0 messages for the portfolio dashboard. Pure functions, no web imports.

Layout lives in components; numbers live in the data model. Components bind to
the data model with {"@path": "/..."}, so price updates only need a new data
model, not a new layout.

Spec: https://a2ui.org/specification/v1.0-a2ui/
"""

import re

A2UI_VERSION = "1.0"
BASIC_CATALOG_ID = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"
# Our own catalog: the basic components we use plus Portfolens components.
# It's an identifier, not a URL anyone fetches; the frontend registers the same id.
PORTFOLENS_CATALOG_ID = "https://github.com/Nathani21/portfolens/catalogs/v1"
DEFAULT_SURFACE_ID = "portfolio_dashboard"

# Components from the basic catalog that our layouts use.
KNOWN_COMPONENTS = {
    "Text", "Row", "Column", "Card", "Divider", "List",
    # Portfolens components (frontend/app/catalog.tsx)
    "Change", "Sparkline", "AllocationBar",
}

# Enum values allowed by the v1.0 basic catalog (checked against catalog.json).
# v1.0 Text has no heading variants. Titles use Markdown bold instead, which
# Text supports. (`weight` is flex-grow layout weight, not font weight.)
ALLOWED_VALUES = {
    "Text": {"variant": {"caption", "body"}},
    "Row": {
        "justify": {"start", "center", "end", "spaceBetween", "spaceAround", "spaceEvenly", "stretch"},
        "align": {"start", "center", "end", "stretch"},
    },
    "Column": {
        "justify": {"start", "center", "end", "spaceBetween", "spaceAround", "spaceEvenly", "stretch"},
        "align": {"start", "center", "end", "stretch"},
    },
}

# UAX #31-style identifier: letters, digits and underscores, not starting with a digit.
ID_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# --- Formatting (the data model holds display strings) ---

def format_money(amount):
    """1234.5 -> "$1,234.50"; negative amounts get a minus sign."""
    sign = "-" if amount < 0 else ""
    return f"{sign}${abs(amount):,.2f}"


def format_signed_money(amount):
    """Like format_money, but always shows + or - (zero shows +)."""
    sign = "-" if amount < 0 else "+"
    return f"{sign}${abs(amount):,.2f}"


def format_pct(pct):
    """2.5 -> "+2.50%"; None (division by zero) -> "—"."""
    if pct is None:
        return "—"
    sign = "-" if pct < 0 else "+"
    return f"{sign}{abs(pct):.2f}%"


def format_change(amount, pct):
    """Money change with its percentage: "+$40.00 (+0.92%)"."""
    return f"{format_signed_money(amount)} ({format_pct(pct)})"


def trend(amount):
    """"up", "down" or "flat", so the Change component can colour a number."""
    if amount > 0:
        return "up"
    if amount < 0:
        return "down"
    return "flat"


def format_weight(pct):
    """54.545 -> "54.55% of portfolio"; None -> "—"."""
    if pct is None:
        return "—"
    return f"{pct:.2f}% of portfolio"


def format_sparkline(closes):
    """[228.1, 229.456] -> "228.10,229.46". Empty when there's no history.

    A comma-separated string, because string bindings are the type we know
    renders reliably; the Sparkline component splits it back into numbers.
    """
    return ",".join(f"{close:.2f}" for close in closes)


def history_trend(closes):
    """Trend over the whole history: last close compared with the first."""
    if len(closes) < 2:
        return "flat"
    return trend(closes[-1] - closes[0])


def format_shares(shares):
    """10.0 -> "10 shares", 1.5 -> "1.5 shares", 1.0 -> "1 share"."""
    text = f"{shares:g}"
    return f"{text} share" if shares == 1 else f"{text} shares"


# --- Data model ---

def dashboard_data_model(summary, mode, history=None):
    """Turn portfolio_summary() output into the data model the dashboard binds to.

    `mode` is "demo" or "live" (from the price service). `history` maps
    ticker -> list of daily closes, oldest first; tickers without history get
    an empty sparkline.
    """
    history = history or {}
    missing = summary["missing"]
    return {
        "mode_note": (
            "Live prices" if mode == "live" else "Demo prices, not real market data"
        ),
        "totals": {
            "value": format_money(summary["total_value"]),
            "day": format_change(summary["day_change"], summary["day_change_pct"]),
            "day_trend": trend(summary["day_change"]),
            "pnl": format_change(summary["pnl"], summary["pnl_pct"]),
            "pnl_trend": trend(summary["pnl"]),
        },
        "positions": [
            {
                "ticker": p["ticker"],
                "shares": format_shares(p["shares"]),
                "value": format_money(p["value"]),
                "day": format_change(p["day_change"], p["day_change_pct"]),
                "day_trend": trend(p["day_change"]),
                "weight": format_weight(p["weight_pct"]),
                "weight_pct": f"{p['weight_pct'] or 0:.2f}",
                "sparkline": format_sparkline(history.get(p["ticker"], [])),
                "sparkline_trend": history_trend(history.get(p["ticker"], [])),
            }
            for p in summary["positions"]
        ],
        "missing_note": f"No price for {', '.join(missing)}" if missing else "",
    }


# --- Components ---

def _text(component_id, text, variant=None):
    """A Text component; `text` is a literal string or {"@path": ...}.

    `variant` is "caption" or "body". For bold, use Markdown in a literal: "**Title**".
    """
    component = {"id": component_id, "component": "Text", "text": text}
    if variant:
        component["variant"] = variant
    return component


def _bind(path):
    """A data binding to a JSON Pointer path."""
    return {"@path": path}


def _change(component_id, text_path, trend_path):
    """A Portfolens Change component: a number coloured by its trend."""
    return {
        "id": component_id,
        "component": "Change",
        "text": _bind(text_path),
        "trend": _bind(trend_path),
    }


def _kpi_card(name, label, value):
    """A Card with a caption label above `value` (a component). Returns 4 components."""
    return [
        {"id": f"kpi_{name}", "component": "Card", "child": f"kpi_{name}_body"},
        {
            "id": f"kpi_{name}_body",
            "component": "Column",
            "children": [f"kpi_{name}_label", f"kpi_{name}_value"],
        },
        _text(f"kpi_{name}_label", label, "caption"),
        {**value, "id": f"kpi_{name}_value"},
    ]


def _position_row(prefix):
    """The components of one holding row, with ids starting with `prefix`.

    Used as a template: paths are relative to each position. Each list on
    the screen needs its own copy (a component can only have one parent),
    hence the prefix. The row's id is f"{prefix}_row".
    """
    p = prefix
    return [
        {
            "id": f"{p}_row",
            "component": "Row",
            "children": [f"{p}_name", f"{p}_spark", f"{p}_numbers"],
            "justify": "spaceBetween",
            "align": "center",
        },
        {"id": f"{p}_name", "component": "Column", "children": [f"{p}_ticker", f"{p}_shares"]},
        _text(f"{p}_ticker", _bind("ticker")),
        _text(f"{p}_shares", _bind("shares"), "caption"),
        {
            "id": f"{p}_spark",
            "component": "Sparkline",
            "points": _bind("sparkline"),
            "trend": _bind("sparkline_trend"),
            # flex-grow: the sparkline takes the space between name and numbers
            "weight": 1,
        },
        {
            "id": f"{p}_numbers",
            "component": "Column",
            "children": [f"{p}_value", f"{p}_day", f"{p}_weight", f"{p}_allocation"],
            "align": "end",
        },
        _text(f"{p}_value", _bind("value")),
        _change(f"{p}_day", "day", "day_trend"),
        _text(f"{p}_weight", _bind("weight"), "caption"),
        {"id": f"{p}_allocation", "component": "AllocationBar", "percent": _bind("weight_pct")},
    ]


def _kpi_row():
    """The row of three KPI cards (total value, today, total gain/loss)."""
    return [
        {
            "id": "kpi_row",
            "component": "Row",
            "children": ["kpi_value", "kpi_day", "kpi_pnl"],
            "justify": "spaceBetween",
        },
        *_kpi_card("value", "Total value", _text("_", _bind("/totals/value"))),
        *_kpi_card("day", "Today", _change("_", "/totals/day", "/totals/day_trend")),
        *_kpi_card(
            "pnl", "Total gain/loss", _change("_", "/totals/pnl", "/totals/pnl_trend")
        ),
    ]


def dashboard_components():
    """The default dashboard layout: header, three KPI cards, one row per holding.

    Holding rows use a template, so the layout doesn't change with the number
    of holdings. Paths inside the template are relative to each position.
    """
    return [
        {
            "id": "root",
            "component": "Column",
            "children": ["header", "kpi_row", "holdings_title", "holdings", "missing"],
        },
        {"id": "header", "component": "Column", "children": ["title", "mode_note"]},
        _text("title", "**Portfolio**"),
        _text("mode_note", _bind("/mode_note"), "caption"),
        *_kpi_row(),
        _text("holdings_title", "**Holdings**"),
        {
            "id": "holdings",
            "component": "Column",
            "children": {"path": "/positions", "componentId": "position_row"},
        },
        *_position_row("position"),
        _text("missing", _bind("/missing_note"), "caption"),
    ]


# --- Messages ---

def create_dashboard_messages(summary, mode, history=None, surface_id=DEFAULT_SURFACE_ID):
    """A2UI messages that draw the dashboard: one createSurface with everything."""
    components = dashboard_components()
    check_components(components)
    return [
        {
            "version": A2UI_VERSION,
            "createSurface": {
                "surfaceId": surface_id,
                "catalogId": PORTFOLENS_CATALOG_ID,
                "components": components,
                "dataModel": dashboard_data_model(summary, mode, history),
            },
        }
    ]


def update_dashboard_message(summary, mode, history=None, surface_id=DEFAULT_SURFACE_ID):
    """One updateDataModel message that replaces all numbers but keeps the layout."""
    return {
        "version": A2UI_VERSION,
        "updateDataModel": {
            "surfaceId": surface_id,
            "path": "/",
            "value": dashboard_data_model(summary, mode, history),
        },
    }


# --- Answers to questions (a plan chosen by the agent) ---

ANSWER_SURFACE_ID = "portfolio_answer"
SECTION_TITLES = {
    "holdings": "**Holdings**",
    "movers": "**Biggest moves today**",
    "focus": "**Selected holdings**",
}


def answer_data_model(summary, mode, history, plan):
    """The dashboard data model plus the answer's title, summary and section lists.

    `plan` comes from agent.parse_plan(), so its text is already cleaned.
    Movers are sorted here by the size of today's move, never by the AI.
    """
    model = dashboard_data_model(summary, mode, history)
    formatted = {p["ticker"]: p for p in model["positions"]}
    raw = {p["ticker"]: p for p in summary["positions"]}
    sections = {}
    for section in plan["sections"]:
        if section["kind"] == "movers":
            order = sorted(
                raw, key=lambda t: abs(raw[t]["day_change_pct"] or 0), reverse=True
            )
            sections["movers"] = [formatted[t] for t in order[: section["limit"]]]
        elif section["kind"] == "focus":
            sections["focus"] = [formatted[t] for t in section["tickers"] if t in formatted]
    model["answer"] = {"title": f"**{plan['title']}**", "summary": plan["summary"]}
    model["sections"] = sections
    return model


def answer_components(plan):
    """Components for an answer: a header, then each section the plan chose, in order."""
    children = ["answer_header"]
    components = [
        {
            "id": "answer_header",
            "component": "Column",
            "children": ["answer_title", "answer_summary", "mode_note"],
        },
        _text("answer_title", _bind("/answer/title")),
        _text("answer_summary", _bind("/answer/summary")),
        _text("mode_note", _bind("/mode_note"), "caption"),
    ]
    for section in plan["sections"]:
        kind = section["kind"]
        if kind == "kpis":
            children.append("kpi_row")
            components += _kpi_row()
            continue
        list_id, path, prefix = (
            ("holdings", "/positions", "position")
            if kind == "holdings"
            else (kind, f"/sections/{kind}", kind)
        )
        children += [f"{kind}_title", list_id]
        components += [
            _text(f"{kind}_title", SECTION_TITLES[kind]),
            {
                "id": list_id,
                "component": "Column",
                "children": {"path": path, "componentId": f"{prefix}_row"},
            },
            *_position_row(prefix),
        ]
    children.append("missing")
    components.append(_text("missing", _bind("/missing_note"), "caption"))
    return [{"id": "root", "component": "Column", "children": children}, *components]


def create_answer_messages(summary, mode, history, plan, surface_id=ANSWER_SURFACE_ID):
    """A2UI messages that draw an answer: one createSurface."""
    components = answer_components(plan)
    check_components(components)
    return [
        {
            "version": A2UI_VERSION,
            "createSurface": {
                "surfaceId": surface_id,
                "catalogId": PORTFOLENS_CATALOG_ID,
                "components": components,
                "dataModel": answer_data_model(summary, mode, history, plan),
            },
        }
    ]


# --- Structural checks ---

def _child_ids(component):
    """IDs this component points to: `child`, a `children` list, or a template."""
    if "child" in component:
        return [component["child"]]
    children = component.get("children")
    if isinstance(children, list):
        return list(children)
    if isinstance(children, dict):
        return [children.get("componentId")]
    return []


def check_components(components):
    """Check the rules A2UI renderers rely on. Raises ValueError on the first problem.

    - every component has a valid, unique id and a known component type
    - enum properties (Text variant, Row/Column justify and align) use allowed values
    - `weight` (flex-grow) only appears on direct children of a Row or Column
    - exactly one component has the id "root"
    - every child id points to a component that exists
    - templates have a string path and a componentId

    This is a structural check, not full JSON Schema validation against the catalog.
    """
    if not isinstance(components, list) or not components:
        raise ValueError("Components must be a non-empty list.")

    ids = set()
    for component in components:
        if not isinstance(component, dict):
            raise ValueError("Every component must be an object.")
        component_id = component.get("id")
        if not isinstance(component_id, str) or not ID_PATTERN.match(component_id):
            raise ValueError(f"Invalid component id: {component_id!r}.")
        if component_id in ids:
            raise ValueError(f"Duplicate component id: {component_id}.")
        component_type = component.get("component")
        if not isinstance(component_type, str) or component_type not in KNOWN_COMPONENTS:
            raise ValueError(f"{component_id}: unknown component type {component_type!r}.")
        for prop, allowed in ALLOWED_VALUES.get(component_type, {}).items():
            value = component.get(prop)
            if prop in component and (not isinstance(value, str) or value not in allowed):
                raise ValueError(
                    f"{component_id}: {prop} {value!r} isn't allowed "
                    f"for {component_type}."
                )
        ids.add(component_id)

    if "root" not in ids:
        raise ValueError('There must be a component with the id "root".')

    in_row_or_column = set()
    for component in components:
        if component["component"] in ("Row", "Column"):
            in_row_or_column.update(c for c in _child_ids(component) if isinstance(c, str))
    for component in components:
        if "weight" in component and component["id"] not in in_row_or_column:
            raise ValueError(
                f"{component['id']}: weight is only allowed inside a Row or Column."
            )

    for component in components:
        children = component.get("children")
        if isinstance(children, dict) and not isinstance(children.get("path"), str):
            raise ValueError(f"{component['id']}: template needs a string path.")
        for child_id in _child_ids(component):
            if not isinstance(child_id, str) or child_id not in ids:
                raise ValueError(f"{component['id']}: child {child_id!r} doesn't exist.")
