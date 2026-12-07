"""The planner: turns one message into one or several tasks, each for one agent.

    "عايز موبايل تحت 10000 وكمان الشحن بكام؟"
        -> t1 shopping: "عايز موبايل تحت 10000"
           t2 support:  "الشحن بكام؟"            (no dependency: both can run together)

It uses the same keyword rules as the router (``rules.route``), so planning costs no LLM call
and the free-tier quota is spent only on the agents' own answers. ``planner_llm`` may propose a
plan for messages the rules cannot read (``suspect`` finds them). The steps:

1. Split the message into clauses: sentence marks, words such as "وكمان" / "وبعدين", commas,
   and a "و" that joins two clauses.
2. Give every clause an agent with ``rules.route``. A clause with no clear signal is joined to
   the clause before it (or after it, when it is the first), so a half sentence is never sent
   to an agent alone.
3. A message whose clauses all go to one agent is not compound: the planner returns ``None``
   and the router handles it exactly as before.
4. Clauses of the same agent become one task, so an agent answers once.

A task waits for an earlier one (``after``) when its clause follows "وبعدين" / "بعد كده" /
"then", starts with "لو" (if), or points back with a word like "ده", "دي", "بتاعه". A wrong
"wait" only costs time. A missing one would make an agent answer without the answer it needed,
so the markers are broad. Everything else runs together.

Not covered: a clause the keyword rules cannot place, and a compound request written as one
unbroken phrase with no "و" or mark. Those are answered by one agent, as before.
"""

import re
from dataclasses import dataclass

from ai_commerce_marketplace.agents.router.rules import ALLOWED, Agent, Role, route
from ai_commerce_marketplace.nlp.arabic import normalize_ar

_SENTENCE = re.compile(r"[؟?!.\n؛;]+")
_COMMA = re.compile(r"[،,]+")
_SEQUENCE = r"(?:و?بعدين|و?بعد كد[هاي]|و?بعدها|ثم|then|and then|after that)"
_ADDITION = r"(?:وكمان|كمان|و[أا]يضا|[أا]يضا|also|and also|plus)"
_CONNECTOR = re.compile(rf"(?<!\w)({_SEQUENCE}|{_ADDITION})(?!\w)", re.I)
_IS_SEQUENCE = re.compile(_SEQUENCE, re.I)
# Words that point back at something said in an earlier clause ("this one", "its", "them").
_POINTERS = {
    normalize_ar(w)
    for w in (
        "ده",
        "دا",
        "دي",
        "دول",
        "بتاعه",
        "بتاعها",
        "بتاعهم",
        "نفسه",
        "نفسها",
        "it",
        "that",
        "this",
        "them",
        "these",
        "those",
        "same",
    )
}
# "I want to know the shipping fee": the request words say nothing about the topic.
_FILLER = {
    normalize_ar(w)
    for w in ("عايز", "عاوز", "عايزه", "محتاج", "نفسي", "اعرف", "قولي", "عرفني", "اعرفني", "ممكن")
}
# A clause that starts like this is conditional on what the clause before it turned out to be.
_CONDITION = {normalize_ar(w) for w in ("لو", "اذا", "لما", "if", "once", "when")}
MAX_TASKS = 3


@dataclass(frozen=True)
class Task:
    id: str
    agent: Agent
    text: str
    after: tuple[str, ...] = ()  # ids of the tasks whose answers this one needs first


@dataclass(frozen=True)
class Plan:
    tasks: tuple[Task, ...]

    def as_trace(self) -> list[dict[str, object]]:
        return [
            {"id": t.id, "agent": t.agent, "text": t.text, "after": list(t.after)}
            for t in self.tasks
        ]


@dataclass(frozen=True)
class _Clause:
    text: str
    sequential: bool  # follows "وبعدين" / "then": needs the clause before it
    agent: Agent | None = None


# A clause made only of these asks about the thing before it: "الشحن بياخد كام يوم وبكام" is one
# question about shipping, and "وبكام" is not a second request to shop.
_PRICE_ONLY = {
    normalize_ar(w) for w in ("بكام", "سعر", "سعره", "سعرها", "تقييم", "تقييمات", "جنيه")
}


def _price_only(text: str) -> bool:
    words = [w for w in normalize_ar(text).split() if w not in _FILLER]
    return bool(words) and all(
        w in _PRICE_ONLY or w.removeprefix("و") in _PRICE_ONLY for w in words
    )


def _decide(text: str, role: Role) -> Agent | None:
    """The agent the rules pick for a clause, also trying it without a leading "و"."""
    if _price_only(text):
        return None  # no request of its own: it belongs to the clause before it
    words = text.split()
    candidates = [text]
    if words and words[0].startswith("و") and (words[0] == "و" or len(words[0]) >= 4):
        candidates.insert(0, " ".join([words[0][1:], *words[1:]]).strip())
    for candidate in candidates:
        if candidate and (decision := route(candidate, role, None)):
            return decision.agent
    # "عايز اعرف الشحن بكام" mixes a request word with a rule word: try it without the request.
    for candidate in candidates:
        bare = " ".join(w for w in candidate.split() if normalize_ar(w) not in _FILLER)
        if bare != candidate and bare and (decision := route(bare, role, None)):
            return decision.agent
    return None


def _is_join(word: str) -> bool:
    """A word that joins two requests: "و" alone, "and", or "و" + a word such as "وايه".

    "وهل" ("and whether") is only three letters, so it is named here.
    """
    return word in {"و", "and"} or (word.startswith("و") and (len(word) >= 4 or word == "وهل"))


def _split_waw(text: str, role: Role) -> list[str]:
    """Cut a clause where a "و" starts a part that has a different agent than the part before."""
    words = text.split()
    for i in range(1, len(words)):
        word = words[i]
        if not _is_join(word):
            continue
        left, right = " ".join(words[:i]), " ".join(words[i:])
        a, b = _decide(left, role), _decide(right, role)
        if a and b and a != b:
            return [left, *_split_waw(right, role)]
    return [text]


def _clauses(message: str, role: Role) -> list[_Clause]:
    out: list[_Clause] = []
    sequential = False
    for sentence in _SENTENCE.split(message):
        parts = _CONNECTOR.split(sentence)  # text, connector, text, ...
        for i, part in enumerate(parts):
            if i % 2:
                sequential = sequential or bool(_IS_SEQUENCE.fullmatch(part))
                continue
            for piece in _COMMA.split(part):
                for text in _split_waw(piece.strip(), role):
                    text = re.sub(r"^(?:و|and)\s+", "", text.strip(), flags=re.I)
                    if text:
                        out.append(_Clause(text, sequential))
                        sequential = False
    return out


# Rule nouns that take a possessive suffix: "ضمانهم" is "their warranty", about things said before.
_RULE_NOUNS = {normalize_ar(w) for w in ("ضمان", "سياسه", "شروط", "استبدال", "شحن", "توصيل")}
_POSSESSIVE = ("هم", "ها")


def _points_back(text: str) -> bool:
    words = normalize_ar(text).split()
    first = words[0].removeprefix("و") if words else ""
    possessive = any(
        w.endswith(s) and w[: -len(s)] in _RULE_NOUNS for w in words for s in _POSSESSIVE
    )
    return bool(_POINTERS & set(words)) or first in _CONDITION or possessive


def waits_for_previous(before: str, text: str) -> bool:
    """Whether a part of a message needs the answer to the part before it.

    ``before`` is the message up to the part: it ends with "وبعدين" / "then" for a sequence.
    The part itself may start with "لو" or point back ("ده", "بتاعه").
    """
    return bool(re.search(rf"(?:{_SEQUENCE})\W*$", before.strip(), re.I)) or _points_back(text)


def plan(message: str, role: Role) -> Plan | None:
    """The tasks of a compound message, or None when one agent can answer all of it."""
    if len(ALLOWED[role]) < 2:
        return None
    clauses = [
        _Clause(c.text, c.sequential, _decide(c.text, role)) for c in _clauses(message, role)
    ]
    if len(clauses) < 2:
        return None

    # A clause with no signal belongs to its neighbour.
    merged: list[_Clause] = []
    carry = ""
    for clause in clauses:
        if clause.agent is None:
            if merged:
                last = merged[-1]
                merged[-1] = _Clause(f"{last.text} {clause.text}", last.sequential, last.agent)
            else:
                carry = f"{carry} {clause.text}".strip()
            continue
        text = f"{carry} {clause.text}".strip() if carry else clause.text
        merged.append(_Clause(text, clause.sequential, clause.agent))
        carry = ""
    if len({c.agent for c in merged}) < 2:
        return None

    # One task per agent, in the order each agent first appears.
    order: list[Agent] = []
    for clause in merged:
        assert clause.agent is not None
        if clause.agent not in order:
            order.append(clause.agent)
    if len(order) > MAX_TASKS:
        return None
    ids = {agent: f"t{n}" for n, agent in enumerate(order, 1)}
    texts: dict[Agent, list[str]] = {agent: [] for agent in order}
    after: dict[Agent, set[str]] = {agent: set() for agent in order}
    for i, clause in enumerate(merged):
        assert clause.agent is not None
        texts[clause.agent].append(clause.text)
        if i and (clause.sequential or _points_back(clause.text)):
            earlier = merged[i - 1].agent
            # Only tasks that come before this one in the plan can be waited for.
            if (
                earlier
                and earlier != clause.agent
                and order.index(earlier) < order.index(clause.agent)
            ):
                after[clause.agent].add(ids[earlier])
    return Plan(tuple(Task(ids[a], a, " ".join(texts[a]), tuple(sorted(after[a]))) for a in order))


def _pairs(message: str) -> list[tuple[str, str]]:
    """Every way to cut the message in two at a mark, a connector word or a "و"."""
    pieces: list[str] = []
    for sentence in _SENTENCE.split(message):
        for part in _CONNECTOR.split(sentence)[::2]:
            pieces += [p.strip() for p in _COMMA.split(part) if p.strip()]
    pairs = list(zip(pieces, pieces[1:], strict=False))
    for piece in pieces:
        words = piece.split()
        for i in range(1, len(words)):
            if _is_join(words[i]):
                pairs.append((" ".join(words[:i]), " ".join(words[i:])))
    return pairs


def suspect(message: str, role: Role) -> bool:
    """Whether the message may hold two requests that the rules could not tell apart.

    True when it can be cut in two parts of at least two words where the rules place one part
    and not the other: the unplaced part may be a request in wording the rules do not know. Only
    then is it worth a model call. A message whose parts all go to the same agent is not
    suspect, and neither is one the rules already split.
    """
    if len(ALLOWED[role]) < 2:
        return False
    whole = route(message, role, None)
    for left, right in _pairs(message):
        if len(left.split()) < 2 or len(right.split()) < 2:
            continue
        a, b = _decide(left, role), _decide(right, role)
        if (a is None) == (b is None):
            continue
        # "عايز موبايل وسعره كام": a short tail the rules cannot place, after a part that goes
        # where the whole message goes, is a detail of that request, not a second one.
        placed, tail = (left, right) if a else (right, left)
        if len(tail.split()) <= 3 and whole is not None and whole.agent == (a or b):
            continue
        return True
    return False
