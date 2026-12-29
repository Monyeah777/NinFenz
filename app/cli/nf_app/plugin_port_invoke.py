"""Resolve the contract a port router actually chose for a plugin provider.

This is an execution gate only: it never chooses providers itself and refuses
plans where the manifest provider was not selected or where multiple different
contracts were chosen for the same plugin.
"""
from __future__ import annotations

from typing import Any, Iterable

from .plugin_port_provider import contract_gate, provider_descriptor

ROUTE_SCHEMA = "nf-port-route-plan/1"


def selected_plugin_contract(route_plan: Any, manifest: Any, *, granted_permissions: Iterable[str] | None = None) -> dict:
    """Return the unique contract chosen for this manifest provider, or a refusal."""
    if not isinstance(route_plan, dict) or route_plan.get("schema") != ROUTE_SCHEMA:
        return {"ok": False, "code": "invalid_route_plan", "message": "route plan must be nf-port-route-plan/1"}
    provider = provider_descriptor(manifest, granted_permissions=granted_permissions)
    if provider is None:
        return {"ok": False, "code": "plugin_has_no_ports", "message": "plugin bundle declares no ports"}
    if route_plan.get("routable") is not True:
        return {"ok": False, "code": "route_not_routable", "message": "route plan is not routable"}
    contracts: list[str] = []
    for req in route_plan.get("requirements") or []:
        if not isinstance(req, dict):
            continue
        chosen = req.get("chosen")
        if not isinstance(chosen, dict):
            continue
        if chosen.get("provider_id") != provider["id"] or chosen.get("kind") != "plugin":
            continue
        contract = chosen.get("matched_contract") or req.get("contract")
        if isinstance(contract, str) and contract:
            contracts.append(contract)
    if not contracts:
        return {"ok": False, "code": "provider_not_chosen", "message": "%s was not chosen by the route plan" % provider["id"]}
    unique = sorted(set(contracts))
    if len(unique) > 1:
        return {"ok": False, "code": "ambiguous_chosen_contract", "message": "multiple chosen contracts for %s: %s" % (provider["id"], ", ".join(unique))}
    gate = contract_gate(manifest, unique[0])
    if not gate.get("ok"):
        return gate
    return {"ok": True, "contract": unique[0], "provider": provider}
