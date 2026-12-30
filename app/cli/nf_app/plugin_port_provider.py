"""Project a plugin-bundle manifest into the same nf-port-provider/1 descriptor as core ops/assets/modules.

This module only projects declared ports and conservative effect/permission facts. It never grants a permission and never invents ports for a legacy capabilities-only plugin.
"""
from __future__ import annotations

from typing import Any, Iterable
import json

from .canonical import digest
from .plugin_lifecycle import validate_manifest


def _side_effect(permissions: list[str]) -> str:
    network = any(p.startswith("network.") for p in permissions)
    write = any(p.endswith(".write") or p in {"workspace.write", "clipboard.write"} for p in permissions)
    if network and write:
        return "mixed"
    if network:
        return "external"
    if write:
        return "local_write"
    return "read"


def provider_descriptor(manifest: Any, *, installed: bool = True, granted_permissions: Iterable[str] | None = None) -> dict | None:
    """Return nf-port-provider/1 for a ports-declaring bundle; None for a legacy unported bundle.

    availability is unavailable when not installed or when any declared permission is
    not in granted_permissions (when that argument is supplied). Missing permissions
    are mirrored in adapter.missing_permissions for explanation; they are not dropped.
    """
    issues = validate_manifest(manifest)
    if issues:
        raise ValueError("invalid plugin bundle manifest: " + issues[0]["code"])
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be object")
    ports = manifest.get("ports")
    if not ports:
        return None
    permissions = list(manifest.get("permissions", []))
    missing = sorted(set(permissions) - set(granted_permissions)) if granted_permissions is not None else []
    available = bool(installed) and not missing
    adapter = {"kind": "plugin_bundle", "plugin_id": manifest["id"], "version": manifest["version"], "permissions": permissions}
    if manifest.get("entry") is not None:
        adapter["entry"] = manifest["entry"]
    if granted_permissions is not None:
        adapter["missing_permissions"] = missing
    return {
        "schema": "nf-port-provider/1",
        "id": f"plugin:{manifest['id']}@{manifest['version']}",
        "kind": "plugin",
        "version": manifest["version"],
        "digest": digest(manifest),
        "description": manifest["name"],
        "provides": ports["provides"],
        "requires": ports["requires"],
        "availability": "available" if available else "unavailable",
        "side_effect": _side_effect(permissions),
        "consent_required": _side_effect(permissions) != "read",
        "adapter": adapter,
    }


def contract_gate(manifest: Any, contract: str) -> dict:
    """Preflight a plugin invocation against its declared ports.

    The target contract must be explicitly listed in the bundle's ports.provides;
    absence is a hard refusal, never an inferred match. This does not grant any
    permission and does not execute plugin code.
    """
    if not isinstance(contract, str) or not contract.strip():
        return {"ok": False, "code": "invalid_contract", "message": "contract must be a non-empty contract id"}
    provider = provider_descriptor(manifest)
    if provider is None:
        return {"ok": False, "code": "plugin_has_no_ports", "message": "plugin bundle declares no ports"}
    provided = [p.get("contract") for p in provider["provides"] if isinstance(p, dict)]
    if contract not in provided:
        return {"ok": False, "code": "port_contract_not_provided",
                "message": "%s does not provide %s" % (provider["id"], contract)}
    return {"ok": True, "provider": provider, "contract": contract}


def installed_providers(data_root: Any, *, bundles: Any = None, granted_permissions: Iterable[str] | None = None) -> dict:
    """Materialize nf-port-provider/1 descriptors for installed plugin bundles that declare ports.

    Read-only: never installs, enables or grants anything. A plugin that is not in the
    enabled state is projected with availability=unavailable; a bundle with no ports is
    reported in unported and never receives invented ports. Invalid or unreadable
    manifests are reported in invalid without aborting the rest of the listing.
    """
    from . import plugin_lifecycle as pl
    bundles_root = pl.resolve_bundles(bundles)
    listing = pl.list_plugins(data_root, bundles=bundles)
    providers: list[dict] = []
    unported: list[str] = []
    invalid: list[dict] = []
    for entry in listing.get("plugins", []):
        pid = entry.get("id")
        version = entry.get("active_version")
        if not isinstance(pid, str) or not isinstance(version, str) or not version:
            continue
        path = pl.bundle_file(bundles_root, pid, version)
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            invalid.append({"id": pid, "reason": str(exc)[:200]})
            continue
        try:
            provider = provider_descriptor(manifest, installed=(entry.get("status") == "enabled"),
                                           granted_permissions=granted_permissions)
        except ValueError as exc:
            invalid.append({"id": pid, "reason": str(exc)[:200]})
            continue
        if provider is None:
            unported.append(pid)
        else:
            providers.append(provider)
    providers.sort(key=lambda p: p["id"])
    return {"schema": "nf-plugin-provider-list/1", "providers": providers,
            "unported": sorted(unported), "invalid": invalid}
