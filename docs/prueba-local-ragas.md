# Probar SupportOps AI y evaluarlo con Ragas en local

Este recorrido usa Ubuntu WSL2, Docker Engine nativo y el repositorio en `~/projects/supportops-ai`. La aplicación usa PostgreSQL/pgvector para recuperar candidatos, un CrossEncoder para reordenarlos y Gemini para proponer la respuesta. Después, Ragas usa Gemini como juez para comprobar el soporte de la respuesta en las fuentes citadas.

Ragas se ejecuta desde la CLI o su contenedor de evaluación; no hay un botón de evaluación en la interfaz. Las peticiones de Gemini salen de tu equipo y consumen la cuota de tu cuenta. Los pasos de tests y el diagnóstico demo no necesitan llamadas al proveedor.

## 1. Configurar los modelos

```bash
cd ~/projects/supportops-ai
```

Conserva la clave que ya has escrito en `.env`. Para probar el flujo con IA real, establece estos valores:

```dotenv
SUPPORTOPS_PROVIDER=gemini
SUPPORTOPS_GEMINI_MODEL=gemini-3.8-flash
SUPPORTOPS_EMBEDDING_BACKEND=sentence-transformers
SUPPORTOPS_EMBEDDING_MODEL=intfloat/multilingual-e5-small
SUPPORTOPS_RERANKER_MODEL=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1
```

El modelo de Gemini debe estar disponible para tu clave. No sustituyas ni publiques `SUPPORTOPS_GEMINI_API_KEY`. El fichero `.env` está excluido de Git y del contexto de construcción Docker.

El [reranker multilingüe](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) se carga mediante `sentence_transformers.CrossEncoder` en CPU, con `trust_remote_code=False`. Reordena diez candidatos y conserva cinco para el analista. Puede utilizarse también con `SUPPORTOPS_EMBEDDING_BACKEND=hash`; el extra `ml` sigue siendo necesario.

Configurar una clave no cambia automáticamente `SUPPORTOPS_PROVIDER`. Si conservas `demo`, el analista usa reglas deterministas y Ragas juzgará esas respuestas, aunque el juez sí utilice Gemini.

## 2. Construir y arrancar el stack con ML

```bash
docker compose -f compose.yml -f compose.ai.yml up -d --build --wait --wait-timeout 600
docker compose ps
curl --fail --silent --show-error http://localhost:8091/api/health/ready
```

El endpoint debe indicar `status: ok`, `provider: gemini` y `embedding: sentence-transformers`. La imagen instala PyTorch CPU y Sentence Transformers; no necesitas CUDA. En el primer arranque se descargan los pesos, con un consumo adicional de red, RAM y disco. Los procesos comparten el volumen `model_cache`.

Si el arranque supera el tiempo de espera, consulta `docker compose logs --tail=80 api worker` para distinguir una descarga en curso de un error de configuración y repite el comando cuando termine. Con reranking o embeddings neuronales, `make up` (a través de `scripts/stack.py`) añade automáticamente el override `compose.ai.yml` cuando `.env` tiene modelos configurados; si invocas `docker compose` a mano, inclúyelo tú al reconstruir.

## 3. Cargar y reindexar la documentación demo

```bash
make seed
```

La carga prepara dos organizaciones, usuarios, documentación y exportaciones de demostración. Repetirla conserva las contraseñas y las exportaciones existentes, y vuelve a indexar las fuentes ficticias con el espacio vectorial actual. Si pasas de hashing a E5, este paso es necesario. Para documentos propios, vuelve a ingerirlos desde Conocimiento; el seed solo reindexa sus fuentes demo.

## 4. Ejecutar los tests sin consumir Gemini

```bash
make check-docker
make test-docker
```

Se ejecutan las comprobaciones de código/arquitectura y pytest con PostgreSQL y Redis reales. Las fixtures usan una base de datos temporal y Redis DB 15; la aplicación sigue conservando sus datos. El proveedor de los tests es simulado, incluida la respuesta externa utilizada por Ragas. La cobertura mínima exigida es 85 %; consulta `reports/htmlcov/index.html` o `reports/coverage.xml`.

Si tienes uv instalado, `make check` y `make test` son la alternativa. El lanzador de pytest excluye la clave y los modelos activos de `.env` para mantener los tests independientes de la configuración del usuario.

## 5. Probar una incidencia desde la web

1. Abre <http://localhost:3010> e inicia sesión como `supervisor@demo1.test`, usando `SUPPORTOPS_DEMO_PASSWORD` de tu `.env`.
2. Comprueba que la cabecera indica Gemini. Crea un caso sobre una exportación fallida E-104 y selecciona una exportación con estado `failed`.
3. Espera la propuesta. Esta investigación llama a Gemini; revisa la respuesta, las citas y la acción.
4. Aprueba la propuesta. En Operaciones, comprueba la exportación completada y el contador de ejecución. En Auditoría, comprueba la decisión y su resultado.
5. Crea otra incidencia y recházala para verificar la otra transición. Los datos del ejemplo son sintéticos, pero las operaciones generan archivos CSV, mensajes y recibos HTTP persistidos. La [guía de resolución operativa](resolucion-operativa.md) recorre los cuatro perfiles y permite evaluar esos resultados con Ragas.

Las pruebas automáticas de navegador se ejecutan con `make web-check` y `make e2e`. Actúan sobre el proveedor del stack: para repetir sus expectativas deterministas y evitar consumo de API, usa el stack con `SUPPORTOPS_PROVIDER=demo`. No cambies el proveedor mientras haya investigaciones pendientes.

## 6. Comprobar la recuperación con un diagnóstico sin llamadas al proveedor

```bash
mkdir -p reports
EVAL_INSTALL_ML=true LOCAL_UID=$(id -u) LOCAL_GID=$(id -g) \
  docker compose -f compose.yml -f compose.eval.yml run --build --rm \
  -e SUPPORTOPS_PROVIDER=demo evaluation \
  python scripts/evaluate.py --split test --limit 5 --output /app/reports/baseline-local.json
```

El proceso utiliza la recuperación PostgreSQL y el reranker configurados, pero fuerza el analista demo solo para esta ejecución. No calcula Ragas ni consume Gemini. Guarda métricas de clasificación, acción, argumentos y Category Hit@5. No crea tickets ni ejecuta acciones.

## 7. Ejecutar Ragas con cinco casos

```bash
EVAL_INSTALL_ML=true make evaluate-docker EVAL_LIMIT=5
```

`EVAL_INSTALL_ML=true` es necesario porque el evaluador reproduce también la recuperación con E5 y/o el reranker. Si se omite, la imagen de evaluación no incluye Sentence Transformers. La evaluación descarga sus pesos en `/tmp/huggingface`; ese contenedor no reutiliza el volumen de caché de API/worker y sus pesos no se conservan al finalizar.

El resultado se guarda en `reports/ragas.json`. Si `SUPPORTOPS_PROVIDER=gemini`, cada caso genera una respuesta con Gemini y Ragas realiza normalmente dos peticiones adicionales para respuestas con afirmaciones y fuentes. Los reintentos pueden aumentar el consumo. No se ejecutan operaciones de negocio ni se crean tickets.

Alternativa con uv y los dos extras explícitos:

```bash
uv run --frozen --extra evals --extra ml python scripts/local.py \
  python scripts/evaluate.py --ragas --allow-live-provider \
  --split test --limit 5 --output reports/ragas.json
```

`make evaluate` y `make evaluate-ragas` solicitan solo el extra `evals`; con ML activo utiliza una de las dos variantes anteriores.

## 8. Leer e interpretar el informe

```bash
python3 - <<'PY'
import json
from pathlib import Path
r = json.loads(Path('reports/ragas.json').read_text())
print(json.dumps({k: r[k] for k in (
    'cases', 'provider', 'model', 'embedding_space', 'reranker_model', 'evaluator', 'metrics'
)}, ensure_ascii=False, indent=2))
for row in r['results']:
    print(row['id'], row['ragas']['status'], row['ragas']['faithfulness'])
PY
```

Comprueba `provider: gemini`, el modelo, `reranker_model` y `evaluator.framework: ragas` para saber qué has medido. `metrics.ragas_faithfulness` es la media de las puntuaciones definidas; `ragas_scored_cases` y `ragas_unscored_cases` indican cuántos casos forman esa media. `no_evidence` y `undefined_score` se guardan como `null`, no como un éxito.

[Faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/) mide el soporte de las afirmaciones de la respuesta en los fragmentos citados, entre 0 y 1. Un resultado alto no acredita por sí solo relevancia, exhaustividad o corrección de la acción. El corpus tiene 50 casos de test sintéticos, sin un gold standard revisado por expertos; cinco casos sirven para comprobar el recorrido, no para establecer una conclusión de calidad.

`input_tokens` y `output_tokens` corresponden al analista; no incluyen el juez. La latencia de evaluación aparece aparte. Consulta el consumo total en tu cuenta de Gemini.

## 9. Ampliar a los 50 casos de test

Conserva primero el resultado anterior:

```bash
cp reports/ragas.json "reports/ragas-$(date +%Y%m%d-%H%M%S).json"
EVAL_INSTALL_ML=true make evaluate-docker EVAL_LIMIT=50
```

Compara ejecuciones con el mismo corpus, proveedor, modelos y partición. Para estudiar el efecto del reranker puedes repetir una ejecución con `SUPPORTOPS_RERANKER_MODEL` vacío, conservando ambos informes y el mismo espacio de embeddings.

## Errores habituales

| Síntoma | Comprobación |
| --- | --- |
| Falta `sentence_transformers` | Reconstruye el stack con `compose.ai.yml` y el evaluador con `EVAL_INSTALL_ML=true`. |
| La web sigue mostrando demo | Cambia `SUPPORTOPS_PROVIDER` y recrea los servicios; tener una clave no activa Gemini. |
| Falta el corpus o todas las fuentes desaparecen tras cambiar embeddings | Ejecuta `make seed` y vuelve a ingerir tus documentos propios. |
| Gemini devuelve 401/403 | Comprueba la clave y sus permisos localmente, sin publicarla. |
| Gemini devuelve 404 por modelo | Selecciona un modelo disponible para tu cuenta y vuelve a evaluar; el nombre es configurable. Si el modelo solo existe en `v1beta`, define `GOOGLE_GENAI_API_VERSION=v1beta` en `.env` y recrea los servicios ([Activar Gemini](ia-y-evaluacion.md#activar-gemini)). |
| Gemini devuelve 429 | Revisa cuota y límites de tu cuenta; reduce el lote y espera antes de repetir. |
| Faithfulness es `null` | Revisa el estado del caso y sus fuentes; no lo interpretes como cero ni como uno. |

Las limitaciones y excepciones de dependencias del evaluador se documentan en [IA y evaluación](ia-y-evaluacion.md). El despliegue de Hetzner es independiente de este recorrido local.
