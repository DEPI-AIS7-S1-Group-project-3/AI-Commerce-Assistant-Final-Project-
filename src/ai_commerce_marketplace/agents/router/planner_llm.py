"""The planner with a model: for messages the keyword rules cannot split or place.

The rules planner (``planner.py``) is free and exact for the wordings it knows. This one asks
the LLM to split the message into tasks, and it is used only when the rules cannot decide (see
``graph.py`` and ``PLANNER_MODE``). The model is a proposer, never trusted: ``parse`` accepts a
plan only if all of this holds, otherwise it returns None and the router goes on as it did
before the model was asked.

- the agents are allowed for the role (a visitor has no Order Actions agent), at most three tasks
- every number in a task is in the customer's message (the model cannot invent an order number)
- the words of a task come from the message (the model must copy, not rewrite)
- an Order Actions task is only accepted when its words hold an action (the keyword rules, or a
  cancel / return stem such as "اكنسله")
- a task can only wait for an earlier task; the waits the message itself shows ("وبعدين", "then",
  "ده") are added whatever the model said, because models leave them out

A task for an agent that already has one is joined to it, as the rules planner does.
"""

import json
import re
from dataclasses import dataclass

from ai_commerce_marketplace.agents.router.classify import parse_label
from ai_commerce_marketplace.agents.router.planner import (
    MAX_TASKS,
    Plan,
    Task,
    plan,
    suspect,
    waits_for_previous,
)
from ai_commerce_marketplace.agents.router.rules import ALLOWED, Agent, Role, route
from ai_commerce_marketplace.llm import LLMClient, LLMError, LLMResponse, Message
from ai_commerce_marketplace.nlp.arabic import normalize_ar

_ABOUT: dict[str, str] = {
    "shopping": "finding, comparing and asking about products: price, specs, reviews, stock",
    "support": "store policies (shipping, returns, warranty, payment) and the status of an order",
    "order_actions": "asking to CANCEL or RETURN an order, which the customer must confirm",
}
_EXAMPLES = """\
Message: عايز موبايل رخيص وكمان الشحن بكام
{"tasks":[{"agent":"shopping","text":"عايز موبايل رخيص","after":[]},\
{"agent":"support","text":"الشحن بكام","after":[]}]}

Message: دورلي على لابتوب وبعدين قولي ضمانه كام
{"tasks":[{"agent":"shopping","text":"دورلي على لابتوب","after":[]},\
{"agent":"support","text":"قولي ضمانه كام","after":[1]}]}

Message: الشحن بكام للصعيد
{"tasks":[{"agent":"support","text":"الشحن بكام للصعيد","after":[]}]}
"""
_ACTION_STEMS = ("كنسل", "اكنسل", "الغي", "الغا", "ارجع", "cancel", "return")
_SMALL = 0.6  # least share of a task's words that must come from the message


def system_prompt(role: Role) -> str:
    agents = [a for a in ALLOWED[role] if a in _ABOUT]
    lines = "\n".join(f'- "{a}": {_ABOUT[a]}' for a in agents)
    return (
        "You split a message from a customer of an online store (Egyptian Arabic or English) "
        "into tasks, one task per agent that must answer part of it.\n"
        f"Agents:\n{lines}\n\n"
        "Rules:\n"
        "- Reply with JSON only: "
        '{"tasks":[{"agent": ..., "text": ..., "after": [...]}]}.\n'
        "- Use one task when one agent can answer everything. Never split just because the "
        "message has two sentences or an 'and'.\n"
        "- At most one task per agent, at most three tasks.\n"
        '- "text" is the part of the message for that agent, copied from the message in the '
        "customer's own words. Do not rewrite it, translate it or add numbers.\n"
        '- "after" lists the numbers (1, 2, ...) of earlier tasks whose answer this task needs '
        "first, for example it says 'it', 'its', 'the one', 'then', or only makes sense if the "
        "earlier task is answered. Otherwise [].\n"
        '- Use "order_actions" only if the customer asks to cancel or return an order; a '
        'question about whether they can is "support".\n\n' + _EXAMPLES
    )


def _digits(text: str) -> set[str]:
    return set(re.findall(r"\d+", normalize_ar(text)))


def _from_message(text: str, message: str) -> bool:
    words = normalize_ar(text).split()
    if not words:
        return False
    whole = normalize_ar(message)
    return sum(w in whole for w in words) / len(words) >= _SMALL


def parse(text: str, message: str, role: Role) -> Plan | None:
    """The model's reply as a plan, or None when anything about it cannot be trusted."""
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        raw = json.loads(match.group(0)).get("tasks")
    except (ValueError, AttributeError):
        return None
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_TASKS:
        return None
    allowed = [a for a in ALLOWED[role] if a in _ABOUT]
    known = _digits(message)
    items: list[tuple[Agent, str, list[int]]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            return None
        agent, said = entry.get("agent"), entry.get("text")
        if agent not in allowed or not isinstance(said, str) or not said.strip():
            return None
        said = said.strip()
        if not _digits(said) <= known or not _from_message(said, message):
            return None
        if agent == "order_actions":
            decision = route(said, role, None)
            stems = any(w.startswith(_ACTION_STEMS) for w in normalize_ar(said).split())
            if not stems and (decision is None or decision.agent != "order_actions"):
                return None
        after = entry.get("after")
        refs = [n for n in after if isinstance(n, int)] if isinstance(after, list) else []
        if items and _waits(said, message):
            refs.append(len(items))  # the task before this one
        items.append((agent, said, refs))
    return _plan(items)


def _waits(said: str, message: str) -> bool:
    """Whether the message itself shows that this part needs the one before it."""
    at = message.find(said)
    if at < 0:
        at = message.find(" ".join(said.split()[:2]))
    return waits_for_previous(message[: max(at, 0)], said)


def _plan(items: list[tuple[Agent, str, list[int]]]) -> Plan:
    order: list[Agent] = []
    for agent, _, _ in items:
        if agent not in order:
            order.append(agent)
    ids = {agent: f"t{n}" for n, agent in enumerate(order, 1)}
    texts: dict[Agent, list[str]] = {agent: [] for agent in order}
    after: dict[Agent, set[str]] = {agent: set() for agent in order}
    for position, (agent, said, refs) in enumerate(items, 1):
        texts[agent].append(said)
        for ref in refs:
            # only an earlier task can be waited for, and only a different agent's
            if 1 <= ref < position:
                earlier = items[ref - 1][0]
                if earlier != agent and order.index(earlier) < order.index(agent):
                    after[agent].add(ids[earlier])
    return Plan(tuple(Task(ids[a], a, " ".join(texts[a]), tuple(sorted(after[a]))) for a in order))


def plan_with_llm(
    llm: LLMClient, message: str, role: Role, last_agent: Agent | None
) -> tuple[Plan | None, LLMResponse]:
    """Ask the model. LLM errors propagate: the caller decides to go on without a plan."""
    hint = f"\nThe previous message was answered by: {last_agent}." if last_agent else ""
    reply = llm.chat(
        [
            Message("system", system_prompt(role) + hint),
            Message("user", f"Message: {message}"),
        ],
        temperature=0.0,
        max_tokens=500,
    )
    proposed = parse(reply.text, message, role)
    if proposed is None and '"tasks"' not in reply.text:
        # A model that answers with a bare label, as the router's one-word prompt asks, still
        # chooses the agent: one task for the whole message.
        label = parse_label(reply.text, ALLOWED[role])
        if label is not None and label in _ABOUT:
            proposed = Plan((Task("t1", label, message),))
    return proposed, reply


@dataclass(frozen=True)
class Planned:
    """What the planners decided for a message."""

    plan: Plan | None  # None: one agent answers, chosen by the router as before
    by: str = ""  # "planner" (keywords) or "llm_planner"
    provider: str | None = None
    asked: bool = False  # the model was asked, so the router must not ask it again


def make_plan(
    llm: LLMClient,
    message: str,
    role: Role,
    last_agent: Agent | None,
    mode: str,
    decision: Agent | None,
) -> Planned:
    """Plan a message in the given mode. ``decision`` is the agent the rules pick for it, if any.

    1. The keyword planner (not in "llm" mode): free and exact for the wordings it knows.
    2. The model, in "hybrid" mode only when the rules could not place the message or may have
       missed a second request in it (``suspect``), in "llm" mode always. A model error or a
       plan that fails its checks leaves things as they were; with a rule decision, a plan of
       one task does not override it.
    """
    if mode != "llm":
        rules = plan(message, role)
        if rules is not None:
            return Planned(rules, "planner")
    if mode == "rules" or len(ALLOWED[role]) < 2:
        return Planned(None)
    if not (mode == "llm" or decision is None or suspect(message, role)):
        return Planned(None)
    try:
        proposed, reply = plan_with_llm(llm, message, role, last_agent)
    except LLMError:
        return Planned(None, asked=True)
    if proposed is not None and (len(proposed.tasks) > 1 or decision is None or mode == "llm"):
        return Planned(proposed, "llm_planner", reply.provider, True)
    return Planned(None, asked=True)
