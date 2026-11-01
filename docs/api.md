# Recorrido de la API

La especificación ejecutable se encuentra en `/api/docs` y `/api/openapi.json`. Los ejemplos siguientes usan datos de demostración y el cliente HTTP de Python para mantener cookie y CSRF sin introducir contraseñas en argumentos shell.

```bash
uv run python scripts/local.py python
```

En el intérprete:

```python
import os
import httpx

client = httpx.Client(base_url="http://localhost:8091")
session = client.post(
    "/api/auth/login",
    json={
        "email": "supervisor@demo1.test",
        "password": os.environ["SUPPORTOPS_DEMO_PASSWORD"],
    },
)
session.raise_for_status()
client.headers["X-CSRF-Token"] = session.json()["csrf_token"]

exports = client.get("/api/exports").json()
failed = next(item for item in exports if item["status"] == "failed")
created = client.post(
    "/api/tickets",
    json={
        "subject": "Exportación fallida E-104",
        "body": "Necesito recuperar la exportación y comprobar el resultado.",
        "export_id": failed["id"],
    },
)
created.raise_for_status()
ticket_id = created.json()["id"]
```

Espera unos segundos y lee el caso:

```python
ticket = client.get(f"/api/tickets/{ticket_id}").json()
print(ticket["status"])
print(ticket["proposal"])
```

Cuando `status` sea `awaiting_approval`, revisa las fuentes y la acción. Para aprobar la propuesta observada:

```python
decision = client.post(
    f"/api/tickets/{ticket_id}/decision",
    json={
        "decision": "approve",
        "digest": ticket["proposal_digest"],
    },
)
decision.raise_for_status()
```

La decisión devuelve el estado aprobado y deja una tarea de reanudación. Consulta después el ticket y `/api/exports`; `resolved` junto con la exportación `completed` y el contador `executions=1` debe acompañarse de una descarga válida en `/api/exports/{id}/download` para acreditar el archivo generado. Reenviar la misma decisión no debe crear un nuevo efecto. Para rechazar usa `decision='reject'` antes de haber aprobado.

## Documentos

```python
result = client.post(
    "/api/knowledge",
    json={
        "title": "Manual de exportaciones",
        "source": "manual/propio/exportaciones",
        "content": "Una exportación E-104 fallida admite un reintento supervisado...",
    },
)
result.raise_for_status()

hits = client.post("/api/knowledge/search", json={"query": "Exportación E-104"}).json()
```

La fuente es un identificador, no una URL que el servidor vaya a descargar. Reutilizarla sustituye su contenido e índice de forma atómica dentro de tu organización.

PDF textual:

```python
from pathlib import Path

response = client.post(
    "/api/knowledge/pdf",
    params={"title": "Procedimiento PDF", "source": "manual/pdf"},
    content=Path("procedimiento.pdf").read_bytes(),
    headers={"Content-Type": "application/pdf"},
)
response.raise_for_status()
```

Se envía el PDF como cuerpo binario, no como multipart. Se aplican los límites de tamaño/páginas y la misma autorización de supervisor. Un PDF escaneado sin texto requiere OCR externo antes de ingerirse.

## Endpoints principales

| Método y ruta | Función |
| --- | --- |
| `GET /api/health/live` | Proceso disponible |
| `GET /api/health/ready` | Acceso a PostgreSQL y Redis |
| `POST /api/auth/login` | Crear sesión, cookie y token CSRF |
| `GET /api/auth/me` | Identidad y CSRF de la sesión |
| `POST /api/auth/logout` | Invalidar sesión |
| `GET/POST /api/tickets` | Listar/crear casos de la organización |
| `GET /api/tickets/sla` | Resumen operativo de cumplimiento SLA (`overdue`, `at_risk`, `on_track`, `resolved`) y cola priorizada de casos para el equipo (`status`, `limit`, `offset`) |
| `GET /api/tickets/{id}` | Detalle, propuesta y trabajos |
| `POST /api/tickets/{id}/decision` | Aprobar/rechazar digest exacto |
| `POST /api/tickets/{id}/retry` | Reintentar un trabajo agotado, supervisor |
| `GET/POST /api/knowledge` | Listar/ingerir documentos |
| `POST /api/knowledge/pdf` | Ingerir PDF textual |
| `POST /api/knowledge/search` | Recuperar cinco fragmentos |
| `GET/POST /api/exports` | Informes visibles / crear ejemplo como cliente |
| `GET /api/exports/{id}/download` | CSV y cabecera X-Artifact-SHA256 |
| `POST /api/tickets/{id}/messages` | Mensaje público o nota interna con idempotency_key UUID |
| `POST /api/tickets/{id}/assignment` | assignee, team y priority |
| `PATCH /api/tickets/{id}/proposal` | Editar answer/action con digest actual |
| `POST /api/tickets/{id}/reopen` | Nueva investigación conservando historia |
| `POST /api/tickets/{id}/confirm` | Confirmación del cliente solicitante |
| `PUT /api/tickets/{id}/export/{export_id}` | Completar informe mientras se espera información |
| `GET /api/team` | Miembros de la organización, solo equipo |
| `PUT /api/team/{id}/role` | Cambio de rol, solo administrador |
| `GET/PUT /api/settings` | Política de resolución, solo administrador |
| `GET /api/audit` | Historial de la organización |
| `GET /api/metrics` | Métricas agregadas de investigación |

Las listas están acotadas para el MVP. No hay API pública para elegir un tenant. El administrador puede modificar roles dentro de su organización. Los clientes solo ven sus propios casos e informes; no reciben propuestas internas, notas ni auditoría. Los errores de dominio devuelven `detail`; los permisos, conflictos y referencias inexistentes usan sus códigos HTTP correspondientes. Los costes sin tarifas configuradas son `null`.
