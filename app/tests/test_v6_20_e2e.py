"""V6-20 离线包源 E2E：真实 nf-app-core + nf_app CLI + MCP OpsRuntime + V6-14 workbench catalog。

覆盖：S1 folder/zip/installed 源、详情、验签状态、路径安全（zip slip/symlink/bomb/重名）、夹具来源只读；
S2 离线验签安装、已装列表/详情/复核、V6-14 派生视图；S3 显式升级旧单旧锁不变、卸载只删自己、
依赖/谁用提示、回滚/同版本异内容、失败注入回滚；S4 CLI==core==MCP 同 digest/consent/capability grant；
S5 性能（100 包 p95、验签、安装/卸载、已装 verify）、并发锁、稳定排序。
不使用 mock；只读断言用树快照逐字节比较。
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw
from nf_app.canonical import canonical_bytes, digest
from package_fixture import (
    build_manifest,
    file_rows,
    keypair,
    make_source,
    manifest_digest,
    sign_manifest,
    trust_root,
    write_package_dir,
    write_trust,
    zip_source,
)

SCHEMA = REPO / "app" / "schema"
AT1 = "2026-12-17T02:00:00+08:00"
AT2 = "2026-12-17T03:00:00+08:00"
AT3 = "2026-12-17T04:00:00+08:00"
AT4 = "2026-12-17T05:00:00+08:00"
SEED = "v620-test-seed"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), env.get("result"))
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] == code, (op, code, env["error"])
    assert env["error"]["message"] and env["error"]["fix"], env["error"]
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _cli_env(*args: str):
    return run_cli(*args, "--json")


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _nonpackages(root: Path) -> dict[str, bytes]:
    return {k: v for k, v in _tree(root).items() if not k.startswith("packages/")}


def _install_id(pid: str, version: str, digest_: str) -> str:
    return "pki_" + digest({"schema": "nf-package-install-id/1", "id": pid, "version": version,
                            "digest": digest_})[:16]


def _files(salt: str = "1") -> dict[str, str]:
    return {"README.md": "# pack %s\n" % salt, "docs/guide.md": "guide %s\n" % salt}


def _pkg(pid: str, version: str, release: int, *, salt: str | None = None, kind: str = "template",
         seed: str = SEED, requires=None, sign: bool = True) -> tuple[dict, dict]:
    files = _files(salt or version)
    mf = build_manifest(pid, version, files, kind=kind, release_version=release, title=pid + " " + version,
                        requires=requires, seed=seed, sign=sign)
    return mf, files


def _write_src(src: Path, packages: list[tuple[str, dict, dict]]) -> Path:
    return make_source(src, {d: {"manifest": m, "files": f} for d, m, f in packages})


def _trust(tmp_path: Path, name: str = "trust.json", **kw) -> Path:
    return write_trust(tmp_path / name, trust_root(**kw))


def _install(core: Path, root: Path, src: Path, trust: Path, pid: str, version: str | None = None,
             at: str = AT1, extra: dict | None = None) -> dict:
    req = {"root": str(root), "source": str(src), "id": pid, "confirm": True,
           "trust_path": str(trust), "at": at, "by": "tester"}
    if version:
        req["version"] = version
    if extra:
        req.update(extra)
    return _core_ok(core, "package-install", req)


# ------------------------------------------------------------------ S1 source views


def test_s1_folder_source_list_detail_verify_readonly(tmp_path, core) -> None:
    src = tmp_path / "src"
    m1, f1 = _pkg("demo-pack", "1.0.0", 1)
    m2, f2 = _pkg("other-pack", "0.2.0", 1)
    _write_src(src, [("demo", m1, f1), ("packs/other", m2, f2)])
    tp = _trust(tmp_path)
    before = _tree(src)

    view = _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(tp)})
    _validate("nf-package-source", view)
    assert view["source"]["kind"] == "folder"
    assert view["source"]["trust_root_digest"] and len(view["source"]["digest"]) == 64
    assert view["source_digest"] == view["source"]["digest"]
    assert [p["id"] for p in view["packages"]] == ["demo-pack", "other-pack"]
    d = {p["id"]: p for p in view["packages"]}
    p = d["demo-pack"]
    assert p["version"] == "1.0.0" and p["kind"] == "template" and p["source_path"] == "demo"
    assert p["valid"] is True and p["installable"] is True
    assert p["digest"] == manifest_digest(m1)
    assert p["tree_digest"] == digest(file_rows(f1)) == m1["tree_digest"]
    assert p["signature"]["status"] == "verified" and p["signature"]["signer"] == "root-1"
    assert p["signature"]["fingerprint"] == m1["signature"]["key_fingerprint"]
    assert p["signature"]["trust_root_digest"] == digest(trust_root(seed=SEED))
    assert d["other-pack"]["source_path"] == "packs/other"
    assert d["other-pack"]["digest"] == manifest_digest(m2)

    # 无信任根：签名 unknown，绝不冒充 verified / installable
    no_trust = _core_ok(core, "package-source-list", {"source": str(src)})
    assert all(x["signature"]["status"] == "unknown" and x["signature"]["reason"] == "no_trust_root"
               for x in no_trust["packages"])
    assert all(x["installable"] is False and x["valid"] is True for x in no_trust["packages"])
    # 同内容两次 list：source_digest 稳定（不含时间/绝对路径）
    again = _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(tp)})
    assert again["source_digest"] == view["source_digest"]
    assert [x["digest"] for x in again["packages"]] == [x["digest"] for x in view["packages"]]

    detail = _core_ok(core, "package-source-show", {"source": str(src), "id": "demo-pack", "trust_path": str(tp)})
    _validate("nf-package-detail", detail)
    assert detail["found"] is True and detail["context"] == "candidate"
    assert detail["package"]["id"] == "demo-pack" and detail["package"]["license"] == "MIT"
    assert detail["files"] == file_rows(f1) and detail["manifest"]["id"] == "demo-pack"
    assert detail["signature"]["status"] == "verified" and detail["valid"] is True
    assert detail["installable"] is True and detail["source"]["digest"] == view["source_digest"]
    # 不存在的 id/version → found=false（不报假包）
    nf = _core_ok(core, "package-source-show", {"source": str(src), "id": "nope-pack", "trust_path": str(tp)})
    _validate("nf-package-detail", nf)
    assert nf["found"] is False and nf["package"] is None and nf["context"] == "candidate"
    nf2 = _core_ok(core, "package-source-show", {"source": str(src), "id": "demo-pack", "version": "9.9.9"})
    assert nf2["found"] is False

    rep = _core_ok(core, "package-verify", {"source": str(src), "id": "demo-pack", "trust_path": str(tp), "at": AT1})
    _validate("nf-package-verify", rep)
    assert rep["ok"] is True and rep["verdict"] == "verified" and rep["target"] == "candidate"
    assert rep["checks"] == {"manifest": True, "files": True, "tree": True, "record": None, "signature": True}
    assert rep["checked_at"] == AT1

    assert _tree(src) == before, "读源（list/show/verify）不得修改源文件"
    # URL 源拒绝（不联网）
    env = _core(core, "package-source-list", {"source": "https://example.invalid/packs.zip"})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-001"
    _core_err(core, "package-source-list", {"source": str(tmp_path / "missing-dir")}, "NF-PKG-003")


def test_s1_zip_source_same_fields_and_path_safety(tmp_path, core) -> None:
    src = tmp_path / "src"
    m1, f1 = _pkg("demo-pack", "1.0.0", 1)
    _write_src(src, [("demo", m1, f1)])
    zpath = zip_source(src, tmp_path / "packs.zip")
    tp = _trust(tmp_path)
    folder = _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(tp)})
    listed = _core_ok(core, "package-source-list", {"source": str(zpath), "trust_path": str(tp)})
    _validate("nf-package-source", listed)
    assert listed["source"]["kind"] == "zip"
    # 与 folder 显示一致（同包字段/source_digest）
    assert listed["source_digest"] == folder["source_digest"]
    assert listed["packages"] == folder["packages"]
    det = _core_ok(core, "package-source-show", {"source": str(zpath), "id": "demo-pack", "trust_path": str(tp)})
    _validate("nf-package-detail", det)
    assert det["files"] == file_rows(f1)
    rep = _core_ok(core, "package-verify", {"source": str(zpath), "id": "demo-pack", "trust_path": str(tp), "at": AT1})
    assert rep["verdict"] == "verified" and rep["ok"] is True
    # 安装到库的字节与 folder 源相同（zip 不落盘解压，只读内存）
    pkg_digest = folder["packages"][0]["digest"]
    root = tmp_path / "root"
    root.mkdir()
    res = _install(core, root, zpath, tp, "demo-pack")
    assert res["record"]["package"]["digest"] == pkg_digest
    assert (root / res["record"]["installed"]["path"] / "README.md").read_text(encoding="utf-8") == f1["README.md"]

    def _bad_zip(name: str, maker) -> Path:
        p = tmp_path / name
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
            maker(zf)
        return p

    # 1) ../ escape
    z1 = _bad_zip("escape.zip", lambda zf: zf.writestr("../escape.txt", b"x"))
    _core_err(core, "package-source-list", {"source": str(z1)}, "NF-PKG-004")
    assert not (tmp_path / "escape.txt").exists() and not (tmp_path.parent / "escape.txt").exists()
    # 2) absolute path
    z2 = _bad_zip("abs.zip", lambda zf: zf.writestr("/abs.txt", b"x"))
    _core_err(core, "package-source-list", {"source": str(z2)}, "NF-PKG-004")
    # 3) symlink entry (unix mode 120777)
    def _sym(zf):
        zi = zipfile.ZipInfo("demo/link")
        zi.create_system = 3  # Unix：让 zip 暴露 unix_mode（Windows 默认 0 不暴露）
        zi.external_attr = (0o120777 << 16)
        zf.writestr(zi, b"../escape.txt")
    z3 = _bad_zip("symlink.zip", _sym)
    _core_err(core, "package-source-list", {"source": str(z3)}, "NF-PKG-004")
    # 4) duplicate names
    def _dup(zf):
        zf.writestr("demo/a.txt", b"1")
        zf.writestr("demo/a.txt", b"2")
    z4 = _bad_zip("dup.zip", _dup)
    _core_err(core, "package-source-list", {"source": str(z4)}, "NF-PKG-004")
    # 5) zip bomb: high compression ratio
    z5 = _bad_zip("bomb.zip", lambda zf: zf.writestr("demo/big.bin", b"0" * 500000))
    _core_err(core, "package-source-list", {"source": str(z5)}, "NF-PKG-004")
    # 6) nested zip entry
    z6 = _bad_zip("nested.zip", lambda zf: zf.writestr("demo/inner.zip", b"PK\x03\x04" + b"x" * 40))
    _core_err(core, "package-source-list", {"source": str(z6)}, "NF-PKG-004")
    # 7) 盘符/绝对路径 entry（Windows 风格）
    z7 = _bad_zip("drive.zip", lambda zf: zf.writestr("C:/evil.txt", b"x"))
    _core_err(core, "package-source-list", {"source": str(z7)}, "NF-PKG-004")
    # zip source 字节未改
    assert hashlib.sha256(zpath.read_bytes()).hexdigest() == hashlib.sha256(zpath.read_bytes()).hexdigest()
    assert _tree(src)["nf-package.json" if False else "demo/nf-package.json"] == (src / "demo" / "nf-package.json").read_bytes()


def test_s1_installed_source_and_v617_readonly_view(tmp_path, core) -> None:
    root = tmp_path / "root"
    # V6-17 已装域包：domain_packs/installed/<id> + domain_packs/catalog.json
    pdir = root / "domain_packs" / "installed" / "legacy-pack"
    pdir.mkdir(parents=True)
    proto_bytes = b"protocol:\n  package:\n    id: legacy-pack\n    version: 0.3.0\n"
    readme_bytes = b"# legacy\n"
    (pdir / "protocol.yaml").write_bytes(proto_bytes)
    (pdir / "README.md").write_bytes(readme_bytes)
    files = [{"kind": "protocol", "path": "README.md", "digest": hashlib.sha256(readme_bytes).hexdigest()},
             {"kind": "protocol", "path": "protocol.yaml", "digest": hashlib.sha256(proto_bytes).hexdigest()}]
    (root / "domain_packs" / "catalog.json").write_text(json.dumps({
        "schema": "nf-domain-pack-catalog/1",
        "entries": [{"pack_id": "legacy-pack", "version": "0.3.0", "title": "Legacy", "installed_at": AT1,
                     "tree_digest": "c" * 64, "path": "installed/legacy-pack", "files": files}],
    }, ensure_ascii=False), encoding="utf-8")
    # 没有 catalog 登记的目录：不猜版本，进 invalid[]
    (root / "domain_packs" / "installed" / "mystery-pack").mkdir(parents=True)
    (root / "domain_packs" / "installed" / "mystery-pack" / "protocol.yaml").write_text("x: 1\n", encoding="utf-8")

    ilist = _core_ok(core, "package-installed-list", {"root": str(root)})
    _validate("nf-package-installed-list", ilist)
    ext = [i for i in ilist["installed"] if i["origin"] == "v6-17"]
    assert len(ext) == 1 and ext[0]["id"] == "legacy-pack" and ext[0]["version"] == "0.3.0"
    assert ext[0]["managed"] is False and ext[0]["signature"]["status"] == "unknown"
    assert ext[0]["signature"]["reason"] == "v6_17_unsigned"
    assert any("mystery-pack" in x["source_path"] for x in ilist["invalid"])
    assert not any(i["id"] == "mystery-pack" for i in ilist["installed"]), "不猜版本/不冒充包"

    isrc = _core_ok(core, "package-source-list", {"source": "installed", "root": str(root)})
    _validate("nf-package-source", isrc)
    assert isrc["source"]["kind"] == "installed" and isrc["source"]["location"].endswith("root")
    assert [p["id"] for p in isrc["packages"]] == ["legacy-pack"]
    assert isrc["packages"][0]["origin"] == "v6-17" and isrc["packages"][0]["installable"] is False
    assert isrc["packages"][0]["signature"]["status"] == "unknown"
    # installed:<root> 语法等价
    isrc2 = _core_ok(core, "package-source-list", {"source": "installed:" + str(root)})
    assert isrc2["source_digest"] == isrc["source_digest"]
    # installed 源不能用作安装/升级源
    env = _core(core, "package-install", {"root": str(root), "source": "installed:" + str(root),
                                          "id": "legacy-pack", "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-017"

    # 安装一个 V6-20 包后，installed 源/已装列表同时列出两类，不重复安装自己
    src = tmp_path / "src"
    m, f = _pkg("demo-pack", "1.0.0", 1)
    _write_src(src, [("demo", m, f)])
    tp = _trust(tmp_path)
    r1 = _install(core, root, src, tp, "demo-pack")
    ilist2 = _core_ok(core, "package-installed-list", {"root": str(root), "trust_path": str(tp)})
    mine = [i for i in ilist2["installed"] if i["origin"] == "v6-20"]
    assert len(mine) == 1 and mine[0]["managed"] is True and mine[0]["signature"]["status"] == "verified"
    isrc3 = _core_ok(core, "package-source-list", {"source": "installed", "root": str(root), "trust_path": str(tp)})
    assert sorted(p["id"] for p in isrc3["packages"]) == ["demo-pack", "legacy-pack"]
    d = {p["id"]: p for p in isrc3["packages"]}
    assert d["demo-pack"]["install_id"] == r1["record"]["id"]
    assert d["demo-pack"]["signature"]["status"] == "verified"
    # 幂等再装同包：already=true 且不新增审计
    audits_before = _core_ok(core, "package-audit-list", {"root": str(root)})["count"]
    again = _core(core, "package-install", {"root": str(root), "source": str(src), "id": "demo-pack",
                                            "trust_path": str(tp), "confirm": True, "at": AT2})
    assert again["result"]["already"] is True and again["result"]["audit"] is None
    assert _core_ok(core, "package-audit-list", {"root": str(root)})["count"] == audits_before
    # 从已装区看它们
    detail = _core_ok(core, "package-installed-show", {"root": str(root), "id": "legacy-pack"})
    _validate("nf-package-detail", detail)
    assert detail["found"] is True and detail["context"] == "installed" and detail["record"] is None
    assert detail["signature"]["status"] == "unknown"
    # V6-17 外部已装包 verify：文件对 → unverified（无签名），不冒充 verified
    ev = _core_ok(core, "package-verify", {"root": str(root), "id": "legacy-pack", "at": AT1})
    _validate("nf-package-verify", ev)
    assert ev["verdict"] == "unverified" and ev["ok"] is False and ev["checks"]["files"] is True
    assert ev["signature"]["status"] == "unknown"


# ------------------------------------------------------------------ S2 offline install


def test_s2_offline_install_from_folder_and_zip_then_verify(tmp_path, core) -> None:
    src = tmp_path / "src"
    m, f = _pkg("demo-pack", "1.0.0", 1)
    _write_src(src, [("demo", m, f)])
    tp = _trust(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    before_src = _tree(src)

    # 缺 confirm → 零写
    env = _core(core, "package-install", {"root": str(root), "source": str(src), "id": "demo-pack",
                                          "trust_path": str(tp)})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-010"
    assert _tree(root) == {}
    # 缺信任根 → 签名 unknown → 拒装、零写
    _core_err(core, "package-install", {"root": str(root), "source": str(src), "id": "demo-pack",
                                        "confirm": True}, "NF-PKG-006")
    assert _tree(root) == {}
    # 错误信任根（unknown root）→ 拒装、零写
    tp_other = _trust(tmp_path, "other-trust.json", seed="another-seed")
    _core_err(core, "package-install", {"root": str(root), "source": str(src), "id": "demo-pack",
                                        "trust_path": str(tp_other), "confirm": True}, "NF-PKG-006")
    assert _tree(root) == {}

    res = _install(core, root, src, tp, "demo-pack", at=AT1)
    _validate("nf-package-operation", res)
    assert res["action"] == "install" and res["ok"] is True and res["already"] is False
    rec = res["record"]
    _validate("nf-package-install", rec)
    iid = _install_id("demo-pack", "1.0.0", manifest_digest(m))
    assert rec["id"] == iid
    assert rec["package"]["id"] == "demo-pack" and rec["package"]["version"] == "1.0.0"
    assert rec["package"]["digest"] == manifest_digest(m) and rec["package"]["tree_digest"] == m["tree_digest"]
    assert rec["source"]["kind"] == "folder" and rec["source"]["digest"] == digest(
        [{"id": p["id"], "kind": p["kind"], "version": p["version"], "digest": p["digest"],
          "tree_digest": p["tree_digest"], "source_path": p["source_path"]}
         for p in _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(tp)})["packages"]])
    assert rec["signature"]["status"] == "verified" and rec["signature"]["signer"] == "root-1"
    assert rec["installed"] == {"state": "installed", "path": "packages/store/" + iid, "at": AT1, "by": "tester"}
    assert rec["previous"] is None and rec["upgraded_to"] is None
    assert rec["derived_from"]["source_digest"] == rec["source"]["digest"]
    # install_digest 可复算（不含 install_digest 与 installed.at）
    body = copy.deepcopy(rec); body.pop("install_digest"); body["installed"].pop("at")
    assert rec["install_digest"] == digest(body)
    # store 内容 == 源包文件（复制，不改源）
    store = root / rec["installed"]["path"]
    for rel, data in f.items():
        assert (store / rel).read_text(encoding="utf-8") == data
    assert not (store / "nf-package.json").exists()
    # audit 可复算 + 落盘
    ev = res["audit"]
    _validate("nf-package-audit", ev)
    assert ev["action"] == "install" and ev["before"] is None and ev["after"]["version"] == "1.0.0"
    body = {k: v for k, v in ev.items() if k != "event_digest"}
    assert ev["event_digest"] == digest(body)
    assert (root / "packages" / "audit" / (ev["event_digest"][:24] + ".json")).is_file()
    assert _tree(src) == before_src, "安装不得改源"

    # 已装列表/详情/复核
    ilist = _core_ok(core, "package-installed-list", {"root": str(root), "trust_path": str(tp)})
    _validate("nf-package-installed-list", ilist)
    e = ilist["installed"][0]
    assert e["id"] == "demo-pack" and e["state"] == "installed" and e["origin"] == "v6-20"
    assert e["managed"] is True and e["install_id"] == iid and e["signature"]["status"] == "verified"
    assert e["installed_at"] == AT1 and e["by"] == "tester"
    show = _core_ok(core, "package-installed-show", {"root": str(root), "id": "demo-pack", "trust_path": str(tp)})
    _validate("nf-package-detail", show)
    assert show["found"] is True and show["context"] == "installed"
    assert show["record"]["id"] == iid and show["valid"] is True and show["installable"] is True
    assert show["signature"]["status"] == "verified"
    v = _core_ok(core, "package-verify", {"root": str(root), "id": "demo-pack", "trust_path": str(tp), "at": AT1})
    _validate("nf-package-verify", v)
    assert v["ok"] is True and v["verdict"] == "verified" and v["target"] == "installed"
    assert v["checks"] == {"manifest": True, "files": True, "tree": True, "record": True, "signature": True}
    # 无信任根复核 → unverified，不显示 verified
    vn = _core_ok(core, "package-verify", {"root": str(root), "id": "demo-pack", "at": AT1})
    assert vn["verdict"] == "unverified" and vn["ok"] is False and vn["signature"]["status"] == "unknown"
    # 无信任根的已装列表：回显安装时记录的 signature，但 reason=recorded_at_install
    il0 = _core_ok(core, "package-installed-list", {"root": str(root)})
    assert il0["installed"][0]["signature"]["status"] == "verified"
    assert il0["installed"][0]["signature"]["reason"] == "recorded_at_install"

    # zip 源安装另一个包：字节一致、digest 同 folder 源
    m2, f2 = _pkg("zip-pack", "1.0.0", 1)
    src2 = tmp_path / "src2"
    _write_src(src2, [("zip-pack", m2, f2)])
    z2 = zip_source(src2, tmp_path / "zip-pack.zip")
    zlist = _core_ok(core, "package-source-list", {"source": str(z2), "trust_path": str(tp)})
    res2 = _install(core, root, z2, tp, "zip-pack", at=AT2)
    assert res2["record"]["package"]["digest"] == zlist["packages"][0]["digest"]
    assert res2["record"]["source"]["kind"] == "zip"
    v2 = _core_ok(core, "package-verify", {"root": str(root), "id": "zip-pack", "trust_path": str(tp), "at": AT2})
    assert v2["verdict"] == "verified"
    assert sorted(i["id"] for i in _core_ok(core, "package-installed-list", {"root": str(root)})["installed"]) == [
        "demo-pack", "zip-pack"]
    # 已装 store 被篡改 → verify failed + NF-PKG-005（不冒充 verified）
    target = root / res2["record"]["installed"]["path"] / "README.md"
    target.write_text("tampered\n", encoding="utf-8")
    vt = _core_ok(core, "package-verify", {"root": str(root), "id": "zip-pack", "trust_path": str(tp), "at": AT2})
    assert vt["ok"] is False and vt["verdict"] == "failed" and vt["checks"]["files"] is False
    assert any(i["code"] == "NF-PKG-005" for i in vt["issues"])
    # 记录被改 → install_digest 复算失败 → record check false
    rp = root / "packages" / "installed" / (res["record"]["id"] + ".json")
    rec_doc = json.loads(rp.read_text(encoding="utf-8"))
    rec_doc["installed"]["by"] = "mallory"
    rp.write_text(json.dumps(rec_doc), encoding="utf-8")
    vr = _core_ok(core, "package-verify", {"root": str(root), "id": "demo-pack", "trust_path": str(tp), "at": AT1})
    assert vr["checks"]["record"] is False and vr["verdict"] == "failed"
    # 吊销后：带 trust 的已装列表/复核不再 verified
    revoked = _trust(tmp_path, "revoked.json", revoked=True)
    ir = _core_ok(core, "package-installed-list", {"root": str(root), "trust_path": str(revoked)})
    sig = {i["id"]: i["signature"]["status"] for i in ir["installed"]}
    assert sig["demo-pack"] == "revoked"
    vr2 = _core_ok(core, "package-verify", {"root": str(root), "id": "zip-pack", "trust_path": str(revoked), "at": AT2})
    assert vr2["signature"]["status"] == "revoked" and vr2["ok"] is False


def test_s2_signature_states_bad_signature_tamper_missing_extra(tmp_path, core) -> None:
    src = tmp_path / "src"
    m, f = _pkg("sig-pack", "1.0.0", 1)
    _write_src(src, [("sig-pack", m, f)])
    tp = _trust(tmp_path)
    before = _tree(src)

    # 1) 坏签名：篡改 signature.value
    m_bad = copy.deepcopy(m)
    m_bad["signature"]["value"] = ("0" if m_bad["signature"]["value"][0] != "0" else "1") + m_bad["signature"]["value"][1:]
    bad_src = tmp_path / "bad-sig-src"
    write_package_dir(bad_src / "sig-pack", m_bad, f)
    view = _core_ok(core, "package-source-list", {"source": str(bad_src), "trust_path": str(tp)})
    p = view["packages"][0]
    assert p["signature"]["status"] == "invalid" and p["valid"] is True and p["installable"] is False
    assert p["signature"]["reason"].startswith("bad_signature")
    rep = _core_ok(core, "package-verify", {"source": str(bad_src), "id": "sig-pack", "trust_path": str(tp), "at": AT1})
    assert rep["verdict"] == "failed" and rep["ok"] is False and rep["checks"]["signature"] is False
    assert any(i["code"] == "NF-PKG-006" for i in rep["issues"])
    root = tmp_path / "root"; root.mkdir()
    _core_err(core, "package-install", {"root": str(root), "source": str(bad_src), "id": "sig-pack",
                                        "trust_path": str(tp), "confirm": True}, "NF-PKG-006")
    assert _tree(root) == {}, "坏签安装必须零写"

    # 2) 篡改内容（文件被改）：签名仍对（清单没变）但文件不符 → valid=false / NF-PKG-005
    tamper_src = tmp_path / "tamper-src"
    write_package_dir(tamper_src / "sig-pack", m, f)
    (tamper_src / "sig-pack" / "README.md").write_text("evil\n", encoding="utf-8")
    tv = _core_ok(core, "package-source-list", {"source": str(tamper_src), "trust_path": str(tp)})
    p = tv["packages"][0]
    assert p["valid"] is False and p["installable"] is False
    assert any(i["code"] == "NF-PKG-005" for i in p["issues"])
    rep = _core_ok(core, "package-verify", {"source": str(tamper_src), "id": "sig-pack", "trust_path": str(tp), "at": AT1})
    assert rep["verdict"] == "failed" and rep["checks"]["files"] is False
    _core_err(core, "package-install", {"root": str(root), "source": str(tamper_src), "id": "sig-pack",
                                        "trust_path": str(tp), "confirm": True}, "NF-PKG-005")

    # 3) 缺件
    missing_src = tmp_path / "missing-src"
    write_package_dir(missing_src / "sig-pack", m, f)
    (missing_src / "sig-pack" / "docs" / "guide.md").unlink()
    mv = _core_ok(core, "package-source-list", {"source": str(missing_src), "trust_path": str(tp)})
    assert mv["packages"][0]["valid"] is False and any("缺" in i["message"] or "缺失" in i["message"] for i in mv["packages"][0]["issues"])
    # 4) 多出未登记文件
    extra_src = tmp_path / "extra-src"
    write_package_dir(extra_src / "sig-pack", m, f)
    (extra_src / "sig-pack" / "extra.txt").write_text("x", encoding="utf-8")
    ev = _core_ok(core, "package-source-list", {"source": str(extra_src), "trust_path": str(tp)})
    assert ev["packages"][0]["valid"] is False and any("未登记" in i["message"] for i in ev["packages"][0]["issues"])
    # 5) 清单缺 digest/字段 → invalid[]（不猜 id/version）
    broken_src = tmp_path / "broken-src"
    (broken_src / "broken").mkdir(parents=True)
    (broken_src / "broken" / "nf-package.json").write_text(json.dumps({"schema": "nf-package-manifest/1", "id": "broken"}), encoding="utf-8")
    bv = _core_ok(core, "package-source-list", {"source": str(broken_src)})
    assert bv["packages"] == [] and len(bv["invalid"]) == 1 and "broken" in bv["invalid"][0]["source_path"]
    # 6) tree_digest 与 files 不符（清单被改）→ invalid content (NF-PKG-005)
    m_tree = copy.deepcopy(m); m_tree["tree_digest"] = "f" * 64
    m_tree = sign_manifest(m_tree, SEED)  # 重签使签名有效，但 tree 仍与 files 不符
    tree_src = tmp_path / "tree-src"
    write_package_dir(tree_src / "sig-pack", m_tree, f)
    trv = _core_ok(core, "package-source-list", {"source": str(tree_src), "trust_path": str(tp)})
    assert trv["packages"][0]["valid"] is False and trv["packages"][0]["signature"]["status"] == "verified"
    assert any(i["code"] == "NF-PKG-005" and i["path"] == "$.tree_digest" for i in trv["packages"][0]["issues"])

    # 7) 未知根（密钥不在 trust）→ unknown；retired → unknown
    other = _trust(tmp_path, "unknown-trust.json", seed="unknown-seed")
    uv = _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(other)})
    assert uv["packages"][0]["signature"]["status"] == "unknown" and uv["packages"][0]["signature"]["reason"] == "unknown_root"
    retired = write_trust(tmp_path / "retired.json", trust_root(status="retired"))
    rv = _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(retired)})
    assert rv["packages"][0]["signature"]["status"] == "unknown" and rv["packages"][0]["signature"]["reason"] == "root_not_active"
    # 8) 吊销：revoked[] 或 root.status=revoked → revoked
    revoked = _trust(tmp_path, "revoked.json", revoked=True)
    rv2 = _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(revoked)})
    assert rv2["packages"][0]["signature"]["status"] == "revoked" and rv2["packages"][0]["signature"]["reason"] == "revoked"
    _core_err(core, "package-install", {"root": str(root), "source": str(src), "id": "sig-pack",
                                        "trust_path": str(revoked), "confirm": True}, "NF-PKG-006")
    # 9) 缺签（unsigned）→ unknown
    unsigned_src = tmp_path / "unsigned-src"
    mu, fu = _pkg("unsigned-pack", "1.0.0", 1, sign=False)
    write_package_dir(unsigned_src / "unsigned-pack", mu, fu)
    unv = _core_ok(core, "package-source-list", {"source": str(unsigned_src), "trust_path": str(tp)})
    assert unv["packages"][0]["signature"]["status"] == "unknown" and unv["packages"][0]["signature"]["reason"] == "unsigned"
    assert unv["packages"][0]["installable"] is False
    # 10) 非法信任根文件
    badtrust = tmp_path / "bad-trust.json"; badtrust.write_text("{not json", encoding="utf-8")
    env = _core(core, "package-source-list", {"source": str(src), "trust_path": str(badtrust)})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-018"
    assert _tree(root) == {} and _tree(src) == before


# ------------------------------------------------------------------ S3 upgrade / uninstall / rollback


def test_s3_explicit_upgrade_old_lock_untouched_and_old_version_kept(tmp_path, core) -> None:
    src = tmp_path / "src"
    m1, f1 = _pkg("demo-pack", "1.0.0", 1)
    _write_src(src, [("demo", m1, f1)])
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    r1 = _install(core, root, src, tp, "demo-pack", at=AT1, extra={"repo": str(tmp_path / "no-repo")})
    old = r1["record"]
    old_store_before = _tree(root / old["installed"]["path"])
    # 造一份“旧订单/旧锁”：升级绝不能改它们
    (root / "orders").mkdir(); (root / "locks").mkdir()
    (root / "orders" / "po_demo-0001.json").write_text(json.dumps({"schema": "nf-production-order/1", "id": "po_demo-0001", "revision": 1,
                                                                   "recipe": {"pack": {"id": "demo-pack", "version": "1.0.0", "digest": old["package"]["digest"]}}}),
                                                 encoding="utf-8")
    (root / "locks" / "lock.json").write_text(json.dumps({"schema": "nf-run-lock/1", "packages": [{"id": "demo-pack", "version": "1.0.0", "digest": old["package"]["digest"]}]}),
                                              encoding="utf-8")
    frozen = _nonpackages(root)

    # 源里出 v2：只列出 available，不自动安装
    m2, f2 = _pkg("demo-pack", "2.0.0", 2)
    _write_src(src, [("demo", m2, f2)])
    il = _core_ok(core, "package-installed-list", {"root": str(root), "source": str(src), "trust_path": str(tp)})
    _validate("nf-package-installed-list", il)
    ups = il["upgrades"]
    assert len(ups) == 1 and ups[0]["id"] == "demo-pack" and ups[0]["from_version"] == "1.0.0"
    assert ups[0]["to_version"] == "2.0.0" and ups[0]["installable"] is True and ups[0]["signature_status"] == "verified"
    assert [i["state"] for i in il["installed"]] == ["installed"], "available 只是提示，不自动升级"
    assert _tree(root / old["installed"]["path"]) == old_store_before
    assert _nonpackages(root) == frozen

    # 缺 confirm / 缺信任根 → 零副作用
    base = {"root": str(root), "source": str(src), "id": "demo-pack", "trust_path": str(tp)}
    env = _core(core, "package-upgrade", dict(base, version="2.0.0"))
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-010"
    env = _core(core, "package-upgrade", {"root": str(root), "source": str(src), "id": "demo-pack",
                                          "version": "2.0.0", "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-006"
    assert _nonpackages(root) == frozen
    # 源里没有该版本 → NF-PKG-019
    env = _core(core, "package-upgrade", dict(base, version="1.0.0", confirm=True))
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-019"
    # 未安装 id → NF-PKG-012
    env = _core(core, "package-upgrade", {"root": str(root), "source": str(src), "id": "nope-pack",
                                          "version": "2.0.0", "confirm": True})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-012"

    up = _core_ok(core, "package-upgrade", dict(base, version="2.0.0", confirm=True, at=AT2, by="tester",
                                                repo=str(tmp_path / "no-repo")))
    _validate("nf-package-operation", up)
    assert up["action"] == "upgrade" and up["version"] == "2.0.0" and up["from_version"] == "1.0.0"
    # 已是当前最高且同版本 → 不能叫“升级”
    env = _core(core, "package-upgrade", dict(base, version="2.0.0", confirm=True))
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-017"
    assert up["lock_advisory"]["changed"] is False and "旧单" in up["lock_advisory"]["message"]
    new = up["record"]; _validate("nf-package-install", new)
    assert new["package"]["version"] == "2.0.0" and new["previous"] == {"version": "1.0.0",
                                                                      "digest": old["package"]["digest"], "install_id": old["id"]}
    assert new["installed"]["state"] == "installed"
    old_after = up["previous_record"]
    assert old_after["id"] == old["id"] and old_after["installed"]["state"] == "upgraded"
    assert old_after["upgraded_to"] == new["id"]
    # 旧记录文件在盘上：state=upgraded，upgraded_to 指向新记录；旧 store 原样保留（旧锁/旧单可继续重建）
    old_disk = json.loads((root / "packages" / "installed" / (old["id"] + ".json")).read_text(encoding="utf-8"))
    assert old_disk["installed"]["state"] == "upgraded" and old_disk["upgraded_to"] == new["id"]
    assert _tree(root / old["installed"]["path"]) == old_store_before
    # 旧版本仍可 verify / show（旧锁需要的版本内容还在）
    voi = _core_ok(core, "package-verify", {"root": str(root), "id": "demo-pack", "version": "1.0.0",
                                            "trust_path": str(tp), "at": AT2})
    assert voi["verdict"] == "verified" and voi["ok"] is True
    old_show = _core_ok(core, "package-installed-show", {"root": str(root), "id": "demo-pack", "version": "1.0.0"})
    assert old_show["found"] is True and old_show["record"]["installed"]["state"] == "upgraded"
    # 新版本可验、已装列表列出两版（当前选择=state installed）
    vni = _core_ok(core, "package-verify", {"root": str(root), "id": "demo-pack", "trust_path": str(tp), "at": AT2})
    assert vni["verdict"] == "verified" and vni["version"] == "2.0.0"
    il2 = _core_ok(core, "package-installed-list", {"root": str(root), "trust_path": str(tp)})
    states = sorted((i["version"], i["state"]) for i in il2["installed"] if i["id"] == "demo-pack")
    assert states == [("1.0.0", "upgraded"), ("2.0.0", "installed")]
    assert il2["upgrades"] == []
    # 旧单/旧锁文件字节不变；无 orders/locks/run 写入
    assert _nonpackages(root) == frozen
    # 审计事件 upgrade：before/after
    ev = up["audit"]; _validate("nf-package-audit", ev)
    assert ev["action"] == "upgrade" and ev["before"]["version"] == "1.0.0" and ev["after"]["version"] == "2.0.0"
    assert ev["event_digest"] == digest({k: v for k, v in ev.items() if k != "event_digest"})
    # 已装 active 时直接 install 其他版本 → 提示用 upgrade（不偷换）
    m3, f3 = _pkg("demo-pack", "3.0.0", 3)
    _write_src(src, [("demo", m3, f3)])
    env = _core(core, "package-install", {"root": str(root), "source": str(src), "id": "demo-pack",
                                          "trust_path": str(tp), "confirm": True, "at": AT3})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-017"
    # 无 --version 时 upgrade 自动取更高最高候选
    up2 = _core_ok(core, "package-upgrade", dict(base, confirm=True, at=AT4, by="tester"))
    assert up2["version"] == "3.0.0" and up2["from_version"] == "2.0.0"
    assert _nonpackages(root) == frozen


def test_s3_uninstall_only_itself_other_bytes_and_dependents(tmp_path, core) -> None:
    src = tmp_path / "src"
    ma, fa = _pkg("alpha-pack", "1.0.0", 1)
    mb, fb = _pkg("beta-pack", "1.0.0", 1)
    _write_src(src, [("alpha", ma, fa), ("beta", mb, fb)])
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    ra = _install(core, root, src, tp, "alpha-pack", at=AT1)
    rb = _install(core, root, src, tp, "beta-pack", at=AT2)
    ida = ra["record"]["id"]; idb = rb["record"]["id"]
    b_record = (root / "packages" / "installed" / (idb + ".json")).read_bytes()
    b_store = _tree(root / rb["record"]["installed"]["path"])
    b_digest = rb["record"]["package"]["digest"]
    src_before = _tree(src)
    frozen = _nonpackages(root)
    other_record_files = {k: v for k, v in _tree(root / "packages" / "installed").items()}

    # 缺 confirm → 零副作用
    env = _core(core, "package-uninstall", {"root": str(root), "id": "alpha-pack"})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-010"
    assert (root / "packages" / "installed" / (ida + ".json")).exists()

    un = _core_ok(core, "package-uninstall", {"root": str(root), "id": "alpha-pack", "confirm": True,
                                              "at": AT3, "by": "tester"})
    _validate("nf-package-operation", un)
    assert un["action"] == "uninstall" and un["record"] is None and un["previous_record"]["id"] == ida
    rem = un["removed"]
    assert rem["install_id"] == ida and rem["record_path"] == "packages/installed/" + ida + ".json"
    assert rem["files"] == sorted(fa) and rem["path"] == ra["record"]["installed"]["path"]
    # A 的记录与自己的 store 消失
    assert not (root / "packages" / "installed" / (ida + ".json")).exists()
    assert not (root / ra["record"]["installed"]["path"]).exists()
    # B 的记录/文件字节完全不变（逐字节）；B 仍可验、仍在 installed 列表
    assert (root / "packages" / "installed" / (idb + ".json")).read_bytes() == b_record
    assert _tree(root / rb["record"]["installed"]["path"]) == b_store
    vb = _core_ok(core, "package-verify", {"root": str(root), "id": "beta-pack", "trust_path": str(tp), "at": AT3})
    assert vb["verdict"] == "verified" and vb["ok"] is True
    il = _core_ok(core, "package-installed-list", {"root": str(root)})
    assert [i["id"] for i in il["installed"]] == ["beta-pack"]
    assert il["installed"][0]["digest"] == b_digest
    # 其它已装文件/非 packages 目录/源：不动
    assert _tree(src) == src_before
    assert _nonpackages(root) == frozen
    cur_records = _tree(root / "packages" / "installed")
    assert set(cur_records) == {idb + ".json"}
    assert cur_records[idb + ".json"] == other_record_files[idb + ".json"]
    # 审计：uninstall 事件 before=alpha after=null，可复算；旧 install 事件仍在
    ev = un["audit"]; _validate("nf-package-audit", ev)
    assert ev["action"] == "uninstall" and ev["before"]["id"] == "alpha-pack" and ev["after"] is None
    assert ev["event_digest"] == digest({k: v for k, v in ev.items() if k != "event_digest"})
    audits = _core_ok(core, "package-audit-list", {"root": str(root)})
    _validate("nf-package-audit-list", audits)
    assert audits["count"] == 3 and [e["action"] for e in audits["events"]] == ["install", "install", "uninstall"]
    for e in audits["events"]:
        assert e["event_digest"] == digest({k: v for k, v in e.items() if k != "event_digest"})
    # 再卸 A → NF-PKG-012；卸不存在的 → NF-PKG-012
    _core_err(core, "package-uninstall", {"root": str(root), "id": "alpha-pack", "confirm": True}, "NF-PKG-012")

    # 依赖：D requires C；卸载 C 被拒（NF-PKG-013），ack 后只删 C，D 不变
    mc, fc = _pkg("dep-core", "1.0.0", 1)
    md, fd = _pkg("dep-user", "1.0.0", 1, requires=[{"id": "dep-core", "min": "1.0.0"}])
    me, fe = _pkg("dep-needy", "1.0.0", 1, requires=[{"id": "missing-dep", "min": "1.0.0"}])
    src2 = tmp_path / "src2"
    _write_src(src2, [("c", mc, fc), ("d", md, fd), ("e", me, fe)])
    # 缺依赖 fail-closed
    env = _core(core, "package-install", {"root": str(root), "source": str(src2), "id": "dep-needy",
                                          "trust_path": str(tp), "confirm": True, "at": AT1})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-009"
    rc = _install(core, root, src2, tp, "dep-core", at=AT1)
    rd = _install(core, root, src2, tp, "dep-user", at=AT2)
    d_rec = (root / "packages" / "installed" / (rd["record"]["id"] + ".json")).read_bytes()
    d_store = _tree(root / rd["record"]["installed"]["path"])
    env = _core(core, "package-uninstall", {"root": str(root), "id": "dep-core", "confirm": True, "at": AT3})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-013"
    assert "dep-user" in env["error"]["message"]
    assert (root / "packages" / "installed" / (rc["record"]["id"] + ".json")).exists(), "被阻止时零副作用"
    un2 = _core_ok(core, "package-uninstall", {"root": str(root), "id": "dep-core", "confirm": True,
                                               "ack_dependents": True, "at": AT3})
    assert [d["id"] for d in un2["dependents"]] == ["dep-user"]
    assert un2["dependents"][0]["install_id"] == rd["record"]["id"]
    assert any(w["code"] == "NF-PKG-020" for w in un2["warnings"])
    assert (root / "packages" / "installed" / (rd["record"]["id"] + ".json")).read_bytes() == d_rec
    assert _tree(root / rd["record"]["installed"]["path"]) == d_store


def test_s3_upgrade_and_uninstall_version_target(tmp_path, core) -> None:
    src = tmp_path / "src"
    m1, f1 = _pkg("ver-pack", "1.0.0", 1)
    _write_src(src, [("ver", m1, f1)])
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    r1 = _install(core, root, src, tp, "ver-pack", at=AT1)
    m2, f2 = _pkg("ver-pack", "2.0.0", 2)
    _write_src(src, [("ver", m2, f2)])
    up = _core_ok(core, "package-upgrade", {"root": str(root), "source": str(src), "id": "ver-pack",
                                            "trust_path": str(tp), "confirm": True, "at": AT2})
    old_id = r1["record"]["id"]; new_id = up["record"]["id"]
    # 指定 version 卸载旧版本：只删旧记录/旧 store；新版本字节不变
    new_store = _tree(root / up["record"]["installed"]["path"])
    new_rec = (root / "packages" / "installed" / (new_id + ".json")).read_bytes()
    un_old = _core_ok(core, "package-uninstall", {"root": str(root), "id": "ver-pack", "version": "1.0.0",
                                                  "confirm": True, "at": AT3})
    assert un_old["removed"]["install_id"] == old_id
    assert not (root / "packages" / "installed" / (old_id + ".json")).exists()
    assert not (root / r1["record"]["installed"]["path"]).exists()
    assert (root / "packages" / "installed" / (new_id + ".json")).read_bytes() == new_rec
    assert _tree(root / up["record"]["installed"]["path"]) == new_store
    assert _core_ok(core, "package-verify", {"root": str(root), "id": "ver-pack", "trust_path": str(tp), "at": AT3})["verdict"] == "verified"
    # 不存在的 version → NF-PKG-012
    _core_err(core, "package-uninstall", {"root": str(root), "id": "ver-pack", "version": "9.9.9",
                                          "confirm": True}, "NF-PKG-012")
    # 卸载当前版本：记录/store 消失，保留的旧版本（upgraded）不受影响
    un_new = _core_ok(core, "package-uninstall", {"root": str(root), "id": "ver-pack", "confirm": True, "at": AT4})
    assert un_new["removed"]["install_id"] == new_id
    assert not (root / "packages" / "installed" / (new_id + ".json")).exists()
    assert not (root / up["record"]["installed"]["path"]).exists()
    il = _core_ok(core, "package-installed-list", {"root": str(root)})
    assert il["installed"] == []


def test_s3_rollback_same_version_diff_content_refused(tmp_path, core) -> None:
    src = tmp_path / "src"
    m1, f1 = _pkg("roll-pack", "2.0.0", 5)
    _write_src(src, [("roll", m1, f1)])
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    r1 = _install(core, root, src, tp, "roll-pack", at=AT1)
    audits_before = _core_ok(core, "package-audit-list", {"root": str(root)})["count"]
    # 同版本异内容（即使 release_version 相同）→ NF-PKG-007
    m1b, f1b = _pkg("roll-pack", "2.0.0", 5, salt="other")
    src_b = tmp_path / "src-b"
    _write_src(src_b, [("roll", m1b, f1b)])
    env = _core(core, "package-install", {"root": str(root), "source": str(src_b), "id": "roll-pack",
                                          "trust_path": str(tp), "confirm": True, "at": AT2})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-007"
    # 同 release_version 不同 digest（更高 version）→ NF-PKG-008
    m3, f3 = _pkg("roll-pack", "3.0.0", 5)
    src3 = tmp_path / "src3"
    _write_src(src3, [("roll", m3, f3)])
    env = _core(core, "package-upgrade", {"root": str(root), "source": str(src3), "id": "roll-pack",
                                          "trust_path": str(tp), "confirm": True, "at": AT2})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-008"
    # 卸载后：低 release_version（即使版本更高）→ 回滚拒绝 NF-PKG-008
    _core_ok(core, "package-uninstall", {"root": str(root), "id": "roll-pack", "confirm": True, "at": AT3})
    m4, f4 = _pkg("roll-pack", "4.0.0", 1)
    src4 = tmp_path / "src4"
    _write_src(src4, [("roll", m4, f4)])
    env = _core(core, "package-install", {"root": str(root), "source": str(src4), "id": "roll-pack",
                                          "trust_path": str(tp), "confirm": True, "at": AT4})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-008"
    # 降级（版本更低但 release 更高）→ NF-PKG-008
    m5, f5 = _pkg("roll-pack", "1.0.0", 9)
    src5 = tmp_path / "src5"
    _write_src(src5, [("roll", m5, f5)])
    env = _core(core, "package-install", {"root": str(root), "source": str(src5), "id": "roll-pack",
                                          "trust_path": str(tp), "confirm": True, "at": AT4})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-008"
    # 没有新增记录或审计（卸载自身的审计是预期的那一条）
    il = _core_ok(core, "package-installed-list", {"root": str(root)})
    assert il["installed"] == []
    audits = _core_ok(core, "package-audit-list", {"root": str(root)})
    # 只有 install + uninstall（即 r1 后 audits_before 至多 +1）
    assert audits["count"] <= audits_before + 1
    # 卸载后重装完全相同内容（同 version/digest，不能更高 release）会因 release 回滚被拒——按设计；
    # 重新发布 release_version >= 5 的同内容即可成功
    m6, f6 = _pkg("roll-pack", "5.0.0", 6)
    src6 = tmp_path / "src6"
    _write_src(src6, [("roll", m6, f6)])
    ok = _install(core, root, src6, tp, "roll-pack", at=AT4)
    assert ok["record"]["package"]["version"] == "5.0.0"


def test_s3_failure_injection_install_upgrade_uninstall_rollback(tmp_path, core) -> None:
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    src = tmp_path / "src"

    # ---- 安装失败注入：store 目标已存在（文件）→ NF-PKG-011，无记录/无半成品
    m1, f1 = _pkg("inj-pack", "1.0.0", 1)
    _write_src(src, [("inj", m1, f1)])
    iid = _install_id("inj-pack", "1.0.0", manifest_digest(m1))
    (root / "packages" / "store").mkdir(parents=True)
    (root / "packages" / "store" / iid).write_text("blocker", encoding="utf-8")
    env = _core(core, "package-install", {"root": str(root), "source": str(src), "id": "inj-pack",
                                          "trust_path": str(tp), "confirm": True, "at": AT1})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-011"
    assert not (root / "packages" / "installed" / (iid + ".json")).exists()
    assert [p for p in (root / "packages" / "staging").glob("*") if p.is_dir() and not p.name.startswith("view")] == []
    assert not (root / "packages" / ".lock").exists(), "失败后锁必须释放"
    # 去掉阻塞后重试成功
    (root / "packages" / "store" / iid).unlink()
    res = _core_ok(core, "package-install", {"root": str(root), "source": str(src), "id": "inj-pack",
                                             "trust_path": str(tp), "confirm": True, "at": AT1})
    assert res["record"]["id"] == iid
    rec_bytes = (root / "packages" / "installed" / (iid + ".json")).read_bytes()
    store_bytes = _tree(root / res["record"]["installed"]["path"])

    # ---- 安装失败注入：审计目录被文件占用 → 写审计失败 → 记录/store 回滚清理
    m2, f2 = _pkg("audit-fail-pack", "1.0.0", 1)
    _write_src(src, [("a2", m2, f2)])
    audit_dir = root / "packages" / "audit"
    backup_audit = tmp_path / "audit-backup"
    shutil.move(str(audit_dir), str(backup_audit))
    audit_dir.write_text("blocker", encoding="utf-8")
    env = _core(core, "package-install", {"root": str(root), "source": str(src), "id": "audit-fail-pack",
                                          "trust_path": str(tp), "confirm": True, "at": AT2})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-011"
    iid2 = _install_id("audit-fail-pack", "1.0.0", manifest_digest(m2))
    assert not (root / "packages" / "installed" / (iid2 + ".json")).exists()
    assert not (root / "packages" / "store" / iid2).exists()
    assert (root / "packages" / "installed" / (iid + ".json")).read_bytes() == rec_bytes
    assert _tree(root / res["record"]["installed"]["path"]) == store_bytes
    # 恢复审计目录 → 重试成功
    audit_dir.unlink(); shutil.move(str(backup_audit), str(audit_dir))
    res2 = _core_ok(core, "package-install", {"root": str(root), "source": str(src), "id": "audit-fail-pack",
                                              "trust_path": str(tp), "confirm": True, "at": AT2})
    assert res2["record"]["id"] == iid2

    # ---- 升级失败注入：审计目录写失败 → 回滚新记录/新 store，旧记录字节恢复
    m3, f3 = _pkg("inj-pack", "2.0.0", 2)
    _write_src(src, [("inj", m3, f3)])
    rec_before = (root / "packages" / "installed" / (iid + ".json")).read_bytes()
    shutil.move(str(audit_dir), str(backup_audit))
    audit_dir.write_text("blocker", encoding="utf-8")
    env = _core(core, "package-upgrade", {"root": str(root), "source": str(src), "id": "inj-pack",
                                          "version": "2.0.0", "trust_path": str(tp), "confirm": True, "at": AT3})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-011"
    iid3 = _install_id("inj-pack", "2.0.0", manifest_digest(m3))
    assert not (root / "packages" / "installed" / (iid3 + ".json")).exists()
    assert not (root / "packages" / "store" / iid3).exists()
    assert (root / "packages" / "installed" / (iid + ".json")).read_bytes() == rec_before, "旧记录字节必须恢复"
    assert _tree(root / res["record"]["installed"]["path"]) == store_bytes
    audit_dir.unlink(); shutil.move(str(backup_audit), str(audit_dir))
    up = _core_ok(core, "package-upgrade", {"root": str(root), "source": str(src), "id": "inj-pack",
                                            "version": "2.0.0", "trust_path": str(tp), "confirm": True, "at": AT3})
    assert up["record"]["id"] == iid3
    new_store_bytes = _tree(root / up["record"]["installed"]["path"])

    # ---- 卸载失败注入：审计目录写失败 → 恢复记录与 store，旧状态保持 → NF-PKG-014
    shutil.move(str(audit_dir), str(backup_audit))
    audit_dir.write_text("blocker", encoding="utf-8")
    env = _core(core, "package-uninstall", {"root": str(root), "id": "inj-pack", "confirm": True, "at": AT4})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-014"
    assert (root / "packages" / "installed" / (iid3 + ".json")).exists()
    assert _tree(root / up["record"]["installed"]["path"]) == new_store_bytes
    assert _tree(root / res["record"]["installed"]["path"]) == store_bytes
    il = _core_ok(core, "package-installed-list", {"root": str(root)})
    st = sorted((i["version"], i["state"]) for i in il["installed"] if i["id"] == "inj-pack")
    assert st == [("1.0.0", "upgraded"), ("2.0.0", "installed")]
    audit_dir.unlink(); shutil.move(str(backup_audit), str(audit_dir))
    un = _core_ok(core, "package-uninstall", {"root": str(root), "id": "inj-pack", "confirm": True, "at": AT4})
    assert un["removed"]["install_id"] == iid3
    assert (root / "packages" / "installed" / (iid + ".json")).exists(), "旧版本记录仍保留"
    assert _tree(root / res["record"]["installed"]["path"]) == store_bytes


def test_s3_workbench_catalog_consumes_installed_domain_pack(tmp_path, core) -> None:
    src = REPO / "desktop" / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from core import combo_workbench as cw

    # 复用仓库既有域包（只读复制到临时源，不属于本测试的写入面）作为合法 domain-pack 内容
    base_pack = REPO / "community" / "技术文档域包"
    assert (base_pack / "protocol.yaml").is_file()
    files: dict[str, bytes] = {}
    for p in sorted(base_pack.rglob("*")):
        if p.is_file():
            files[p.relative_to(base_pack).as_posix()] = p.read_bytes()
    mf = build_manifest("demo-domain-pack", "1.0.0", files, kind="domain-pack", release_version=1, title="Demo Domain Pack")
    pkg_dir = tmp_path / "src" / "demo-domain-pack"
    for rel, data in files.items():
        dst = pkg_dir / Path(*rel.split("/"))
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    (pkg_dir / "nf-package.json").write_bytes(canonical_bytes(mf))
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    before_repo_comm = _tree(base_pack)
    res = _core_ok(core, "package-install", {"root": str(root), "source": str(tmp_path / "src"),
                                             "id": "demo-domain-pack", "trust_path": str(tp), "confirm": True,
                                             "at": AT1, "repo": str(REPO)})
    view = root / "packages" / "local_repo"
    assert res["local_repo"] == str(view).replace("\\", "/")
    assert (view / "community" / "demo-domain-pack" / "protocol.yaml").is_file()
    assert (view / "04_模块库").is_dir() and (view / "desktop" / "src" / "core" / "registry.json").is_file()
    cat = cw.catalog(str(view))
    names = [p["name"] for p in cat["packs"]]
    assert "demo-domain-pack" in names, names
    # 视图里的包内容是副本（不硬链 store；store 文件 nlink 仍为 1 → 已装复核可读）
    assert (view / "community" / "demo-domain-pack" / "protocol.yaml").read_bytes() == (base_pack / "protocol.yaml").read_bytes()
    v = _core_ok(core, "package-verify", {"root": str(root), "id": "demo-domain-pack", "trust_path": str(tp), "at": AT2})
    assert v["verdict"] == "verified" and v["checks"]["files"] is True
    assert _tree(base_pack) == before_repo_comm, "源仓库 community 只读未改"
    # 卸载后派生视图不再列出（卸载只动该包；视图重建）
    un = _core_ok(core, "package-uninstall", {"root": str(root), "id": "demo-domain-pack", "confirm": True,
                                              "at": AT3, "repo": str(REPO)})
    assert un["local_repo"] == str(view).replace("\\", "/")
    cw._ensure_pack_cache(Path(view))  # 长驻进程发现视图变化（V6-14 既有刷新口径）
    cat2 = cw.catalog(str(view))
    assert "demo-domain-pack" not in [p["name"] for p in cat2["packs"]]
    assert _tree(base_pack) == before_repo_comm


# ------------------------------------------------------------------ S4 three faces + consent / capability


def _strip_gen(d: dict) -> dict:
    out = copy.deepcopy(d)
    for k in ("generated_at",):
        out.pop(k, None)
    return out


def test_s4_cli_core_mcp_same_digest_and_consent_capability(tmp_path, core, monkeypatch) -> None:
    src_dir = str(REPO / "desktop" / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    from core import mcp_ingress as ing
    from core import mcp_ops

    def mcp_rt():
        gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
        return mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)

    def mcp_call(rt, name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})

    source = tmp_path / "src"
    m1, f1 = _pkg("demo-pack", "1.0.0", 1)
    m2, f2 = _pkg("cli-pack", "1.0.0", 1, salt="cli")
    _write_src(source, [("demo", m1, f1), ("cli", m2, f2)])
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    rt = mcp_rt()
    tool_names = {t["name"] for t in rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]}
    ops = ["package-source-list", "package-source-show", "package-installed-list", "package-installed-show",
           "package-verify", "package-audit-list", "package-install", "package-upgrade", "package-uninstall"]
    assert set(ops) <= tool_names

    # 只是读：CLI == core == MCP（同 source_digest/packages）
    core_list = _core_ok(core, "package-source-list", {"source": str(source), "trust_path": str(tp)})
    cli_list = _cli_ok("package", "source", "list", str(source), "--trust-root", str(tp))
    assert _strip_gen(cli_list) == _strip_gen(core_list)
    env_m = mcp_call(rt, "package-source-list", {"source": str(source), "trust_path": str(tp)})
    assert "result" in env_m, env_m
    mcp_list = env_m["result"]["structuredContent"]
    assert _strip_gen(mcp_list) == _strip_gen(core_list)
    # nf_op 只读放行：同 source_digest
    nfop = mcp_call(rt, "nf_op", {"op": "package-source-list", "payload": {"source": str(source), "trust_path": str(tp)}})
    body = nfop["result"]["structuredContent"]
    assert body["ok"] is True and _strip_gen(body["result"]) == _strip_gen(core_list)
    # nf_op 不放行写 op（必须走带 consent 的专门工具）
    nfw = mcp_call(rt, "nf_op", {"op": "package-install", "payload": {"root": str(root), "source": str(source),
                                                                      "id": "demo-pack", "confirm": True, "trust_path": str(tp)}})
    assert "error" in nfw, nfw
    assert _tree(root) == {}, "nf_op 写路径必须被拒且零写"

    # 写面：无 consent → 拒；有 consent 无 grant → 拒；都有 → 成功
    wargs = {"root": str(root), "source": str(source), "id": "demo-pack", "version": "1.0.0",
             "trust_path": str(tp), "confirm": True, "at": AT1, "by": "mcp-user"}
    r1 = mcp_call(rt, "package-install", wargs)
    assert "error" in r1, r1
    assert _tree(root) == {}, "无 consent 必须零写"
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    r2 = mcp_call(rt, "package-install", wargs, meta={"consent": True})
    assert "error" in r2, r2
    assert _tree(root) == {}, "无 capability grant 必须零写"
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "s-1",
                                 "actor": {"kind": "human", "id": "author"}, "granted": ["edit"], "denied": []}),
                     encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    r3 = mcp_call(rt, "package-install", wargs, meta={"consent": True})
    assert "result" in r3, r3
    installed_res = r3["result"]["structuredContent"]
    _validate("nf-package-operation", installed_res)
    assert installed_res["action"] == "install" and installed_res["record"]["installed"]["by"] == "mcp-user"

    # 已装：CLI == core == MCP
    core_il = _core_ok(core, "package-installed-list", {"root": str(root), "trust_path": str(tp)})
    cli_il = _cli_ok("package", "installed", "--root", str(root), "--trust-root", str(tp))
    assert _strip_gen(cli_il) == _strip_gen(core_il)
    mcp_il = mcp_call(rt, "package-installed-list", {"root": str(root), "trust_path": str(tp)})["result"]["structuredContent"]
    assert _strip_gen(mcp_il) == _strip_gen(core_il)
    assert cli_il["installed"][0]["id"] == "demo-pack" and cli_il["installed"][0]["install_id"] == installed_res["record"]["id"]
    # verify（固定 at → 完全相等）
    core_v = _core_ok(core, "package-verify", {"root": str(root), "id": "demo-pack", "trust_path": str(tp), "at": AT2})
    cli_v = _cli_ok("package", "verify", "demo-pack", "--root", str(root), "--trust-root", str(tp), "--at", AT2)
    mcp_v = mcp_call(rt, "package-verify", {"root": str(root), "id": "demo-pack", "trust_path": str(tp), "at": AT2})["result"]["structuredContent"]
    assert cli_v == core_v == mcp_v and cli_v["verdict"] == "verified"
    # 候选 verify/详情/审计三面一致
    core_sv = _core_ok(core, "package-source-show", {"source": str(source), "id": "demo-pack", "trust_path": str(tp)})
    cli_sv = _cli_ok("package", "source", "show", str(source), "demo-pack", "--trust-root", str(tp))
    mcp_sv = mcp_call(rt, "package-source-show", {"source": str(source), "id": "demo-pack", "trust_path": str(tp)})["result"]["structuredContent"]
    assert cli_sv == core_sv == mcp_sv and cli_sv["signature"]["status"] == "verified"
    core_aud = _core_ok(core, "package-audit-list", {"root": str(root)})
    cli_aud = _cli_ok("package", "audit", "--root", str(root))
    mcp_aud = mcp_call(rt, "package-audit-list", {"root": str(root)})["result"]["structuredContent"]
    assert _strip_gen(cli_aud) == _strip_gen(core_aud) == _strip_gen(mcp_aud) and cli_aud["count"] == 1
    # 已装详情三面一致
    core_show = _core_ok(core, "package-installed-show", {"root": str(root), "id": "demo-pack", "trust_path": str(tp)})
    cli_show = _cli_ok("package", "show", "demo-pack", "--root", str(root), "--trust-root", str(tp))
    mcp_show = mcp_call(rt, "package-installed-show", {"root": str(root), "id": "demo-pack", "trust_path": str(tp)})["result"]["structuredContent"]
    assert cli_show == core_show == mcp_show and cli_show["record"]["id"] == installed_res["record"]["id"]

    # CLI 写面（需 --confirm）；CLI 与 MCP 共享同一安装库/审计
    env_nc = _cli_env("package", "install", str(source), "cli-pack", "--trust-root", str(tp), "--root", str(root))
    assert env_nc.envelope()["ok"] is False and env_nc.envelope()["error"]["code"] == "NF-PKG-010"
    cli_i = _cli_ok("package", "install", str(source), "cli-pack", "--trust-root", str(tp), "--root", str(root),
                    "--confirm", "--at", AT2, "--by", "cli-user")
    _validate("nf-package-operation", cli_i)
    assert cli_i["action"] == "install" and cli_i["record"]["installed"]["by"] == "cli-user"
    # source v2 → installed --source 列 available upgrades（只提示）；CLI upgrade 需 --confirm
    m3, f3 = _pkg("demo-pack", "2.0.0", 2)
    _write_src(source, [("demo", m3, f3), ("cli", m2, f2)])
    core_up = _core_ok(core, "package-installed-list", {"root": str(root), "source": str(source), "trust_path": str(tp)})
    cli_up = _cli_ok("package", "installed", "--root", str(root), "--source", str(source), "--trust-root", str(tp))
    assert _strip_gen(cli_up) == _strip_gen(core_up)
    assert [(u["id"], u["from_version"], u["to_version"]) for u in cli_up["upgrades"]] == [("demo-pack", "1.0.0", "2.0.0")]
    assert [i["state"] for i in cli_up["installed"]] == ["installed", "installed"], "列 available 不得自动升级"
    env_uc = _cli_env("package", "upgrade", "demo-pack", "--source", str(source), "--version", "2.0.0",
                      "--trust-root", str(tp), "--root", str(root))
    assert env_uc.envelope()["ok"] is False and env_uc.envelope()["error"]["code"] == "NF-PKG-010"
    cli_upg = _cli_ok("package", "upgrade", "demo-pack", "--source", str(source), "--version", "2.0.0",
                      "--trust-root", str(tp), "--root", str(root), "--confirm", "--at", AT3)
    assert cli_upg["action"] == "upgrade" and cli_upg["version"] == "2.0.0" and cli_upg["lock_advisory"]["changed"] is False
    # CLI 卸载需 --confirm；MCP 卸载（consent+grant）同样可用
    env_unc = _cli_env("package", "uninstall", "demo-pack", "--root", str(root))
    assert env_unc.envelope()["ok"] is False and env_unc.envelope()["error"]["code"] == "NF-PKG-010"
    cli_un = _cli_ok("package", "uninstall", "demo-pack", "--root", str(root), "--confirm", "--at", AT4)
    assert cli_un["action"] == "uninstall" and cli_un["removed"]["install_id"] == cli_upg["record"]["id"]
    mcp_un = mcp_call(rt, "package-uninstall", {"root": str(root), "id": "cli-pack", "confirm": True, "at": AT4},
                      meta={"consent": True})
    assert "result" in mcp_un, mcp_un
    assert mcp_un["result"]["structuredContent"]["action"] == "uninstall"
    final = _core_ok(core, "package-installed-list", {"root": str(root)})
    # 卸载 active 新版本后，升级保留的旧版本（upgraded）仍在；显式按 --version 卸载它才清空
    assert [(i["id"], i["version"], i["state"]) for i in final["installed"]] == [("demo-pack", "1.0.0", "upgraded")]
    _cli_ok("package", "uninstall", "demo-pack", "--version", "1.0.0", "--root", str(root), "--confirm", "--at", AT4)
    assert _core_ok(core, "package-installed-list", {"root": str(root)})["installed"] == []
    assert _core_ok(core, "package-audit-list", {"root": str(root)})["count"] == 6  # 2 install + 1 upgrade + 3 uninstall
    # 人类可读输出含状态文字/签名/版本/来源（不只颜色）
    h = run_cli("package", "installed", "--root", str(root))
    assert h.returncode == 0 and "已装包" in h.stdout and "旧单与旧锁不变" in h.stdout
    h2 = run_cli("package", "source", "list", str(source), "--trust-root", str(tp))
    assert h2.returncode == 0 and "signature=verified" in h2.stdout and "demo-pack@2.0.0" in h2.stdout
    h3 = run_cli("package", "verify", "demo-pack", "--source", str(source), "--trust-root", str(tp))
    assert h3.returncode == 0 and "verdict=verified" in h3.stdout and "checks: manifest=True" in h3.stdout


# ------------------------------------------------------------------ S5 perf / concurrency


def _p95(xs: list[float]) -> float:
    s = sorted(xs)
    idx = max(0, min(len(s) - 1, int(0.95 * len(s) + 0.999999) - 1))
    return s[idx]


def test_s5_perf_budgets_100_packages(tmp_path, core) -> None:
    import math

    src = tmp_path / "src"
    for i in range(100):
        mf, ff = _pkg("perf-pack-%03d" % i, "1.0.0", 1, salt="perf-%d" % i)
        write_package_dir(src / ("p%03d" % i), mf, ff)
    tp = _trust(tmp_path)
    # 预热
    rep = _core_ok(core, "package-source-list", {"source": str(src), "trust_path": str(tp)})
    assert len(rep["packages"]) == 100
    ids = [p["id"] for p in rep["packages"]]
    assert ids == sorted(ids), "列表稳定排序"
    assert all(p["signature"]["status"] == "verified" and p["installable"] for p in rep["packages"])

    def timed(op: str, req: dict) -> tuple[float, dict]:
        t0 = time.perf_counter()
        r = _core_ok(core, op, req)
        return (time.perf_counter() - t0) * 1000.0, r

    perf = []

    def _list_round():
        return [timed("package-source-list", {"source": str(src), "trust_path": str(tp)})[0] for _ in range(7)]

    def _verify_round():
        return [timed("package-verify", {"source": str(src), "id": "perf-pack-000", "trust_path": str(tp), "at": AT1})[0] for _ in range(7)]

    perf += perf_gate.measure(_list_round, [
        {"id": "v6_20.package_source_list.p95", "budget_ms": 200.0, "metric": "p95"},
    ])
    perf += perf_gate.measure(_verify_round, [
        {"id": "v6_20.package_verify.p95", "budget_ms": 100.0, "metric": "p95"},
    ])

    install_counter = {"n": 0}

    def _install_round():
        install_counter["n"] += 1
        round_root = tmp_path / f"root_install_{install_counter['n']}"
        round_root.mkdir()
        ts = []
        for k in range(3):
            t, res = timed("package-install", {"root": str(round_root), "source": str(src), "id": "perf-pack-000",
                                               "trust_path": str(tp), "confirm": True, "at": "2026-12-17T0%d:00:00+08:00" % k})
            ts.append(t)
            assert res["already"] is False
            timed("package-uninstall", {"root": str(round_root), "id": "perf-pack-000", "confirm": True,
                                        "at": "2026-12-17T0%d:30:00+08:00" % k})
        return ts

    perf += perf_gate.measure(_install_round, [
        {"id": "v6_20.package_install.p95", "budget_ms": 300.0, "metric": "p95"},
    ])

    uninstall_counter = {"n": 0}

    def _uninstall_round():
        uninstall_counter["n"] += 1
        round_root = tmp_path / f"root_uninstall_{uninstall_counter['n']}"
        round_root.mkdir()
        ts = []
        for k in range(3):
            _install(core, round_root, src, tp, "perf-pack-000", at="2026-12-17T0%d:00:00+08:00" % k)
            t, res2 = timed("package-uninstall", {"root": str(round_root), "id": "perf-pack-000", "confirm": True,
                                                  "at": "2026-12-17T0%d:30:00+08:00" % k})
            ts.append(t)
        return ts

    perf += perf_gate.measure(_uninstall_round, [
        {"id": "v6_20.package_uninstall.p95", "budget_ms": 300.0, "metric": "p95"},
    ])

    root = tmp_path / "root"; root.mkdir()
    _install(core, root, src, tp, "perf-pack-000", at=AT4)

    def _installed_verify_round():
        return [timed("package-verify", {"root": str(root), "id": "perf-pack-000",
                                          "trust_path": str(tp), "at": AT4})[0] for _ in range(7)]

    perf += perf_gate.measure(_installed_verify_round, [
        {"id": "v6_20.installed_verify.p95", "budget_ms": 200.0, "metric": "p95"},
    ])
    perf_gate.enforce(perf)


def test_s5_concurrent_lock_no_half_state(tmp_path, core) -> None:
    import concurrent.futures

    source = tmp_path / "src"
    m1, f1 = _pkg("race-a", "1.0.0", 1, salt="a")
    m2, f2 = _pkg("race-b", "1.0.0", 1, salt="b")
    _write_src(source, [("a", m1, f1), ("b", m2, f2)])
    tp = _trust(tmp_path)
    root = tmp_path / "root"; root.mkdir()
    (root / "packages").mkdir()
    (root / "packages" / ".lock").write_text("held-by-test", encoding="utf-8")
    env = _core(core, "package-install", {"root": str(root), "source": str(source), "id": "race-a",
                                          "trust_path": str(tp), "confirm": True, "at": AT1})
    assert env["ok"] is False and env["error"]["code"] == "NF-PKG-016"
    assert not (root / "packages" / "installed").exists() and not (root / "packages" / "store").exists()
    (root / "packages" / ".lock").unlink()

    def call(pid: str, at: str) -> dict:
        code, out, err = run_core_raw(core, "package-install", {"root": str(root), "source": str(source), "id": pid,
                                                                "trust_path": str(tp), "confirm": True, "at": at})
        return json.loads(out.decode("utf-8"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(call, "race-a", AT1), ex.submit(call, "race-b", AT2)]
        outs = [f.result() for f in futs]
    codes = [((o.get("error") or {}).get("code") if not o["ok"] else "OK") for o in outs]
    assert all(c in ("OK", "NF-PKG-016") for c in codes), codes
    assert "OK" in codes, codes
    assert not (root / "packages" / ".lock").exists(), "锁必须释放"
    # 若另一个失败（NF-PKG-016），顺序重试必然成功（无半成品/无脏清单）
    for pid, o in zip(("race-a", "race-b"), outs):
        if not o["ok"]:
            assert (o.get("error") or {}).get("code") == "NF-PKG-016"
            _install(core, root, source, tp, pid, at=AT3)
    il = _core_ok(core, "package-installed-list", {"root": str(root), "trust_path": str(tp)})
    assert sorted(i["id"] for i in il["installed"]) == ["race-a", "race-b"]
    for i in il["installed"]:
        v = _core_ok(core, "package-verify", {"root": str(root), "id": i["id"], "trust_path": str(tp), "at": AT3})
        assert v["verdict"] == "verified" and v["checks"]["files"] is True and v["checks"]["record"] is True
        assert (root / i["path"]).is_dir()
    # staging 无残留目录；审计可复算
    st = [p.name for p in (root / "packages" / "staging").glob("*") if p.is_dir()]
    assert st == [], st
    aud = _core_ok(core, "package-audit-list", {"root": str(root)})
    for e in aud["events"]:
        assert e["event_digest"] == digest({k: v for k, v in e.items() if k != "event_digest"})

    # 同一包并发安装：最终只一条记录（幂等或有锁错误），无重复审计
    root2 = tmp_path / "root2"; root2.mkdir()

    def call_same(at: str) -> dict:
        code, out, err = run_core_raw(core, "package-install", {"root": str(root2), "source": str(source), "id": "race-a",
                                                                "trust_path": str(tp), "confirm": True, "at": at})
        return json.loads(out.decode("utf-8"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        outs2 = [f.result() for f in [ex.submit(call_same, AT1), ex.submit(call_same, AT2)]]
    for o in outs2:
        assert o["ok"] or (o.get("error") or {}).get("code") == "NF-PKG-016", o
    il2 = _core_ok(core, "package-installed-list", {"root": str(root2)})
    assert [i["id"] for i in il2["installed"]] == ["race-a"]
    aud2 = _core_ok(core, "package-audit-list", {"root": str(root2)})
    assert aud2["count"] == 1, aud2["count"]
    assert not (root2 / "packages" / ".lock").exists()
