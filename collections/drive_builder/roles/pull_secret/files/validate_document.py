#!/usr/bin/env python3
"""Validate an auth document. Messages name the problem, never the secret."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def entry_ok(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    auth = entry.get("auth")
    if isinstance(auth, str) and auth.strip():
        return True
    user = entry.get("username")
    secret = entry.get("password")
    if not isinstance(secret, str) or not secret.strip():
        secret = entry.get("token")
    return (
        isinstance(user, str)
        and bool(user.strip())
        and isinstance(secret, str)
        and bool(secret.strip())
    )


def main() -> int:
    path = Path(sys.argv[1])
    required = [item for item in sys.argv[2].split(",") if item]
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        print("The document could not be read.")
        return 1
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        print("The file is not valid JSON.")
        return 1
    if not isinstance(document, dict) or not isinstance(document.get("auths"), dict):
        print("The document has no auths object.")
        return 1
    auths = document["auths"]
    missing = [name for name in required if name not in auths]
    if missing:
        print("Absent registries: " + ", ".join(missing))
        return 1
    bad = [name for name, entry in auths.items() if not entry_ok(entry)]
    if bad:
        print("These registries have no auth value: " + ", ".join(bad))
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
