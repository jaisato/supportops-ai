# DDD y arquitectura hexagonal

## Alcance del dominio

SupportOps AI es un monolito modular con procesos de API y trabajadores separados. Se priorizan transacciones y reglas explícitas sobre microservicios. Los contextos lógicos son **gestión de casos**, **conocimiento**, **operaciones del SaaS**, **identidad** y **auditoría**. Comparten PostgreSQL; no se presentan como servicios distribuidos independientes.

Gestión de casos contiene el dominio rico: `Ticket` es raíz de agregado; `Proposal`, `Evidence`, `Principal`, `Action`, `Role` y `Status` expresan valores y reglas. Conocimiento y operaciones se acceden mediante puertos. Identidad se implementa como servicio de infraestructura alrededor de sesiones y usuarios, sin inventar un agregado complejo para autenticación.

## Regla de dependencias

```text
entrypoints -> infrastructure -> application -> domain
```

`domain` usa la biblioteca estándar. `application` define `Protocol` para `TicketRepository`, `KnowledgeRepository`, `UnitOfWorkFactory`, `Operations`, `CaseRepository`, `Analyst`, `Embedder` y `Reranker`. La infraestructura implementa estos contratos. `Container` es la raíz de composición. Cambiar Gemini por otro proveedor requiere implementar `Analyst`, no modificar `Ticket`.

Los DTO de Pydantic pertenecen a la API; las filas ORM pertenecen a infraestructura. El agregado no hereda de SQLAlchemy ni de Pydantic. La CI comprueba las importaciones y aplica mypy estricto al dominio y los casos de uso.

## Estados y aprobación

```mermaid
stateDiagram-v2
  [*] --> new
  new --> awaiting_approval: investigación y propuesta
  awaiting_approval --> approved: agente autorizado aprueba digest
  awaiting_approval --> rejected: agente autorizado rechaza digest
  approved --> resolved: reply o retry_export verificado
  approved --> escalated: create_escalation verificado
  approved --> waiting_customer: ask_customer publica pregunta
  resolved --> confirmed: cliente confirma
  waiting_customer --> new: datos aportados y nueva investigación
  confirmed --> new: reapertura con nuevo ciclo
```

La propuesta contiene categoría, respuesta, acción, argumentos, fuentes y metadatos del proveedor. Su digest SHA-256 se calcula sobre una serialización canónica de todo ese contenido. Una aprobación de una propuesta antigua no sirve para otra. La decisión exige mismo tenant, estado admisible y autorización contextual: supervisor, o agente asignado dentro de la política. El administrador configura los límites, sin permiso implícito de aprobación.

`Command(resume=True)` de LangGraph **no autoriza** una operación: el caso de uso consulta de nuevo el agregado en PostgreSQL. Las operaciones propuestas esperan una autorización humana, incluidas las respuestas; las habituales pueden autorizarlas los agentes asignados. Rechazar termina el flujo sin ejecutar la acción.

## Transacciones y recuperación

1. Crear un caso guarda el agregado y el trabajo `analyse` en la misma transacción. No existe una ventana entre guardar el caso y registrar que necesita procesamiento.
2. Beat consulta la outbox y publica IDs en Redis. Los trabajadores reclaman el trabajo con bloqueo de fila, número de intento y lease de 240 segundos.
3. Un advisory lock por organización/caso serializa las ejecuciones del grafo. El límite duro del proceso es 210 segundos, menor que el lease.
4. La consulta documental y la inferencia suceden fuera de las transacciones que bloquean el agregado. Al guardar la propuesta se vuelve a cargar el caso con bloqueo.
5. LangGraph guarda checkpoints en PostgreSQL y se interrumpe para revisión. La aprobación y el trabajo `resume` se guardan en una transacción.
6. Ejecutar bloquea el caso y valida su estado y digest. El CSV, su hash, el mensaje público, la operación y la auditoría se confirman en una transacción. Una entrega HTTP tiene un efecto externo: el receptor conserva una clave idempotente y un recibo consultable para reconciliar reintentos.

Un mensaje puede entregarse más de una vez. El diseño produce un único efecto operativo mediante clave tenant/caso/ciclo/digest y restricciones de base de datos; no afirma entrega exactamente una vez en Redis. Un lease expirado vuelve a ser elegible. La espera crece exponencialmente hasta 60 segundos. El límite es cinco intentos para fallos ordinarios y veinte cuando el fallo es `WorkflowBusy` (otro trabajo conserva el lock) o `WorkflowNotReady` (el análisis todavía no creó el checkpoint). Se usa el contador de intentos del trabajo, no dos contadores independientes. Al agotarlo, se registra la recuperación para preparar un escalado sin autorización heredada.

`describe()` conserva la clase del error y, cuando procede, el código HTTP, el marcador transitorio o el mensaje acotado de un error del dominio. Los logs incluyen IDs, tipo de trabajo, intento y condición transitoria; no guardan el cuerpo de una respuesta del proveedor ni credenciales. El receptor compara tokens como bytes y devuelve 403 también ante un token no ASCII inválido.

Las pruebas cubren reinicio después de investigar, aprobaciones concurrentes, entrega duplicada y el punto de fallo entre confirmar la propuesta e interrumpir el grafo. El adaptador HTTP aplica ese contrato al receptor privado de ejemplo. La atomicidad de PostgreSQL no abarca una API remota.

## Aislamiento y autorización

- El tenant proviene de la sesión autenticada. No se acepta un tenant proporcionado por un ticket, un documento o el LLM.
- Cada unidad de trabajo establece `app.tenant_id` localmente a la transacción y añade filtros explícitos. Las tablas de negocio tienen RLS con `FORCE ROW LEVEL SECURITY`.
- El rol de ejecución `supportops_app` no es superusuario ni propietario de las tablas. La contraseña del propietario solo llega al contenedor de migración.
- Usuarios y tenants forman el directorio de identidad del servicio; las tablas internas de checkpoints son infraestructura de confianza, sin acceso directo de clientes. RLS no constituye aislamiento entre procesos que ya poseen las credenciales internas.
- El usuario de la aplicación puede insertar auditoría pero no actualizarla ni borrarla. El administrador de PostgreSQL sigue pudiendo modificarla; no es un registro criptográficamente inmutable.
- Las sesiones son tokens opacos, aleatorios, con hash almacenado en base de datos. La cookie es HttpOnly, SameSite Strict y Secure en producción. Las mutaciones exigen token CSRF y validan el origen cuando existe.
- Argon2 protege las contraseñas. Redis limita intentos por identificador de cuenta. El límite por cuenta no sustituye una protección de red contra ataques distribuidos.

## Conocimiento y límites de confianza

La ingesta admite texto y PDF textual acotado: 2 MB por petición, hasta 50 páginas, sin OCR. Se fragmenta con 1.200 caracteres y solapamiento de 200; una ingesta completa sustituye una fuente de forma atómica. Los fragmentos ya citados se conservan como snapshots dentro de la propuesta aunque el manual cambie.

Las consultas filtran primero organización y espacio vectorial. Se combinan rankings vectoriales y full-text español con RRF (`1/(60+rank)`) y luego un reranker opcional selecciona cinco fragmentos. Se usa distancia exacta, razonable para el corpus pequeño. Escalar a millones de fragmentos requeriría evaluar índices, selectividad y el efecto de RLS antes de cambiar a ANN.

Los textos se marcan como datos no confiables en la instrucción del proveedor. El modelo solo devuelve categorías/acciones de un esquema cerrado y IDs de fragmentos entregados. El código verifica referencias, obtiene el identificador de exportación del caso y obliga a escalar si la operación propuesta carece de soporte o incumple sus precondiciones. Pedir información puede hacerse sin fuentes; los cambios de permisos se escalan. Esto limita las acciones disponibles; no demuestra inmunidad universal frente a prompt injection.

## Conversación, operaciones y política

`CaseService` gestiona asignación, mensajes, propuestas editables, reapertura y confirmación mediante puertos. `ResolutionPolicy` y las transiciones viven en dominio. `Cases` y `ReportOperations` son adaptadores PostgreSQL/HTTP. Los ciclos generan claves de checkpoint y outbox distintas, conservando el historial. Los trabajos obsoletos no ejecutan un ciclo nuevo. Al agotar reintentos, el trabajo de recuperación se registra junto al fallo en la outbox y crea una propuesta de escalado sin autorización heredada.

Los límites de cliente se aplican por solicitante/propietario además del tenant; las notas internas y los datos de investigación no salen al portal del cliente. Los fragmentos recuperados se conservan en la investigación para evaluar el contexto original. La [guía funcional](resolucion-operativa.md) detalla los contratos de las operaciones y sus límites.
