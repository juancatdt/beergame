"""The named teams used by the demo screen. Hand-written policies, not results about the paper's agents."""
from . import EchelonTower, decentralized_team


def teams(cfg, mode="both"):
    n = cfg.n_stages
    every = {
        "local, beta=1": lambda: decentralized_team(cfg),
        "local, beta=0.34": lambda: decentralized_team(cfg, beta=0.34),
        "orchestrator, gamma=1": lambda: [EchelonTower(n)],
        "orchestrator, gamma=0.5": lambda: [EchelonTower(n, gamma=0.5)],
    }
    keep = {"both": ("local", "orchestrator"), "local": ("local",), "orchestrator": ("orchestrator",)}[mode]
    return {k: v for k, v in every.items() if k.startswith(keep)}
