# IA, corpus y evaluación

Para reproducir el recorrido completo con Docker, Gemini, embeddings, reranking y lectura de resultados, sigue [Prueba local y evaluación con Ragas](prueba-local-ragas.md).

## Activar Gemini

En `.env`, establece `SUPPORTOPS_PROVIDER=gemini`, configura `SUPPORTOPS_GEMINI_API_KEY` y selecciona `SUPPORTOPS_GEMINI_MODEL`. El ejemplo usa `gemini-3.8-flash`, identificado como estable en la [documentación oficial consultada](https://ai.google.dev/gemini-api/docs/models). Una versión de modelo es configurable y debe reevaluarse al cambiarla.

```bash
docker compose up -d --build --wait
```

Desde `google-genai` 3 el SDK llama a la versión `v1` de la API de Gemini; antes usaba `v1beta`. Los alias `-latest`, algunos modelos `-preview`, la API Live y la caché de contexto solo existen en `v1beta`. Si el modelo configurado responde 404 o la API rechaza un campo de la petición, define `GOOGLE_GENAI_API_VERSION=v1beta` en `.env` (o en `.env.production`) y recrea los servicios: los ficheros Compose pasan esa variable a la API, a los trabajadores y al evaluador, y `make evaluate` la lee del mismo `.env`. Vacía o sin definir no cambia nada.

El SDK recibe un JSON que separa ticket, hechos obtenidos del sistema y fragmentos documentales. La respuesta debe validar un esquema Pydantic con categoría, texto, acción e IDs de citas. No hay shell ni herramientas arbitrarias disponibles para el modelo. La aprobación y la ejecución se resuelven en código Python fuera de la inferencia.

El proveedor tiene tiempo máximo de 45 segundos por solicitud y dos intentos de transporte. La outbox reintenta fallos de procesamiento hasta cinco veces; un fallo externo puede generar más de una llamada facturable aunque nunca duplique el efecto operativo. Revisa las cuotas de tu cuenta y comienza con evaluaciones pequeñas. Las claves se guardan fuera de Git y nunca forman parte de las imágenes.

## Embeddings neuronales en CPU

Edita `.env`:

```dotenv
SUPPORTOPS_EMBEDDING_BACKEND=sentence-transformers
SUPPORTOPS_EMBEDDING_MODEL=intfloat/multilingual-e5-small
```

```bash
docker compose -f compose.yml -f compose.ai.yml up -d --build --wait --wait-timeout 600
docker compose exec -T api python -m supportops.entrypoints.cli seed
```

El extra `ml` instala PyTorch desde su índice CPU explícito. No requiere CUDA. Los pesos se descargan de Hugging Face en el primer arranque y se conservan en `model_cache`. E5 produce vectores normalizados de 384 dimensiones; la implementación usa `query:` para consultas y `passage:` para documentos según la [ficha del modelo](https://huggingface.co/intfloat/multilingual-e5-small). Un modelo de dimensión diferente se rechaza al cargarlo.

Para reranking, configura en `.env`:

```dotenv
SUPPORTOPS_RERANKER_MODEL=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1
```

Este [CrossEncoder multilingüe de Sentence Transformers](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) puntúa pares de consulta/fragmento. El adaptador lo ejecuta en CPU y reordena los diez candidatos recuperados antes de seleccionar cinco. Reconstruye con `compose.ai.yml`, incluso si mantienes los embeddings por hashing: el reranker también necesita el extra `ml`. Cambiar solo el reranker no requiere reindexar; cambiar el modelo de embeddings sí.

El reranker añade memoria, descarga y latencia. La CI básica no descarga sus pesos ni acredita su calidad en español. El ejemplo mantiene el campo vacío por defecto para que la demo sin extras siga arrancando.

**Reindexación:** no mezcles embeddings de modelos distintos. La columna `space` identifica el vectorizador y las búsquedas filtran por ese valor. En desarrollo, `make seed` reindexa las fuentes ficticias; en producción, vuelve a ingerir tus fuentes explícitamente. Un cambio de modelo no reindexa automáticamente la base.

## Qué contiene el corpus

`data/knowledge.json` contiene 36 documentos de un SaaS ficticio, distribuidos en exportaciones, permisos y límites de planes. El seed los carga, junto con un procedimiento de webhooks, en cada una de dos organizaciones. Son fixtures pedagógicos, no documentación de un producto comercial.

`data/eval_cases.jsonl` contiene 150 casos sintéticos: 100 de desarrollo y 50 de prueba. `scripts/build-eval-corpus.py` documenta su construcción. Las familias de asuntos están separadas entre particiones; los contextos usan plantillas compartidas. Hay exportaciones fallidas, completadas y sin identificador, peticiones de permisos, consultas de plan y temas fuera del corpus.

Estos casos no han sido revisados por un experto humano y no constituyen un benchmark independiente. Para presentar resultados de calidad en un portfolio, añade casos reales anonimizados o redactados/revisados manualmente, etiqueta fuentes exactas, conserva un conjunto de prueba que no uses para ajustar prompts y registra cada cambio de versión.

## Evaluar con Ragas

**Ragas 0.4.4 es el evaluador de fidelidad**. Se utiliza su implementación real `ragas.metrics.collections.Faithfulness`; el proyecto no calcula una aproximación propia. Ragas descompone la respuesta en afirmaciones y pide al juez comprobar su soporte en los fragmentos citados. El resultado está entre 0 y 1. [Métrica oficial](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/), [integración con Gemini](https://docs.ragas.io/en/stable/howtos/integrations/gemini/).

El extra `evals` contiene Ragas, Instructor con soporte GenAI y `langchain-community`, una dependencia de Ragas que el proyecto no importa y que declara solo para acotarla (`>=0.4.1,<1`) y que Dependabot la siga. La integración configura explícitamente `InstructorLLM` con el cliente asíncrono de GenAI: la factoría de Ragas crea un cliente síncrono, que hasta 0.4.3 era incompatible con `ascore` y desde 0.4.4 se ejecutaría en un hilo aparte. Se conserva un único event loop durante el lote y se cierran las conexiones al terminar o fallar.

Hasta el 05/12/2026 estuvo fijada en 0.4.1 y Dependabot excluía la 0.4.2: con Ragas 0.4.3, importar `ragas.metrics.collections.Faithfulness` fallaba con `ModuleNotFoundError: langchain_community.chat_models.vertexai`. Ragas 0.4.4 hace opcional esa importación, así que el pin y la exclusión se retiraron y el lockfile resuelve 0.4.2; las importaciones y los tests unitarios de evaluación se repitieron con esa versión. Si una versión futura de Ragas vuelve a exigir una concreta, el paso `tests/unit` del CI lo detecta.

Configura `SUPPORTOPS_GEMINI_API_KEY` en `.env`. El juez usa `SUPPORTOPS_GEMINI_MODEL`, incluso si el analista está en modo demo. Para evaluar respuestas generadas por Gemini, cambia también `SUPPORTOPS_PROVIDER=gemini`; con `demo`, Ragas evalúa las respuestas de las reglas deterministas.

Con el stack y el seed preparados:

```bash
uv sync --frozen --extra evals
make evaluate                  # Ragas, 5 casos de test, llamadas de pago
make evaluate EVAL_LIMIT=50     # Ragas, conjunto test completo
# Alias equivalente:
make evaluate-ragas
```

El informe se escribe en `reports/ragas.json`. Para ejecutar todo el evaluador en Docker, sin instalar uv ni sus paquetes en Ubuntu:

```bash
make evaluate-docker           # Ragas, mismos 5 casos por defecto
# Si la aplicación utiliza embeddings neuronales o reranking:
EVAL_INSTALL_ML=true make evaluate-docker
```

Con embeddings neuronales o reranking, la alternativa con uv debe incluir ambos extras en la misma invocación: `uv run --frozen --extra evals --extra ml python scripts/local.py python scripts/evaluate.py --ragas --allow-live-provider --limit 5 --output reports/ragas.json`. Los targets `make evaluate`/`make evaluate-ragas` solo solicitan `evals`; usa la variante Docker anterior o esta invocación explícita para conservar `ml`.

`compose.eval.yml` construye el target `evaluation`. Ejecuta el proceso sin root, con filesystem de solo lectura, temporales en `/tmp` y una salida montada en `reports/`. Recibe la conexión de runtime, no la contraseña de propietario de PostgreSQL. Ragas no se instala en las imágenes de API/worker ni se ejecuta desde la web. Los pesos opcionales se descargan en `/tmp/huggingface` y no se conservan al eliminar este contenedor.

También se puede invocar la CLI directamente:

```bash
uv run --frozen --extra evals python scripts/local.py python scripts/evaluate.py \
  --split test --limit 5 --ragas --allow-live-provider --output reports/ragas.json
```

`--judge` sigue funcionando como alias de `--ragas`; ambos ejecutan Ragas. La CLI exige `--allow-live-provider` y una clave antes de cualquier llamada. Los targets `make evaluate` y `make evaluate-docker` incluyen esa opción explícitamente. Una evaluación normal hace dos peticiones del juez por respuesta con afirmaciones, además de la generación si el proveedor de la aplicación es Gemini. Los reintentos pueden incrementar el consumo; no se han medido aquí costes ni calidad con una API real.

El informe contiene:

- `evaluator`: framework, versión de Ragas, métrica, proveedor/modelo del juez y alcance `cited_evidence`.
- `results[].ragas.faithfulness`: puntuación obtenida por Ragas para cada respuesta.
- `results[].ragas.status`: `scored`, `no_evidence` o `undefined_score`. Los casos sin fuentes o sin puntuación definida llevan `null`, nunca un éxito implícito ni `NaN` en JSON.
- `metrics.ragas_faithfulness`: media de puntuaciones definidas; `ragas_scored_cases` y `ragas_unscored_cases` permiten ver qué parte del lote se puntuó.
- Hash SHA-256 del corpus, commit cuando está disponible, partición, proveedor de la aplicación, espacio de embeddings y `reranker_model` (`null` si está desactivado).

La métrica se aplica a los fragmentos **citados por la propuesta**. No comprueba la verdad externa, la precisión de los IDs de cada cita ni Recall@5. El corpus carece de respuestas y documentos de referencia revisados por humanos; no se presentan Context Recall o Answer Correctness sin esas etiquetas. Los errores del proveedor hacen fallar la ejecución. `evaluation_latency_ms` mide al juez por separado: las latencias y tokens del analista no incluyen el consumo del juez.

## Diagnóstico de la demo sin API externa

Se conservan las métricas deterministas de clasificación, acción, argumentos y política para detectar regresiones del producto. Este diagnóstico no calcula fidelidad de Ragas:

```bash
make evaluate-baseline
uv run python scripts/local.py python scripts/evaluate.py --split development --output reports/development.json
```

Con `SUPPORTOPS_PROVIDER=demo`, estas comprobaciones no necesitan clave ni consumen API. La CI ejecuta el diagnóstico y, por separado, los tests del evaluador real de Ragas con respuestas simuladas únicamente en el límite del SDK de Gemini.

Estos comandos básicos no solicitan el extra `ml`. Con reranking o embeddings neuronales activados, utiliza el diagnóstico en Docker descrito en el paso 6 de [la guía local](prueba-local-ragas.md), que instala ML y fuerza el proveedor demo solo para esa ejecución.

El programa consulta la recuperación real en PostgreSQL y las mismas políticas deterministas que la aplicación. No crea tickets ni ejecuta acciones. Los hechos de cada escenario proceden del dataset y se identifican como sintéticos. **Category Hit@5** indica si algún fragmento recuperado pertenece a la categoría esperada; no equivale a Recall@5. La CI falla ante los reintentos de exportación que infringen la política comprobada, y muestra las demás métricas sin inventar umbrales de calidad.

## Dependencias y avisos de seguridad

La revisión del 23/12/2026 deja dos avisos sin versión corregida publicada: [DiskCache / CVE-2025-69872](https://github.com/advisories/GHSA-w8v5-vhqr-4h9v) requiere acceso de escritura a una caché que se deserializa con pickle, y [Pillow / CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) requiere `ImageMath` con división o módulo y operando `-1` sobre una imagen en modo `I`. [Ragas / CVE-2026-6587](https://github.com/advisories/GHSA-95ww-475f-pr4f), que afectaba al procesamiento multimodal de URLs/ficheros, está corregido en Ragas 0.4.4 y su excepción se ha retirado. El entorno base ya no instala `orjson`: LangGraph 1.3.6 y `langgraph-checkpoint-postgres` 3.3.0 usan `meteorjson`.

La integración usa `Faithfulness`, `AgentGoalAccuracyWithReference`, `ContextPrecision` y `ContextRecall` sobre texto, y `ToolCallAccuracy` sobre la traza de operaciones. No usa métricas multimodales. El juez recibe `cache=None`: no abre cachés ni descarga las URLs contenidas en las evidencias. Desactiva la telemetría de Ragas con `RAGAS_DO_NOT_TRACK=true`. El código de la aplicación, los scripts y los tests no importan `orjson` ni `PIL.ImageMath`. Las regresiones comprueban estas rutas, pero no convierten las versiones de los paquetes en versiones corregidas. Cada ejecución de `make audit-evals` vuelve a comprobar las excepciones revisadas.

`make audit-evals` conserva el informe completo de pip-audit en `reports/evals-audit.json`. La política versionada `config/evals-audit-exceptions.json` limita las excepciones a esos avisos, paquetes y versiones, solo en el entorno opcional de evaluación. Un aviso distinto, una versión distinta o la aparición de una versión corregida hacen fallar la auditoría. El entorno base mantiene su auditoría estricta sin excepciones.

## Métricas y trazas

El panel muestra latencia de investigación, tokens y coste estimado según las tarifas que configures en `.env`. Los tokens de salida de Gemini incluyen los tokens de razonamiento comunicados por el proveedor. Si las tarifas son cero, el coste se muestra sin configurar; el panel no pretende sustituir la factura ni aplicar descuentos por caché o batch.

Para exportar trazas, configura `SUPPORTOPS_OTLP_ENDPOINT` con la URL HTTP completa de recepción y `SUPPORTOPS_OTLP_HEADERS` con los encabezados del destino. Es compatible con un collector OTLP o el endpoint OTLP de Langfuse. Sigue la [documentación de Langfuse](https://langfuse.com/docs/opentelemetry/get-started) para generar la autenticación. El proyecto no incluye una instancia de Langfuse ni credenciales de un servicio alojado.

Las trazas de API y trabajos no registran textos completos de tickets, claves ni contraseñas. Las métricas y la auditoría de la aplicación permanecen en PostgreSQL por organización. Configura retención de datos y borrado operativo según el uso que des al producto.

## Casos resueltos y métricas de operaciones

La [guía de resolución operativa](resolucion-operativa.md#evaluar-un-caso-real-con-ragas) añade evaluación de operaciones efectivamente registradas con Ragas ToolCallAccuracy y verificación del CSV, mensaje o recibo. El juez opcional incorpora AgentGoalAccuracyWithReference, ContextPrecision y ContextRecall. Las referencias de objetivo y respuesta se introducen por separado; no se confunde la documentación del procedimiento con la prueba de que ocurrió un efecto.
