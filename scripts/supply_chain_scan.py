#!/usr/bin/env python3
"""独立依赖供应链复扫器（nf-supply-chain-scan/1）。

为什么：CI 绿不等于全依赖 CVE 清零；本器独立读各生态锁文件/清单，向 OSV 查询已知漏洞
（Python 另用 pip-audit 做完整解析图），输出：输入件路径+sha256、工具/查询时间、逐生态
依赖与漏洞、以及 UNKNOWN/BLOCKED 项（缺锁/不可达不当作零漏洞）。

用法：python scripts/supply_chain_scan.py [--out PATH] [--json] [--root PATH]
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import subprocess  # nosec B404 - fixed local interpreter, fixed args
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from importlib import metadata as importlib_metadata
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop" / "src"))
from core import atomic_write, json_doc  # noqa: E402 - 承重件在 desktop/src，脚本须能独立运行

SCHEMA = "nf-supply-chain-scan/1"
OSV_BATCH = "https://api.osv.dev/v1/querybatch"
OSV_VULN = "https://api.osv.dev/v1/vulns/"
SKIP_DIRS = {"node_modules", "target", ".git", "build", ".gradle"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _walk(root: Path, names: set[str]) -> list[Path]:
    out = []
    for p in root.rglob("*"):
        if not p.is_file() or p.name not in names:
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        out.append(p)
    return sorted(out)


def _fetch_json(url: str, body: dict | None = None, retries: int = 2) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    parts = urlsplit(url)
    last = None
    for _ in range(retries + 1):
        try:
            if parts.scheme != "https" or not parts.hostname:
                raise RuntimeError(
                    "OSV 只允许 HTTPS"
                    "（修复指引：确认 OSV_* 常量使用 https URL 后重跑 "
                    "scripts/supply_chain_scan.py）"
                )
            conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=60)
            try:
                path = parts.path + (("?" + parts.query) if parts.query else "")
                headers = {"Content-Type": "application/json"} if data else {}
                conn.request("POST" if data else "GET", path, body=data, headers=headers)
                resp = conn.getresponse()
                raw = resp.read()
                if resp.status >= 400:
                    raise RuntimeError(
                        f"HTTP {resp.status}"
                        "（修复指引：检查 OSV 服务可用性后重跑 scripts/supply_chain_scan.py）"
                    )
                return json_doc.loads(raw.decode("utf-8"), None, what="OSV 响应")
            finally:
                conn.close()
        except Exception as exc:
            last = exc
    raise RuntimeError(
        f"OSV 查询失败：{last}"
        "（修复指引：检查网络与 OSV 可用性后重跑 scripts/supply_chain_scan.py）"
    )


def _osv(queries: list[dict]) -> tuple[list[dict], str]:
    """返回 (逐 query 的 vulns 列表, 查询时间)。不可达抛 RuntimeError（调用方记 UNKNOWN）。"""
    at = _now()
    out: list[list[dict]] = []
    for i in range(0, len(queries), 500):
        chunk = queries[i:i + 500]
        resp = _fetch_json(OSV_BATCH, {"queries": chunk})
        results = resp.get("results") or []
        if len(results) != len(chunk):
            raise RuntimeError(
                "OSV 返回条数不匹配"
                "（修复指引：检查 OSV 返回后重跑 scripts/supply_chain_scan.py）"
            )
        for r in results:
            out.append(list(r.get("vulns") or []))
    return out, at


def _pip_audit(root: Path, rel: str) -> tuple[list[dict], list[dict], str]:
    """对一份 requirements 做解析图审计。返回 (依赖, 漏洞, 错误)。"""
    try:
        proc = subprocess.run(  # nosec B603 - fixed local interpreter, fixed args
            [sys.executable, "-m", "pip_audit", "--progress-spinner", "off",
             "-r", rel, "--format", "json"],
            cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=900,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [], [], str(exc)
    try:
        doc = json_doc.loads(proc.stdout, None, what="pip-audit 输出")
    except ValueError:
        msg = proc.stderr or proc.stdout or f"rc={proc.returncode}"
        return [], [], msg[:400]
    deps = [
        {"name": str(d.get("name")), "version": str(d.get("version"))}
        for d in doc.get("dependencies") or []
    ]
    vulns = []
    for d in doc.get("dependencies") or []:
        for v in d.get("vulns") or []:
            vulns.append({
                "package": str(d.get("name")),
                "version": str(d.get("version")),
                "id": str(v.get("id")),
                "fix_versions": list(v.get("fix_versions") or []),
            })
    return deps, vulns, ""


def _parse_requirements_pins(path: Path) -> list[dict]:
    pins = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;]+)", line)
        if m:
            pins.append({"name": m.group(1), "version": m.group(2)})
    return pins


def _pyproject_pins(path: Path) -> tuple[list[dict], list[str]]:
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    proj = doc.get("project") or {}
    pins, unpinned = [], []
    groups = {"dependencies": proj.get("dependencies") or []}
    groups.update(proj.get("optional-dependencies") or {})
    for deps in groups.values():
        for spec in deps or []:
            m = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;]+)", str(spec).strip())
            if m:
                pins.append({"name": m.group(1), "version": m.group(2)})
            else:
                unpinned.append(str(spec))
    return pins, unpinned


def _cargo_packages(path: Path) -> tuple[list[dict], list[dict]]:
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    reg, local = [], []
    for pkg in doc.get("package") or []:
        name, ver = str(pkg.get("name")), str(pkg.get("version"))
        src = str(pkg.get("source") or "")
        if src.startswith("registry+") or src.startswith("sparse+"):
            reg.append({"name": name, "version": ver})
        else:
            local.append({"name": name, "version": ver, "source": src or "path/workspace"})
    return reg, local


def _nuget_packages(path: Path) -> list[dict]:
    doc = json_doc.load(path, None, what=path.name)
    seen = {}
    for fw in (doc.get("dependencies") or {}).values():
        for name, meta in (fw or {}).items():
            if not isinstance(meta, dict):
                continue
            ver = meta.get("resolved") or meta.get("version")
            if ver:
                seen[(name, str(ver))] = True
    return [{"name": n, "version": v} for n, v in sorted(seen)]


def _ci_actions(root: Path) -> dict:
    wf = root / ".github" / "workflows"
    pins, unpinned = [], []
    for path in sorted(wf.glob("*.yml")) if wf.is_dir() else []:
        for i, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            m = re.search(r"^\s*-?\s*uses:\s*([^\s#]+)", raw)
            if not m:
                continue
            ref = m.group(1).strip("'")
            if ref.startswith("./"):
                continue
            pins.append({"workflow": path.name, "line": i, "ref": ref})
            if "@" not in ref or not re.match(r"^[^@]+@[0-9a-f]{40}$", ref):
                unpinned.append(ref)
    return {"pins": len(pins), "unpinned": sorted(set(unpinned)), "actions": pins}


def scan(root: Path) -> dict:
    root = Path(root).resolve()
    inputs: list[dict] = []
    findings: list[dict] = []
    info: list[dict] = []
    unknown: list[dict] = []
    ecosystem: dict[str, dict] = {}

    def add_input(eco: str, path: Path, packages: int) -> None:
        inputs.append({"ecosystem": eco, "path": path.relative_to(root).as_posix(),
                       "sha256": _sha256(path), "packages": packages})

    # --- Python: pip-audit 解析图（CI 四份固定集 + 根 requirements） ---
    py = {"tool": "pip-audit", "files": {}, "deps": 0}
    for rel in (".github/requirements-ci.txt", ".github/requirements-lint.txt",
                ".github/requirements-sast.txt", ".github/requirements-audit.txt",
                "requirements.txt"):
        path = root / rel
        if not path.is_file():
            unknown.append(
                {"ecosystem": "Python", "path": rel, "reason": "requirement file missing"}
            )
            continue
        deps, vulns, err = _pip_audit(root, rel)
        if err and ("Hashes are required" in err or "require-hashes" in err):
            # 根 requirements 用 -r 引入固定集并追加无 hash 软依赖；回退为只解析直接 pin
            direct = [ln for ln in path.read_text(encoding="utf-8").splitlines()
                      if ln.strip() and not ln.lstrip().startswith(("#", "-"))]
            with tempfile.TemporaryDirectory(prefix="nf-supply-req-") as tmpdir:
                tmp = Path(tmpdir) / "requirements.txt"
                atomic_write.write_text(tmp, "\n".join(direct) + "\n")
                deps, vulns, err = _pip_audit(root, str(tmp))
        if err:
            unknown.append({"ecosystem": "Python", "path": rel, "reason": "pip-audit 失败: " + err})
            continue
        add_input("Python", path, len(deps))
        py["files"][rel] = len(deps)
        py["deps"] += len(deps)
        for v in vulns:
            findings.append({
                "ecosystem": "Python", "package": v["package"], "version": v["version"],
                "id": v["id"], "source": "pip-audit", "fixed": v["fix_versions"],
            })
    ecosystem["Python"] = py

    # --- Pyproject extras：固定 pin 直查 OSV；未 pin 记 UNKNOWN ---
    pyproject = root / "pyproject.toml"
    osv_queries: list[dict] = []
    query_labels: list[tuple[str, str, str]] = []
    py_extra = {"pins": 0}
    if pyproject.is_file():
        pins, unpinned = _pyproject_pins(pyproject)
        add_input("Python", pyproject, len(pins))
        py_extra["pins"] = len(pins)
        if unpinned:
            unknown.append({"ecosystem": "Python", "path": "pyproject.toml",
                            "reason": "未固定版本规格: " + ", ".join(unpinned[:5])})
        for p in pins:
            osv_queries.append({
                "package": {"ecosystem": "PyPI", "name": p["name"]}, "version": p["version"],
            })
            query_labels.append(("Python", p["name"], p["version"]))
    py["pyproject_pins"] = py_extra["pins"]

    # --- Rust: 全部 Cargo.lock ---
    rs = {"files": {}, "registry_packages": 0, "local_packages": 0}
    for path in _walk(root, {"Cargo.lock"}):
        reg, local = _cargo_packages(path)
        add_input("Rust", path, len(reg))
        rel = path.relative_to(root).as_posix()
        rs["files"][rel] = {"registry": len(reg), "local": len(local)}
        rs["registry_packages"] += len(reg)
        rs["local_packages"] += len(local)
        for p in reg:
            osv_queries.append({
                "package": {"ecosystem": "crates.io", "name": p["name"]},
                "version": p["version"],
            })
            query_labels.append(("Rust", p["name"], p["version"]))
    ecosystem["Rust"] = rs

    # --- .NET: packages.lock.json ---
    dn = {"files": {}, "packages": 0}
    for path in _walk(root, {"packages.lock.json"}):
        pkgs = _nuget_packages(path)
        add_input(".NET", path, len(pkgs))
        dn["files"][path.relative_to(root).as_posix()] = len(pkgs)
        dn["packages"] += len(pkgs)
        for p in pkgs:
            osv_queries.append({
                "package": {"ecosystem": "NuGet", "name": p["name"]}, "version": p["version"],
            })
            query_labels.append((".NET", p["name"], p["version"]))
    ecosystem[".NET"] = dn

    # --- NPM / JS ---
    npm = {"manifests": 0, "locks": 0, "declared_packages": 0}
    locks = _walk(root, {"package-lock.json", "npm-shrinkwrap.json"})
    npm["locks"] = len(locks)
    for path in locks:
        doc = json_doc.load(path, None, what=path.name)
        pkgs = doc.get("packages") or {}
        count = 0
        for key, meta in pkgs.items():
            if not key or not isinstance(meta, dict) or not meta.get("version"):
                continue
            count += 1
            name = meta.get("name") or key.split("node_modules/")[-1]
            osv_queries.append({
                "package": {"ecosystem": "npm", "name": name},
                "version": str(meta["version"]),
            })
            query_labels.append(("NPM", name, str(meta["version"])))
        add_input("NPM", path, count)
    for path in _walk(root, {"package.json"}):
        doc = json_doc.load(path, None, what=path.name)
        deps = {**(doc.get("dependencies") or {}), **(doc.get("devDependencies") or {})}
        npm["manifests"] += 1
        npm["declared_packages"] += len(deps)
        rel = path.relative_to(root).as_posix()
        if deps and not list(path.parent.glob("package-lock.json")):
            unknown.append({
                "ecosystem": "NPM", "path": rel,
                "reason": "有声明依赖但无 lock，无法解析实际图",
            })
        add_input("NPM", path, len(deps))
    ecosystem["NPM"] = npm

    # --- Android / Gradle ---
    gradle = _walk(root, {"build.gradle.kts", "build.gradle", "libs.versions.toml"})
    if gradle:
        for path in gradle:
            add_input("Android", path, 0)
        unknown.append({
            "ecosystem": "Android", "path": "app/android",
            "reason": "无 Gradle 依赖锁/解析图落盘（无 gradle 离线解析），"
                      "实际 runtime graph 待 CI/真机构建产出",
        })
        ecosystem["Android"] = {"files": len(gradle), "resolved_graph": "UNKNOWN"}
    else:
        ecosystem["Android"] = {"files": 0}

    # --- Swift / macOS ---
    swift = _walk(root, {"Package.resolved", "Package.swift"})
    if swift:
        for path in swift:
            add_input("Swift", path, 0)
        unknown.append({"ecosystem": "Swift", "path": "Package.resolved",
                        "reason": "Swift 原生清单解析器未接入，需人工核对"})
        ecosystem["Swift"] = {"files": len(swift)}
    else:
        ecosystem["Swift"] = {
            "files": 0, "status": "N/A（仓库内无 Package.resolved/Package.swift）",
        }

    # --- CI actions ---
    ci = _ci_actions(root)
    ecosystem["CI"] = {"action_pins": ci["pins"], "unpinned": ci["unpinned"]}
    if ci["unpinned"]:
        unknown.append({"ecosystem": "CI", "path": ".github/workflows",
                        "reason": "未按 40 位 SHA 固定的 action: " + ", ".join(ci["unpinned"][:5])})

    # --- OSV 查询 ---
    queried_at = ""
    osv_error = ""
    if osv_queries:
        try:
            results, queried_at = _osv(osv_queries)
        except Exception as exc:
            osv_error = str(exc)
            results = None
        if results is None:
            unknown.append({"ecosystem": "OSV", "path": "crates.io/NuGet/npm/PyPI",
                            "reason": "OSV API 不可达: " + osv_error})
        else:
            detail_cache: dict[str, dict] = {}
            seen_keys: set[tuple] = set()
            for (eco, name, ver), vulns in zip(query_labels, results, strict=False):
                for v in vulns:
                    vid = str(v.get("id"))
                    if vid not in detail_cache:
                        try:
                            detail_cache[vid] = _fetch_json(OSV_VULN + vid)
                        except Exception:
                            detail_cache[vid] = {}
                    key = (eco, name.lower(), ver, vid)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    detail = detail_cache[vid]
                    affected = detail.get("affected") or []
                    informational = any(
                        (a.get("database_specific") or {}).get("informational")
                        for a in affected if isinstance(a, dict)
                    )
                    row = {"ecosystem": eco, "package": name, "version": ver, "id": vid,
                           "source": "OSV", "aliases": list(detail.get("aliases") or []),
                           "summary": str(detail.get("summary") or "")[:300]}
                    if informational:
                        row["informational"] = "unmaintained"
                        info.append(row)
                    else:
                        findings.append(row)

    # 去重：同一 (ecosystem, package, version) 下按 id/aliases 合并同一条公告的多个编号
    grouped: dict[tuple, list[dict]] = {}
    for f in findings:
        grouped.setdefault((f["ecosystem"], f["package"].lower(), f["version"]), []).append(f)
    merged: list[dict] = []
    for rows in grouped.values():
        buckets: list[tuple[set, dict]] = []
        for f in rows:
            ids = {f["id"], *[str(a) for a in f.get("aliases") or []]}
            hit = None
            for bucket in buckets:
                if ids & bucket[0]:
                    hit = bucket
                    break
            if hit is None:
                buckets.append((ids, f))
            elif f.get("fixed") and not hit[1].get("fixed"):
                hit[1]["fixed"] = f["fixed"]
        merged.extend(b[1] for b in buckets)
    findings = sorted(merged, key=lambda x: (x["ecosystem"], x["package"], x["version"], x["id"]))
    info = sorted(info, key=lambda x: (x["ecosystem"], x["package"], x["version"], x["id"]))

    try:
        pa_version = "pip-audit " + importlib_metadata.version("pip-audit")
    except importlib_metadata.PackageNotFoundError:
        pa_version = ""

    return {
        "schema": SCHEMA,
        "generated_at": _now(),
        "osv_queried_at": queried_at,
        "tools": {"python": sys.version.split()[0], "pip-audit": pa_version, "osv_api": OSV_BATCH},
        "inputs": sorted(inputs, key=lambda x: (x["ecosystem"], x["path"])),
        "ecosystems": ecosystem,
        "osv_queries": len(osv_queries),
        "findings": findings,
        "informational": info,
        "unknown": unknown,
        "summary": {"known_vulnerabilities": len(findings), "informational_advisories": len(info),
                    "unknown_or_blocked": len(unknown)},
        "note": "独立复扫；CI 绿不等于零漏洞，UNKNOWN 不当作零漏洞，零已知不等于绝对安全。",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="supply_chain_scan",
                                 description="独立依赖供应链复扫（各生态锁文件 + OSV/pip-audit）")
    ap.add_argument("--out", default="", help="报告 JSON 输出路径（缺省只打印摘要）")
    ap.add_argument("--json", action="store_true", help="stdout 输出机器可读摘要")
    ap.add_argument("--root", default="", help="仓库根（缺省=本仓）")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    doc = scan(root)
    text = json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = root / out
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write.write_text(out, text)
    if args.json:
        print(json.dumps({"schema": SCHEMA, "summary": doc["summary"],
                          "findings": len(doc["findings"]), "unknown": len(doc["unknown"]),
                          "osv_queried_at": doc["osv_queried_at"]}, ensure_ascii=False))
    else:
        s = doc["summary"]
        print(
            f"supply-chain scan: known={s['known_vulnerabilities']} "
            f"unknown={s['unknown_or_blocked']} osv_queries={doc['osv_queries']}"
        )
        for f in doc["findings"][:20]:
            print("  VULN {} {}@{} {}".format(f["ecosystem"], f["package"], f["version"], f["id"]))
        for u in doc["unknown"][:10]:
            print("  UNKNOWN {} {}: {}".format(u["ecosystem"], u["path"], u["reason"][:100]))
    return 1 if doc["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
