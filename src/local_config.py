"""Local env/TLS helpers for System-1-Console (copied from agentredteam.config)."""
from __future__ import annotations

import os
import shlex
import ssl
from pathlib import Path


def make_ssl_context(*ca_env_vars: str) -> ssl.SSLContext:
    """Verified TLS context that works on macOS framework Python, whose default
    CA file is often unset (CERTIFICATE_VERIFY_FAILED). Resolution order: the given
    env vars (e.g. JEV_CA_BUNDLE), SSL_CERT_FILE, /etc/ssl/cert.pem, certifi.
    Verification is never disabled."""
    candidates = [os.environ.get(v, "") for v in ca_env_vars]
    candidates += [os.environ.get("SSL_CERT_FILE", ""), "/etc/ssl/cert.pem"]
    try:
        import certifi
        candidates.append(certifi.where())
    except ImportError:
        pass
    for cand in candidates:
        if cand and Path(cand).is_file():
            return ssl.create_default_context(cafile=cand)
    return ssl.create_default_context()


def load_dotenv(path: str | Path = ".env", *, override: bool = False) -> list[str]:
    """Load KEY=VALUE lines from a .env file into os.environ (stdlib only).

    Real environment variables win unless override=True. Missing file is a no-op.
    Returns the keys actually set. Values are never logged.
    """
    env_path = Path(path)
    if not env_path.is_file():
        return []
    loaded: list[str] = []
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or not (key[0].isalpha() or key[0] == "_") or not all(c.isalnum() or c == "_" for c in key):
            continue
        value = value.strip()
        if value and value[0] in "\"'":
            try:
                value = shlex.split(value)[0] if shlex.split(value) else ""
            except ValueError:
                value = value.strip("\"'")
        if override or key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded
