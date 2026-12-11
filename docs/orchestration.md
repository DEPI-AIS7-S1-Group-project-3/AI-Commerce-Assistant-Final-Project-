# Orchestration: compound messages

One message can ask for several things ("عايز موبايل تحت 10000 وكمان الشحن بكام؟"). The graph
plans the message into tasks, gives each task to the right agent, runs the independent ones
together and the dependent ones in order, and answers once. This page is the design; the
reasons behind the earlier router choices are in [router-decisions.md](router-decisions.md).

## The graph

```text
prepare -> confirm -> plan -> dispatch -> task (1 to 3, together) -> dispatch -> ... -> aggregate
                                                                                     -> guard -> persist
```

When `confirm` just ran a "yes", it goes straight to `guard`.

| Node | What it does |
|---|---|
| `prepare` | loads the conversation history |
| `confirm` | runs a pending action after "yes" (unchanged, see D6) |
| `plan` | splits the message into tasks (`planner.py`), or keeps it whole |
| `dispatch` | starts every task that has not run and whose dependencies are done |
| `task` | one agent answers one task (`execution.py`); several run in parallel threads |
| `aggregate` | joins the answers, stores a confirmation, adds up the trace |
| `guard`, `persist` | as before; one stored turn per message |

A message for one agent is a plan of one task and takes the same path. It makes the same LLM
calls as before (the planner uses no model).

## Planning (`agents/router/planner.py`)

Rules first, the same keyword rules the router uses, so planning usually costs no LLM call. A model can
plan the messages the rules cannot read (see "The LLM planner" below).

1. **Split** into clauses at sentence marks, commas, words such as "وكمان" / "وبعدين" /
   "then" / "also", and a "و" that starts a part with a different agent than the part before.
2. **Choose an agent** per clause with `rules.route`. A clause the rules cannot place joins the
   one before it.
3. **Not compound?** If all clauses go to one agent, there is no plan and the router decides as
   before.
4. **One task per agent.** Clauses for the same agent are one task, so the agent answers once.
   A customer therefore has at most three tasks.

A task **waits** for an earlier one when its clause follows "وبعدين" / "بعد كده" / "then",
starts with "لو" (if), or points back ("ده", "دي", "بتاعه"). A task that waits gets the earlier
question and answer as context. A wrong wait only costs time; a missing one would make an agent
answer without what it needed, so the markers are broad. Everything else runs together.

An agent is asked only its own part. When it was shown the whole message, each agent mentioned
the other parts in its answer ("that is for the shopping assistant").

## The LLM planner (`agents/router/planner_llm.py`)

`PLANNER_MODE` (default `hybrid`):

| Mode | Behaviour |
|---|---|
| `rules` | Rules only. The model is never asked to plan. |
| `hybrid` | Rules first. The model is asked only when the rules cannot place the message, or when `planner.suspect` says one part is placed and another is not (a second request in wording the rules do not know). |
| `llm` | The model plans every message. For evaluation, not for production. |

The model is a proposer, never trusted. It returns JSON `{"tasks": [{"agent", "text", "after"}]}`
and `parse` rejects the plan unless all of this holds:

- 1 to 3 tasks, each agent allowed for the role (a visitor gets no `order_actions`; the seller is never split);
- every number in a task's text is in the message;
- at least 60% of a task's words come from the message (the model may cut, not rewrite);
- an `order_actions` task contains words the rules read as an action;
- `after` points only to an earlier task of another agent; tasks of one agent are joined.

The waits are not left to the model: when the message itself shows one ("وبعدين", "بعد كده",
"then", a part starting with "لو", or "ده" / "بتاعه"), the dependency is added to the plan even if the
model left it out. In the first real run the model missed "وبعدين" every time. An action word may also
be a prefixed form such as "اكنسله".

In `hybrid`, a plan from the model is used only when it has more than one task (or the rules had
no answer at all); a rule decision is never overridden by a one-task plan. If the model fails
or its plan is invalid, the router falls back to the rules or the single-agent path, with no
second call when the model was already asked. The trace shows `by: "llm_planner"` and the provider.

Limits: when the rules are wrong and not suspect (both parts placed on the same agent, or a
wrong split), the model is not asked. Only `llm` mode would catch those.

## Running (`agents/router/execution.py`)

- LangGraph runs the tasks that are ready at the same time (the `Send` API). Each task is a
  normal agent loop (`runner.run_agent`) with its own tool rounds and its own cap:
  `AgentSpec.max_rounds` in `agents/catalog.py`, 7 model calls for Shopping and Seller (a search
  then a details and a reviews lookup per product, or several sales queries) and 5 for the others.
  Past the cap the agent answers with the apology.
- The agents share one database session, which is not meant for two threads at once, so one
  lock guards every tool call. What overlaps is the wait for the LLM, which is the slow part.
- A task never changes the conversation. A confirmation to store comes back in its result and
  `aggregate` stores it.
- If an LLM call fails for one task, the others are still answered and the reply says which part
  could not be answered. If every task fails, the error goes up and the API answers `503`, as for
  a single agent.

## Answer (aggregator)

The answers are joined in plan order, separated by a blank line. A confirmation question is
always last. **There is no LLM call to rewrite them**: a rewrite costs quota and could change a
number, a source or the fixed confirmation question that the guard already checked.

Every part passes the output guard on its own (a made-up source or a false "I cancelled it" is
replaced in that part only), and the guard report in the trace is the sum.

## Sensitive actions stay human-in-the-loop

A cancellation or return task only prepares the action. The server stores it for 10 minutes and
runs it after a "yes", exactly as in a single message. The answers of the other tasks come with
the question, and the question is the last thing in the reply. Nothing changes in the same turn.
A visitor has no Order Actions agent; a seller has one agent and is never split.

## Trace (development only)

`trace.plan` lists the tasks (`id`, `agent`, `text`, `after`). `trace.tasks` has each task's
model, rounds and number of tool calls (or `failed` with the error code). `tools`, `rounds` and
`tokens` are totals, as for a single agent, and each tool call carries its `task`.

## Checking it

| Command | What it checks | Cost |
|---|---|---|
| `uv run python -m scripts.planner_eval` | 46 labelled messages: tasks, agents, waits (`--mode rules`, the default) | none |
| `uv run python -m scripts.planner_eval --mode hybrid --delay 5` | the same messages with the model asked as in production; prints right/total, model calls | one call per asked message |
| `uv run python -m scripts.planner_eval --mode llm --delay 5` | the model plans every message (comparison only) | about one call per message |
| `uv run python -m scripts.orchestration_eval` | 4 compound messages through the whole assistant with your LLM key; nothing is saved | about 10 calls |
| `uv run pytest tests/unit/test_planner.py tests/integration/test_orchestration.py` | the planner, real parallelism, order, failures, confirmation, guards | none |

The parallel test proves that two agents ask the model at the same time (each waits for the
other). It does not measure the time saved with a real provider: `orchestration_eval` prints the
run time.

## Limits

- The planner is keyword rules plus an optional model proposal in `hybrid` mode. Messages the
  rules cannot place and `suspect` does not flag are answered by one agent. English is weaker
  than Egyptian Arabic. A case the rules get wrong is marked `known_gap` in
  `router/eval/plans.json`; none is marked now, since the four open ones were placed by rules.
  A new wording that the rules miss should be added as a case with `known_gap` first.
- The labelled messages were written by the planner's author and some were used to tune it: the
  score shows no regression, not accuracy on real customers' messages.
- A compound message costs the sum of its agents' calls (about 2 to 3 each) against a free-tier
  quota; the per-user limit counts messages, not calls.
- Two cancellations in one message are one task for one agent; only one action can wait for a
  "yes" at a time.
- Product cards come from the first task that found products.
- With "if it arrived, return it", the Support answer is given to the Order Actions agent as
  context, but the action's eligibility is still decided by its own tools, not by that answer.
