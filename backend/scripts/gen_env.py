"""Generate `.env` with strong random secrets (`make env`, spec §16.6).

Never overwrites an existing `.env` unless `--force` is given, so a teammate's
secrets are not lost; only secrets a later phase introduced are added to it, where they
are missing or empty (D336). Values are hex/base64 so they are safe inside URLs.
Standard library only (runs on the host).
"""

from __future__ import annotations

import base64
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / ".env"


# Secrets newer than the first `.env` files: added to an existing one when missing or empty.
ADDED_LATER = (
    "JUDGE0_AUTH_TOKEN",
    "JUDGE0_DB_PASSWORD",
    "JUDGE0_REDIS_PASSWORD",
    "REDIS_CACHE_PASSWORD",  # Phase 15: the cache Redis (D452)
)


def render() -> str:
    """Return `.env` content: non-secret values from `.env.example`, secrets generated."""
    generated = {
        "SECRET_KEY": base64.b64encode(secrets.token_bytes(64)).decode(),
        "CAPTCHA_HMAC_KEY": secrets.token_hex(32),
        "POSTGRES_PASSWORD": secrets.token_hex(24),
        "DEVSYNC_MIGRATOR_PASSWORD": secrets.token_hex(24),
        "DEVSYNC_APP_PASSWORD": secrets.token_hex(24),
        "DEVSYNC_WORKER_PASSWORD": secrets.token_hex(24),
        "DEVSYNC_READONLY_PASSWORD": secrets.token_hex(24),
        "REDIS_PASSWORD": secrets.token_hex(24),
        **{name: secrets.token_hex(24) for name in ADDED_LATER},
    }
    lines = []
    for raw in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        key = raw.split("=", 1)[0].strip()
        if key in generated and not raw.lstrip().startswith("#"):
            lines.append(f"{key}={generated[key]}")
        else:
            lines.append(raw)
    return "\n".join(lines) + "\n"


def add_missing(text: str) -> tuple[str, list[str]]:
    """`text` with a fresh value for each `ADDED_LATER` secret it lacks, and their names. Every
    other line, and any value already set, stays exactly as it is."""
    lines = text.splitlines()
    added = []
    for name in ADDED_LATER:
        at = [i for i, line in enumerate(lines) if line.split("=", 1)[0].strip() == name]
        if any(lines[i].partition("=")[2].strip() for i in at):
            continue
        value = f"{name}={secrets.token_hex(24)}"
        if at:
            lines[at[-1]] = value
        else:
            lines.append(value)
        added.append(name)
    return ("\n".join(lines) + "\n" if added else text), added


def main(argv: list[str]) -> int:
    """CLI entry point."""
    if TARGET.exists() and "--force" not in argv:
        text, added = add_missing(TARGET.read_text(encoding="utf-8"))
        if added:
            TARGET.write_text(text, encoding="utf-8")
            print(f".env already exists; added the missing {', '.join(added)}")
        else:
            print(".env already exists; keeping it (use `make env FORCE=1` to regenerate)")
        return 0
    TARGET.write_text(render(), encoding="utf-8")
    TARGET.chmod(0o600)
    print("wrote .env with fresh secrets (permissions 600; never commit it)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
