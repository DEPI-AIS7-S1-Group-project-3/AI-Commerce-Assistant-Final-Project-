"""Test doubles shared by the agent and router tests."""

from ai_commerce_marketplace.llm import LLMResponse, ToolCall, Usage


class FakeLLM:
    """Returns the scripted responses one by one and records what it was sent."""

    name = "fake"

    def __init__(self, *responses):
        self.responses, self.sent = list(responses), []

    def chat(self, messages, tools=(), *, temperature=0.2, max_tokens=1024):
        self.sent.append((list(messages), list(tools)))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def say(text, **kw):
    return LLMResponse(text, (), "stop", Usage(10, 5), kw.pop("provider", "gemini"), "m", **kw)


def call(name, args, id="c1"):
    c = ToolCall(id, name, args)
    return LLMResponse("", (c,), "tool_calls", Usage(10, 2), "gemini", "m")


class AgentLLM:
    """A scripted model for runs where several agents answer at the same time.

    The agent is read from the system prompt, so each agent gets its own script no matter which
    thread asks first. ``meet`` makes every agent wait until that many of them are asking at once:
    the run only finishes if the agents really ran in parallel.
    """

    name = "fake"
    MARKERS = {
        "support": "مساعد الدعم",
        "shopping": "مساعد تسوق",
        "order_actions": "مساعد طلبات العملاء",
        "planner": "You split a message",
    }

    def __init__(self, scripts, meet=0):
        import threading

        self.scripts = {agent: list(items) for agent, items in scripts.items()}
        self.sent = {agent: [] for agent in scripts}
        self.order = []  # the agents in the order their first answer was asked for
        self._lock = threading.Lock()
        self._meeting = threading.Barrier(meet, timeout=5) if meet else None
        self._met = set()

    def _agent(self, messages):
        text = messages[0].content.splitlines()[0]  # the others are named in the later rules
        return next(a for a, marker in self.MARKERS.items() if marker in text)

    def chat(self, messages, tools=(), *, temperature=0.2, max_tokens=1024):
        agent = self._agent(messages)
        with self._lock:
            self.order.append(agent)
            first = agent not in self._met
            self._met.add(agent)
            self.sent[agent].append(list(messages))
        if self._meeting is not None and first:
            self._meeting.wait()  # raises BrokenBarrierError when the others never come
        with self._lock:
            item = self.scripts[agent].pop(0)
        if isinstance(item, Exception):
            raise item
        return item
