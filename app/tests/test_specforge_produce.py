"""Production-efficiency path: one command, one explicit confirm, no manual digest copying."""
from __future__ import annotations

import io

import pytest

from conftest import FIXTURES, REPO
from nf_app import specforge as sf
from nf_app.canonical import canonical_bytes, loads_strict
from nf_app.specforge import __main__ as cli

SAMPLE = FIXTURES / "specforge"
BY = "human:EfficiencyReviewer"


@pytest.fixture
def case(tmp_path):
    sources = {}
    for sid, rel in loads_strict((SAMPLE / "sources.json").read_bytes()).items():
        path = REPO / rel
        (tmp_path / path.name).write_bytes(path.read_bytes())
        sources[sid] = path.name
    return sources, loads_strict((SAMPLE / "response.json").read_bytes())


def _inputs(tmp_path, case):
    sources, body = case
    (tmp_path / "sources.json").write_bytes(canonical_bytes(sources))
    (tmp_path / "response.json").write_bytes(canonical_bytes(body))
    return body


def _produce(cli_mod, stdin):
    return cli_mod.main(["produce", "--sources", "sources.json", "--response", "response.json",
                         "--by", BY, "--out", "result"])


def test_produce_review_confirm_render_verify_in_one_command(core, tmp_path, case, monkeypatch, capfd):
    _inputs(tmp_path, case)
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO("confirm\n"))
    assert _produce(cli, cli.sys.stdin) == 0
    out, err = capfd.readouterr()
    receipt = loads_strict(out)
    assert receipt["state"] == "executable"
    assert receipt["confirmation"]["by"] == BY
    assert (tmp_path / "result" / "receipt.json").is_file()
    assert "state=pending_confirmation" in err
    assert "Type 'confirm'" in err
    assert "confirmed, rendered and verified in" in err
    assert "proposal_digest=" in err
    # No separate verify invocation or copied digest was needed to finish the flow.
    assert sf.verify(tmp_path, "result", receipt["receipt_digest"])


def test_produce_cancel_writes_nothing(core, tmp_path, case, monkeypatch, capfd):
    _inputs(tmp_path, case)
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO("no\n"))
    assert _produce(cli, cli.sys.stdin) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert "cancelled; nothing was written" in err
    assert not (tmp_path / "result").exists()


def test_produce_blocked_review_returns_json_without_prompt(core, tmp_path, case, monkeypatch, capfd):
    body = _inputs(tmp_path, case)
    body["open_questions"] = ["What is the handover time?"]
    (tmp_path / "response.json").write_bytes(canonical_bytes(body))
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO("confirm\n"))
    assert _produce(cli, cli.sys.stdin) == 2
    out, err = capfd.readouterr()
    review = loads_strict(out)
    assert review["state"] == "missing_evidence"
    assert "not confirmable" in err
    assert not (tmp_path / "result").exists()
