"""python3 -m beergame --explain-policies : the four policy constants (beta, alpha, theta, gamma) in depth."""
from __future__ import annotations

import textwrap

from .ui import ACCENT, GOOD, MUTED, WARN, box, pad, rule

W = 100
STERMAN = "Sterman (1989), Management Science 35(3), 321-339.  https://doi.org/10.1287/mnsc.35.3.321"
DISNEY = "Disney & Towill (2003), Omega 31(3), 157-167.  https://doi.org/10.1016/S0305-0483(03)00028-8"
DISNEY2 = "Disney, Towill & van de Velde (2004), Int. J. Production Economics 90(3), 295-309.  https://doi.org/10.1016/j.ijpe.2003.10.009"


def _wrap(lines, width):
    out = []
    for l in lines:
        out += textwrap.wrap(l, width, break_long_words=False, break_on_hyphens=False) or [""]
    return out


def _param(st, name, who, title, blocks):
    """blocks: [(label, [paragraph, ...])] drawn as a solid box, label in accent, text wrapped, references dim."""
    lines = [st.fg(name, ACCENT, True) + st.dim("  ·  ") + st.fg(who, WARN, True) + st.dim("  ·  ") + title, ""]
    for label, paras in blocks:
        lines.append(st.fg(label, GOOD, True))
        for p in paras:
            for w in _wrap([p], W - 8):
                lines.append(st.dim(w) if label in ("Literature", "Reference") else w)
        lines.append("")
    return ["  " + x for x in box(lines[:-1], W - 2, st)] + [""]


def render(st):
    A = lambda x: st.fg(x, ACCENT, True)
    L = [""]
    L += [rule("POLICY PARAMETERS  what the four constants are", W, st), ""]
    for t in textwrap.wrap(
            "A policy is the rule that turns what a player sees into an order. There are two policies here. In the "
            "LOCAL one, every stage orders for itself and sees only its own stock, backlog and incoming orders. In the "
            "ORCHESTRATOR one, a single decision-maker sees every stage and places every stage's order. Four constants "
            "tune them: beta, alpha and theta_local belong to the local rule, gamma and theta_orchestrator to the orchestrator.", W - 4):
        L.append("  " + t)
    L += ["", st.dim("  " + pad("constant", 20) + pad("applies to", 14) + pad("baseline", 10) + pad("allowed", 10) + "in one line")]
    for k, who, base, rng, line in [
            ("beta", "local players", "1", "0 to 1.5", "weight on the orders already on their way"),
            ("alpha", "local players", "1", "0 to 2", "how fast a stock gap is corrected"),
            ("theta_local", "local players", "0.3", "0 to 1", "how quickly the local demand forecast reacts"),
            ("theta_orchestrator", "orchestrator", "0.3", "0 to 1", "the same, for the orchestrator"),
            ("gamma", "orchestrator", "1", "0 to 1.5", "how fast the orchestrator closes its gap")]:
        L.append("  " + A(pad(k, 20)) + pad(who, 14) + pad(base, 10) + pad(rng, 10) + line)

    L += ["", rule("THE TWO RULES", W, st), ""]
    rules = [st.fg("Local player at stage i", WARN, True),
             "order = max(0,  f  +  alpha * ( L*f  -  ( stock + beta * on_order ) ))", "",
             "f        the forecast of incoming orders:   f = theta * (this week's incoming order) + (1 - theta) * (last f)",
             "stock    inventory minus backlog",
             "on_order orders this stage has placed that have not arrived yet (the supply line)",
             "L        the stage's lead time: order delay + shipping delay, in weeks", "",
             "Read it as: order what you expect to be asked for (f), then correct for the gap between the stock you want",
             "(L weeks of forecast demand) and the stock you hold plus the supply line you count.", "",
             st.fg("Orchestrator, for each stage i", WARN, True),
             "order_i = max(0,  f  +  gamma * ( target_i  -  position_i ))", "",
             "position_i  goods held or in transit at stages 0..i, minus the customer backlog, plus what stage i+1 still owes",
             "target_i    f * (cumulative lead time of stages 0..i + safety_weeks), safety_weeks = 0 by default",
             "f           the same smoothed forecast, with theta, built from end-customer demand"]
    rules = [l if l.startswith("\x1b") or l.startswith("order") else x for l in rules for x in (_wrap([l], W - 8) if not l.startswith("\x1b") else [l])]
    for l in box(rules, W - 2, st): L.append("  " + l)
    L += ["", st.dim("  With theta 0.3, alpha 1 and beta 1 the local rule is the baseline."),
          st.dim("  The baseline orchestrator has gamma 1 and theta 0.3."), ""]

    L += [rule("beta  alpha  theta  gamma", W, st), ""]
    L += _param(st, "beta", "local players", "supply line weight", [
        ("What it is", ["The supply line is the beer you have already ordered but not yet received. beta says how much of it "
                        "you count when you decide how much to order. beta = 1 counts all of it; beta = 0 ignores it completely."]),
        ("What it does", ["With beta = 1, a player who is short orders to fill the gap once, then waits for it to arrive. With "
                          "beta < 1, the player keeps seeing an empty shelf, forgets what is on its way, and orders again and again. "
                          "When the deliveries finally land, stock is far too high. The swing travels up the chain and grows at every "
                          "stage: that is the bullwhip effect, and it is the main thing the local team in the results shows.",
                          "beta > 1 over-counts the supply line, so the player under-orders and runs into backlog."]),
        ("Literature", [STERMAN,
                        "Sterman fitted this rule to people playing the game and found that they under-weighted the supply line, which "
                        "is what produced the oscillation and amplification. In his model the weight is called beta.",
                        "The tool's 'beta = 0.34' team is our illustration of an under-weighting player. We have not checked that number "
                        "against the paper's tables."]),
        ("In this tool", ["Baseline 1, allowed 0 to 1.5. Set it in --policies or with --beta. It can change during the game "
                          "and differ per stage (schedules, --schedule-builder beta)."])])
    L += _param(st, "alpha", "local players", "stock adjustment", [
        ("What it is", ["The share of the gap between the stock you want and the stock you have (plus the supply line you count) "
                        "that you try to close in one week. alpha = 1 closes all of it at once; alpha = 0.5 closes half."]),
        ("What it does", ["A large alpha reacts hard: it recovers quickly from a shortfall, but it also overreacts and amplifies noise. "
                          "A small alpha is gentle and smooth, but slow: backlog lingers after a demand jump. Together with beta it "
                          "decides how much of the swing comes from the player's own reaction instead of from demand itself.",
                          "System-dynamics versions write this as a stock adjustment time, which is 1 / alpha weeks."]),
        ("Literature", [STERMAN, "alpha is the stock adjustment fraction of his anchoring-and-adjustment rule."]),
        ("In this tool", ["Baseline 1, allowed 0 to 2. Not asked in --policies; set it with --set alpha=0.5, or as a schedule."])])
    L += _param(st, "theta", "local and orchestrator", "forecast smoothing", [
        ("What it is", ["Each week the forecast of demand is updated: new forecast = theta * this week's demand + (1 - theta) * old "
                        "forecast. theta is how much weight the newest week gets. Roughly, the forecast looks back 1 / theta weeks, "
                        "so theta = 0.3 is about three weeks."]),
        ("What it does", ["A high theta follows demand quickly, and also follows its noise: orders jump. A low theta is smooth, but "
                          "slow to notice that demand has really stepped up, so it runs short first and over-corrects after. In this game, "
                          "demand steps from 4 to 8 in week 5, which is the test of how well theta, beta and alpha work together.",
                          "Smoothing the signal you receive is one of the classic causes of the bullwhip effect (Lee, Padmanabhan & Whang, "
                          "1997, 'demand signal processing')."]),
        ("Literature", [STERMAN, "theta is the forecast smoothing parameter of his expected-demand anchor."]),
        ("In this tool", ["Baseline 0.3, allowed 0 to 1. There are two settings, theta_local and theta_orchestrator, so the two teams can differ. --set theta=0.5 sets both; a specific one wins. Schedules work too."])])
    L += _param(st, "gamma", "orchestrator", "adjustment speed", [
        ("What it is", ["The share of the orchestrator's gap that it closes each week. The gap is the difference between the stock "
                        "position it wants at a stage and the one it has, counting everything held or in transit at that stage and "
                        "below it (the echelon position). gamma = 1 closes the whole gap every week, which is an order-up-to rule."]),
        ("What it does", ["With gamma = 1 the orchestrator corrects fast and exactly, but passes every wobble of demand straight "
                          "up the chain. gamma < 1 spreads the correction over several weeks, so orders are smoother and costs are "
                          "often lower. Too small a gamma leaves the chain short for too long. gamma > 1 overshoots."]),
        ("Literature", ["gamma is our own constant, not a published parameter. The nearest published relatives are the APIOBPCS "
                        "ordering rules, which also correct only a fraction of the inventory and pipeline error each period, and "
                        "show that this lowers the bullwhip:", DISNEY, DISNEY2,
                        "Those rules use separate fractions for the inventory gap and the pipeline gap; ours uses one fraction for the "
                        "combined gap, so the two are relatives and not the same constant.",
                        "The echelon position it uses goes back to Clark & Scarf (1960). Ours is a simple forecast-based version, not "
                        "their optimal policy."]),
        ("In this tool", ["Baseline 1, allowed 0 to 1.5. Set it in --policies or with --gamma. It can change during the game, "
                          "but gamma takes one schedule only, not one per stage."])])

    L += [rule("TRY THIS", W, st), ""]
    for cmd, what in [("--beta 0.34", "one local team that under-weights its supply line, against the baseline"),
                      ("--beta 'steps:0:0.34,8:1'", "starts forgetting the supply line, then learns from week 9"),
                      ("--gamma 0.5", "an orchestrator that corrects half its gap each week"),
                      ("--set theta=0.7 --set alpha=0.5", "a fast forecast with a gentle correction"),
                      ("--policies", "be asked for beta and gamma and see them compared with the baseline")]:
        L += ["  " + st.fg("python3 -m beergame " + cmd, ACCENT), st.dim("      " + what)]
    L.append("")
    return "\n".join(L)
