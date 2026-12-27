"""MSIX identities come from the build's framework package, including its version."""
from pathlib import Path
import importlib.util
import json
import zipfile
import xml.etree.ElementTree as ET

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "package_winui_msix.py"
spec = importlib.util.spec_from_file_location("package_winui_msix", SCRIPT)
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)


def test_selects_framework_not_main_ddlm_or_singleton(tmp_path, monkeypatch):
    monkeypatch.setenv("NUGET_PACKAGES", str(tmp_path / "cache"))
    source = tmp_path / "app"
    source.mkdir()
    (source / "NFStudio.App.deps.json").write_text(json.dumps({
        "libraries": {"Microsoft.WindowsAppSDK/1.7.test": {}}
    }), encoding="utf-8")
    packages = tmp_path / "cache/microsoft.windowsappsdk/1.7.test/tools/MSIX/win10-x64"
    packages.mkdir(parents=True)
    identity = ('<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">'
                '<Identity Name="Microsoft.WindowsAppRuntime.1.7" Version="7000.522.1444.0" '
                'Publisher="CN=Example" ProcessorArchitecture="x64" />'
                '<Properties><Framework>true</Framework></Properties></Package>')
    for name in ("Microsoft.WindowsAppRuntime.1.7.msix", "Microsoft.WindowsAppRuntime.Main.1.7.msix",
                 "Microsoft.WindowsAppRuntime.DDLM.1.7.msix", "Microsoft.WindowsAppRuntime.Singleton.1.7.msix"):
        with zipfile.ZipFile(packages / name, "w") as archive:
            archive.writestr("AppxManifest.xml", identity)
    dependency = ET.fromstring(packaging.runtime_dependency(source))
    assert dependency.attrib == {
        "Name": "Microsoft.WindowsAppRuntime.1.7", "Publisher": "CN=Example", "MinVersion": "7000.522.1444.0"
    }
    invalid = tmp_path / "arm.msix"
    with zipfile.ZipFile(invalid, "w") as archive:
        archive.writestr("AppxManifest.xml", identity.replace('Architecture="x64"', 'Architecture="arm64"'))
    with pytest.raises(ValueError, match="x64"):
        packaging.runtime_dependency(source, str(invalid))


def test_framework_is_declared_in_rendered_manifest():
    text = packaging.MANIFEST.format(version="0.1.0.0", dependency='<PackageDependency Name="Example" />')
    root = ET.fromstring(text)
    ns = {"m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10"}
    assert root.find("m:Dependencies/m:PackageDependency", ns).get("Name") == "Example"
    assert {item.get("Language") for item in root.findall("m:Resources/m:Resource", ns)} == {"zh-CN", "en-US"}
