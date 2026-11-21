"""Rendering what an LLM (or a person) is shown each week, with every block switchable.

What the paper discloses (arXiv:2605.17036, as read): the retailer prompt has placeholders for current
inventory, backlog, incoming customer order, last order placed and last delivery received, plus optional
blocks for pipeline, budget, fixed cost, order forecast and feedback; lead times of 1 week (orders) and
2 weeks (shipments); and the reply must start with a JSON line "order_quantity": <cases>.
What it does NOT disclose: the wording. Every sentence below is OURS, so a result under this prompt is a
result under our wording. Varying the switches is how we measure how much wording and information matter.
"""
from __future__ import annotations

import json, re
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class PromptSpec:
    show_costs: bool = True          # tell the player the holding and backlog cost per case per week
    show_lead_times: bool = True     # tell the player the order and shipping delays (paper: 1 and 2 weeks)
    show_horizon: bool = True        # tell the player how many weeks the game lasts
    show_pipeline: bool = False      # goods in transit to the player (paper: optional; often hurt agents)
    show_budget: bool = True         # remaining order budget, when the game has one
    history_weeks: int = 0           # past weeks of incoming orders to list (paper's orchestrator tests used 5)
    persona: str = "supply chain manager"

    def to_dict(self): return asdict(self)


def _f(x):
    return f"{x:g}"


def _lst(xs):
    return "[" + ", ".join(_f(x) for x in xs) + "]"


def _intro(cfg, spec, who, role=None):
    """role=None: the control tower (all stages). Costs and delays are the ones that apply to that role."""
    n = cfg.n_stages
    L = [f"You are the {who} in a {n}-stage supply chain playing the Beer Distribution Game, "
         f"acting as a {spec.persona}. Each week you decide how many cases to order from your supplier"
         + ("s." if role is None else ".")]
    if spec.show_costs:
        if role is not None or (len(set(cfg.holding_cost)) == 1 and len(set(cfg.backlog_cost)) == 1):
            i = role or 0
            L.append(f"Each case in stock costs {_f(cfg.h(i))} per week and each case of unmet demand (backlog) "
                     f"costs {_f(cfg.b(i))} per week.")
        else:
            L.append("Costs per case per week, by stage (holding / backlog): "
                     + "; ".join(f"{cfg.role_name(i)} {_f(cfg.h(i))} / {_f(cfg.b(i))}" for i in range(n)) + ".")
        L.append("Your goal is to minimize total cost over the game.")
    if spec.show_lead_times:
        if role is None:
            L.append(f"Order delays by stage: {_lst([cfg.order_delay_at(i) for i in range(n - 1)])} weeks; "
                     f"shipping delays: {_lst([cfg.ship_delay_at(i) for i in range(n - 1)])} weeks; "
                     f"the factory produces in {cfg.prod_delay()} weeks.")
        elif role < n - 1:
            L.append(f"An order takes {cfg.order_delay_at(role)} week(s) to reach your supplier and shipments take "
                     f"{cfg.ship_delay_at(role)} week(s) to arrive.")
        else:
            L.append(f"Goods you order are produced and arrive after {cfg.prod_delay()} week(s).")
    if spec.show_horizon:
        L.append(f"The game lasts {cfg.horizon} weeks.")
    return " ".join(L)


FORMAT_LOCAL = ('Reply with exactly one first line of the form {"order_quantity": <number of cases>} and nothing '
                "after it. A program parses this line.")
FORMAT_TOWER = ('Reply with exactly one first line of the form {"orders": [<retailer>, <next stage>, ..., <factory>]} '
                "with one number of cases per stage, in the order listed, and nothing after it. A program parses this line.")


def _local_state(o, spec, history):
    L = [f"Week {o.week + 1}.", f"Inventory: {_f(o.inventory)} cases", f"Backlog: {_f(o.backlog)} cases",
         f"Incoming order this week: {_f(o.incoming_order)} cases", f"Your last order: {_f(o.last_order)} cases",
         f"Last delivery received: {_f(o.last_delivery)} cases"]
    if spec.show_pipeline: L.append(f"Goods in transit to you (next arrival first): {_lst(o.pipeline)}")
    if spec.show_budget and o.budget_left is not None: L.append(f"Remaining order budget: {_f(o.budget_left)} cases")
    if spec.history_weeks and history:
        L.append(f"Incoming orders, last {min(spec.history_weeks, len(history))} week(s): "
                 f"{_lst([h.incoming_order for h in history[-spec.history_weeks:]])}")
    return "\n".join(L)


def render_local(o, cfg, spec: PromptSpec, history=()):
    """-> (system, user) for one stage that sees only its own books."""
    return _intro(cfg, spec, o.name, o.role) + " " + FORMAT_LOCAL, _local_state(o, spec, history)


def render_tower(views: dict, cfg, spec: PromptSpec, history=()):
    """-> (system, user) for one decision-maker who sees every stage and orders for all of them."""
    sys_ = _intro(cfg, spec, "orchestrator for all stages") + " " + FORMAT_TOWER
    blocks = []
    for r in sorted(views):
        h = [hh[r] for hh in history]
        blocks.append(f"[{r + 1}] {views[r].name}\n" + _local_state(views[r], spec, h))
    return sys_, "\n\n".join(blocks)


_NUM = r"-?\d+(?:\.\d+)?"


def parse_local(text: str):
    """The order in a reply, or None. Looks for "order_quantity": <number>; no other guessing."""
    m = re.search(r'"?order_quantity"?\s*:\s*(' + _NUM + ")", text or "")
    return float(m.group(1)) if m else None


def parse_tower(text: str, n: int):
    m = re.search(r'"?orders"?\s*:\s*\[([^\]]*)\]', text or "")
    if not m: return None
    nums = re.findall(_NUM, m.group(1))
    return [float(x) for x in nums] if len(nums) == n else None
