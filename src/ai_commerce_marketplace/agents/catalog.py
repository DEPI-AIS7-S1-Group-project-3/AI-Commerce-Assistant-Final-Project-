"""The four agents as ``AgentSpec`` objects, in one place for the router."""

from ai_commerce_marketplace.agents import runner
from ai_commerce_marketplace.agents.order_actions import prompts as order_actions_prompts
from ai_commerce_marketplace.agents.order_actions import tools as order_actions_tools
from ai_commerce_marketplace.agents.seller import graph as seller_graph
from ai_commerce_marketplace.agents.seller import prompts as seller_prompts
from ai_commerce_marketplace.agents.seller import tools as seller_tools
from ai_commerce_marketplace.agents.shopping import prompts as shopping_prompts
from ai_commerce_marketplace.agents.shopping import tools as shopping_tools
from ai_commerce_marketplace.agents.support import prompts as support_prompts
from ai_commerce_marketplace.agents.support import tools as support_tools

# A shopping answer about 2 or 3 products can take a search, then a details and a reviews
# lookup per product: 5 rounds ran out on 2026-12-11 and the visitor got the apology.
SHOPPING_MAX_ROUNDS = 7

AGENTS: dict[str, runner.AgentSpec] = {
    "shopping": runner.AgentSpec(
        "shopping",
        shopping_tools.REGISTRY,
        shopping_tools.call_tool,
        shopping_prompts.build_system_prompt,
        max_rounds=SHOPPING_MAX_ROUNDS,
    ),
    "support": runner.AgentSpec(
        "support",
        support_tools.REGISTRY,
        support_tools.call_tool,
        support_prompts.build_system_prompt,
    ),
    "order_actions": runner.AgentSpec(
        "order_actions",
        order_actions_tools.REGISTRY,
        order_actions_tools.call_tool,
        order_actions_prompts.build_system_prompt,
    ),
    "seller": runner.AgentSpec(
        "seller",
        seller_tools.REGISTRY,
        seller_tools.call_tool,
        seller_prompts.build_system_prompt,
        max_rounds=seller_graph.MAX_STEPS,
    ),
}
