"""Atomically select previously published commit images; never execute dotenv contents."""

import os
import re
import sys
from pathlib import Path

revision = sys.argv[1]
ml = len(sys.argv) > 2 and sys.argv[2] == "true"
if not re.fullmatch(r"[a-f0-9]{40}", revision):
    raise SystemExit("Se requiere el SHA completo del commit publicado")
path = Path(".env.production")
original = path.read_text()
content = original
for kind in ("API", "WEB"):
    pattern = rf"^{kind}_IMAGE=(ghcr\.io/[a-z0-9_.\-/]+):[a-zA-Z0-9_.-]+$"
    suffix = "-ml" if ml and kind == "API" else ""
    content, count = re.subn(
        pattern,
        lambda m, kind=kind, suffix=suffix: f"{kind}_IMAGE={m[1]}:{revision}{suffix}",
        content,
        flags=re.M,
    )
    if count != 1:
        raise SystemExit(f"Configura una única imagen GHCR válida en {kind}_IMAGE")
for name, value in [(".env.previous", original), (".env.production.tmp", content)]:
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(name, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(value)
os.replace(".env.production.tmp", path)
print(f"Imágenes seleccionadas: {revision}{' (API con ML)' if ml else ''}")
