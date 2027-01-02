# Pruebas, cobertura y CI

## Reproducción local

```bash
make up
make seed
make test-docker
make check-docker
make web-check
make test-ml
make e2e
bash scripts/smoke-production.sh
```

`make test-docker` construye el target `test` del Dockerfile. No necesita uv instalado en Ubuntu. La imagen ejecuta pytest como el UID/GID de tu usuario para que los informes sean editables. `make web-check` ejecuta Node 24 en Docker y prepara las dependencias del navegador. Playwright usa su imagen oficial con Chromium, red del host Linux y la misma versión bloqueada en npm: `scripts/e2e.sh` lee `@playwright/test` de `web/package.json` y lanza `mcr.microsoft.com/playwright:v<versión>-noble`. `tests/unit/test_e2e_playwright.py` comprueba esa alineación en `quality`, también en las PR.

Alternativa rápida con uv:

```bash
make check
make test
uv run --extra evals python scripts/local.py pytest tests/integration/test_workflow.py -v
```

El fichero `.env` local no se publica. `scripts/local.py` configura las URLs de las dependencias Docker. Si ejecutas pytest directamente sin esas URLs, las pruebas de integración se omiten; ese resultado **no sustituye** `make test` ni valida PostgreSQL.

Cuando el comando es pytest, el lanzador elimina la configuración de proveedor heredada del shell y de `.env`, fuerza demo/hashing, desactiva reranking y telemetría y excluye la clave de Gemini. Así `make test` conserva sus contratos deterministas aunque la aplicación local tenga IA real configurada. Las evaluaciones explícitas conservan el proveedor y los modelos de `.env`. El contenedor de `make test-docker` solo recibe las conexiones de pruebas.

## Niveles y riesgos que comprueban

| Nivel | Evidencia que aporta |
| --- | --- |
| Dominio | Transiciones, aprobación exacta, roles, aislamiento del actor, argumentos y digest |
| Ragas | Métrica Faithfulness real, adaptador asíncrono GenAI/Instructor con SDK simulado, puntuaciones completas/parciales/nulas, ausencia de fuentes, sin caché ni acceso a URLs y formato del informe sobre PostgreSQL |
| Contrato del proveedor | Esquema cerrado, citas inexistentes, herramientas inválidas y recuento de uso; SDK simulado |
| API + PostgreSQL + Redis | Cookie/CSRF, bloqueo de acceso, sesiones, límites, ingesta, búsqueda, métricas, cola SLA (solo equipo, aislamiento, filtros, orden, paginación y recuento SQL igual al dominio), RLS y auditoría sin edición |
| Flujo persistido | Reinicio, checkpoint anterior a la interrupción, rechazo, intentos, leases y aprobación concurrente |
| Idempotencia | Cuatro aprobaciones/ejecuciones concurrentes producen un efecto y un recibo |
| Administración | Migraciones repetidas, seed repetido, usuarios y bloqueo del seed en producción |
| Navegador | Login, crear/investigar/aprobar, rechazo, búsqueda de fuentes y pantalla móvil |
| Operación | Topología de producción independiente, HTTPS con CA local, dump y restauración que revierte un cambio conocido |
| Configuración SSH | Prioridad de argumentos/entorno/fichero, lectura sin ejecutar expresiones y validación `--check` sin invocar SSH ni SCP |
| ML opcional | Sentence Transformers y PyTorch CPU reales, embeddings normalizados de 384 dimensiones y reranking con pesos aleatorios locales, sin acceso a red |
| Caché de modelos | Tres volúmenes nuevos y cuatro contenedores concurrentes por volumen: inicialización y escritura como UID 10001 |

La fixture de integración crea una base `supportops_test_<aleatorio>`, aplica migraciones y checkpoints y usa el rol de runtime. Al terminar elimina **solo esa base**, nunca la base `supportops` con tus datos. Redis usa la base 15 para los tests. No ejecutes esta suite con URLs de producción.

## Cobertura

pytest-cov mide líneas y ramas de todo `src/supportops`; no elimina del denominador los adaptadores opcionales de ML o telemetría. El umbral es 85 %. Las herramientas, scripts de operación, TypeScript y migraciones no se suman a la cobertura Python: tienen comprobaciones específicas. mypy estricto se aplica al núcleo, no a todos los adaptadores de terceros.

- HTML: `reports/htmlcov/index.html`.
- XML para CI: `reports/coverage.xml`.
- Navegador: `web/playwright-report/index.html`, capturas y trazas en `web/test-results`.
- Diagnóstico demo: `reports/evaluation.json`.
- Evaluación Ragas: `reports/ragas.json` al ejecutarla con una clave real. Los tests simulados no generan un benchmark de calidad.
- Auditoría del extra Ragas: `reports/evals-audit.json`, incluyendo los avisos excepcionados.
- Aceptación de producción: `reports/production-smoke.json`.

Una cifra alta no prueba calidad del LLM, seguridad exhaustiva ni capacidad de carga. No se han definido SLOs de carga para tráfico público; los tiempos de demo se miden con reglas locales y corpus pequeño.

## GitHub Actions

`ci.yml` se ejecuta en pull request, al hacer push a `master` y mediante `workflow_dispatch`. En una PR se ejecuta `quality`; `integration` (regresiones de resolución y navegador incluidas) y `optional-ml` se omiten para reducir el coste y se ejecutan en la rama predeterminada y en lanzamientos manuales. Una PR verde por sí sola acredita las comprobaciones rápidas; reproduce la integración en local (`make up`, `make seed`, `make test`, `make e2e`) o lanza el workflow a mano antes de fusionar cambios que la afecten. No se necesitan claves de Gemini para estos checks.

Sus jobs:

1. **quality:** entorno uv bloqueado, Ruff, formato, mypy, límites de importación, `actionlint` sobre todos los workflows, regresiones de los controles de release/SSH sin mutaciones de red, pip-audit estricto del entorno base y auditoría del extra `evals` con excepciones versionadas; Node 24, TypeScript, Prettier y npm audit.
2. **integration:** construye el stack, carga datos, ejecuta pytest con cobertura mínima, Playwright, diagnóstico demo de 50 casos, construcción de la imagen Ragas y la prueba aislada de producción. Publica los informes como artefactos durante 14 días y recoge logs al fallar.
3. **optional-ml:** usa las mismas acciones de Buildx y construcción que producción, con `push: false`, para construir el extra `ml`. Ejecuta `scripts/smoke-ml.py` con red deshabilitada, filesystem de solo lectura y sin privilegios. Los modelos pequeños se generan dentro de `/tmp`; el resultado verifica compatibilidad de APIs, no calidad de búsqueda ni de Gemini.

`make test-ml` reproduce el tercer job en Docker. `python3 scripts/smoke-model-cache.py supportops-api:local` reproduce la regresión de concurrencia tras construir la imagen API. Solo elimina los contenedores y volúmenes temporales que crea. El directorio de caché de la imagen queda vacío y pertenece al usuario de runtime; Hugging Face crea sus subdirectorios al usarlos. Así se evita que Docker intente copiar simultáneamente el mismo subdirectorio a un volumen nuevo.

`images.yml` y `deploy.yml` usan `scripts/release-gate.py`. Consulta GitHub mediante `gh api`, pagina ejecuciones y jobs, y falla si no puede verificar los datos. Exige:

- Lanzamiento desde la rama principal, actualmente `master`, y SHA completo perteneciente a su historial.
- Última CI de ese SHA en la rama principal, con evento `push` o `workflow_dispatch`, finalizada satisfactoriamente. Una ejecución de PR no sirve como evidencia de release.
- `quality`, `integration` y `optional-ml` completados con éxito en ese intento. Los jobs omitidos, ausentes o duplicados no cuentan. Si se reejecuta una CI, usa **Re-run all jobs** para conservar evidencia completa del intento.
- Para desplegar: publicación satisfactoria de ese SHA con el job `publish-base` o `publish-ml`, según la variante pedida. Un intento posterior fallido de la misma variante bloquea el despliegue. Las publicaciones antiguas sin este nombre de variante no se aceptan como evidencia: se necesita una nueva release desde la rama principal con el workflow actualizado.

La publicación incorpora provenance, SBOM, etiqueta OCI de revisión y digests en el resumen de Actions. La imagen API opcional usa sufijo `-ml`. El despliegue comprueba además los manifiestos de ambas imágenes en GHCR antes de configurar SSH; utiliza manifiestos y scripts del SHA que se desplegará y el environment `production`. Ambos workflows siguen siendo manuales.

Para reproducir las comprobaciones rápidas sin publicar ni conectar al VPS:

```bash
make workflows-check
uv run --frozen pytest tests/unit/test_release_gate.py tests/unit/test_deployment_config.py
git fetch origin
python3 scripts/release-gate.py --repository jaisato/supportops-ai \
  --sha "$(git rev-parse origin/master)"
```

El último comando requiere autenticación de `gh` con lectura del repositorio y Actions; solo consulta GitHub. Debe haber terminado la CI completa del SHA consultado en `master`. Las ejecuciones históricas asociadas al nombre anterior de la rama no sustituyen esa evidencia. Para comprobar una release publicada, añade `--published --install-ml true` o `false`. Las pruebas unitarias simulan las respuestas de GitHub y cubren SHA/rama incorrectos, CI incompleta, reintentos fallidos, paginación y variantes. `make workflows-check` usa la [imagen oficial de actionlint 1.7.12](https://github.com/rhysd/actionlint/releases/tag/v1.7.12); el contenedor analiza YAML, expresiones y shell sin red. La primera descarga de esa imagen sí necesita acceso al registro.

Antes de fusionar cambios que afecten al flujo completo, se puede lanzar la integración manual sobre la rama de la PR, conservando la política de gasto:

```bash
gh workflow run ci.yml --ref NOMBRE_DE_LA_RAMA
gh run list --workflow ci.yml --branch NOMBRE_DE_LA_RAMA
```

No publiques hasta que la CI del commit fusionado en la rama principal también haya terminado. La CI manual de la rama de la PR sirve para la revisión; la de la rama principal acredita el SHA de release. Las protecciones de rama y revisores del environment deben configurarse en GitHub según el plan contratado; un fichero YAML no acredita que estén habilitadas.

Los tests usan el paquete Ragas instalado y su algoritmo real; solo se simula la llamada externa a Gemini. No necesitan secretos de proveedor en CI. `make audit-evals` falla ante avisos no contemplados o corregibles; las excepciones revisadas se describen en [IA y evaluación](ia-y-evaluacion.md).

Para auditar localmente con el mismo aislamiento que CI:

```bash
uv sync --frozen                  # Deja únicamente el entorno base y desarrollo
uv run --no-sync pip-audit       # Sin excepciones
make audit-evals                 # Instala y audita el extra opcional de Ragas
```

`uv run` por sí solo puede conservar paquetes adicionales de una sesión previa. Usa la sincronización explícita para no confundir los avisos conocidos del extra `evals` con los del entorno base. No cambies el entorno mientras otra suite Python esté ejecutándose.

Las acciones se fijan por commit y Dependabot propone actualizaciones mensuales de uv, npm, Docker y Actions. Eso no implica que una actualización pueda aceptarse sin volver a ejecutar la suite. Los contenedores base se actualizan dentro de sus tags de versión; para reconstrucción binaria estricta, conserva los digests de las imágenes publicadas.

## Diagnosticar un fallo de navegador

```bash
# Repite la suite después de levantar y sembrar el stack.
make e2e
# Abre web/playwright-report/index.html en un navegador.
```

La suite guarda traza y captura al fallar. Los tests usan el worker real y esperan estados observables; no cambian directamente los estados por SQL. Los casos sintéticos creados por E2E quedan en la organización demo y pueden verse en la interfaz. No uses la suite contra producción.

## Resolución operativa

La [guía de producto](resolucion-operativa.md#pruebas) describe los escenarios añadidos: clientes de una misma organización, conversación privada/pública, permisos por asignación, CSV real, recibos HTTP, respuesta perdida, reapertura y RAGAS sobre efectos registrados. El receptor de las pruebas usa HTTP real en un puerto local temporal y la base de tests.
