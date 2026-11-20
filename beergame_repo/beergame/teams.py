"""The named teams used by the demo screen. Hand-written policies, not results about the paper's agents."""
from . import EchelonTower, decentralized_team


def teams(cfg):
    n = cfg.n_stages
    return {
        "local, beta=1": lambda: decentralized_team(cfg),
        "local, beta=0.34": lambda: decentralized_team(cfg, beta=0.34),
        "orchestrator, gamma=1": lambda: [EchelonTower(n)],
        "orchestrator, gamma=0.5": lambda: [EchelonTower(n, gamma=0.5)],
    }
