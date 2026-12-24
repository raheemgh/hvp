#!/usr/bin/env python
"""Send ONE prompt file to ONE OpenRouter model and keep the raw answer, to be scored by `bench/<pack>/score_external.py` (CR-044).
Standalone like paid_check.py: it does not import HVP and it does NOT write the HVP spend ledger, so compare the key's `usage` before and after.
The route is the registry's (max_price, data_collection=deny, require_parameters); the sampling is the provider's default (as in a chat app).
    python tools/ask_external.py --model meta/muse-ember --prompt bench/boltane_hard2/PROMPT_EXTERNAL.md --out bench/boltane_hard2/answers/ember_1.txt \
        --cap 0.06 --max-tokens 32000 --price-in 0.15 --price-out 0.60
The worst case (the whole prompt at the input price plus max_tokens at the output price) must fit under --cap or nothing is sent. A call that is cut by
the token limit is still billed: the tool says so and exits with 2."""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cap", type=float, required=True, help="USD: refuse to send if the worst case could exceed it")
    ap.add_argument("--price-in", type=float, default=0.15, help="USD per 1M input tokens: the route pin and the worst-case estimate")
    ap.add_argument("--price-out", type=float, default=0.60, help="USD per 1M output tokens: the route pin and the worst-case estimate")
    ap.add_argument("--max-tokens", type=int, default=32000)
    ap.add_argument("--effort", default="high", help="reasoning effort, or 'none' to send no reasoning option")
    ap.add_argument("--no-require-parameters", action="store_true")
    ap.add_argument("--timeout", type=float, default=900.0)
    ap.add_argument("--base-url", default="https://openrouter.ai/api/v1")
    ap.add_argument("--key-env", default="OPENROUTER_PAID_KEY")
    a = ap.parse_args(argv)
    key = os.environ.get(a.key_env)
    if not key:
        print(f"error: {a.key_env} is not set (read -rs {a.key_env}; export {a.key_env})")
        return 2
    prompt = open(a.prompt, encoding="utf-8").read()
    worst = (len(prompt) / 3 * a.price_in + a.max_tokens * a.price_out) / 1e6  # 3 characters per token is a deliberate over-estimate for code and Arabic
    if a.cap <= 0 or worst > a.cap:
        print(f"refused: the worst case ${worst:.4f} is above --cap ${a.cap:.4f} (prompt {len(prompt)} chars, max_tokens {a.max_tokens}); nothing was sent")
        return 2
    body = {"model": a.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": a.max_tokens, "usage": {"include": True},
            "provider": {"max_price": {"prompt": a.price_in, "completion": a.price_out}, "data_collection": "deny", "require_parameters": not a.no_require_parameters}}
    if a.effort != "none":
        body["reasoning"] = {"effort": a.effort}
    req = urllib.request.Request(a.base_url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=a.timeout) as r:  # noqa: S310 - the base url is the operator's own choice
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        msg = re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "sk-***", " ".join(e.read().decode("utf-8", "replace").split()))[:300]
        print(f"HTTP {e.code}: {msg}")
        return 2
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        print(f"error: {type(e).__name__}: {str(e)[:150]} (the request may still have been billed: compare the key's usage)")
        return 2
    ch = (data.get("choices") or [{}])[0]
    text = (ch.get("message") or {}).get("content") or ""
    u = data.get("usage") or {}
    det = u.get("completion_tokens_details") or {}
    print(f"model {a.model}; provider={data.get('provider')}; finish_reason={ch.get('finish_reason')}; {time.time() - t0:.0f}s; prompt_tokens={u.get('prompt_tokens')}, "
          f"completion_tokens={u.get('completion_tokens')}, reasoning_tokens={det.get('reasoning_tokens')}; answer_chars={len(text)}; cost=${u.get('cost')}")
    if not text.strip():
        print("the answer is EMPTY (the thinking probably used all of --max-tokens); it was billed. Nothing was saved.")
        return 2
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"saved {a.out}")
    return 0 if ch.get("finish_reason") != "length" else 2


if __name__ == "__main__":
    sys.exit(main())
