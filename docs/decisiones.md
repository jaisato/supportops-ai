# Decisiones técnicas y fuentes

Comprobación de dependencias y referencias: 11 de octubre de 2026. Las versiones exactas están bloqueadas en los ficheros de dependencias. Se elige un ecosistema extendido y mantenible; este documento no atribuye un ranking de adopción a cada biblioteca.

## ADR 001: monolito modular y hexágono

El MVP necesita consistencia entre caso, aprobación, recibo y auditoría. Un único PostgreSQL y un monolito con procesos separados permiten probar estas propiedades sin simular transacciones distribuidas. El núcleo no depende de frameworks. Los adaptadores se cambian a través de puertos; un dominio rico se usa donde hay invariantes y servicios sencillos donde no los hay.

## ADR 002: workflow duradero y outbox

LangGraph conserva el estado y las interrupciones. Celery transporta trabajo y limita su ejecución. PostgreSQL mantiene la intención de ejecutar en una outbox, por lo que perder un mensaje Redis no pierde el caso. Los duplicados son esperables; los efectos se hacen idempotentes. Desde el 23/12/2026 el lock exige LangGraph `>=1.3.2,<2` y `langgraph-checkpoint-postgres>=3.3,<4`, versiones que sustituyen `orjson` por `meteorjson` mientras no exista una publicación corregida de `orjson`. [Persistencia de LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence), [interrupciones](https://docs.langchain.com/oss/python/langgraph/interrupts), [tareas Celery](https://docs.celeryq.dev/en/stable/userguide/tasks.html), [avisos de orjson](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/).

## ADR 003: PostgreSQL para transacciones y búsqueda

pgvector evita añadir otro servicio para un corpus pequeño. Full-text español aporta coincidencias léxicas y RRF fusiona rankings. Se filtra tenant antes de recuperar y se emplea RLS con un rol runtime sin propiedad de tablas. Para el tamaño del fixture se conserva búsqueda vectorial exacta; no se anuncia escala que no se haya medido. [pgvector](https://github.com/pgvector/pgvector), [RLS de PostgreSQL](https://www.postgresql.org/docs/17/ddl-rowsecurity.html), [SQLAlchemy](https://docs.sqlalchemy.org/en/20/orm/session_basics.html).

## ADR 004: Python 3.12 y dependencias bloqueadas

La versión de Python equilibra soporte de contenedores, ML y herramientas. uv resuelve y bloquea dependencias; CI usa `--frozen`. Las imágenes se construyen sin paquetes de desarrollo en runtime. Los extras neuronales usan PyTorch CPU para evitar descargar CUDA en el VPS. [uv y Docker](https://docs.astral.sh/uv/guides/integration/docker/), [FastAPI](https://fastapi.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/latest/).

## ADR 005: salida estructurada, capacidades pequeñas

El analista real usa Google Gen AI SDK. El modelo produce una propuesta, no ejecuta herramientas. El backend conserva la autoridad sobre identidad, acción, argumentos, estado y aprobación. El modo demo tiene reglas explícitas y etiqueta visible. E5 se ejecuta en CPU y usa los prefijos de entrenamiento correctos. [Salida estructurada de Gemini](https://ai.google.dev/gemini-api/docs/structured-output), [SDK oficial](https://googleapis.github.io/python-genai/), [Sentence Transformers](https://sbert.net/), [E5 multilingüe](https://huggingface.co/intfloat/multilingual-e5-small).

## ADR 006: VPS Docker con Caddy

El destino solicitado es Hetzner con Ubuntu 24.04. Compose y Caddy permiten desplegar el mismo tipo de imagen probado localmente, con HTTPS y almacenamiento persistente. No se añade AWS/Terraform/Kubernetes porque el despliegue solicitado es un único VPS. Se documentan indisponibilidad durante actualización, copia previa y recuperación. [Docker Engine en Ubuntu](https://docs.docker.com/engine/install/ubuntu/), [Compose en producción](https://docs.docker.com/compose/how-tos/production/), [Caddy HTTPS](https://caddyserver.com/docs/automatic-https), [Hetzner Cloud](https://docs.hetzner.com/cloud/).

## ADR 007: Ragas como evaluador de fidelidad

Se utiliza Ragas 0.4.4 con `metrics.collections.Faithfulness`, Instructor asíncrono y Google GenAI. La ampliación operativa añade `ToolCallAccuracy` para la traza autorizada y, con juez opcional, `AgentGoalAccuracyWithReference`, `ContextPrecision` y `ContextRecall`. Los efectos persistidos se verifican por separado. La puntuación de operaciones deterministas no demuestra calidad de Gemini. El extra `evals` y el target Docker `evaluation` separan sus dependencias de la API y los trabajadores. `langchain-community` estuvo fijado en 0.4.1 porque Ragas 0.4.3 importaba `ChatVertexAI`; Ragas 0.4.4 hace opcional esa importación y el pin se retiró el 05/12/2026: el extra admite `>=0.4.1,<1` y el lockfile fija la combinación probada.

El aviso de [Ragas](https://github.com/advisories/GHSA-95ww-475f-pr4f) quedó corregido en Ragas 0.4.4 y su excepción se retiró el 03/12/2026. El de [DiskCache](https://github.com/advisories/GHSA-w8v5-vhqr-4h9v) sigue sin corrección indicada. El de [Pillow / CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) afecta a 13.0.0; la versión corregida 13.1.0 no está publicada. Se han revisado las rutas: no hay caché en disco y la evaluación no llama a `ImageMath`. Las excepciones quedan limitadas por aviso/paquete/versión en `config/evals-audit-exceptions.json`, con informe completo y tests de las restricciones. La auditoría base continúa sin excepciones. [Métrica oficial de Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/).

## ADR 008: entrega y trazabilidad

GitHub Actions valida código y contenedores; GHCR almacena imágenes por SHA. Publicar y desplegar requieren ejecución manual y verifican el estado de CI para la revisión seleccionada. Las acciones se fijan por commit. OpenTelemetry permite enviar trazas a un receptor elegido sin obligar a ejecutar otra plataforma completa en el VPS. [GitHub environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments), [GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry), [OpenTelemetry Python](https://opentelemetry.io/docs/languages/python/), [Playwright](https://playwright.dev/docs/docker).

Actualización del 24/10/2026: se conserva la política de coste del 17/10: solo `quality` se ejecuta automáticamente en PR; la integración completa se lanza manualmente antes de una fusión relevante y de nuevo con el push a la rama principal. El control de release consulta el SHA, la rama, el evento y los jobs del intento concreto; no acepta jobs omitidos ni una CI anterior que oculte una ejecución posterior fallida. La publicación identifica la variante base/ML y registra digests; el despliegue exige esa variante y comprueba su disponibilidad antes de SSH. Véanse [workflows](pruebas.md#github-actions), [API de ejecuciones de GitHub](https://docs.github.com/en/rest/actions/workflow-runs) y [API de jobs por intento](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt).
