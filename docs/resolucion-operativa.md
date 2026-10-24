# Resolver un caso completo en SupportOps AI

SupportOps representa el equipo de soporte de un SaaS B2B que genera informes. El cliente tiene un problema con su informe, soporte investiga, propone una solución y ejecuta operaciones con efectos verificables. Los datos del ejemplo son sintéticos; la conversación, el archivo CSV, la entrega HTTP y sus recibos se persisten realmente.

## Montaje y actualización en Ubuntu WSL2

```bash
cd ~/projects/supportops-ai
make up
make seed
```

`make up` conserva `.env`, incorpora un secreto independiente para el receptor privado si falta, y selecciona `compose.ai.yml` cuando hay reranking o embeddings neuronales configurados. No cambia el proveedor ni la clave de Gemini. La migración `0002` añade campos y tablas sin borrar casos ni auditoría. Las exportaciones históricas marcadas como completadas conservan su estado: no se les inventa un archivo.

La web está en <http://localhost:3010> y OpenAPI en <http://localhost:8091/api/docs>. El nuevo servicio `receiver` solo escucha en la red privada de Compose. Comparte PostgreSQL y sus recibos entran en el backup habitual. No requiere un puerto público ni otro servicio externo.

Las cuatro cuentas de cada organización usan la contraseña local `SUPPORTOPS_DEMO_PASSWORD`. No copies esa contraseña a documentación, commits ni comandos publicados.

| Cuenta demo 1 | Responsabilidad |
| --- | --- |
| `customer@demo1.test` | Sus informes y sus casos; mensajes públicos y confirmación |
| `operator@demo1.test` | Asumir casos libres, investigar y resolver dentro de la política |
| `supervisor@demo1.test` | Asignar equipo, resolver excepciones y recibir escalados |
| `admin@demo1.test` | Configurar límites, habilitar la integración y cambiar roles |

También existen las cuatro cuentas de `demo2.test`, aisladas de demo 1. El administrador no puede aprobar operaciones por el hecho de ser administrador. Un cambio de rol invalida las sesiones del miembro afectado y se comprueba de nuevo antes de ejecutar cualquier autorización pendiente.

## Primera demostración: problema → CSV → confirmación

1. Entra como **customer**. En **Operaciones**, introduce un título y pulsa **Crear informe de ejemplo**. El ejemplo comienza con un error E-104 reproducible y dos registros sintéticos.
2. Pulsa **Solicitar ayuda con este informe**. Se crea el caso vinculado al informe del cliente; no es posible vincular el de otro cliente.
3. Cierra sesión y entra como **operator**. Abre ese caso y despliega **Asignación y prioridad**. Pulsa **Guardar asignación** para asumirlo. No puedes apropiarte del caso de otro agente.
4. Revisa la propuesta, las fuentes y **Cómo se ha investigado este caso**. La investigación consulta hechos operativos, conversación y documentación. Si el proveedor es `demo`, sigue siendo una decisión por reglas explícitamente identificada.
5. Añade una **Nota interna**. No será visible para el cliente ni se enviará al modelo que redacta la respuesta pública. Puedes editar la respuesta propuesta; eso produce un nuevo digest y deja sin validez cualquier decisión sobre la versión anterior.
6. Pulsa **Aprobar y ejecutar**. El operador puede hacerlo porque tiene asignado el caso y la exportación entra en los límites. El worker genera el CSV, calcula SHA-256, comprueba el archivo y publica el mensaje de resolución.
7. Entra de nuevo como **customer**. Abre el caso, descarga el CSV y comprueba sus dos filas. Solo verás los mensajes públicos. Pulsa **Confirmar resolución**.

La confirmación del cliente es distinta de la resolución técnica. El cliente puede reabrir el caso; se crea un nuevo ciclo de investigación sin borrar conversación, operaciones ni auditoría.

Cada ciclo tiene su propia clave de ejecución: repetir una entrega del mismo trabajo no duplica mensajes, pero una nueva resolución tras reabrir sí queda registrada. La clave externa del webhook sigue vinculada a la versión del archivo para no duplicar su entrega.

## Segunda demostración: entrega HTTP y recuperación

Desde el informe generado, pulsa **Solicitar entrega a la integración**. El agente asume el nuevo caso y revisa la propuesta `retry_webhook`. Tras autorizarla:

1. El adaptador envía `report.ready`, el ID del informe y su SHA-256 al receptor privado. No envía el CSV ni el texto de la incidencia.
2. El receptor guarda un recibo bajo una clave estable derivada de organización, informe y versión del archivo.
3. El adaptador consulta ese recibo por HTTP antes de marcar la entrega como realizada.
4. La interfaz muestra **Notificación: Recibida** y el identificador del recibo.

El secreto del receptor se configura en el servidor; el modelo y los usuarios no eligen URLs ni credenciales. Es una integración local de ejemplo, no una conexión con un SaaS comercial.

Si se pierde la respuesta después de aceptar la entrega, el reintento recupera el mismo recibo. Una transacción de PostgreSQL no puede deshacer una petición HTTP: la idempotencia y la lectura del recibo resuelven ese límite explícitamente. Los fallos ordinarios tienen un límite de cinco intentos; los marcadores transitorios de bloqueo o checkpoint pendiente amplían el límite a veinte, como describe [la recuperación](arquitectura.md#transacciones-y-recuperación). Al agotarse el límite, se guarda un trabajo de recuperación en la outbox. Este prepara una nueva propuesta de escalado, pendiente de autorización; no afirma que una operación de resultado incierto no haya ocurrido.

## Información incompleta y escalado

Un caso E-104 sin informe vinculado propone **Pedir información**. Al ejecutar la propuesta, se publica la pregunta y el caso queda **Esperando al cliente**. El cliente puede responder, vincular uno de sus informes y pulsar **Investigar con la nueva información**. El nuevo ciclo utiliza la conversación reciente y vuelve a consultar el estado operativo.

El agente también puede cambiar una propuesta pendiente a responder, pedir información o escalar. No puede sustituir por texto libre el ID del recurso operativo. Un escalado asigna realmente el caso a un supervisor de la organización, equipo `engineering`, prioridad alta y plazo de cuatro horas. Si no existe un supervisor configurado, no se declara completado el escalado.

## Política de ejecución

El administrador configura la política en **Organización**:

- Número máximo de filas para un reintento autorizado por soporte: 1.000 por defecto.
- Número máximo de reintentos de soporte: uno por defecto.
- Habilitación de la integración de notificaciones.

El operador necesita tener el caso asignado. El supervisor puede revisar operaciones que superan los límites del operador; el límite técnico del ejemplo es de 10.000 filas. Desactivar la integración impide también su ejecución por un supervisor. La política y el rol se vuelven a comprobar al ejecutar, de modo que una aprobación previa no conserva permisos revocados.

Los plazos son fechas persistidas y se muestran como vencidos en la interfaz. No hay envío de correo, avisos programados de SLA ni cambios automáticos de prioridad. Los mensajes se publican en el portal del cliente.

## Qué se ejecuta dentro del sistema

```mermaid
sequenceDiagram
  actor C as Cliente
  participant API as API y casos de uso
  participant DB as PostgreSQL
  participant W as Worker y LangGraph
  actor A as Agente de soporte
  participant OP as Operaciones
  C->>API: Crear caso sobre su informe
  API->>DB: Caso + trabajo de investigación + auditoría
  W->>DB: Estado del informe, conversación y documentos
  W->>W: Propuesta demo/Gemini y restricciones
  W->>DB: Guardar propuesta y pausar
  A->>API: Asignar, revisar/editar y autorizar digest
  API->>DB: Aprobación + trabajo de reanudación
  W->>API: Revalidar digest, rol y política
  W->>OP: Generar CSV o entregar notificación
  OP->>DB: Resultado comprobado y mensaje público
  C->>API: Descargar y confirmar resolución
```

El proceso es acotado: lectura de herramientas conocidas, propuesta estructurada, revisión humana y ejecución verificable. La IA no tiene shell, acceso SQL libre ni autorización para inventar herramientas. Las nuevas investigaciones se producen al reabrir o aportar datos; no se presenta este diseño como un agente autónomo general.

## Pruebas

```bash
make check
make test
make web-check
make e2e
```

Alternativa Python enteramente en Docker: `make check-docker` y `make test-docker`. Las pruebas de integración crean una base temporal y no vacían la base de la aplicación. Las pruebas E2E sí crean casos sintéticos visibles en demo 1.

La regresión `tests/integration/test_resolution.py` comprueba el CSV y su integridad, aislamiento entre clientes de una misma organización, notas privadas, digest obsoleto, edición, asignación, roles revocados, política modificada, conversación con varias investigaciones, escalado y receptor HTTP real. Simula además pérdida de respuesta después de persistir el recibo para comprobar la recuperación sin duplicados.

`web/tests/resolution.spec.ts` usa el navegador y los workers reales: cliente → agente → descarga → confirmación → entrega HTTP. `reports/coverage.xml`, `reports/htmlcov/` y `web/playwright-report/` recogen los resultados.

## Evaluar un caso real con RAGAS

Las evaluaciones no crean casos ni ejecutan acciones. Primero resuelve un caso y copia sus UUID completos desde la API o la interfaz. El ID de demo 1 es `00000000-0000-4000-8000-000000000001`.

### Operación y resultado, sin consumir Gemini

```bash
uv run --frozen --extra evals python scripts/local.py python scripts/evaluate-resolution.py \
  --organization 00000000-0000-4000-8000-000000000001 \
  --case UUID_DEL_CASO \
  --expected-action retry_export \
  --expected-export UUID_DEL_INFORME
```

`ToolCallAccuracy` de Ragas compara la operación registrada y sus argumentos con la expectativa que has proporcionado. Además se comprueba que existe el mensaje público y que el contenido descargable coincide con SHA-256. El resultado se guarda en `reports/resolution-evaluation.json`. El comando termina con código 1 si no acredita el resultado esperado. No necesita cargar embeddings ni el reranker.

`ragas_tool_call_accuracy=1` no implica `business_goal_verified=true`: una operación registrada correctamente cuyo archivo se haya dañado debe fallar la comprobación de negocio. Las pruebas comprueban expresamente esta diferencia.

Si un caso tiene varias operaciones por reaperturas, usa `--expectations reports/expected-calls.json` en lugar de `--expected-action` y `--expected-export`:

```json
[
  {"name": "ask_customer", "args": {}},
  {"name": "retry_export", "args": {"export_id": "UUID_DEL_INFORME"}}
]
```

### Juez Gemini: objetivo, fidelidad y recuperación

Añade al comando anterior:

```bash
  --ragas-judge --allow-live-provider \
  --reference 'El cliente dispone del CSV solicitado y ha recibido un mensaje con el resultado.' \
  --reference-answer 'La exportación E-104 fallida admite reintento y comprobación del archivo generado.'
```

Esta variante **consume API** y transmite al juez la conversación pública del caso, los resultados y los textos necesarios para evaluar la respuesta. Usa casos locales sintéticos. La clave se lee de `.env`, nunca de argumentos ni del informe generado. Las pruebas automatizadas sustituyen únicamente la respuesta externa del SDK; no miden la calidad de Gemini.

- `Faithfulness`: fidelidad de la propuesta a las evidencias citadas.
- `AgentGoalAccuracyWithReference`: valoración del objetivo conversacional frente a `--reference`.
- `ContextPrecision` y `ContextRecall`: recuperación frente a `--reference-answer`, utilizando los fragmentos guardados durante la última investigación. Sin una respuesta de referencia, estas métricas quedan sin puntuación.
- `business_goal_verified`: comprobaciones deterministas de efectos persistidos; independiente del juez.

Las referencias del ejemplo están redactadas para explicar el uso. Debes revisarlas antes de utilizar las puntuaciones como benchmark. No hay un conjunto de producción validado por expertos ni una medición de calidad de modelo acreditada por los tests.

El corpus sintético anterior se mantiene con una corrección de contrato: los casos de exportación sin informe vinculado esperan `ask_customer`. Su objetivo es pedir el dato que falta antes de actuar. Las expectativas de los demás casos no se han cambiado para mejorar puntuaciones.

En Docker, construye el evaluador con `docker compose -f compose.yml -f compose.eval.yml build evaluation` y ejecuta el mismo script con `docker compose -f compose.yml -f compose.eval.yml run --rm evaluation python scripts/evaluate-resolution.py ... --output /app/reports/resolution-evaluation.json`. Para casos ya guardados, este evaluador no necesita el extra ML. El evaluador anterior de corpus sigue disponible con `make evaluate` y `make evaluate-docker`.

Fuentes oficiales consultadas: [interrupciones de LangGraph](https://docs.langchain.com/oss/python/langgraph/interrupts), [métricas de agentes de Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/agents/). Las firmas se contrastan también con Ragas 0.4.3 instalado y bloqueado en el proyecto.

## Producción

La topología de producción incluye el receptor privado y el secreto `SUPPORTOPS_WEBHOOK_SECRET`. `scripts/production.sh` y `scripts/restore.sh` contemplan ese proceso. Los archivos CSV y recibos se guardan en PostgreSQL, por lo que el backup habitual los incluye. La prueba aislada de producción valida HTTPS local y restauración; no despliega Hetzner. El destino SSH continúa siendo una variable de entorno que debes configurar explícitamente.
