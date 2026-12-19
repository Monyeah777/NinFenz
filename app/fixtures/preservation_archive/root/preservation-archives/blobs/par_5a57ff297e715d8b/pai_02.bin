# NF Protocol 2.0.0 (preserved fixture bytes)

Status: frozen protocol reference for the V7-51 preservation archive fixture.
Version 2 adds a meta.schema marker and a mandatory error.fix hint.

## Envelope

- request: {"id": string, "op": string, "input": object, "meta": {"schema": "nf-protocol/2"}}
- response: {"id": string, "ok": boolean, "result": object, "error": {"code": string, "fix": string}}

## Rule P-1

A response MUST echo the request id and the request meta.schema value.

## Rule P-2

Unknown ops MUST return ok=false with a non-empty error code and fix hint.
