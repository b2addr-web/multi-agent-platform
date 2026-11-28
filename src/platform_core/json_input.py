"""Reject ambiguous JSON before validation or dispatch."""

import json


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate_json_key")
    return values


def _invalid_constant(value: str) -> object:
    raise ValueError("invalid_json_constant")


def load_json(value: bytes | str) -> object:
    try:
        result: object = json.loads(
            value, object_pairs_hook=_unique, parse_constant=_invalid_constant
        )
    except RecursionError:
        raise ValueError("json_nesting_limit") from None
    return result
