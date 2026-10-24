# Plan para completar la operación pública de SupportOps AI

Fecha de planificación: 24 de octubre de 2026. Destino previsto: Ubuntu 24.04 en Hetzner, `https://supportops-ai.jasato.com`. El alcance es operar este servicio públicamente y completar sus dependencias operativas. No supone desplegar ahora ni crear servicios externos. SSH sigue preparado mediante `SUPPORTOPS_SSH_TARGET`; no se guardan direcciones, contraseñas ni claves en este plan.

## Punto de partida

La rama principal de GitHub es `codex/initial-implementation`. La PR #28 está fusionada en `b549238`. Los flujos de cliente, agente, supervisor y administrador, CSV persistido, recibos HTTP, recuperación, autorización y evaluación con Ragas están implementados. Véanse [producto](resolucion-operativa.md), [arquitectura](arquitectura.md) y [evidencia](validacion.md).

Hay Compose de producción, Caddy, migraciones, dump/restauración y despliegue SSH manual. La CI completa del merge pasó con 110 tests, 93,54 % de cobertura y cinco escenarios de navegador. Esto acredita el código y la topología probada localmente, no un servicio público ni calidad de Gemini. La evaluación operativa sin juez acredita las operaciones registradas del escenario.

Esta actualización añade validación de workflows y controles de release por SHA, jobs completos y variante de imagen; conserva el ahorro de Actions en las PR. El backlog siguiente sigue pendiente salvo que se registre evidencia de su ejecución. Las estimaciones son orientativas de trabajo técnico, excluyendo esperas de proveedores, DNS y decisiones del propietario.

## Secuencia y dependencias

| Fase | Prioridad / esfuerzo orientativo | Depende de | Resultado verificable |
| --- | --- | --- | --- |
| 1. Release y evaluación | P0 / 1–2 días | CI de esta actualización fusionada | Imágenes y configuración trazables; evaluación apropiada al modo que se publicará |
| 2. Infraestructura y secretos | P0 / 0,5–1 día | Acceso del propietario a Hetzner/DNS | VPS preparado, puertos comprobados, identidad SSH y secretos disponibles |
| 3. Copias y recuperación | P0 / 1–2 días | Fase 2; destino externo elegido | Copia cifrada fuera del VPS y restauración demostrada |
| 4. Observabilidad y capacidad | P0 / 1–2 días | Entorno de ensayo con datos sintéticos | Alertas comprobadas y límites medidos |
| 5. Salida pública | P0 / 0,5–1 día | Fases 1–4 y decisión de publicar | HTTPS público y caso completo validados con registro de release |
| 6. Mantenimiento | P1 / periódico | Fase 5 | Actualizaciones, simulacros y retención operativa |

Fases 1 y 2 pueden prepararse en paralelo. Las fases 3 y 4 pueden probarse en un entorno aislado antes de permitir usuarios. No hace falta Kubernetes ni dividir el monolito para cerrar estos requisitos de un único VPS.

## Fase 1: release reproducible y evaluación

- [ ] Fusionar esta actualización, ejecutar la CI completa del SHA resultante y registrar sus tres jobs satisfactorios.
- [ ] Publicar la variante correcta: `install_ml=true` cuando se configure Sentence Transformers o CrossEncoder. Registrar SHA, digests, lockfiles, migración y configuración no secreta.
- [ ] Completar fijación por digest: ampliar selector de imágenes/despliegue para consumir un manifiesto de release con ambas referencias, variante y revisión. Probar rechazo de digest/variante incorrectos y conservar la release anterior para rollback. Actualmente se despliega por tag SHA.
- [ ] Fijar modo público: demo identificado o Gemini. Una clave presente en `.env` no activa el proveedor. Definir modelos, versiones/revisiones de pesos, idioma y reindexación necesaria.
- [ ] Si se publica Gemini, preparar al menos 50 casos revisados por una persona, con fuentes, respuesta esperada y operaciones permitidas. Separar desarrollo y evaluación final y evitar duplicados de plantilla.
- [ ] Ejecutar Ragas con autorización explícita de consumo, referencias independientes y presupuesto limitado. Registrar cobertura de puntuación, `Faithfulness`, recuperación, objetivo y exactitud de llamadas junto a resultado de negocio, latencia y tokens/coste. El juez también tiene error; revisar discrepancias manualmente.
- [ ] Definir umbrales antes de ejecutar y analizar por tipo de incidencia. Exigir cero operaciones fuera de permisos en la batería de aceptación. No convertir las puntuaciones de demo en un benchmark del modelo.

**Aceptación:** un documento de release identifica exactamente qué se publicará y enlaza pruebas e informes. Para modo demo basta la aceptación determinista, con su limitación visible. Para afirmar calidad de Gemini se exige evaluación real revisada; no basta tener adaptador y clave. [Guía local de Ragas](prueba-local-ragas.md).

## Fase 2: infraestructura y secretos

- [ ] El propietario aporta el destino SSH mediante variable local o environment de GitHub; contrastar la huella del host por un canal independiente.
- [ ] Inventariar el VPS y posibles servicios existentes antes de ocupar 80/443. Preparar usuario, Docker Engine/Compose, directorio y acceso de lectura a GHCR.
- [ ] Preparar DNS A/AAAA para el subdominio y reglas de firewall; PostgreSQL, Redis y receptor continúan privados. No modificar el dominio principal `jasato.com`.
- [ ] Provisionar `.env.production` con secretos separados, incluida la integración privada, y un procedimiento de rotación. Definir cuentas iniciales de los cuatro perfiles sin cargar el seed.
- [ ] Configurar environment `production`, variables, secretos y restricciones de despliegue disponibles en el plan de GitHub. Registrar qué protecciones están realmente activas.

**Aceptación:** inventario revisado, configuración validada, acceso GHCR comprobado y `remote-deploy.sh --check` satisfactorio sin conexión de despliegue. El documento de preparación registra quién puede operar y dónde se recuperan los secretos. [Runbook de producción](produccion.md).

## Fase 3: copias y recuperación

- [ ] Elegir almacenamiento fuera del VPS, con cifrado, credenciales de alcance mínimo y retención. La copia local previa a migrar ya existe; por sí sola no cubre pérdida del host.
- [ ] Implementar transferencia y programación mediante timer del host, con detección de fallo, antigüedad y espacio. Propuesta inicial a validar: copia diaria, 7 diarias y 4 semanales.
- [ ] Conservar también instrucciones/configuración recuperables, versiones de imágenes y política para Caddy. Guardar secretos por separado del repositorio y de informes de pruebas.
- [ ] Restaurar en un stack aislado y comprobar tenants, casos, CSV y SHA-256, recibos, auditoría y continuidad de outbox/checkpoints. No ejecutar restauración de ensayo sobre la base pública.
- [ ] Medir pérdida máxima de datos y duración. Objetivos iniciales propuestos para una demo: RPO ≤24 h y RTO ≤2 h; ajustar frecuencia y recursos si las mediciones no los cumplen.

**Aceptación:** evidencia fechada de copia externa y simulacro completo de restauración con tiempos y verificaciones. Un dump exitoso no basta para acreditar recuperabilidad.

## Fase 4: observabilidad y capacidad

- [ ] Elegir receptor OTLP y retención; comprobar una traza API → outbox → worker. Revisar que el contenido de tickets, credenciales y datos personales no aparezcan en logs/trazas.
- [ ] Añadir métricas para edad de la outbox, trabajos fallidos, leases expirados, reintentos transitorios, latencia/errores HTTP, recursos del host, espacio y última copia externa válida.
- [ ] Configurar canal de alertas autorizado y probar su entrega mediante fallos controlados. Registrar quién recibe y cómo actuar; no asumir que API saludable implica worker operativo.
- [ ] Definir carga representativa y ejecutar pruebas con datos sintéticos: sesiones concurrentes, ingesta, investigación, CSV y webhooks. Medir p95/p99, memoria, CPU, cola y consumo de modelo.
- [ ] Proponer objetivos de servicio con esas medidas, fijar concurrencia y límites de recursos y documentar capacidad. El tamaño sugerido de VPS no es una capacidad validada.
- [ ] Crear runbooks para API caída, cola detenida, bloqueo transitorio, dependencia de IA indisponible, disco lleno, copia fallida y entrega de resultado incierto. Mantener reintentos acotados y verificación idempotente.

**Aceptación:** paneles con datos reales del ensayo, alerta recibida por el destinatario autorizado, prueba de fallo/recuperación del worker y capacidad medida. El smoke con modelos aleatorios solo verifica compatibilidad de APIs de ML.

## Fase 5: salida pública controlada

- [ ] Revisar checklist de fases anteriores y decidir explícitamente el primer despliegue.
- [ ] Ejecutar publicación/despliegue manual para el SHA aceptado; comprobar certificado público, redirección HTTPS, disponibilidad y registro de release.
- [ ] Crear usuarios reales y realizar un caso de principio a fin: cliente → agente asignado → autorización → CSV o recibo verificable → confirmación del cliente.
- [ ] Comprobar aislamiento entre organizaciones y entre clientes, notas internas, permisos revocados, CSRF y accesibilidad básica con cuentas de aceptación.
- [ ] Ensayar rollback de código compatible con esquema y documentar cuándo se necesita restauración. No automatizar downgrade destructivo ni prometer interrupción cero en un único VPS.
- [ ] Definir datos admitidos, retención de sesiones/casos/auditoría/checkpoints/documentos y procedimiento de borrado antes de recibir datos personales reales. Implementar y probar la política acordada sin romper la trazabilidad requerida.

**Aceptación:** URL pública probada desde fuera del VPS, recorrido de negocio completo, restauración/rollback documentados y responsabilidades asignadas. La CA local de la suite no acredita este punto.

## Fase 6: mantenimiento y cierre

- [ ] Revisar actualizaciones de Dependabot y ejecutar la validación completa antes de publicar cambios relevantes.
- [ ] Revisar las excepciones versionadas de Ragas/DiskCache y retirarlas cuando exista una corrección compatible; mantener Ragas fuera de API/worker.
- [ ] Verificar copias diariamente y ensayar recuperación al menos cada mes o tras cambios de esquema relevantes. Registrar resultado y acciones pendientes.
- [ ] Revisar mensualmente coste, disco, retención, permisos y latencia, y verificar las renovaciones de certificados y credenciales.

Para cada tarea cerrada se registrará responsable, fecha, SHA/configuración, evidencia y limitaciones. Los documentos de estado deben separar lo implementado, lo probado en local, lo validado en Actions y lo efectivamente desplegado.

## Extensiones funcionales posteriores

No bloquean una demo pública del alcance actual. Si se decide convertirla en un servicio operativo más amplio, planificar por separado: proveedor de correo con entregas verificadas; avisos/escalados automáticos de SLA; integración con un SaaS comercial a través del puerto `Operations`; gestión del ciclo de vida de cuentas y recuperación de acceso. Cada integración requiere credenciales, contrato de errores, idempotencia, permisos y pruebas propias. Las fechas SLA y los mensajes del portal ya existen; los correos y escalados programados aún no.
