"""Explore the Octopus Energy Germany (Kraken) GraphQL introspection schema offline.

Note: the bundled snapshot only contains type/field *names and descriptions*
(no argument or return types). Use `desc` to read a field's documentation.

Usage:
  python scripts/schema_explorer.py desc <Type> <field>       # description of a field
  python scripts/schema_explorer.py type <TypeName>        # fields of a type
  python scripts/schema_explorer.py field <Query|Mutation> <name>  # args + return type
  python scripts/schema_explorer.py search <substring>    # find types/fields
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

SCHEMA = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "kraken_schema.json"


def _fmt(t: dict | None) -> str:
    if not t:
        return "?"  # snapshot only contains names/descriptions
    if t["kind"] == "NON_NULL":
        return _fmt(t["ofType"]) + "!"
    if t["kind"] == "LIST":
        return "[" + _fmt(t["ofType"]) + "]"
    return t["name"]


def main() -> None:
    schema = json.loads(SCHEMA.read_text())["data"]["__schema"]
    types = {t["name"]: t for t in schema["types"]}
    roots = {"Query": schema["queryType"]["name"], "Mutation": schema["mutationType"]["name"]}
    cmd, *args = sys.argv[1:]
    if cmd == "type":
        t = types[args[0]]
        print(f"{t['kind']} {t['name']}")
        for f in t.get("fields") or t.get("inputFields") or []:
            a = ", ".join(f"{x['name']}: {_fmt(x.get('type'))}" for x in f.get("args") or [])
            print(f"  {f['name']}({a}): {_fmt(f.get('type'))}")
        for e in t.get("enumValues") or []:
            print(f"  {e['name']}")
        for p in t.get("possibleTypes") or []:
            print(f"  | {p['name']}")
    elif cmd == "field":
        t = types[roots[args[0]]]
        for f in t["fields"]:
            if f["name"] == args[1]:
                print((f.get("description") or "").strip())
                for x in f.get("args") or []:
                    print(f"  {x['name']}: {_fmt(x.get('type'))}")
                print(f"  -> {_fmt(f.get('type'))}")
    elif cmd == "desc":
        for f in types[args[0]].get("fields") or []:
            if f["name"] == args[1]:
                print(f.get("description"))
    elif cmd == "search":
        needle = args[0].lower()
        for t in types.values():
            if needle in t["name"].lower():
                print("TYPE", t["name"])
            for f in t.get("fields") or []:
                if needle in f["name"].lower():
                    print(f"FIELD {t['name']}.{f['name']}: {_fmt(f.get('type'))}")


if __name__ == "__main__":
    main()
