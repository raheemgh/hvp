"""CR-024/CR-025: transport failures must not abort work that can still be finished (found in the first free-tier pilots)."""
import http.client
import json
import time

import pytest
from helpers import BUGGY, GOOD, Scripted, add_unit
from test_solve_http import ENV, P, registry

from hvp.ame.client import ChatClient, ProviderUnavailable
from hvp.ame.router import AME
from hvp.phase2.models import Pool
from hvp.phase2.pipeline import Features, build_unit
from hvp.runner.executor import Executor

POOL = Pool(families=["fa", "fb", "fc"], strong_family="fa")
EX = Executor()


def feat(**kw):
    return Features(**{"n_candidates": 3, **kw})


def _ok_body(text="hello"):
    return json.dumps({"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}).encode()


def test_incomplete_read_is_a_network_error_that_is_retried_and_named():
    calls = {"n": 0}

    def flaky(url, headers, body, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise http.client.IncompleteRead(b"par")  # HTTPException, not OSError: it used to escape and kill the whole run
        return 200, {}, _ok_body()

    chat = ChatClient(AME(registry(1), P["ame"], time.time), ENV, flaky)
    assert chat.complete("hi", None, "r1") == "hello" and calls["n"] == 2
    assert any(c["outcome"] == "network_error" and c["detail"] == "IncompleteRead" for c in chat.calls)


def test_a_persistent_network_failure_names_the_exception_class():
    def dead(url, headers, body, timeout):
        raise http.client.IncompleteRead(b"x")

    chat = ChatClient(AME(registry(1), P["ame"], time.time), ENV, dead, attempts=2)
    with pytest.raises(ProviderUnavailable) as e:
        chat.complete("hi", None, "r1")
    assert "network error (IncompleteRead)" in str(e.value)


class Unreachable(Scripted):
    """Scripted models whose chosen families can be 'down' for generate / repair / arbitrate."""

    def __init__(self, *a, down_gen=(), down_repair=(), down_arbiter=False, **k):
        super().__init__(*a, **k)
        self.down_gen, self.down_repair, self.down_arbiter = set(down_gen), set(down_repair), down_arbiter

    def generate(self, unit, family, strategy, attempt):
        if family in self.down_gen:
            raise ProviderUnavailable(f"{family}: network error (TimeoutError)")
        return super().generate(unit, family, strategy, attempt)

    def repair(self, unit, code, packet, rung, family, attempt):
        if rung in self.down_repair:
            raise ProviderUnavailable(f"{family}: network error (TimeoutError)")
        return super().repair(unit, code, packet, rung, family, attempt)

    def arbitrate(self, unit, case):
        if self.down_arbiter:
            raise ProviderUnavailable("arbiter: network error (TimeoutError)")
        return super().arbitrate(unit, case)


def test_one_unreachable_family_does_not_abort_the_unit():
    models = Unreachable({"fa": GOOD, "fb": GOOD, "fc": GOOD}, down_gen={"fc"})
    rec = build_unit(add_unit(), models, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.code == GOOD  # fa and fb agree; fc's empty reply simply failed its parse gate


def test_an_outage_of_every_family_is_still_an_error_not_a_verdict():
    models = Unreachable({"fa": GOOD, "fb": GOOD, "fc": GOOD}, down_gen={"fa", "fb", "fc"})
    with pytest.raises(ProviderUnavailable):
        build_unit(add_unit(), models, POOL, EX, feat())


def test_an_unreachable_repair_rung_is_skipped_and_the_ladder_continues():
    models = Unreachable({"fa": BUGGY, "fb": BUGGY, "fc": BUGGY}, repairs={"alt_free": BUGGY, "strong_free": GOOD}, down_repair={"alt_free"})
    rec = build_unit(add_unit(), models, POOL, EX, feat())
    assert rec.state == "VERIFIED" and rec.selection_state == "repaired"
    assert rec.repairs[0]["rung"] == "alt_free" and rec.repairs[0].get("unavailable") is True
    assert rec.repairs[-1]["rung"] == "strong_free" and rec.repairs[-1]["passed"]
