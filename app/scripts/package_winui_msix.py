#!/usr/bin/env python3
"""把 WinUI 构建输出打成未签名 MSIX；不做签名/公证。"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

MANIFEST = r"""<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap rescap">
  <Identity Name="NinFenz.NFStudio" Publisher="CN=NinFenz" Version="{version}" ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>NF Studio</DisplayName>
    <PublisherDisplayName>NinFenz</PublisherDisplayName>
    <Logo>Assets\StoreLogo.png</Logo>
  </Properties>
  <Resources><Resource Language="zh-CN" /><Resource Language="en-US" /></Resources>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.22621.0" />
    {dependency}
  </Dependencies>
  <Applications>
    <Application Id="NFStudio" Executable="NFStudio.App.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="NF Studio" Description="NF Studio native desktop" BackgroundColor="transparent"
        Square150x150Logo="Assets\Square150x150Logo.png" Square44x44Logo="Assets\Square44x44Logo.png" />
    </Application>
  </Applications>
  <Capabilities><rescap:Capability Name="runFullTrust" /></Capabilities>
</Package>
"""

def runtime_dependency(source: Path, framework: str = "") -> str:
    """Take the runtime identity from the exact SDK framework MSIX used by the build."""
    if framework:
        archive = Path(framework)
    else:
        deps = json.loads((source / "NFStudio.App.deps.json").read_text(encoding="utf-8"))
        versions = [key.split("/", 1)[1] for key in deps["libraries"] if key.startswith("Microsoft.WindowsAppSDK/")]
        if len(versions) != 1:
            raise ValueError("Expected one Windows App SDK version in NFStudio.App.deps.json")
        cache = Path(os.environ.get("NUGET_PACKAGES", str(Path.home() / ".nuget" / "packages")))
        candidates = [path for path in
                      (cache / "microsoft.windowsappsdk" / versions[0] / "tools" / "MSIX" / "win10-x64")
                      .glob("Microsoft.WindowsAppRuntime.*.msix")
                      if re.fullmatch(r"Microsoft\.WindowsAppRuntime\.\d+\.\d+\.msix", path.name)]
        if len(candidates) != 1:
            raise ValueError("SDK framework MSIX unavailable. Supply --runtime-framework from the same SDK.")
        archive = candidates[0]
    with zipfile.ZipFile(archive) as package:
        manifest = ET.fromstring(package.read("AppxManifest.xml"))
    ns = {"m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10"}
    identity = manifest.find("m:Identity", ns)
    if identity is None or identity.get("ProcessorArchitecture") != "x64" or (
        manifest.findtext("m:Properties/m:Framework", namespaces=ns) != "true"
    ):
        raise ValueError("Expected an x64 Windows App Runtime framework")
    if not identity.get("Name", "").startswith("Microsoft.WindowsAppRuntime."):
        raise ValueError("Unexpected framework identity")
    return ET.tostring(ET.Element("PackageDependency", {
        key: identity.attrib[src] for key, src in
        (("Name", "Name"), ("Publisher", "Publisher"), ("MinVersion", "Version"))
    }), encoding="unicode")


def png(width: int, height: int, rgba: tuple[int, int, int, int]) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgba) * width for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-dir", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--version", default="0.4.0.0")
    parser.add_argument("--makeappx", default="")
    parser.add_argument("--core", default="")
    parser.add_argument("--runtime-framework", default="", help="Framework MSIX from the matching Windows App SDK")
    args = parser.parse_args()

    source = Path(args.app_dir).resolve()
    exe = source / "NFStudio.App.exe"
    if not exe.is_file():
        raise SystemExit(f"missing {exe}")
    dependency = runtime_dependency(source, args.runtime_framework)
    makeappx = Path(args.makeappx) if args.makeappx else None
    if not makeappx:
        for base in [Path(r"C:\Program Files (x86)\Windows Kits\10\bin")]:
            if base.is_dir():
                for candidate in sorted(base.glob("*/x64/makeappx.exe"), reverse=True):
                    makeappx = candidate
                    break
    if not makeappx or not makeappx.is_file():
        raise SystemExit("makeappx.exe not found; set --makeappx")

    out = Path(args.out).resolve()
    if out.exists():
        raise SystemExit(f"output already exists: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nf-msix-") as tmp:
        staging = Path(tmp) / "stage"
        shutil.copytree(source, staging, ignore=shutil.ignore_patterns("sample.md", "crash.txt"))
        if args.core:
            core = Path(args.core).resolve()
            if not core.is_file():
                raise SystemExit(f"missing core dll: {core}")
            shutil.copy2(core, staging / "nf_app_core.dll")
        assets = staging / "Assets"
        assets.mkdir(exist_ok=True)
        (assets / "StoreLogo.png").write_bytes(png(50, 50, (17, 24, 32, 255)))
        (assets / "Square150x150Logo.png").write_bytes(png(150, 150, (17, 24, 32, 255)))
        (assets / "Square44x44Logo.png").write_bytes(png(44, 44, (17, 24, 32, 255)))
        (staging / "AppxManifest.xml").write_text(MANIFEST.format(version=args.version, dependency=dependency), encoding="utf-8")
        result = subprocess.run([str(makeappx), "pack", "/d", str(staging), "/p", str(out)], text=True, capture_output=True)
        print(result.stdout.strip())
        print(result.stderr.strip(), file=__import__("sys").stderr)
        if result.returncode != 0:
            return result.returncode
    print(f"wrote {out} ({out.stat().st_size} bytes, unsigned)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
