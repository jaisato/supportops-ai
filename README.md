# SupportOps AI

Un centro de operaciones de soporte que investiga incidencias, consulta documentación de la organización, prepara una propuesta con fuentes y permite al agente resolver casos dentro de sus permisos, con revisión del supervisor para las excepciones. El cliente conversa con soporte, descarga informes CSV reales y confirma la resolución.

El producto permite demostrar ingeniería de IA aplicada: recuperación híbrida, salida estructurada del modelo, autorización independiente del LLM, procesos duraderos, aislamiento de organizaciones, idempotencia, evaluación y operación con Docker.

La rama principal del repositorio es **[`master`](https://github.com/jaisato/supportops-ai/tree/master)**; su referencia remota local es `origin/master`. Las nuevas ramas `codex/...` parten de `origin/master` y las PR se fusionan en `master`, como explica el [ciclo de desarrollo](docs/desarrollo.md#4-ciclo-de-trabajo). La [evidencia fechada](docs/validacion.md) distingue validación local, CI y despliegue. El [plan de operación pública](docs/plan-operacion-publica.md) recoge lo que falta para servir `supportops-ai.jasato.com` en Hetzner.

## Arranque en Ubuntu WSL2

Requisitos: Ubuntu 24.04 en WSL2, Docker Engine nativo con Compose, Git, Python 3 y Make. La instalación completa está en [WSL2 y desarrollo](docs/desarrollo.md). El código y los volúmenes deben estar en el filesystem Linux, por ejemplo `~/projects/supportops-ai`.

```bash
cd ~/projects/supportops-ai
make up
make seed
```

- Interfaz: <http://localhost:3010>
- OpenAPI y pruebas manuales de la API: <http://localhost:8091/api/docs>
- Disponibilidad: <http://localhost:8091/api/health/ready>

`make up` genera `.env` con secretos aleatorios y permisos `0600`, construye las imágenes, espera PostgreSQL y Redis y aplica las migraciones. Una configuración existente se conserva y se añade el secreto privado de la integración si falta. Cuando hay modelos de ML configurados, se incluye automáticamente `compose.ai.yml`. `make seed` crea dos organizaciones, ocho usuarios y 37 documentos por organización; repetirlo no cambia las contraseñas ni reinicia las exportaciones.

| Perfil | Empresa Demo 1 | Empresa Demo 2 |
| --- | --- | --- |
| Cliente | `customer@demo1.test` | `customer@demo2.test` |
| Agente | `operator@demo1.test` | `operator@demo2.test` |
| Supervisor | `supervisor@demo1.test` | `supervisor@demo2.test` |
| Administrador | `admin@demo1.test` | `admin@demo2.test` |

Consulta **en tu equipo** `SUPPORTOPS_DEMO_PASSWORD` en `.env` para iniciar sesión. Es una contraseña generada para esta instalación, no un valor publicado en Git. La ingesta de datos de demostración está bloqueada en producción.

## Prueba el producto

1. Entra como **customer** y crea un informe de ejemplo en **Operaciones**. Pulsa **Solicitar ayuda con este informe**.
2. Entra como **operator**, revisa el indicador de cumplimiento SLA de la bandeja (`GET /api/tickets/sla`, actualizado cada 30 s), abre el caso y asúmelo desde **Asignación y prioridad**.
3. Revisa las fuentes y la investigación. Puedes escribir notas internas, responder al cliente o editar la propuesta antes de autorizarla.
4. Aprueba el reintento. El worker genera un CSV y verifica su SHA-256; el resultado aparece en el caso y en Operaciones.
5. Vuelve como **customer**, descarga el archivo y pulsa **Confirmar resolución**. Las notas internas no son visibles.
6. Desde el informe generado, solicita su entrega a la integración. Soporte puede reintentar el webhook y comprobar su recibo HTTP persistido.

La [guía de resolución operativa](docs/resolucion-operativa.md) explica el recorrido completo, los cuatro perfiles, la petición de información, el escalado, las políticas y la evaluación de casos reales con RAGAS. Los datos son sintéticos, los efectos se persisten y el receptor es una integración local de ejemplo. Los mensajes se publican en el portal; no se envían correos ni se conecta un SaaS comercial.

## IA de demostración y proveedor real

El arranque predeterminado utiliza `demo`: reglas deterministas y un vectorizador léxico por hashing. Funciona sin claves, GPU ni servicios de pago. La interfaz lo identifica expresamente. Sus resultados no representan la calidad de un LLM ni de embeddings neuronales.

La implementación incluye un adaptador real para **Gemini mediante `google-genai`**, un adaptador **Sentence Transformers** para `intfloat/multilingual-e5-small` y reranking opcional con `CrossEncoder`. Para activarlos, sigue [IA, corpus y evaluación](docs/ia-y-evaluacion.md). Cada cambio de espacio de embeddings requiere reindexar los documentos.

## Tecnologías y responsabilidad

| Componente | Implementación |
| --- | --- |
| Lenguaje y dependencias | Python 3.12, uv y `uv.lock` |
| API y contratos | FastAPI, Pydantic 2, Uvicorn |
| Dominio y persistencia | dataclasses/Protocol, SQLAlchemy 2, Alembic, psycopg 3 |
| Recuperación | PostgreSQL 17, pgvector 384 dimensiones, full-text español y RRF |
| Inferencia y ranking | Google Gen AI SDK, Sentence Transformers, CrossEncoder |
| Orquestación | LangGraph con checkpoints PostgreSQL e interrupciones duraderas |
| Trabajos | Celery y Redis; outbox transaccional en PostgreSQL |
| Seguridad de acceso | pwdlib/Argon2, sesiones opacas, CSRF, roles y RLS |
| Interfaz | Next.js 16, React 19, TypeScript, CSS adaptable |
| Observabilidad | OpenTelemetry/OTLP, métricas de latencia/tokens/coste y auditoría |
| Calidad | pytest, pytest-cov, Playwright, Ruff, mypy, import-linter, pip-audit y Ragas (respuesta, recuperación y operaciones) |
| Operación | Docker Engine, Docker Compose, Caddy, GitHub Actions, GHCR |

Se eligen por su función y compatibilidad, sin afirmar que cada paquete sea el número uno en adopción. Las versiones exactas están en `uv.lock` y `web/package-lock.json`; [fuentes y decisiones](docs/decisiones.md) registra las referencias oficiales y los compromisos.

## Arquitectura

```mermaid
flowchart LR
  UI[Next.js] --> API[FastAPI: adaptador HTTP]
  API --> UC[Casos de uso]
  UC --> D[Dominio: Ticket / Proposal / Principal]
  UC --> P[Puertos: repositorios, UoW, Analyst, Embedder, Operations]
  P --> DB[(PostgreSQL + pgvector)]
  P --> LLM[Gemini / demo]
  P --> ML[Sentence Transformers / hashing]
  DB --> O[Outbox]
  O --> C[Celery + Redis]
  C --> G[LangGraph + checkpoints]
  G --> UC
  G --> H[Interrupción para aprobación]
  H --> UI
```

El dominio y los casos de uso no importan FastAPI, SQLAlchemy, Celery o LangGraph. `import-linter` comprueba esa dirección de dependencias. Los adaptadores viven en infraestructura y los puntos de entrada componen el sistema. Consulta [DDD y arquitectura hexagonal](docs/arquitectura.md) para los contextos, invariantes, transacciones y límites de confianza.

```text
src/supportops/
  domain/          # Agregado, estados, roles, invariantes y errores
  application/     # Casos de uso, puertos y políticas deterministas
  infrastructure/  # PostgreSQL, LLM, embeddings, auth, grafo y telemetría
  entrypoints/     # API HTTP, worker/beat y CLI de administración
migrations/        # Migraciones versionadas y políticas RLS
web/               # Interfaz Next.js y pruebas Playwright
tests/             # Pruebas unitarias y de integración real
scripts/           # Configuración, evaluaciones y operación
data/             # Documentación ficticia y casos sintéticos
deploy/            # Caddy e inicialización PostgreSQL
.github/workflows/ # CI, publicación de imágenes y despliegue manual
```

## Pruebas y CI

```bash
make test-docker       # Unitarias + PostgreSQL/Redis reales, cobertura >=85 %
make check-docker      # Ruff, mypy del núcleo e import-linter
make web-check         # Node 24 en Docker: tipos, formato y auditoría npm
make workflows-check   # actionlint: sintaxis, expresiones y shell de GitHub Actions
make e2e               # Chromium real contra el stack levantado y con seed
bash scripts/smoke-production.sh  # HTTPS local + backup y restauración aislados
```

Para `make e2e`, ejecuta `make web-check` una vez para instalar las dependencias de Playwright. Los informes están en `reports/htmlcov/index.html`, `reports/coverage.xml` y `web/playwright-report/index.html`. [Pruebas y CI](docs/pruebas.md) explica qué comprueba cada nivel, cómo reproducir fallos y qué no acredita la cobertura.

En las PR, GitHub Actions ejecuta `quality`: comprobaciones estáticas, auditorías, validación de workflows y regresiones del control de publicación/despliegue. Para conservar la política de gasto, `integration` y `optional-ml` se ejecutan en la rama principal o mediante lanzamiento manual; incluyen Docker, cobertura, navegador, evaluación demo y la topología de producción. Publicar exige los tres jobs satisfactorios en la última CI completa del mismo SHA de la rama principal. Desplegar exige además la publicación de la variante base/ML solicitada y que ambas imágenes sigan disponibles en GHCR. Los dos workflows son manuales.

## Evaluación con Ragas

Además del corpus, puedes evaluar un caso que hayas resuelto: `scripts/evaluate-resolution.py` utiliza `ToolCallAccuracy` y comprueba los efectos persistidos sin API de pago. El juez opcional añade fidelidad, objetivo y recuperación. [Comandos e interpretación](docs/resolucion-operativa.md#evaluar-un-caso-real-con-ragas).

El evaluador de fidelidad es **Ragas**, con la métrica textual `Faithfulness` y Gemini como juez. Configura `SUPPORTOPS_GEMINI_API_KEY` en `.env` y ejecuta:

```bash
make evaluate                # 5 casos, requiere clave y consume API
make evaluate EVAL_LIMIT=50  # Conjunto test completo
make evaluate-docker        # Alternativa completamente en Docker
EVAL_INSTALL_ML=true make evaluate-docker  # Si activas embeddings neuronales o reranking
make evaluate-baseline      # Diagnóstico sin API con el proveedor demo
```

Los resultados de Ragas se guardan en `reports/ragas.json`, con versión, modelo, puntuaciones individuales, media y casos sin puntuación. [IA y evaluación](docs/ia-y-evaluacion.md) explica la interpretación, el entorno opcional `evals` y las dos excepciones de auditoría acotadas a rutas que no utiliza el evaluador.

## Producción: Hetzner, Ubuntu 24.04, supportops-ai.jasato.com

`compose.production.yml` contiene la topología para el VPS. Solo Caddy publica puertos, termina HTTPS y envía `/api/*` a FastAPI. Las imágenes de API y web se seleccionan por SHA de commit. La actualización realiza una copia de PostgreSQL antes de migrar.

[Despliegue en Hetzner](docs/produccion.md) contiene preparación del servidor, DNS, primer usuario, publicación de imágenes, secretos de GitHub, despliegue, copias y recuperación. El destino SSH queda preparado en `SUPPORTOPS_SSH_TARGET`, dentro de `.env.deploy` o como variable de entorno. No se establece ninguna conexión hasta ejecutar explícitamente el despliegue. La prueba local con una CA de Caddy no demuestra que el certificado público o el VPS estén desplegados.

## Documentación

- [Producto, roles, acciones reales y evaluación de casos](docs/resolucion-operativa.md)
- [Montaje y trabajo diario en WSL2](docs/desarrollo.md)
- [DDD, arquitectura hexagonal y seguridad](docs/arquitectura.md)
- [IA, evaluaciones y límites del corpus](docs/ia-y-evaluacion.md)
- [Prueba local paso a paso con Gemini, reranking y Ragas](docs/prueba-local-ragas.md)
- [Tests, cobertura y GitHub Actions](docs/pruebas.md)
- [Plan para completar la operación del servicio público](docs/plan-operacion-publica.md)
- [Producción, copias, restauración y operación](docs/produccion.md)
- [Decisiones técnicas y documentación oficial](docs/decisiones.md)
- [Recorrido de la API](docs/api.md)
- [Evidencia de validación de la entrega](docs/validacion.md)

## Licencia

[MIT](LICENSE).
