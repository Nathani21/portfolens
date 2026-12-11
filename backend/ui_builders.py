"""Build A2UI v1.0 messages for the portfolio dashboard. Pure functions, no web imports.

Layout lives in components; numbers live in the data model. Components bind to
the data model with {"@path": "/..."}, so price updates only need a new data
model, not a new layout.

Spec: https://a2ui.org/specification/v1.0-a2ui/
"""

import re

from portfolio import DEMO_HOLDINGS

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
    "Badge", "StatCard", "SectionTitle", "HoldingsHeader", "HoldingRow", "AnswerCard",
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


def format_abs_pct(pct):
    """2.5 or -2.5 -> "2.50%" (the arrow shows the direction); None -> "—"."""
    if pct is None:
        return "—"
    return f"{abs(pct):.2f}%"


def format_count(count):
    """1 -> "1 holding", 5 -> "5 holdings"."""
    return f"{count} holding" if count == 1 else f"{count} holdings"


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
        "mode": "live" if mode == "live" else "demo",
        "mode_note": (
            "Live prices" if mode == "live" else "Demo prices, not real market data"
        ),
        "totals": {
            "value": format_money(summary["total_value"]),
            "count": format_count(len(summary["positions"])),
            "day_amount": format_signed_money(summary["day_change"]),
            "day_detail": format_abs_pct(summary["day_change_pct"]),
            "pnl_amount": format_signed_money(summary["pnl"]),
            "pnl_detail": f"{format_abs_pct(summary['pnl_pct'])} since purchase",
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
                "weight_short": (
                    f"{p['weight_pct']:.1f}%" if p["weight_pct"] is not None else "—"
                ),
                "sparkline": format_sparkline(history.get(p["ticker"], [])),
                "sparkline_trend": history_trend(history.get(p["ticker"], [])),
            }
            for p in summary["positions"]
        ],
        "missing_note": missing_note(missing, mode),
    }


def missing_note(missing, mode):
    """Say which holdings have no price. In demo mode, say which tickers do."""
    if not missing:
        return ""
    if mode == "live":
        return f"No price for {', '.join(missing)}"
    demo = [h.ticker for h in DEMO_HOLDINGS]
    return (
        f"No demo price for {', '.join(missing)}. "
        f"Demo prices cover {', '.join(demo[:-1])} and {demo[-1]}."
    )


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


def _stat_card(name, label, value_path, detail_path, trend_path=None):
    """A StatCard: label, big value, small detail; coloured by trend when given.

    `weight: 1` (flex-grow) makes the three cards in the KPI row equal widths.
    """
    return {
        "id": f"stat_{name}",
        "component": "StatCard",
        "label": label,
        "value": _bind(value_path),
        "detail": _bind(detail_path),
        "trend": _bind(trend_path) if trend_path else "flat",
        "weight": 1,
    }


def _kpi_row():
    """Three equal StatCards: total value, today, total gain/loss."""
    return [
        {
            "id": "kpi_row",
            "component": "Row",
            "children": ["stat_value", "stat_day", "stat_pnl"],
        },
        _stat_card("value", "Total value", "/totals/value", "/totals/count"),
        _stat_card("day", "Today", "/totals/day_amount", "/totals/day_detail", "/totals/day_trend"),
        _stat_card(
            "pnl", "Total gain/loss", "/totals/pnl_amount", "/totals/pnl_detail", "/totals/pnl_trend"
        ),
    ]


def _position_row(prefix):
    """One HoldingRow, used as a template: paths are relative to each position.

    Each list on screen needs its own row component (a component can only
    have one parent), hence the prefix. The row's id is f"{prefix}_row".
    """
    return [
        {
            "id": f"{prefix}_row",
            "component": "HoldingRow",
            "ticker": _bind("ticker"),
            "shares": _bind("shares"),
            "points": _bind("sparkline"),
            "sparkTrend": _bind("sparkline_trend"),
            "value": _bind("value"),
            "change": _bind("day"),
            "changeTrend": _bind("day_trend"),
            "share": _bind("weight_short"),
            "sharePct": _bind("weight_pct"),
        }
    ]


def _holdings_list(kind, title, path, prefix):
    """A section title, the table's column headings, and one row per item at `path`.

    Returns (child ids for the parent, components). The list's id is `kind`.
    """
    ids = [f"{kind}_title", f"{kind}_header", kind]
    components = [
        {"id": f"{kind}_title", "component": "SectionTitle", "text": title},
        {"id": f"{kind}_header", "component": "HoldingsHeader"},
        {
            "id": kind,
            "component": "Column",
            "children": {"path": path, "componentId": f"{prefix}_row"},
        },
        *_position_row(prefix),
    ]
    return ids, components


def _mode_badge():
    """The demo/live badge, coloured by /mode."""
    return {"id": "mode_badge", "component": "Badge", "text": _bind("/mode_note"), "tone": _bind("/mode")}


def dashboard_components():
    """The default dashboard: mode badge, three KPI cards, a one-line row per holding.

    Holding rows use a template, so the layout doesn't change with the number
    of holdings.
    """
    holdings_ids, holdings = _holdings_list("holdings", "Holdings", "/positions", "position")
    return [
        {
            "id": "root",
            "component": "Column",
            "children": ["mode_badge", "kpi_row", *holdings_ids, "missing"],
        },
        _mode_badge(),
        *_kpi_row(),
        *holdings,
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
    "holdings": "Holdings",
    "movers": "Biggest moves today",
    "focus": "Selected holdings",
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
    model["answer"] = {"title": plan["title"], "summary": plan["summary"]}
    model["sections"] = sections
    return model


def answer_components(plan):
    """Components for an answer: the answer card, the mode badge, then each section in order."""
    children = ["answer_card", "mode_badge"]
    components = [
        {
            "id": "answer_card",
            "component": "AnswerCard",
            "title": _bind("/answer/title"),
            "summary": _bind("/answer/summary"),
        },
        _mode_badge(),
    ]
    for section in plan["sections"]:
        kind = section["kind"]
        if kind == "kpis":
            children.append("kpi_row")
            components += _kpi_row()
            continue
        path, prefix = (
            ("/positions", "position") if kind == "holdings" else (f"/sections/{kind}", kind)
        )
        ids, parts = _holdings_list(kind, SECTION_TITLES[kind], path, prefix)
        children += ids
        components += parts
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


# --- Answers laid out by the AI itself (layout_agent.py, AI_LAYOUT=a2ui) ---

def layout_data_model(summary, mode, history, title, text):
    """The dashboard data model plus /stocks (each holding by ticker) and the answer text.

    The AI binds to /stocks/TICKER/... so its components can pick holdings by name.
    """
    model = dashboard_data_model(summary, mode, history)
    model["stocks"] = {p["ticker"]: p for p in model["positions"]}
    model["answer"] = {"title": title, "summary": text}
    return model


def binding_paths(model):
    """Every path the AI may bind to: each value under /totals and /stocks/TICKER."""
    paths = {f"/totals/{key}" for key in model["totals"]}
    for ticker, fields in model["stocks"].items():
        paths.update(f"/stocks/{ticker}/{key}" for key in fields)
    return paths


def layout_answer_components(ai_components, content_id="content"):
    """Our answer card, mode badge and missing note around the AI's checked components."""
    return [
        {
            "id": "root",
            "component": "Column",
            "children": ["answer_card", "mode_badge", content_id, "missing"],
        },
        {
            "id": "answer_card",
            "component": "AnswerCard",
            "title": _bind("/answer/title"),
            "summary": _bind("/answer/summary"),
        },
        _mode_badge(),
        *ai_components,
        _text("missing", _bind("/missing_note"), "caption"),
    ]


def create_layout_answer_messages(model, ai_components, surface_id=ANSWER_SURFACE_ID):
    """A2UI messages for an AI-written layout: one createSurface. `model` from layout_data_model."""
    components = layout_answer_components(ai_components)
    check_components(components)
    return [
        {
            "version": A2UI_VERSION,
            "createSurface": {
                "surfaceId": surface_id,
                "catalogId": PORTFOLENS_CATALOG_ID,
                "components": components,
                "dataModel": model,
            },
        }
    ]
