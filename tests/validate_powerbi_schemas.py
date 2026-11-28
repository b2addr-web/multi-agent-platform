"""Explicit, optional verification against the public Microsoft JSON schemas."""

import argparse
import json
from pathlib import Path
from urllib.request import urlopen

from jsonschema import Draft7Validator  # type: ignore[import-untyped]
from referencing import Registry, Resource

from platform_core.bi_native import REPORT, SCHEMA


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--online", action="store_true")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)

    def schema(uri: str) -> Resource[dict[str, object]]:
        if not uri.startswith(SCHEMA):
            raise ValueError("Schema URI outside the Microsoft schema family")
        suffix, _, filename = uri.removeprefix(SCHEMA).rpartition("/")
        if filename not in {"schema.json", "schema-embedded.json"}:
            raise ValueError("Unknown schema document")
        parts = suffix.split("/")
        if any(
            p in {"", ".", ".."} or not all(c.isascii() and (c.isalnum() or c == ".") for c in p)
            for p in parts
        ):
            raise ValueError("Invalid schema URI")
        cache_name = "" if filename == "schema.json" else "_embedded"
        cache = args.cache / ("_".join(parts) + cache_name + ".json")
        if not cache.is_file():
            if not args.online:
                raise ValueError(f"Schema unavailable offline: {uri}")
            url = f"https://raw.githubusercontent.com/microsoft/json-schemas/main/fabric/{suffix}/{filename}"
            with urlopen(url, timeout=10) as response:  # noqa: S310
                payload = response.read(2_000_001)
            if len(payload) > 2_000_000:
                raise ValueError("Schema size limit")
            cache.write_bytes(payload)
        data = json.loads(cache.read_bytes())
        # Microsoft publishes the embedded variant with a dotted canonical ID.
        accepted_ids = {uri}
        if filename == "schema-embedded.json":
            accepted_ids.add(uri.removesuffix(filename) + "schema.embedded.json")
        if data.get("$id") not in accepted_ids:
            raise ValueError(f"Schema identity mismatch: {uri}")
        return Resource.from_contents(data)

    registry = Registry(retrieve=schema)  # type: ignore[call-arg]
    root = args.project
    checked = 0
    errors = 0
    inputs = [*root.glob("*.pbip"), *root.glob("*/*.pbir"), *root.glob("*/*.pbism")]
    inputs.extend((root / REPORT / "definition").rglob("*.json"))
    for path in sorted(inputs):
        document = json.loads(path.read_bytes())
        reference = document["$schema"]
        for error in Draft7Validator(schema(reference).contents, registry=registry).iter_errors(
            document
        ):
            print(f"{path.relative_to(root)} {error.json_path}: {error.message}")
            errors += 1
        checked += 1
    print(f"{checked} Microsoft schema validations, {errors} errors")
    return 0 if checked and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
