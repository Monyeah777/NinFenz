"""`nf label`：标注 IR 的派发（声明层 + sidecar + PNG 载体；载体写入走 embed）。"""
from __future__ import annotations

import os
import sys



def run(args, root: str, machine_fail, rel_out, rel_display, rel_display_keys) -> int:
    global ROOT, _machine_fail, _rel_out, _rel_display, _rel_display_keys
    ROOT = root
    _machine_fail = machine_fail
    _rel_out = rel_out
    _rel_display = rel_display
    _rel_display_keys = rel_display_keys
    return _dispatch(args)
def _label_embed(args):
    """nf label embed：IR → 载体（PNG iTXt / JPEG APP15；不改输入，像素面摘要前后一致）。"""
    import json as _json

    from core import json_doc, label_carrier
    obj = str(getattr(args, "label_object", "") or "")
    if not obj or not getattr(args, "ir", ""):
        return _machine_fail(args, "缺 --object / --ir（修复指引：nf label embed --object <图.png> "
                                   "--ir <IR.json>；IR 用 nf label ir 生成）", 2)
    src = obj if os.path.isabs(obj) else _rel_out(obj)
    out = _rel_out(args.out) if args.out else src + ".labeled.png"
    try:
        ir = json_doc.load(_rel_out(args.ir), dict, what=args.ir)
        if getattr(args, "mode", "text") == "watermark":
            from core import atomic_write, label_watermark
            with open(src, "rb") as fh:
                raw = fh.read()
            payload = label_watermark._frame_for_ir(ir)
            wm_out, winfo = label_watermark.embed(raw, payload)
            atomic_write.write_bytes(out, wm_out)
            back = label_watermark.extract(wm_out)
            info = {"src": src, "out": out, "format": "png", "carrier": "png-lsb-watermark",
                    "keyword": "NFWM1", "replaced": False, **winfo,
                    "readback_ok": bool(back["ok"]),
                    "readback_confidence": back["confidence"],
                    "pixel_digest": label_carrier.pixel_digest(wm_out)}
            if not back["ok"]:
                return _machine_fail(args, "水印写完后读不回来（内部不一致，已中止）", 1)
        else:
            info = label_carrier.embed_file(src, ir, out)
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 2)
    if args.json:
        print(_json.dumps({"kind": "label-embed", "ok": True, **_rel_display_keys(info)},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf label embed（{_rel_display(src)} → {_rel_display(out)}）==")
        fmt = info.get("format", "?")
        carrier = info.get("carrier") or fmt
        print(f"  载体：{carrier} · keyword={info['keyword']} · 已替换={info['replaced']}")
        if carrier == "png-lsb-watermark":
            print(f"  冗余：{info['redundancy']} 块 × {info['bits_per_tile']} bit")
            print(f"  回读自检：ok={info['readback_ok']} · 置信度 {info['readback_confidence']}")
            print("  只承诺：删掉文本块仍可读回摘要帧、扛裁剪与重存；"
                  "不承诺抗 JPEG/缩放/截屏")
        else:
            print(f"  像素面：{info['pixel_digest'][:16]}（写入前后一致）")
            print("  只承诺：能读回、不改像素、块 CRC 合法；抗转码/水印不在本件")
    return 0


def _label_extract(args):
    """nf label extract：PNG iTXt → IR（判定词表与 sidecar 对齐）。"""
    import json as _json

    from core import label_carrier
    obj = str(getattr(args, "label_object", "") or "")
    src = obj if os.path.isabs(obj) else _rel_out(obj)
    try:
        with open(src, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        return _machine_fail(args, f"读不到对象：{exc}", 2)
    res = label_carrier.read(raw)
    res["object"] = _rel_display(src)
    if (not res.get("ok")) and getattr(args, "mode", "auto") != "text":
        from core import label_watermark
        wm_res = label_watermark.extract(raw)
        if wm_res["ok"]:
            res = {"ok": True, "verdict": "ok", "label": None, "object": _rel_display(src),
                   "source": "watermark",
                   "watermark_payload": wm_res["payload"].decode("utf-8", "replace"),
                   "confidence": wm_res["confidence"], "issues": [],
                   "warnings": ["水印层只带 IR 的摘要帧（版本/标准/对象摘要前缀/条目名），"
                                "不是整份 IR；整份 IR 用文本载体或 sidecar"]}
        else:
            res["watermark"] = {"ok": False, "issues": wm_res["issues"]}
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf label extract（{_rel_display(src)}）==")
        origin = res.get("source") or res.get("carrier") or "text"
        print(f"  判定：{res['verdict']} · 来源：{origin}")
        for issue in res["issues"]:
            print(f"  [FAIL] {issue}", file=sys.stderr)
        if res["verdict"] == "ok" and res.get("source") == "watermark":
            print(f"  水印帧：{res['watermark_payload']}")
            print(f"  置信度：{res['confidence']}")
            for warn in res["warnings"]:
                print(f"  [WARN] {warn}", file=sys.stderr)
        elif res["verdict"] == "ok":
            label = res["label"] or {}
            print(f"  标注：{label.get('standard')} · 档位 {label.get('level')}")
    return 0 if res["verdict"] == "ok" else 1


def _dispatch(args):
    """nf label：标注 IR 的派发（声明层 + sidecar + PNG 载体；载体写入走 embed）。"""
    sub = getattr(args, "label_cmd", "") or ""
    if sub == "ir":
        return _label_ir(args)
    if sub == "validate":
        return _label_validate(args)
    if sub == "write":
        return _label_write(args)
    if sub == "read":
        return _label_read(args)
    if sub == "list":
        return _label_list(args)
    if sub == "embed":
        return _label_embed(args)
    if sub == "extract":
        return _label_extract(args)
    print("用法：nf label ir ｜ validate ｜ write --object/--ir ｜ read ｜ list"
          "（各自 --help 看逐条）", file=sys.stderr)
    return 2


def _label_write(args):
    """nf label write：IR → 对象旁 sidecar（绑定对象摘要；embedded 恒 false）。"""
    import json as _json

    from core import json_doc, label_sidecar
    obj = str(getattr(args, "label_object", "") or "")
    if not obj or not getattr(args, "ir", ""):
        return _machine_fail(args, "缺 --object / --ir（修复指引：nf label write --object <对象> "
                                   "--ir <IR.json>；IR 用 nf label ir 生成）", 2)
    src = obj if os.path.isabs(obj) else _rel_out(obj)
    try:
        ir = json_doc.load(_rel_out(args.ir), dict, what=args.ir)
        dest, info = label_sidecar.write(src, ir, out=_rel_out(args.out) if args.out else "")
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 2)
    if args.json:
        print(_json.dumps({"kind": "label-write", "ok": True, "sidecar": _rel_display(dest),
                           "object": _rel_display(src), "digest": info["digest"],
                           "embedded": info["embedded"]},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf label write（{_rel_display(src)}）==")
        print(f"  旁车：{_rel_display(dest)} · 绑定摘要 {info['digest'][:16]}")
        print("  embedded=false：sidecar 不是嵌入——这只声明「该带哪些标识」，不冒充已嵌入")
    return 0


def _label_read(args):
    """nf label read：读 sidecar 并与对象摘要对账。"""
    import json as _json

    from core import label_sidecar
    obj = str(getattr(args, "label_object", "") or "")
    src = obj if os.path.isabs(obj) else _rel_out(obj)
    path = _rel_out(args.sidecar) if getattr(args, "sidecar", "") else ""
    res = label_sidecar.read(src, path=path)
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf label read（{_rel_display(src)}）==")
        print(f"  判定：{res['verdict']} · embedded={res['embedded']}")
        for issue in res["issues"]:
            print(f"  [FAIL] {issue}", file=sys.stderr)
        if res["verdict"] == "ok":
            label = res["label"] or {}
            print(f"  标注：{label.get('standard')} · 档位 {label.get('level')} · "
                  f"显式 {len(label.get('explicit') or [])} / "
                  f"隐式 {len(label.get('implicit') or [])}")
    return 0 if res["verdict"] == "ok" else 1


def _label_list(args):
    """nf label list：清点仓内旁车（只读）。"""
    import json as _json

    from core import label_sidecar
    root = _rel_out(args.root) if getattr(args, "root", "") else str(ROOT)
    rows = label_sidecar.discover(root)
    if args.json:
        print(_json.dumps({"kind": "label-list", "count": len(rows),
                           "rows": [{"sidecar": s, "object": o, "embedded": e}
                                    for s, o, e in rows]},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf label list（{len(rows)} 份旁车）==")
        for sidecar, obj, embedded in rows:
            print(f"  {obj}  ←  {sidecar}  embedded={embedded}")
        if not rows:
            print("  （仓内暂无旁车：标注声明还没落到旁车文件）")
    return 0


def _label_ir(args):
    """nf label ir：组装 nf-label/1 IR（纯数据；给了 --out 才落盘，走 atomic_write）。"""
    import hashlib
    import json as _json

    from core import atomic_write, json_doc, label_ir
    obj = str(args.label_object)
    src = _rel_out(obj) if not os.path.isabs(obj) else obj
    if not os.path.isfile(src):
        return _machine_fail(args, f"对象不是文件：{src}（修复指引：先 ls 定位；目录请逐个列出）",
                             2)
    try:
        with open(src, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        items = (json_doc.load(_rel_out(args.items), list, what=args.items)
                 if getattr(args, "items", "") else [])
        doc = label_ir.build(_rel_display(src), digest, contract=args.contract,
                             level=args.level, items=items, producer=args.producer)
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 4)
    text = _json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    out = ""
    if getattr(args, "out", ""):
        out = _rel_out(args.out)
        parent = os.path.dirname(out)
        if parent:
            os.makedirs(parent, exist_ok=True)
        atomic_write.write_text(out, text)
    if args.json:
        print(text, end="")
    else:
        print(f"== nf label ir（{doc['object']['path']} · {doc['level']}）==")
        print(f"  显式 {len(doc['explicit'])} 项 · 隐式 {len(doc['implicit'])} 项 · "
              f"digest {digest[:16]}")
        if out:
            print(f"  已写入：{_rel_display(out)}")
        print("  注意：本件只声明「该有哪些标识」，不证明载体里写入了任何东西")
    return 0


def _label_validate(args):
    """nf label validate：校验 IR（形状 + 档位必需项 + 未证明提示）。"""
    import json as _json

    from core import json_doc, label_ir
    raw_path = str(args.label_ir)
    path = raw_path if os.path.isabs(raw_path) else _rel_out(raw_path)
    try:
        doc = json_doc.load(path, dict, what=str(args.label_ir))
        res = label_ir.validate(doc)
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 4)
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf label validate（{_rel_display(path)}）==")
        print(f"  判定：{res['verdict']} · 档位：{res['level']} · "
              f"已满足 {len(res['applied'])} 条 · 缺 {len(res['missing'])} 条")
        for i in res["issues"]:
            print(f"  [FAIL] {i}", file=sys.stderr)
        for w in res["warnings"]:
            print(f"  [WARN] {w}", file=sys.stderr)
        if res["verdict"] == "ok":
            print("  ✓ 声明形状与档位齐备（**不等于**载体里真的带标识）")
    return 0 if res["verdict"] == "ok" else 1
