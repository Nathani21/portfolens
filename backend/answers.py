"""Answer a question with A2UI messages, using whichever layout mode is switched on.

- "plan" (default): the AI picks ready-made sections (agent.py)
- "a2ui": the AI writes the components itself (layout_agent.py)

Both fall back to the full dashboard with a reason. Pure: no web imports.
"""

import logging

from agent import BACKUP_SECONDS, plan_answer, without_figures
from layout_agent import layout_answer
from ui_builders import (
    binding_paths,
    create_answer_messages,
    create_layout_answer_messages,
    layout_data_model,
)

logger = logging.getLogger(__name__)

UNUSABLE_LAYOUT = "The AI's layout couldn't be used, so here's the full dashboard."


def _response(messages, reason):
    """The body of POST /ask."""
    return {"messages": messages, "fallback": reason is not None, "reason": reason}


def answer_question(question, summary, mode, history, client, layout="plan"):
    """A2UI messages answering `question`, plus whether (and why) we fell back.

    The AI only sees figures in demo mode, where the prices are made up.
    """
    positions = summary["positions"] if mode == "demo" else without_figures(summary["positions"])
    if layout == "a2ui" and client is not None:
        model = layout_data_model(summary, mode, history, "", "")
        result, reason = layout_answer(question, positions, binding_paths(model), client)
        if result is not None:
            title, text, components = result
            model["answer"] = {"title": title, "summary": text}
            try:
                return _response(create_layout_answer_messages(model, components), None)
            except ValueError as error:  # a rule only the final check knows, e.g. weight placement
                logger.warning("AI layout rejected: %s", error)
                reason = UNUSABLE_LAYOUT
        # Picking ready-made sections is a much smaller job, so try that before giving up.
        plan, plan_reason = plan_answer(question, positions, client, BACKUP_SECONDS)
        if plan_reason is None:
            reason = None
        return _response(create_answer_messages(summary, mode, history, plan), reason)

    plan, reason = plan_answer(question, positions, client)
    return _response(create_answer_messages(summary, mode, history, plan), reason)
