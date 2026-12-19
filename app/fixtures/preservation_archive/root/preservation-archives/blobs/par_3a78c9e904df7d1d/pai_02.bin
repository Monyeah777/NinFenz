# NF Protocol 1.0.0 (preserved fixture bytes)

Status: frozen protocol reference for the V7-51 preservation archive fixture.

## Envelope

- request: {"id": string, "op": string, "input": object}
- response: {"id": string, "ok": boolean, "result": object}

## Rule P-1

A response MUST echo the request id.

## Rule P-2

Unknown ops MUST return ok=false with a non-empty error code.
