# IA, corpus y evaluación

## Activar Gemini

En `.env`, establece `SUPPORTOPS_PROVIDER=gemini`, configura `SUPPORTOPS_GEMINI_API_KEY` y selecciona `SUPPORTOPS_GEMINI_MODEL`. El ejemplo usa `gemini-3.8-flash`, identificado como estable en la [documentación oficial consultada](https://ai.google.dev/gemini-api/docs/models). Una versión de modelo es configurable y debe reevaluarse al cambiarla.

```bash
docker compose up -d --build --wait
```

El SDK recibe un JSON que separa ticket, hechos obtenidos del sistema y fragmentos documentales. La respuesta debe validar un esquema Pydantic con categoría, texto, acción e IDs de citas. No hay shell ni herramientas arbitrarias disponibles para el modelo. La aprobación y la ejecución se resuelven en código Python fuera de la inferencia.

El proveedor tiene tiempo máximo de 45 segundos por solicitud y dos intentos de transporte. La outbox reintenta fallos de procesamiento hasta cinco veces; un fallo externo puede generar más de una llamada facturable aunque nunca duplique el efecto de negocio del simulador. Revisa las cuotas de tu cuenta y comienza con evaluaciones pequeñas. Las claves se guardan fuera de Git y nunca forman parte de las imágenes.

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

Para reranking, configura `SUPPORTOPS_RERANKER_MODEL` con un modelo CrossEncoder compatible, por ejemplo `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, y reconstruye con el mismo override. El reranker añade memoria, descarga y latencia. La CI básica no descarga sus pesos ni acredita su calidad en español.

**Reindexación:** no mezcles embeddings de modelos distintos. La columna `space` identifica el vectorizador y las búsquedas filtran por ese valor. En desarrollo, `make seed` reindexa las fuentes ficticias; en producción, vuelve a ingerir tus fuentes explícitamente. Un cambio de modelo no reindexa automáticamente la base.

## Qué contiene el corpus

`data/knowledge.json` contiene 36 documentos de un SaaS ficticio, distribuidos en exportaciones, permisos y límites de planes. El seed los carga en cada una de dos organizaciones. Son fixtures pedagógicos, no documentación de un producto comercial.

`data/eval_cases.jsonl` contiene 150 casos sintéticos: 100 de desarrollo y 50 de prueba. `scripts/build-eval-corpus.py` documenta su construcción. Las familias de asuntos están separadas entre particiones; los contextos usan plantillas compartidas. Hay exportaciones fallidas, completadas y sin identificador, peticiones de permisos, consultas de plan y temas fuera del corpus.

Estos casos no han sido revisados por un experto humano y no constituyen un benchmark independiente. Para presentar resultados de calidad en un portfolio, añade casos reales anonimizados o redactados/revisados manualmente, etiqueta fuentes exactas, conserva un conjunto de prueba que no uses para ajustar prompts y registra cada cambio de versión.

## Ejecutar evaluaciones

Con el stack arrancado y el seed cargado:

```bash
make evaluate
uv run python scripts/local.py python scripts/evaluate.py --split development --output reports/development.json
uv run python scripts/local.py python scripts/evaluate.py --split all --output reports/all-cases.json
```

El evaluador consulta la recuperación real en PostgreSQL y utiliza el analista configurado y las mismas políticas deterministas que la aplicación. No crea casos, no ejecuta acciones ni mezcla trabajos de evaluación con la bandeja de soporte. Los hechos de cada escenario vienen del dataset y se identifican como sintéticos.

El informe JSON incluye hash SHA-256 del corpus, commit, proveedor, modelo, espacio de embeddings, latencias p50/p95, tokens, resultados por caso y métricas agregadas:

- Exactitud de categoría, acción y argumentos frente a las etiquetas del fixture.
- **Category Hit@5:** si alguno de los cinco fragmentos pertenece a la categoría documental esperada. No es Recall@5 de documentos relevantes ni mide fidelidad de la respuesta.
- Infracciones comprobadas de política: reintentar una exportación cuyo estado no es `failed`.

La CI usa el proveedor demo y falla ante las infracciones comprobadas. No oculta los errores de clasificación/recuperación ni establece un umbral de calidad ficticio. La seguridad completa se verifica por los tests de dominio, API y concurrencia, además de esta métrica acotada.

Para un proveedor real configurado:

```bash
uv run python scripts/local.py python scripts/evaluate.py --split test --limit 5 --allow-live-provider --output reports/gemini.json
```

Las llamadas externas requieren `--allow-live-provider` y pueden tener coste. Para añadir un modelo como juez de fidelidad sobre las citas:

```bash
uv run python scripts/local.py python scripts/evaluate.py --split test --limit 5 --allow-live-provider --judge --output reports/gemini-judge.json
```

El juez realiza llamadas adicionales al modelo configurado. Su juicio es una estimación, no una verdad de referencia; contrástalo con revisión humana. Se usa un esquema Pydantic cerrado: afirmaciones, indicador de soporte e IDs de fuentes. El programa rechaza IDs desconocidos y afirmaciones marcadas como sustentadas sin cita. No descarga URLs ni carga ficheros indicados por el modelo. Se informa como `faithfulness_estimate`, sin presentarlo como puntuación Ragas.

La propuesta inicial contemplaba Ragas. La auditoría del 11/10/2026 detectó los avisos [PYSEC-2026-3046](https://osv.dev/vulnerability/PYSEC-2026-3046) y [PYSEC-2026-2447](https://osv.dev/vulnerability/PYSEC-2026-2447), sin versión corregida indicada. Aunque las rutas afectadas no eran parte del flujo textual previsto, se retiró la dependencia del lockfile y se conservó el evaluador textual acotado. No se añadieron excepciones a pip-audit.

## Métricas y trazas

El panel muestra latencia de investigación, tokens y coste estimado según las tarifas que configures en `.env`. Los tokens de salida de Gemini incluyen los tokens de razonamiento comunicados por el proveedor. Si las tarifas son cero, el coste se muestra sin configurar; el panel no pretende sustituir la factura ni aplicar descuentos por caché o batch.

Para exportar trazas, configura `SUPPORTOPS_OTLP_ENDPOINT` con la URL HTTP completa de recepción y `SUPPORTOPS_OTLP_HEADERS` con los encabezados del destino. Es compatible con un collector OTLP o el endpoint OTLP de Langfuse. Sigue la [documentación de Langfuse](https://langfuse.com/docs/opentelemetry/get-started) para generar la autenticación. El proyecto no incluye una instancia de Langfuse ni credenciales de un servicio alojado.

Las trazas de API y trabajos no registran textos completos de tickets, claves ni contraseñas. Las métricas y la auditoría de la aplicación permanecen en PostgreSQL por organización. Configura retención de datos y borrado operativo según el uso que des al producto.
