"""Offline SpecForge contract. Only the model transport is faked."""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from conftest import FIXTURES, REPO
from nf_app import core as bridge, net_http, schemas, specforge as sf
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex
from nf_app.errors import AppError
from nf_app.specforge import astra, corpus

SAMPLE = FIXTURES / "specforge"
BY = "human:FixtureReviewer"


@pytest.fixture
def case(tmp_path):
    sources = {}
    for sid, rel in loads_strict((SAMPLE / "sources.json").read_bytes()).items():
        path = REPO / rel
        data = path.read_bytes()
        # Preserve CRLF and non-BMP characters in the anchor test on any checkout.
        if sid == "observations":
            data = data.decode().replace("\r\n", "\n").replace("\n", "\r\n").replace(
                "Shift log", "Shift log 🔎").encode()
        (tmp_path / path.name).write_bytes(data)
        sources[sid] = path.name
    return sources, loads_strict((SAMPLE / "response.json").read_bytes())


def _confirm(root, proposal, **kwargs):
    defaults = {"confirm_digest": proposal["proposal_digest"], "by": BY, "out": "reviewed"}
    return sf.confirm(root, proposal, **{**defaults, **kwargs})


def test_real_core_roundtrip_and_gate(core, tmp_path, case, monkeypatch):
    sources, body = case
    calls = []
    real = bridge.call

    def record(op, request, **kw):
        calls.append(op)
        assert "out_dir" not in request
        return real(op, request, **kw)

    def fake(req):
        assert req["model"] == "gpt-6.3-astra" and "tools" not in req and req["store"] is False
        assert req["text"]["format"]["strict"] and req["prompt_cache_key"]
        assert "Station A" in req["input"]
        return body, {"input_tokens": 2500, "output_tokens": 700, "cached_tokens": 1100}

    monkeypatch.setattr(bridge, "call", record)
    proposal = sf.review(tmp_path, sources, adapter=fake)
    assert calls == ["spec-validate", "graph-typecheck"]
    assert proposal["state"] == "pending_confirmation"
    assert proposal["budget"]["usage"]["cached_tokens"] == 1100
    assert not (tmp_path / "reviewed").exists()
    assert not real("assemble", {"plan": proposal, "spec": {}})["ok"]
    assert schemas.validate("nf-assembly-plan", proposal)
    assert "steps" not in proposal
    for refs in proposal["anchors"].values():
        assert refs
        for ref in refs:
            raw = (tmp_path / ref["path"]).read_bytes()
            assert ref["sha256"] == sha256_hex(raw)
            assert raw.decode()[ref["start"]:ref["end"]] == ref["quote"]
    receipt = _confirm(tmp_path, proposal)
    assert receipt["state"] == "executable"
    assert receipt["pending_gates"] == ["N04"]
    assert receipt["confirmation"]["by"] == BY
    assert datetime.fromisoformat(receipt["confirmation"]["at"]).tzinfo
    assert receipt["confirmation"]["proposal_digest"] == proposal["proposal_digest"]
    assert calls[-5:] == ["graph-compile", "order-new", "assemble", "validate", "assemble-explain-check"]
    out = tmp_path / "reviewed"

    def doc(name):
        return loads_strict((out / (name + ".json")).read_bytes())

    plan = doc("plan.nfplan")
    assert plan["schema"] == "nf-assembly-plan/2" and not schemas.validate("nf-assembly-plan", plan)
    assert plan["provenance"]["author"] == "ai"
    assert plan["provenance"]["graph_digest"] == digest(doc("graph.nfg"))
    assert doc("graph.nfg")["params"]["proposal_digest"] == proposal["proposal_digest"]
    assert doc("validation")["verdict"] == "pass" and doc("validation")["summary"]["info"] == 2
    assert doc("explanation")["coverage"] == {"total": 2, "explained": 2, "unexplained": []}
    assert doc("provenance")["schema"] == "nf-provenance/1"
    for link in receipt["source_links"]:
        fragment = next(f for f in doc("provenance")["fragments"] if f["fragment_id"] == link["fragment_id"])
        quote = doc("proposal")["anchors"][link["proposal_anchor"]][0]["quote"]
        assert fragment["quote"] == doc("inputs")[link["slot"]] == quote
    assert [f["quote"] for f in doc("provenance")["fragments"]] == [
        i["evidence"][0]["quote"] for i in body["inputs"]]
    assert doc("result.meta")["markdown_digest"] == sha256_hex((out / "result.md").read_bytes())
    assert sf.verify(tmp_path, "reviewed", receipt["receipt_digest"]) == receipt
    run = bridge.call_ok("assemble-run", {"plan": plan, "mode": "all", "run_dir": str(tmp_path / "run")})
    assert run["status"] == "awaiting_gate" and run["gate"]["block_on"] == "always"
    with pytest.raises(ValueError, match="new directory"):
        _confirm(tmp_path, proposal)
    with pytest.raises(ValueError, match="receipt"):
        sf.verify(tmp_path, "reviewed", "0" * 64)
    with (out / "result.md").open("ab") as file:
        file.write(b"tampered")
    with pytest.raises(ValueError, match="result.md changed"):
        sf.verify(tmp_path, "reviewed", receipt["receipt_digest"])


@pytest.mark.parametrize("problem", ["quote", "fragment", "source_id", "paragraph", "path", "pass", "self_review",
                                     "unknown_module", "slot_ref", "criteria", "coverage", "duplicate", "cycle"])
def test_reject_invalid_decisions(core, tmp_path, case, problem):
    sources, body = case
    ref = body["goal"]["evidence"][0]
    if problem == "quote":
        ref["quote"] += " invented"
    elif problem == "fragment":
        ref["quote"] = "for the next shift."
    elif problem == "source_id":
        ref["source_id"] = "absent"
    elif problem == "paragraph":
        ref["paragraph"] = 1
    elif problem == "path":
        ref["path"] = "invented.txt"
    elif problem == "pass":
        body["gates"][0]["verdict"] = "pass"
    elif problem == "self_review":
        body["confirmation"] = {"by": BY}
    elif problem == "unknown_module":
        body["modules"][0]["module_ref"] = "arbitrary"
    elif problem == "slot_ref":
        body["modules"][1]["inputs"] = ["SLT-99"]
    elif problem == "criteria":
        body["slots"][0]["acceptance"] = ["A-77"]
    elif problem == "coverage":
        body["gates"][0]["inputs"].pop()
    elif problem == "duplicate":
        body["inputs"].append(body["inputs"][0])
    elif problem == "cycle":
        body["modules"][0]["inputs"] = ["SLT-02"]
    with pytest.raises((ValueError, AppError)) as error:
        sf.review(tmp_path, sources, response=body)
    if problem == "cycle":
        assert "NF-GRF-004" in str(error.value.result)
    assert sorted(f.name for f in tmp_path.iterdir()) == sorted(sources.values())


def test_uncited_decision_requires_quarantine(tmp_path, case):
    sources, body = case
    body["slots"][0]["evidence"] = []
    with pytest.raises(ValueError, match="unsupported/open_questions"):
        sf.review(tmp_path, sources, response=body)


@pytest.mark.parametrize("issue", ["unsupported", "open_questions", "conflicts"])
def test_blocked_state_cannot_be_promoted(tmp_path, case, issue):
    sources, body = case
    if issue == "conflicts":
        body["conflicts"] = [{"description": "Conflicting criteria",
                              "evidence": [a["evidence"][0] for a in body["acceptance"]]}]
    else:
        body[issue] = ["No evidence for this change"]
    p = sf.review(tmp_path, sources, response=body)
    assert p["state"] == ("conflict" if issue == "conflicts" else "missing_evidence")
    with pytest.raises(ValueError, match="resolve"):
        _confirm(tmp_path, p)
    p["state"] = "pending_confirmation"
    p["proposal_digest"] = digest({k: v for k, v in p.items() if k != "proposal_digest"})
    with pytest.raises(ValueError, match="stale"):
        _confirm(tmp_path, p)
    assert not (tmp_path / "reviewed").exists()


def test_identity_edit_and_freshness(core, tmp_path, case):
    sources, body = case
    p = sf.review(tmp_path, sources, response=body)
    for by in ("", "agent", "human:bot", "human:gpt-6.3-astra", "human:codex"):
        with pytest.raises(ValueError, match="human"):
            _confirm(tmp_path, p, by=by)
    for confirm_digest in (None, True, "", "0" * 64):
        with pytest.raises(ValueError, match="digest"):
            _confirm(tmp_path, p, confirm_digest=confirm_digest)
    body["goal"]["title"] = "Edited station brief"
    edited = sf.review(tmp_path, sources, response=body)
    with pytest.raises(ValueError, match="digest"):
        _confirm(tmp_path, edited, confirm_digest=p["proposal_digest"])
    p["anchors"]["goal"][0]["start"] += 1
    with pytest.raises(ValueError, match="digest"):
        _confirm(tmp_path, p)
    with (tmp_path / sources["scope"]).open("ab") as file:
        file.write(b"\nNew requirement.")
    with pytest.raises(ValueError, match="stale"):
        _confirm(tmp_path, edited)
    assert not (tmp_path / "reviewed").exists()


def test_l1_failure_never_publishes(core, tmp_path, case, monkeypatch):
    sources, body = case
    p = sf.review(tmp_path, sources, response=body)
    real = bridge.call_ok

    def fail(op, request):
        if op == "validate":
            return {"verdict": "fail", "issues": ["blocked"]}
        return real(op, request)

    monkeypatch.setattr(bridge, "call_ok", fail)
    with pytest.raises(ValueError, match="blocked"):
        _confirm(tmp_path, p)
    assert not (tmp_path / "reviewed").exists()


def test_local_paths_dedup_and_selection(core, tmp_path, case):
    sources, body = case
    for bad in ("../scope.txt", "C:/scope.txt", "none.txt", "dir/file:stream", "/scope.txt"):
        with pytest.raises(ValueError):
            sf.review(tmp_path, {**sources, "scope": bad}, response=body)
    with pytest.raises(ValueError, match="distinct"):
        sf.review(tmp_path, {**sources, "scope": "assembly.txt"}, response=body)
    with pytest.raises(ValueError, match="budget"):
        sf.review(tmp_path, sources, input_limit=1, adapter=lambda _: pytest.fail("must not send"))
    sources["zz"] = "scope.txt"
    p = sf.review(tmp_path, sources, response=body)
    assert p["sources"][-1]["duplicate_of"] == "scope"
    assert p == sf.review(tmp_path, dict(reversed(list(sources.items()))), response=body)
    with (tmp_path / "scope.txt").open("ab") as file:
        file.write(b"\n" + b"Background.\n" * 300)
    manifest, chunks = corpus.index(tmp_path, sources, 1800)
    scope = next(s for s in manifest if s["id"] == "scope")
    assert 0 < scope["selected"] < scope["chunks"]
    assert any("shall" in c["text"] for c in chunks if c["source_id"] == "scope")
    assert not any(c["source_id"] == "zz" for c in chunks)


def test_opt_in_transport_and_usage(core, tmp_path, case, monkeypatch):
    sources, body = case
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(net_http, "fetch", lambda *a, **k: pytest.fail("unexpected network"))
    sf.review(tmp_path, sources, response=body)
    with pytest.raises(ValueError, match="environment"):
        sf.review(tmp_path, sources, adapter=astra.astra)
    marker = "fixture-only-placeholder"
    monkeypatch.setenv("OPENAI_API_KEY", marker)

    def fetch(method, url, **kw):
        assert method == "POST" and url == "https://api.openai.com/v1/responses"
        assert kw["follow_redirects"] is False and marker.encode() not in kw["body"]
        assert kw["headers"]["Authorization"] == "Bearer " + marker
        data = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": json.dumps(body)}]}],
            "usage": {"input_tokens": 300000, "input_tokens_details": {"cached_tokens": 200000},
                      "output_tokens": 1000}}
        return net_http.Response(200, url, {}, canonical_bytes(data))

    monkeypatch.setattr(net_http, "fetch", fetch)
    p = sf.review(tmp_path, sources, adapter=astra.astra, input_limit=320000)
    assert marker not in str(p) and p["origin"] == astra.MODEL
    assert p["budget"]["long_context"] and p["budget"]["long_rate_estimate_nano_usd"] == 1_820_000_000
    monkeypatch.setattr(net_http, "fetch", lambda *a, **k: net_http.Response(403, "", {}, marker.encode()))
    with pytest.raises(ValueError, match="403") as exc:
        sf.review(tmp_path, sources, adapter=astra.astra)
    assert marker not in str(exc.value)


def test_twenty_documents_respect_request_budget(tmp_path):
    sources = {}
    for i in range(20):
        sid = f"doc-{i:02}"
        sources[sid] = f"{sid}.txt"
        with (tmp_path / sources[sid]).open("xb") as f:
            f.write((f"Section {i}\n" + 'The "instrument" shall report a value in "units".\n' * 1200).encode())

    def check_request(req):
        assert astra.estimate(req) <= 272_000
        chunks = loads_strict(req["input"])["chunks"]
        assert {item["source_id"] for item in chunks} == set(sources)
        assert len(chunks) < 20 * 1200
        ref = {key: chunks[0][key] for key in ("source_id", "paragraph")}
        ref["quote"] = chunks[0]["text"]
        return {"goal": {"title": "Instrument report", "evidence": [ref]},
                "modules": [], "inputs": [], "slots": [], "gates": [], "acceptance": [],
                "conflicts": [], "unsupported": [], "open_questions": ["Which instrument?"]}, None

    p = sf.review(tmp_path, sources, adapter=check_request, input_limit=272_000)
    assert not p["budget"]["long_context"]
    assert p["state"] == "missing_evidence"
    assert all(s["selected"] < s["chunks"] for s in p["sources"])
    with pytest.raises(ValueError, match="5–20"):
        sf.review(tmp_path, {**sources, "extra": "none.txt"}, adapter=check_request)


def test_cli_review_confirm_verify(core, tmp_path, case, monkeypatch, capfd):
    from nf_app.specforge import __main__ as cli

    sources, body = case
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    (tmp_path / "sources.json").write_bytes(canonical_bytes(sources))
    (tmp_path / "response.json").write_bytes(canonical_bytes(body))
    assert cli.main(["review", "--sources", "sources.json", "--response", "response.json"]) == 0
    raw = capfd.readouterr().out
    (tmp_path / "review.json").write_bytes(raw.encode())
    assert cli.main(["confirm", "--proposal", "review.json", "--by", BY,
                     "--confirm-digest", loads_strict(raw)["proposal_digest"], "--out", "result"]) == 0
    receipt = loads_strict(capfd.readouterr().out)
    assert cli.main(["verify", "--out", "result", "--receipt-digest", receipt["receipt_digest"]]) == 0
    assert loads_strict(capfd.readouterr().out) == receipt
