# Producción en Hetzner: Ubuntu 24.04 y https://supportops-ai.jasato.com

## Qué queda preparado y qué exige el servidor

El repositorio contiene Compose de producción, proxy HTTPS, imágenes seleccionadas por commit, migración, copia previa, despliegue por SSH y restauración. El entorno necesita una dirección o alias SSH autorizado, acceso a las imágenes privadas y control del DNS de `supportops-ai.jasato.com`.

El [plan de operación pública](plan-operacion-publica.md) ordena el trabajo pendiente y sus criterios de aceptación. Esta guía describe cómo ejecutar el despliegue cuando se prepare el servidor; no acredita que el VPS ni el HTTPS público estén activos.

Antes del primer despliegue, conecta al VPS y comprueba sistema, disco, RAM, servicios y puertos:

```bash
cat /etc/os-release
free -h
df -h
sudo ss -lntp
docker ps --format 'table {{.Names}}\t{{.Ports}}\t{{.Status}}'
```

Si otra web ya atiende 80/443 o `supportops-ai.jasato.com`, hay que integrar las rutas en su proxy o acordar una migración. No detengas esos servicios ni cambies el DNS a ciegas. Para una instalación nueva, una máquina de 4 vCPU y 8 GiB es un punto de partida conservador para este conjunto de procesos y modelos CPU opcionales, no un dimensionamiento validado por carga.

Instala Docker Engine desde el repositorio oficial de Ubuntu como se explica en [desarrollo](desarrollo.md), además de `curl`, `python3` y `util-linux` para `flock`. Usa un usuario de despliegue con acceso a Docker y un directorio dedicado `/opt/supportops-ai`. No se monta el socket Docker en ningún contenedor de la aplicación.

## Red, DNS y HTTPS

Configura el firewall de Hetzner para permitir SSH desde tus orígenes administrativos y HTTP/HTTPS públicos. PostgreSQL, Redis, API y Next.js no publican puertos en este Compose. Caddy publica 80/TCP, 443/TCP y 443/UDP. Revisa también IPv6 y cualquier firewall del host; Docker configura sus propias reglas de red.

El registro A de `supportops-ai.jasato.com` debe apuntar al VPS; publica AAAA solo si IPv6 está configurado. Si usas proxy de Cloudflare, comprueba la validación del certificado del origen y usa Full (strict) una vez exista un certificado válido. Evita Flexible, que puede crear bucles de redirección. Para el primer certificado ACME, el dominio y el desafío HTTP/TLS deben poder llegar a Caddy. No cambies un DNS existente sin comprobar dónde aloja la web actual.

Caddy obtiene y renueva los certificados automáticamente, conservando su estado en `caddy_data`. Su listener de salud interno 8080 no se publica en el host. [HTTPS automático de Caddy](https://caddyserver.com/docs/automatic-https). Un 526 de Cloudflare indica un problema al validar el certificado de origen; consulta su [guía oficial](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-526/).

## Configuración y secretos

Copia `.env.production.example` como `.env.production` **en el VPS**, con permisos `0600`. Edita:

- `DOMAIN=supportops-ai.jasato.com` y `SUPPORTOPS_PUBLIC_ORIGIN=https://supportops-ai.jasato.com`.
- `ACME_EMAIL`: una dirección válida que controles.
- Tres secretos distintos para propietario PostgreSQL, usuario runtime y Redis. Genera cada uno con `python3 -c 'import secrets; print(secrets.token_hex(32))'`.
- `SUPPORTOPS_WEBHOOK_SECRET`: un cuarto secreto independiente, de al menos 24 caracteres hexadecimales, generado igual. El receptor privado lo exige en cada entrega y `compose.production.yml` no arranca sin él; una instalación anterior a la migración `0002` debe añadirlo a su `.env.production` antes de actualizar.
- Proveedor, clave, modelo y tarifas cuando actives Gemini. `demo` sigue siendo un modo válido para una demostración pública identificada.
- `API_IMAGE` y `WEB_IMAGE`: referencias de GHCR con SHA completo de un commit publicado. La imagen de API con extras usa `<sha>-ml`.

No pegues claves en el chat ni las guardes en GitHub Variables. `.env.production` no se copia desde tu equipo en el script de despliegue. El contenedor de migración recibe las credenciales del propietario; API/worker reciben solo la conexión de runtime y su configuración específica.

Autentica el daemon del usuario de despliegue en GHCR con un token que pueda leer los paquetes privados. Usa `docker login ghcr.io --username jaisato --password-stdin` y suministra el token por un gestor de secretos o entrada protegida. No escribas el token en el argumento del comando.

## Dejar SSH preparado sin conectar

El subdominio elegido es **supportops-ai.jasato.com**. La entrega no ejecuta conexiones al VPS. El cliente de despliegue toma `SUPPORTOPS_SSH_TARGET` de una variable de entorno o de `.env.deploy`.

```bash
cp .env.deploy.example .env.deploy   # Solo si todavía no existe
chmod 600 .env.deploy
```

Completa ese fichero cuando quieras desplegar: destino SSH, directorio remoto, SHA de imágenes publicado y variante ML. Usa valores simples sin comillas; el script lee el fichero como datos y nunca ejecuta su contenido. Los argumentos explícitos tienen prioridad sobre el entorno, y el entorno sobre el fichero.

También puedes definirlo directamente en tu shell:

```bash
export SUPPORTOPS_SSH_TARGET='deploy@IP_DEL_VPS'
export SUPPORTOPS_DEPLOY_PATH='/opt/supportops-ai'
export SUPPORTOPS_IMAGE_SHA='SHA_COMPLETO_PUBLICADO'
export SUPPORTOPS_INSTALL_ML=false
bash scripts/remote-deploy.sh --check  # Valida sin conectar ni copiar nada
# Cuando decidas ejecutar el despliegue:
bash scripts/remote-deploy.sh
```

En un servidor nuevo, crea primero el directorio para el usuario de despliegue con `sudo install -d -o "$USER" -g "$(id -gn)" /opt/supportops-ai`. La clave SSH, la confianza en el host y `.env.production` se provisionan en el destino cuando lo prepares.

## Publicar y desplegar

En GitHub, ejecuta **Publish Docker images** desde la rama principal **`codex/initial-implementation`**. Publica el SHA seleccionado por ese lanzamiento. Antes debe haber terminado la última **CI** de ese SHA en la rama principal, con los tres jobs `quality`, `integration` y `optional-ml` completados con éxito. Una PR verde con jobs omitidos no permite publicar. El workflow identifica su job como `publish-base` o `publish-ml`, usa `GITHUB_TOKEN` con `packages:write` y produce:

```text
ghcr.io/jaisato/supportops-ai-api:<sha>
ghcr.io/jaisato/supportops-ai-web:<sha>
# variante opcional de API:
ghcr.io/jaisato/supportops-ai-api:<sha>-ml
```

Con la configuración preparada y confianza SSH comprobada:

```bash
bash scripts/remote-deploy.sh usuario@IP_DEL_VPS /opt/supportops-ai SHA_COMPLETO false
```

El cuarto argumento es `true` si se publicó la variante ML. La dirección `usuario@IP_DEL_VPS` es un marcador que debes sustituir por el destino real. El script valida los argumentos, exige la clave conocida del servidor, copia únicamente manifiestos/scripts y ejecuta el despliegue remoto. Esta vía manual no consulta Actions: antes comprueba el SHA y la variante con `scripts/release-gate.py --published --install-ml true` (o `false`), incluyendo `--repository` y `--sha` como en [Pruebas](pruebas.md#github-actions), y usa un checkout de esa misma revisión para copiar los scripts correctos. `--check` del script SSH solo valida configuración; no demuestra una release publicada.

En el servidor también se puede ejecutar directamente:

```bash
cd /opt/supportops-ai
bash scripts/production.sh SHA_COMPLETO false
```

El proceso usa un bloqueo `flock`, guarda `.env.previous`, selecciona las imágenes, descarga, espera las dependencias, hace `pg_dump`, aplica migraciones, actualiza procesos y comprueba la API interna y la URL HTTPS pública. El fallo de una copia o migración detiene el proceso. Un fallo en el chequeo público no revierte automáticamente esquema y contenedores: hay que inspeccionar el estado antes de decidir la recuperación.

Este diseño de un solo VPS tiene una breve interrupción durante actualizaciones y no proporciona alta disponibilidad. Los tags por SHA identifican la revisión, pero el registro permite sobrescribir tags con los permisos adecuados; conserva el digest publicado si necesitas fijación criptográfica del contenido.

## Primer usuario e ingesta

El seed está bloqueado cuando `SUPPORTOPS_ENVIRONMENT=production`. Para crear una organización y su supervisor, genera un UUID (`python3 -c 'import uuid; print(uuid.uuid4())'`) y usa una contraseña nueva:

```bash
cd /opt/supportops-ai
read -rsp 'Contraseña inicial: ' SUPPORTOPS_BOOTSTRAP_PASSWORD
export SUPPORTOPS_BOOTSTRAP_PASSWORD
printf '\n'
docker compose --env-file .env.production -f compose.production.yml exec -T \
  -e SUPPORTOPS_BOOTSTRAP_PASSWORD api python -m supportops.entrypoints.cli create-user \
  --email TU_CORREO --organization UUID_GENERADO --name 'Mi organización' --role supervisor
unset SUPPORTOPS_BOOTSTRAP_PASSWORD
```

La CLI exige al menos 16 caracteres y no cambia la contraseña de usuarios existentes. Crea operadores con el mismo UUID y `--role operator`. Entra en HTTPS e ingiere documentación desde Conocimiento o la API. El servicio aún representa las operaciones del SaaS de demostración; conectar un sistema comercial exige implementar su adaptador `Operations` con idempotencia y verificación reales.

## Despliegue desde GitHub Actions

Crea o selecciona el environment **production** y configura:

| Tipo | Nombre | Contenido |
| --- | --- | --- |
| Secret | `PRODUCTION_SSH_KEY` | Clave privada dedicada del usuario de despliegue |
| Secret | `PRODUCTION_KNOWN_HOSTS` | Clave pública del host verificada por un canal independiente |
| Variable | `PRODUCTION_SSH_TARGET` | `usuario@host` autorizado |
| Variable | `PRODUCTION_PATH` | `/opt/supportops-ai` |

No confíes en un `ssh-keyscan` sin contrastar la huella con el servidor. Configura los revisores y reglas de ramas del environment según las opciones de tu plan de GitHub. Ejecuta **Deploy to Hetzner** desde `codex/initial-implementation`, con `image_sha` completo y la variante publicada. El control exige historial en la rama principal, CI completa y una publicación con el job correspondiente a la variante; después comprueba que las imágenes API/web existan en GHCR. Solo entonces configura SSH y ejecuta los scripts de la revisión seleccionada. Las publicaciones anteriores al control de variantes no habilitan este despliegue; publica una nueva release desde la rama principal con el workflow actualizado. No hay despliegue automático por cada push.

Los digests de API/web y la variante quedan en el resumen de **Publish Docker images**. El despliegue todavía utiliza tags por SHA; la fijación por digest y la conservación de un manifiesto de release forman parte del [plan pendiente](plan-operacion-publica.md#fase-1-release-reproducible-y-evaluación).

## Copias, restauración y rollback

```bash
cd /opt/supportops-ai
bash scripts/backup.sh
# Solo cuando hayas decidido reemplazar los datos actuales:
bash scripts/restore.sh backups/supportops-FECHA.dump CONFIRM_RESTORE
```

La copia usa formato custom de PostgreSQL, escribe primero un temporal y lo renombra cuando termina, con permisos restringidos. La restauración detiene los procesos que escriben, ejecuta `pg_restore --clean --if-exists --exit-on-error` y arranca de nuevo el stack. Si falla, deja los servicios detenidos para que puedas corregir el problema antes de aceptar tráfico.

Las copias locales protegen frente a una actualización fallida, no frente a perder el VPS. Copia los dumps a almacenamiento externo cifrado, define retención y prueba la restauración periódicamente. No hay un destino externo ni una tarea programada creados por este proyecto.

Para retroceder código, vuelve a seleccionar un SHA anterior compatible con el esquema. `.env.previous` permite recuperar las referencias previas. No apliques `alembic downgrade` automáticamente: una migración destructiva requiere restaurar una copia compatible y asumir la pérdida de cambios posteriores. El proyecto tiene dos migraciones (`0001` inicial y `0002`, aditiva, cuyo `downgrade` elimina tablas y columnas con datos); cada migración futura debe diseñarse y probarse con su estrategia de rollback.

## Comprobaciones operativas

```bash
docker compose --env-file .env.production -f compose.production.yml ps
docker compose --env-file .env.production -f compose.production.yml logs --tail=100 api worker scheduler caddy
curl --fail https://supportops-ai.jasato.com/api/health/ready
```

La disponibilidad de API comprueba PostgreSQL y Redis; no garantiza que los trabajadores estén al día. Comprueba también casos pendientes, trabajos fallidos, espacio en disco, copias y un caso completo supervisado. Los logs rotan por tamaño. Las trazas OTLP requieren un receptor configurado. Establece retención de sesiones, auditoría, checkpoints y documentos antes de usar datos personales reales.

La aceptación local `bash scripts/smoke-production.sh` crea un proyecto Compose único, una CA local, puertos de loopback y volúmenes temporales. Inserta un marcador, hace copia, lo modifica y restaura para comprobar que vuelve al valor anterior. Elimina únicamente su propio entorno al finalizar. No obtiene un certificado ACME público ni se conecta a Hetzner.

## Perfiles y receptor de informes

Crea también un usuario `--role admin` para configurar la organización, `--role operator` para soporte y `--role customer` para el portal. El administrador no hereda permisos de supervisor. Define `SUPPORTOPS_WEBHOOK_SECRET` con un secreto independiente de al menos 24 caracteres. API, worker y receptor privado reciben ese secreto; no se expone ningún puerto de `receiver` al host. Las copias PostgreSQL incluyen los CSV y recibos. Consulta [la guía funcional](resolucion-operativa.md) antes de habilitar el flujo para usuarios.
