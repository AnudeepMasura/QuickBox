"""Deterministic language understanding: rules, no LLM, no network.

Runs before any LLM call (K8: the cheap, predictable fast path) and is the only
thing that ever sees an address or a pincode (K1, R-24).
"""
