"""Generate local secrets without printing or overwriting existing configuration."""

import os
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = root / ".env"
content = (root / ".env.example").read_text()
for _ in range(content.count("GENERATE_ME")):
    content = content.replace("GENERATE_ME", secrets.token_hex(24), 1)
try:
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    print(".env ya existe; se conserva sin cambios.")
else:
    with os.fdopen(descriptor, "w") as handle:
        handle.write(content)
    print("Configuración creada en .env (permisos 0600).")
