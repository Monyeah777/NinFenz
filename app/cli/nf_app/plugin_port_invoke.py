"""Resolve the contract a port router actually chose for a plugin provider.

This is an execution gate only: it never chooses providers itself and refuses
plans where the manifest provider was not selected or where multiple different
contracts were chosen for the same plugin.
"""
from __future__ import annotations

from typing import Any, Iterable

from .plugin_port_provider import contract_gate, provider_descriptor

ROUTE_SCHEMA = "nf-port-route-plan/1"
ORDER_SCHEMA = "nf-order-route-plan/1"
TEMPLATE_SCHEMA = "nf-template-route-plan/1"
BATCH_SCHEMA = "nf-order-batch-route-plan/1"


def _chosen_contracts(route_plan: dict, provider_id: str) -> list[str]:
    found: list[str] = []
    for req in route_plan.get("requirements") or []:
        if not isinstance(req, dict):
            continue
        chosen = req.get("chosen")
        if not isinstance(chosen, dict):
            continue
        if chosen.get("provider_id") != provider_id or chosen.get("kind") != "plugin":
            continue
        contract = chosen.get("matched_contract") or req.get("contract")
        if isinstance(contract, str) and contract:
            found.append(contract)
    return found


def _chosen_from_slot_plan(raw: Any, provider_id: str) -> list[str]:
    found: list[str] = []
    if not isinstance(raw, dict):
        return found
    for item in raw.get("plans") or []:
        if not isinstance(item, dict):
            continue
        inner = item.get("plan") if isinstance(item.get("plan"), dict) else {}
        steps = inner.get("steps") or []
        if any(isinstance(step, dict) and step.get("provider_id") == provider_id and step.get("kind") == "plugin" for step in steps):
            contract = item.get("contract")
            if isinstance(contract, str) and contract:
                found.append(contract)
    return found


def _chosen_from_slot_document(doc: dict, provider_id: str) -> list[str]:
    found = _chosen_from_slot_plan(doc, provider_id)
    if doc.get("schema") == BATCH_SCHEMA:
        for row in doc.get("rows") or []:
            if isinstance(row, dict) and isinstance(row.get("route_plan"), dict):
                found.extend(_chosen_from_slot_plan(row["route_plan"], provider_id))
    return found


def selected_plugin_contract(route_plan: Any, manifest: Any, *, granted_permissions: Iterable[str] | None = None) -> dict:
    """Return the unique contract chosen for this manifest provider, or a refusal."""
    if not isinstance(route_plan, dict) or route_plan.get("schema") not in (ROUTE_SCHEMA, ORDER_SCHEMA, TEMPLATE_SCHEMA, BATCH_SCHEMA):
        return {"ok": False, "code": "invalid_route_plan", "message": "route plan must be nf-port-route-plan/1, nf-order-route-plan/1, nf-template-route-plan/1 or nf-order-batch-route-plan/1"}
    provider = provider_descriptor(manifest, granted_permissions=granted_permissions)
    if provider is None:
        return {"ok": False, "code": "plugin_has_no_ports", "message": "plugin bundle declares no ports"}
    if route_plan.get("routable") is not True:
        return {"ok": False, "code": "route_not_routable", "message": "route plan is not routable"}
    if route_plan.get("schema") == ROUTE_SCHEMA:
        contracts = _chosen_contracts(route_plan, provider["id"])
    else:
        contracts = _chosen_from_slot_document(route_plan, provider["id"])
    if not contracts:
        return {"ok": False, "code": "provider_not_chosen", "message": "%s was not chosen by the route plan" % provider["id"]}
    unique = sorted(set(contracts))
    if len(unique) > 1:
        return {"ok": False, "code": "ambiguous_chosen_contract", "message": "multiple chosen contracts for %s: %s" % (provider["id"], ", ".join(unique))}
    gate = contract_gate(manifest, unique[0])
    if not gate.get("ok"):
        return gate
    return {"ok": True, "contract": unique[0], "provider": provider}
