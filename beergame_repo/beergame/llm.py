"""LLM players: provider-agnostic clients, and controllers that turn a model reply into orders.

Nothing here talks to the network unless you call a real client. The standard library only (urllib), so no
installs are needed. The clients are written against the providers' documented HTTP APIs but have NOT been
run live from this workspace (no network); try one cheap call first. Keys come from the environment:
ANTHROPIC_API_KEY or OPENAI_API_KEY.

Arms:  A  one LLMAgent per stage, local information (as in the paper)
       C  one LLMTower for all stages with full visibility
       B' one LLMTower-like agent per stage that sees everything: Controller(roles=(i,), visible=all)  (not built yet)
"""
from __future__ import annotations

import json, os, urllib.error, urllib.request
from typing import Callable, Optional

from .control import Agent, Controller, Decision
from .prompt import PromptSpec, render_local, render_tower, parse_local, parse_tower


class LLMConfigError(RuntimeError):
    """A problem that retrying cannot fix: no key, wrong key, unknown model. The run stops instead of
    quietly falling back to 'repeat the last order' for every week."""


# ---------------------------------------------------------------- clients
class LLMClient:
    meta: dict = {}

    def check(self) -> None:
        """Raise LLMConfigError before any money is spent if the client cannot work."""

    def complete(self, system: str, user: str) -> str:
        raise NotImplementedError


class MockClient(LLMClient):
    """A fake model for trying the whole pipeline (prompts, parsing, logs, saving) at zero cost: it simply
    orders what each stage was just asked for. Its numbers say nothing about any real model."""

    def __init__(self):
        self.meta = {"provider": "mock", "model": "order-what-you-receive"}

    def complete(self, system, user):
        import re
        inc = [float(x) for x in re.findall(r"Incoming order this week: (-?[\d.]+)", user)]
        if '"orders"' in system:
            return json.dumps({"orders": inc})
        return json.dumps({"order_quantity": inc[0]})


class ScriptedClient(LLMClient):
    """For tests and for --show-prompt: reply = fn(system, user, call_index). No network."""

    def __init__(self, fn: Callable[[str, str, int], str], label="scripted"):
        self.fn, self.calls, self.meta = fn, 0, {"provider": label}

    def complete(self, system, user):
        r = self.fn(system, user, self.calls); self.calls += 1
        return r


def _http_post(url, headers, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class AnthropicClient(LLMClient):
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, model, temperature=None, max_tokens=512, api_key=None, timeout=120, post=_http_post):
        self.model, self.temperature, self.max_tokens, self.timeout, self._post = model, temperature, max_tokens, timeout, post
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self.meta = {"provider": "anthropic", "model": model, "temperature": temperature, "max_tokens": max_tokens}

    def check(self):
        if not self.api_key: raise LLMConfigError("no API key: run  export ANTHROPIC_API_KEY=...  in this terminal first")

    def complete(self, system, user):
        self.check()
        body = {"model": self.model, "max_tokens": self.max_tokens, "system": system,
                "messages": [{"role": "user", "content": user}]}
        if self.temperature is not None: body["temperature"] = self.temperature
        out = self._post(self.URL, {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, body, self.timeout)
        return "".join(b.get("text", "") for b in out.get("content", []))


class OpenAIClient(LLMClient):
    URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self, model, temperature=None, max_tokens=512, api_key=None, timeout=120, post=_http_post,
                 base_url=None, api_key_env="OPENAI_API_KEY"):
        self.model, self.temperature, self.max_tokens, self.timeout, self._post = model, temperature, max_tokens, timeout, post
        self.api_key = api_key or os.environ.get(api_key_env)
        self.url, self.key_env = base_url or self.URL, api_key_env
        self.meta = {"provider": "openai" if not base_url else "openai-compatible", "model": model,
                     "temperature": temperature, "max_tokens": max_tokens, **({"base_url": base_url} if base_url else {})}

    def check(self):
        if not self.api_key: raise LLMConfigError(f"no API key: run  export {self.key_env}=...  in this terminal first")

    def complete(self, system, user):
        self.check()
        body = {"model": self.model, "max_completion_tokens": self.max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.temperature is not None: body["temperature"] = self.temperature     # some models reject it: leave None
        out = self._post(self.url, {"authorization": f"Bearer {self.api_key}"}, body, self.timeout)
        return out["choices"][0]["message"]["content"] or ""


def make_client(provider, model, temperature=None, max_tokens=512, base_url=None, api_key_env=None):
    if provider == "mock": return MockClient()
    if provider == "anthropic": return AnthropicClient(model, temperature, max_tokens, api_key=os.environ.get(api_key_env) if api_key_env else None)
    if provider == "openai": return OpenAIClient(model, temperature, max_tokens, base_url=base_url, api_key_env=api_key_env or "OPENAI_API_KEY")
    raise ValueError("provider must be 'anthropic' or 'openai'")


# ---------------------------------------------------------------- players
def _ask(client, system, user, parse, retries):
    """-> (parsed or None, log dict). Retries a reply that cannot be parsed; logs every attempt."""
    attempts = []
    for _ in range(retries + 1):
        try:
            text = client.complete(system, user); err = None
        except LLMConfigError:
            raise
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):       # bad key, unknown model, malformed request: retrying will not help
                raise LLMConfigError(f"the API refused the request (HTTP {e.code}). Check the key, the model name and your credit. "
                                     f"Detail: {e.read().decode(errors='replace')[:300]}")
            text, err = "", f"HTTPError {e.code}"
        except Exception as e:                       # network or API error: logged, then retried
            text, err = "", f"{type(e).__name__}: {e}"
        val = parse(text) if not err else None
        attempts.append({"response": text, **({"error": err} if err else {})})
        if val is not None: break
    return val, {"system": system, "prompt": user, "attempts": attempts, "n_attempts": len(attempts),
                 "parsed": val, "fallback": val is None}


class LLMAgent(Agent):
    """Arm A: one stage, local information. A reply that cannot be parsed falls back to repeating the last order."""

    def __init__(self, role, client, spec=PromptSpec(), retries=2, name=None):
        super().__init__(role, name=name or f"LLM[{role}]")
        self.client, self.spec, self.retries, self.hist = client, spec, retries, []

    def reset(self, cfg): self.cfg, self.hist = cfg, []

    def decide(self, week, views):
        r = self.roles[0]; o = views[r]
        system, user = render_local(o, self.cfg, self.spec, self.hist)
        self.hist.append(o)
        val, log = _ask(self.client, system, user, parse_local, self.retries)
        return Decision({r: o.last_order if val is None else val}, log)


class LLMTower(Controller):
    """Arm C: sees every stage, orders for every stage in one reply."""

    def __init__(self, n_stages, client, spec=PromptSpec(), retries=2, name="LLMTower"):
        roles = tuple(range(n_stages))
        super().__init__(roles, visible=roles, name=name)
        self.client, self.spec, self.retries, self.hist = client, spec, retries, []

    def reset(self, cfg): self.cfg, self.hist = cfg, []

    def decide(self, week, views):
        system, user = render_tower(views, self.cfg, self.spec, self.hist)
        self.hist.append(dict(views))
        val, log = _ask(self.client, system, user, lambda t: parse_tower(t, len(self.roles)), self.retries)
        orders = {r: views[r].last_order for r in self.roles} if val is None else dict(zip(self.roles, val))
        return Decision(orders, log)


def arm_controllers(arm, cfg, client, spec=PromptSpec(), retries=2):
    if arm == "A": return [LLMAgent(i, client, spec, retries) for i in range(cfg.n_stages)]
    if arm == "C": return [LLMTower(cfg.n_stages, client, spec, retries)]
    raise ValueError("arm must be 'A' or 'C' (B-prime and H are not built yet)")


def calls_estimate(arm, cfg, runs):
    return (cfg.n_stages if arm == "A" else 1) * cfg.horizon * runs
