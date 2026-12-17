#!/usr/bin/env python
"""V6-53 外部 CCOS runner 的本地 stub（stdlib only，不联网、不执行包内任何内容）。

模拟"另一机/外部 CCOS"：只读一个 nf-offline-task-package/1 zip（先复核 manifest/files sha256），
读取 task/context/profile，产出外部结果 nf-task-result/1（status=completed、human_confirm=null），
写到 --out 文件（或 - 为 stdout）。这不是真实 CCOS 协议/远程机器；仅用于离线往返 e2e 证明。

用法：
  python stub_ccos.py --package package.zip --out result.json [--output-json '{"text":"..."}']
       [--output-file output.json] [--provider external-ccos-stub] [--model stub-model-1]
       [--usage '{"input_tokens":120,"output_tokens":40,"total_tokens":160}']
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path


def canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def dg(o) -> str:
    return hashlib.sha256(canon(o)).hexdigest()


def fail(msg: str, code: int = 2):
    sys.stderr.write("stub_ccos: " + msg + "\n")
    raise SystemExit(code)


def load_package(path: Path) -> dict:
    with zipfile.ZipFile(path, "r") as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            fail("package zip has duplicate entries")
        infos = {i.filename: i for i in z.infolist()}
        for n in names:
            if n.startswith("/") or ".." in n.replace("\\", "/").split("/"):
                fail("unsafe zip entry: " + n)
        if "manifest.json" not in infos:
            fail("manifest.json missing")
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        body = {k: v for k, v in manifest.items() if k not in ("package_digest", "package_id")}
        recomputed = dg(body)
        if recomputed != manifest.get("package_digest"):
            fail("package_digest mismatch")
        if manifest.get("package_id") != "otp_" + recomputed[:16]:
            fail("package_id mismatch")
        listed = {f["path"]: f for f in manifest.get("files", [])}
        if set(listed) != set(n for n in names if n != "manifest.json"):
            fail("zip entries != manifest.files")
        for p, f in listed.items():
            data = z.read(p)
            if len(data) != f["bytes"] or hashlib.sha256(data).hexdigest() != f["digest"]:
                fail("payload digest mismatch: " + p)
        task = json.loads(z.read("payload/task.json").decode("utf-8"))
        context = json.loads(z.read("payload/context.json").decode("utf-8"))
        profile = json.loads(z.read("payload/profile.json").decode("utf-8"))
        ctx_txt = z.read("payload/context.txt").decode("utf-8")
        if ctx_txt != context.get("context_text"):
            fail("context.txt != context.context_text")
        if task.get("task_digest") != manifest["task"]["digest"] or context.get("context_digest") != manifest["context"]["digest"]:
            fail("manifest/task/context digest binding mismatch")
        inputs = {f.get("ref", f["name"]): z.read(f["path"]) for f in manifest.get("inputs", [])}
        return {"manifest": manifest, "task": task, "context": context, "profile": profile, "inputs": inputs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="V6-53 离线任务包外部 runner 本地 stub（nf-task-result/1 产出）")
    ap.add_argument("--package", required=True, help="nf-offline-task-package/1 zip 路径")
    ap.add_argument("--out", required=True, help="写出 nf-task-result/1 JSON 路径（- 为 stdout）")
    ap.add_argument("--output-json", default="", help="显式输出对象 JSON 字符串（覆盖默认 fixture 输出）")
    ap.add_argument("--output-file", default="", help="从文件读输出对象 JSON（覆盖默认 fixture 输出）")
    ap.add_argument("--provider", default="external-ccos-stub", help="外部 provider 名（仅 provenance）")
    ap.add_argument("--model", default="stub-model-1", help="外部 model 名（仅 provenance）")
    ap.add_argument("--usage", default="", help="usage JSON 对象字符串")
    args = ap.parse_args(argv)
    pkg = load_package(Path(args.package))
    manifest, task, context = pkg["manifest"], pkg["task"], pkg["context"]
    if args.output_json:
        output = json.loads(args.output_json)
    elif args.output_file:
        output = json.loads(Path(args.output_file).read_text(encoding="utf-8"))
    else:
        # 默认按 V6-51 fixture 任务（output_schema:{text:string 8..200}; constraint must_cite [inputs/brief.md]; acceptance contains "验收通过"）生成。
        output = {"text": "离线外部 stub 验收通过 [inputs/brief.md] ctx=" + context["context_digest"][:8]}
    if not isinstance(output, dict):
        fail("output must be a JSON object")
    usage = json.loads(args.usage) if args.usage else {"input_tokens": 120, "output_tokens": 40, "total_tokens": 160}
    body = {
        "schema": "nf-task-result/1",
        "package_id": manifest["package_id"],
        "package_digest": manifest["package_digest"],
        "task_id": task["id"],
        "task_digest": task["task_digest"],
        "context_id": context["id"],
        "context_digest": context["context_digest"],
        "output": output,
        "output_digest": dg(output),
        "provider": args.provider,
        "model": args.model,
        "usage": usage,
        "execution": {"source": "external-stub", "external": True},
        "status": "completed",
        "human_confirm": None,
    }
    result_digest = dg({k: v for k, v in body.items() if k not in ("id", "result_digest", "status", "human_confirm")})
    body["id"] = "otr_" + result_digest[:16]
    body["result_digest"] = result_digest
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if args.out == "-":
        sys.stdout.write(text + "\n")
    else:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    sys.stderr.write("stub_ccos: package=%s result=%s status=completed (machine result, human_confirm=null)\n" % (manifest["package_id"], body["id"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
