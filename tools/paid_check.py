"""Capability check for ONE paid model on OpenRouter, with a HARD spend ceiling. Standalone: it does not import HVP.

It sends a few tiny requests, each with a different way of asking the model to think less or more, and prints for each:
HTTP status, seconds, reasoning tokens, output tokens and cost. Use the result to decide the --fast-options / --think-options
of `python -m hvp.ame.paid`. Before every call it adds the call's WORST case to what was spent so far and stops if that would
cross the ceiling (default $0.02). It never prints the key.

    export OPENROUTER_PAID_KEY=...        # a key with a credit limit set on openrouter.ai
    python tools/paid_check.py            # model z-ai/glm-5.3-flash:floor, ceiling $0.02
    python tools/paid_check.py --cap 0.01 --model z-ai/glm-5.3-flash:floor
    python tools/paid_check.py --route --cap 0.01 --max-tokens 300 --model openai/gpt-6-luna   # CR-042: why does the registry's pinned route answer 404?

`--route` sends the request exactly as the pilot does (the three route pins of hvp.ame.paid: max_price, data_collection=deny, require_parameters,
plus temperature 0.2 and usage accounting), then once more with each element left out. The variant that turns 404 into 200 names the culprit.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request

PROMPT = "Write a Python function is_palindrome(s) that ignores case and non-alphanumerics. Reply with code only."
VARIANTS = [
    ("no options (provider default)", {}),
    ("reasoning effort none", {"reasoning": {"effort": "none"}}),
    ("reasoning enabled=false", {"reasoning": {"enabled": False}}),
    ("reasoning effort low", {"reasoning": {"effort": "low"}}),
    ("reasoning effort high", {"reasoning": {"effort": "high"}}),
]


def route_variants(price_in: float, price_out: float) -> list[tuple[str, dict]]:
    """The registry's route (CR-030) and the same request with one element left out at a time. `_drop` names body keys to remove."""
    pins = {"max_price": {"prompt": price_in, "completion": price_out}, "data_collection": "deny", "require_parameters": True}
    think = {"reasoning": {"effort": "high"}}

    def with_pins(**off) -> dict:
        return {"provider": {k: v for k, v in pins.items() if k not in off}, **think}
    return [
        ("registry route (all three pins, temperature 0.2)", with_pins()),
        ("without require_parameters", with_pins(require_parameters=1)),
        ("without data_collection=deny", with_pins(data_collection=1)),
        ("without max_price", with_pins(max_price=1)),
        ("without temperature (all pins kept)", {**with_pins(), "_drop": ["temperature"]}),
        ("no pins at all", dict(think)),
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="z-ai/glm-5.3-flash:floor")
    ap.add_argument("--cap", type=float, default=0.02, help="hard ceiling in USD for the whole check")
    ap.add_argument("--max-tokens", type=int, default=1500)
    ap.add_argument("--price-in", type=float, default=0.15, help="USD per million input tokens used for the WORST case")
    ap.add_argument("--price-out", type=float, default=0.60, help="USD per million output tokens used for the WORST case")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--base-url", default="https://openrouter.ai/api/v1")
    ap.add_argument("--key-env", default="OPENROUTER_PAID_KEY")
    ap.add_argument("--route", action="store_true", help="CR-042: replay the pilot's pinned route and leave out one element at a time")
    a = ap.parse_args()
    key = os.environ.get(a.key_env, "")
    if not key:
        print(f"{a.key_env} is not set")
        return 2
    worst = (len(PROMPT) / 3 * a.price_in + a.max_tokens * a.price_out) / 1e6
    spent = 0.0
    print(f"model {a.model}; ceiling ${a.cap:.4f}; worst case per call ${worst:.5f}")
    for name, opts in (route_variants(a.price_in, a.price_out) if a.route else VARIANTS):
        opts = dict(opts)
        drop = opts.pop("_drop", [])
        if spent + worst > a.cap:
            print(f"- {name}: SKIPPED (the next call could cross the ceiling; spent ${spent:.5f})")
            break
        body = {"model": a.model, "messages": [{"role": "user", "content": PROMPT}], "max_tokens": a.max_tokens, "temperature": 0.2,
                "usage": {"include": True}, **opts}
        for k in drop:
            body.pop(k, None)
        req = urllib.request.Request(a.base_url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        t = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=a.timeout) as r:  # noqa: S310
                data = json.loads(r.read())
            u = data.get("usage") or {}
            cost = u.get("cost")
            cost = float(cost) if isinstance(cost, (int, float)) else (u.get("prompt_tokens", 0) * a.price_in + u.get("completion_tokens", 0) * a.price_out) / 1e6
            spent += cost
            reasoning = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
            text = (data["choices"][0]["message"].get("content") or "")
            print(f"- {name}: HTTP 200, {time.monotonic() - t:.1f}s, reasoning_tokens={reasoning}, completion_tokens={u.get('completion_tokens')}, "
                  f"content_chars={len(text)}, cost=${cost:.6f}, provider={data.get('provider')}")
        except urllib.error.HTTPError as e:
            msg = e.read(300).decode("utf-8", "replace").replace(key, "***")
            print(f"- {name}: HTTP {e.code} {msg[:160]!r}")
        except Exception as e:  # noqa: BLE001
            print(f"- {name}: {type(e).__name__}: {str(e)[:100]}")
    print(f"spent about ${spent:.6f} of ${a.cap:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
