# Evidencia de validación

## Sustitución de orjson y auditoría del extra evals — 23 de diciembre de 2026

Sobre `master` en `b166938`, esta actualización retira `orjson` 3.13.0 del lock. El paquete llegaba de forma transitiva por `langgraph-checkpoint-postgres`, `langgraph-sdk` y `langsmith`; la aplicación no lo importa. No hay publicación corregida de `orjson` en PyPI. Se subió LangGraph a 1.3.6 y `langgraph-checkpoint-postgres` a 3.3.0, que dependen de `meteorjson` 3.13.0. El extra `evals` incorpora una excepción revisada para Pillow 13.0.0 / CVE-2026-137940 mientras 13.1.0 no esté publicado; la evaluación no llama a `ImageMath`. Validación local ejecutada:

| Comprobación | Resultado |
| --- | --- |
| `make check` | Ruff, formato, mypy, contrato hexagonal y Compose correctos |
| `make test` | 163 tests pasados; cobertura de líneas y ramas 93,88 %, mínimo 85 % |
| `uv run pip-audit` | Entorno base sin vulnerabilidades conocidas; `orjson` ausente |
| `make audit-evals` | Sin avisos inesperados; excepciones revisadas de DiskCache 5.6.3 y Pillow 13.0.0 |
| `make workflows-check` | actionlint 1.7.12 correcto |
| Web | TypeScript, Prettier y npm audit con cero vulnerabilidades |

La CI de la PR #63 había fallado el 22/12/2026 en `pip-audit` por PYSEC-2026-4403 a PYSEC-2026-4406. Esos avisos dejan de aplicar cuando `orjson` no forma parte del entorno. Una auditoría histórica no acredita avisos publicados después.

## Actualización de documentación y workflows — 24 de octubre de 2026

Sobre la implementación fusionada de `b549238`, esta actualización incorpora controles de release y alinea documentación y planificación operativa. Validación local ejecutada:

| Comprobación | Resultado |
| --- | --- |
| `make check` | Ruff, formato, mypy, contrato hexagonal y Compose correctos |
| `make test` | 138 tests pasados; cobertura de líneas y ramas 93,54 %, mínimo 85 % |
| Controles de release | 28 regresiones nuevas: SHA/rama/evento, jobs omitidos, último intento, paginación, variantes y errores de GitHub |
| `make workflows-check` | actionlint 1.7.12: los tres workflows válidos, incluido shellcheck |
| Auditorías del 24/10 | Entorno base sin vulnerabilidades conocidas; extra `evals` sin avisos inesperados, conservando únicamente las dos excepciones revisadas |
| Web del 24/10 | TypeScript y Prettier correctos; auditoría npm con cero vulnerabilidades tras actualizar Next.js a 16.4.3 |
| Consulta real de GitHub | Antes del cambio de nombre de la rama, el control identificó `codex/initial-implementation`, SHA `b549238` y CI completa `39720696368`; no publica ni despliega |
| Documentación | Enlaces locales comprobados; versiones y límites cotejados con código y lockfile |

Los tests de scripts no se añaden al denominador de cobertura de `src/supportops`; por eso los 28 casos nuevos no alteran el porcentaje. El script de release funciona con `gh` 2.45 de Ubuntu 24.04 y pagina mediante JSONL sin depender de `--slurp`. El informe regenerable local es `reports/docs-ci-tests.log`. La CI remota del 22/10 descrita debajo pertenece al código base; no se presenta como ejecución de estos nuevos workflows.

La [primera CI de esta actualización](https://github.com/jaisato/supportops-ai/actions/runs/40089948865) detectó seis avisos en `filelock 4.1.0`, corregibles a partir de 4.2.1. Se actualizó únicamente esa dependencia del lock a [filelock 4.2.4](https://github.com/tox-dev/filelock/releases/tag/4.2.4), se repitieron `make check` y los 138 tests, y las auditorías anteriores pasaron sin añadir excepciones. Los informes locales son `reports/docs-ci-base-audit.log` y `reports/docs-ci-evals-audit.log`. Una auditoría histórica satisfactoria no acredita que no se hayan publicado avisos después.

La [auditoría posterior de la web](https://github.com/jaisato/supportops-ai/actions/runs/40090195844) detectó también avisos en Next.js 16.4.0. Se actualizó a [16.4.3](https://github.com/vercel/next.js/releases/tag/v16.4.3), con sus paquetes `@next/env` y SWC correspondientes, manteniendo React y el resto de versiones. `make web-check` pasó con cero vulnerabilidades npm; el informe es `reports/docs-ci-web-check.log`. No se relajó el umbral de ninguna auditoría.

## Implementación fusionada — 22 de octubre de 2026

La [PR #28](https://github.com/jaisato/supportops-ai/pull/28) se fusionó en `b5492384b721137f2f4a812c0bda700653901683`, en la rama principal que entonces se llamaba **`codex/initial-implementation`** (ahora `master`). La [CI 39720696368](https://github.com/jaisato/supportops-ai/actions/runs/39720696368), disparada por el push de ese SHA, terminó con `quality`, `integration` y `optional-ml` satisfactorios. Resultado contrastado de nuevo el 24/10, incluyendo logs de los jobs:

| Comprobación remota | Resultado |
| --- | --- |
| pytest, PostgreSQL y Redis | 110 tests pasados; cobertura de líneas y ramas 93,54 %, mínimo 85 % |
| Playwright Chromium | Cinco escenarios pasados |
| Calidad | Ruff, formato, mypy, contrato hexagonal, tipos y formato web correctos |
| Dependencias | Auditoría base y npm satisfactorias; extra `evals` con dos excepciones únicas revisadas, sin avisos inesperados |
| Docker | Caché concurrente/no root, Ragas aislado, topología de producción con CA local y dump/restauración comprobados |
| ML CPU | Adaptadores reales con modelos pequeños de pesos aleatorios y red deshabilitada |

Además de la ampliación funcional, el merge contiene el tratamiento de `WorkflowBusy`/`WorkflowNotReady` hasta veinte intentos, diagnósticos acotados, rechazo 403 de tokens no ASCII, secreto obligatorio del receptor en producción y correcciones de dependencias. El lock de este SHA fija certifi 2026.10.19, pypdf 6.21.2 y Pillow 13.0.0; se cita el lock, no los títulos de los commits.

La cobertura anterior de 104 tests/93,58 % se conserva debajo como evidencia histórica del 18/10. Estos resultados no prueban inferencia real de Gemini, calidad de recuperación sobre datos de clientes, un receptor OTLP externo ni producción pública. No había una ejecución de publicación de imágenes para este merge ni despliegues registrados al contrastar Actions el 24/10. El [plan de operación pública](plan-operacion-publica.md) identifica las evidencias pendientes.

## Ampliación de resolución operativa — 18 de octubre de 2026

Validación local sobre Ubuntu WSL2 con Docker Engine. Se conservó una copia de la base de la aplicación antes de aplicar `0002`. La actualización mantiene los casos y la auditoría anteriores; la suite usa bases temporales independientes.

| Comprobación ejecutada | Resultado |
| --- | --- |
| `make test` | 104 tests pasados; 93,58 % de cobertura de líneas y ramas, mínimo requerido 85 % |
| `make check` | Ruff, formato, mypy, contrato hexagonal y configuración Compose correctos |
| Web | Typecheck, Prettier y build Next.js correctos; auditoría npm sin vulnerabilidades conocidas |
| `make e2e` | Cinco escenarios Chromium pasados, sin reintentos en la ejecución final: cliente/agente/CSV/webhook, administrador, aprobación, rechazo y vista móvil |
| Migración real `0001 → 0002` | Caso, auditoría y exportación histórica conservados; no se inventa archivo para una finalización simulada antigua |
| Conversación y permisos | Aislamiento entre clientes, notas privadas excluidas del modelo, roles revocados, política vigente y digest de propuesta comprobados |
| Recuperación | Respuesta HTTP perdida después de persistir recibo, entrega concurrente, trabajo agotado y reapertura con propuesta idéntica cubiertos por regresiones |
| Ragas sobre dos casos del stack local | CSV y webhook: `ToolCallAccuracy=1`, estado esperado y efectos persistidos verificados; sin juez externo |
| Docker de producción | Receptor privado incluido, HTTPS mediante CA local, disponibilidad tras restaurar PostgreSQL y marcador restaurado correctamente |
| Dependencias opcionales de evaluación | Cero avisos inesperados; se mantiene el único aviso revisado, el de DiskCache 5.6.3 (el de Ragas quedó corregido en 0.4.4) |

Los informes regenerables de esta ampliación son `reports/resolution-tests.log`, `reports/coverage.xml`, `reports/resolution-e2e.log`, `reports/resolution-*-evaluation.json` y `reports/production-smoke.json`. Contienen evidencia local y no se versionan. La [guía operativa](resolucion-operativa.md) explica cómo repetir los recorridos y las evaluaciones.

Ragas se ha ejecutado con su implementación real para las operaciones registradas. Las métricas con juez —fidelidad, objetivo y recuperación— se comprueban usando respuestas simuladas del SDK, sin consumir Gemini. No se atribuyen estas puntuaciones a la calidad de un LLM. El stack conserva la configuración local: proveedor demo y reranker CrossEncoder instalado; disponer de la clave no activa Gemini automáticamente. No se ha conectado por SSH ni desplegado Hetzner.

## Evidencia histórica

Validación inicial realizada el 11 de octubre de 2026 en Ubuntu 24.04 WSL2 con Docker Engine nativo. La suite Python, la arquitectura y la integración de Ragas se volvieron a comprobar el 12 de octubre. Las pruebas de embeddings con pesos reales corresponden a la entrega inicial. Esta página describe comprobaciones ejecutadas, no una certificación de producción.

El 15 de octubre se volvió a validar localmente la combinación de las actualizaciones de Dependabot con Ragas: 84 tests y 94,25 % de cobertura, mypy 2.4.0, typecheck y build Docker con TypeScript 7.0.2. Sentence Transformers 6.1.0 pasó el smoke de los adaptadores reales con modelos pequeños de pesos aleatorios, sin red. Es una comprobación de compatibilidad; la prueba de calidad limitada de E5 de la tabla sigue correspondiendo al 11 de octubre.

La revisión encontró una carrera al inicializar el volumen compartido de modelos, visible en la [CI del merge de Ragas](https://github.com/jaisato/supportops-ai/actions/runs/38691882970). La imagen ahora contiene el directorio de caché vacío y con propietario UID 10001. La regresión local comprobó tres volúmenes nuevos con cuatro contenedores simultáneos por volumen. Esta prueba y el extra `ml` tienen comprobaciones permanentes en CI, descritas en [Pruebas](pruebas.md).

| Comprobación | Resultado observado |
| --- | --- |
| Backend, despliegue y Ragas, con PostgreSQL y Redis reales | 84 tests pasados; 94,25 % de cobertura total de líneas y ramas |
| Ragas Faithfulness | Algoritmo real e integración GenAI/Instructor comprobados con SDK simulado; informe probado sobre recuperación PostgreSQL real |
| Dominio | 100 % en el informe de cobertura |
| Arquitectura | Contrato de capas de import-linter conservado; mypy estricto del núcleo sin errores |
| Ruff | Lint y formato correctos |
| Chromium | 3 escenarios pasados: aprobar, rechazar/buscar y vista móvil |
| Producción en entorno local aislado | Caddy con TLS local, API disponible y restauración de un marcador comprobada |
| Cliente SSH configurable | Prioridad argumentos > entorno > fichero; modo `--check` sin acceso a red; contenido del fichero nunca ejecutado |
| Embeddings reales CPU | E5 multilingüe devuelve 384 dimensiones y ordena primero el documento pertinente en un smoke test de dos documentos |
| Evaluación demo, 50 casos test | Categoría 100 %, acción 92 %, argumentos 98 %, Category Hit@5 87,5 %, cero infracciones de la política comprobada |
| Auditoría Python con extra ML | Sin vulnerabilidades conocidas encontradas; paquete local y variante CPU de torch no auditables en PyPI |
| Auditoría del extra evals (12/10) | Dos avisos únicos revisados, Ragas y DiskCache; cero avisos inesperados. Excepciones por aviso/paquete/versión documentadas |
| Auditoría npm | Sin vulnerabilidades conocidas encontradas |

Los informes regenerables están en `reports/` y en los artefactos de GitHub Actions. Las métricas demo corresponden a reglas y hashing sobre un corpus sintético con plantillas. No son una medición de Gemini, de rendimiento bajo carga ni de calidad sobre consultas reales de clientes.

No se han usado claves para llamar a Gemini ni al juez externo. La métrica y los adaptadores de Ragas son reales en los tests; se simula únicamente la respuesta externa de GenAI. Esas puntuaciones de fixtures no miden la calidad de Gemini. Los embeddings sí se ejecutaron con pesos reales en CPU. No se ha validado un receptor OTLP externo ni se ha conectado un SaaS comercial.

Por petición del usuario, el despliegue de Hetzner queda preparado para `https://supportops-ai.jasato.com`, sin establecer ninguna conexión SSH. El destino se configura con `SUPPORTOPS_SSH_TARGET` en el entorno o en `.env.deploy`. La prueba local de HTTPS no representa un certificado público emitido para ese subdominio.

El estado de CI y las referencias de imágenes se consultan directamente en [GitHub Actions](https://github.com/jaisato/supportops-ai/actions). Los resultados locales no se presentan como un resultado remoto de CI.
