"""Generate translations/en.json from strings.json and verify de.json has the same keys.

Custom integrations do not get ``[%key:...%]`` references resolved, so en.json must contain
literal strings. Run with ``--write`` to regenerate en.json.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any

BASE = Path(__file__).resolve().parent.parent / "custom_components" / "octopus_energy_de"
COMMON = {
    "common::config_flow::data::email": "Email",
    "common::config_flow::data::password": "Password",
    "common::config_flow::title::reauth": "Reauthenticate integration",
    "common::config_flow::error::invalid_auth": "Invalid authentication",
    "common::config_flow::error::cannot_connect": "Failed to connect",
    "common::config_flow::error::unknown": "Unexpected error",
    "common::config_flow::abort::already_configured_account": "Account is already configured",
    "common::config_flow::abort::reauth_successful": "Re-authentication was successful",
    "common::config_flow::abort::reconfigure_successful": "Re-configuration was successful",
}
REF = re.compile(r"\[%key:([^%]+)%\]")


def resolve(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: resolve(v) for k, v in node.items()}
    if isinstance(node, str):
        return REF.sub(lambda m: COMMON[m.group(1)], node)
    return node


def keys(node: Any, prefix: str = "") -> set[str]:
    if isinstance(node, dict):
        return set().union(*(keys(v, f"{prefix}.{k}") for k, v in node.items())) if node else set()
    return {prefix}


def placeholders(node: Any, prefix: str = "") -> dict[str, set[str]]:
    if isinstance(node, dict):
        out: dict[str, set[str]] = {}
        for k, v in node.items():
            out.update(placeholders(v, f"{prefix}.{k}"))
        return out
    return {prefix: set(re.findall(r"\{(\w+)\}", str(node)))}


def main() -> int:
    strings = json.loads((BASE / "strings.json").read_text())
    en = resolve(strings)
    en_path = BASE / "translations" / "en.json"
    if "--write" in sys.argv:
        en_path.write_text(json.dumps(en, indent=2, ensure_ascii=False) + "\n")
    ok = True
    if json.loads(en_path.read_text()) != en:
        print("en.json is out of date; run: python scripts/check_translations.py --write")
        ok = False
    for path in sorted((BASE / "translations").glob("*.json")):
        other = json.loads(path.read_text())
        missing, extra = keys(strings) - keys(other), keys(other) - keys(strings)
        if missing or extra:
            print(f"{path.name}: missing={sorted(missing)} extra={sorted(extra)}")
            ok = False
        ph_s, ph_o = placeholders(strings), placeholders(other)
        for key in ph_s.keys() & ph_o.keys():
            if ph_s[key] != ph_o[key]:
                print(f"{path.name}: placeholder mismatch at {key}: {ph_o[key]} != {ph_s[key]}")
                ok = False
    print("translations OK" if ok else "translations FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
