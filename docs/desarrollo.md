# Desarrollo en Ubuntu WSL2 con Docker Engine nativo

## 1. Comprobar WSL y systemd

En PowerShell, `wsl --version` y `wsl -l -v` deben identificar una distribución Ubuntu que use WSL2. Dentro de Ubuntu:

```bash
cat /etc/os-release
ps -p 1 -o comm=
docker version
docker compose version
```

Si PID 1 no es systemd, incorpora `[boot]` y `systemd=true` a `/etc/wsl.conf`, preservando las demás secciones. Ejecuta `wsl --shutdown` desde PowerShell y vuelve a abrir Ubuntu. Ese comando detiene las distribuciones WSL abiertas, por lo que debes guardar antes tu trabajo. [Documentación de Microsoft](https://learn.microsoft.com/windows/wsl/systemd).

## 2. Instalar Docker Engine en una instalación nueva

En el equipo usado para desarrollar este proyecto Docker Engine ya estaba funcionando. No es necesario reinstalarlo. En un Ubuntu nuevo, usa el repositorio APT oficial:

```bash
sudo apt update
sudo apt install -y ca-certificates curl git make python3
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF_DOCKER
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF_DOCKER
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

Cierra y abre la sesión para aplicar el grupo, y prueba `docker run --rm hello-world`. El grupo `docker` concede control privilegiado sobre el host; úsalo solo para cuentas administradoras. Si existe otra instalación de Docker, revisa primero los paquetes conflictivos de la [guía oficial](https://docs.docker.com/engine/install/ubuntu/). No mezcles Docker Desktop y Engine apuntando accidentalmente a daemons diferentes: comprueba `docker context show` y `docker info`.

## 3. Preparar el proyecto

```bash
mkdir -p ~/projects
cd ~/projects
git clone https://github.com/jaisato/supportops-ai.git
cd supportops-ai
make up
make seed
```

El repositorio es privado: autentícate con una cuenta autorizada. Mantén el checkout en `/home/...`, no en `/mnt/c/...`, para las operaciones frecuentes de disco. La ruta Linux permite trabajar desde un IDE de Windows mediante su integración WSL.

La rama principal en GitHub se llama `master` y la rama local sigue `origin/master`. Para actualizar una instalación con el árbol de trabajo limpio:

```bash
git fetch origin
git switch master
git pull --ff-only origin master
make up
curl --fail http://localhost:8091/api/health/ready
```

`git pull` actualiza los ficheros; `make up` reconstruye y recrea los servicios. Un contenedor iniciado antes del pull conserva su código anterior. La configuración `.env`, la base de datos y los volúmenes de modelos se conservan. La API está instalada en el entorno Python de la imagen; no se debe buscar el código en `/app/src` para comprobar su versión. El modo demo no cambia a Gemini por tener una clave configurada.

La configuración usa puertos locales 3010, 8091, 55439 y 56389 para evitar los habituales 3000/8000/5432/6379. Si cambias `WEB_PORT`, cambia también `SUPPORTOPS_PUBLIC_ORIGIN`. Si cambias secretos de PostgreSQL después de inicializar el volumen, debes rotar también la contraseña del rol: editar `.env` no actualiza automáticamente los usuarios existentes.

El primer build necesita Internet para imágenes y paquetes. El modo demo no descarga modelos ni usa una API de pago. Reserva espacio para las capas Docker y los informes; los extras de ML descargan además PyTorch CPU y pesos del modelo.

## 4. Ciclo de trabajo

Cada cambio nuevo se desarrolla en su propia rama a partir de la última versión remota de `master`. Con el árbol de trabajo limpio:

```bash
git fetch origin
git switch master
git pull --ff-only origin master
git switch --no-track -c codex/descripcion-del-cambio origin/master
# Implementar, validar y crear los commits.
git push -u origin HEAD
gh pr create --base master
```

Sustituye `descripcion-del-cambio` por el nombre del trabajo. `--no-track` evita que la rama nueva siga accidentalmente `origin/master`; el primer push configura su propia rama remota. Revisa la PR y sus checks antes de fusionarla. Después de la fusión, vuelve a `master` y ejecuta `git pull --ff-only origin master`. No desarrolles directamente en la rama principal.

El repositorio usaba anteriormente `codex/initial-implementation`. En otros clones que todavía conserven ese nombre, sigue la [migración local recomendada por GitHub](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-branches-in-your-repository/renaming-a-branch), siempre con el árbol limpio y sin una rama local `master` preexistente:

```bash
git branch -m codex/initial-implementation master
git fetch origin --prune
git branch --set-upstream-to=origin/master master
git remote set-head origin -a
git switch master
git pull --ff-only origin master
```

Si el avance rápido falla porque tienes commits propios, consérvalos en una rama de trabajo y revísalos antes de integrar; no fuerces el cambio ni descartes el historial local.

Comandos habituales de desarrollo:

```bash
make logs                         # API, worker y scheduler
make up                           # Reconstruir y aplicar cambios
make down                         # Detener sin eliminar volúmenes
make seed                         # Recargar/reindexar documentación ficticia
make test-docker
make web-check
make e2e
```

El Compose de desarrollo no monta el código como volumen: después de editar Python o la web debes reconstruir. Así se prueba el mismo tipo de imagen que se utilizará en producción. PostgreSQL, Redis y los pesos tienen volúmenes independientes. `docker compose down -v` elimina los datos de este proyecto; no forma parte del apagado normal.

Para un ciclo Python más rápido, instala uv siguiendo su [documentación](https://docs.astral.sh/uv/getting-started/installation/) y usa:

```bash
uv sync --frozen --extra evals
make check
make test
make evaluate-baseline
```

`scripts/local.py` lee `.env` como datos y adapta las URLs a los puertos localhost. No ejecuta su contenido como código shell. Los tests crean y eliminan una base de datos con nombre aleatorio, conservando los datos de la demo.

## 5. Diagnóstico

- **API no saludable:** `docker compose logs --tail=100 migrate api postgres redis`. La migración debe terminar con código cero antes de arrancar la API.
- **Caso en investigación:** consulta worker y scheduler. La entrega de trabajos se realiza cada cinco segundos. El límite de intentos es cinco para fallos ordinarios y veinte ante `WorkflowBusy` o `WorkflowNotReady`, con espera creciente hasta 60 segundos. Al agotarlo se prepara un escalado pendiente de autorización. El supervisor también puede reintentar el trabajo desde el detalle. Véase [recuperación](arquitectura.md#transacciones-y-recuperación).
- **403 al enviar formularios:** comprueba el origen configurado, la cookie de sesión y el token CSRF. Usa siempre el mismo hostname en el navegador; `localhost` y `127.0.0.1` son orígenes distintos.
- **Documentos sin resultados después de cambiar embeddings:** vuelve a indexar. La consulta filtra por el identificador del espacio vectorial.
- **Puertos ocupados:** cambia los cuatro puertos en `.env` si hace falta. No detengas otros proyectos para liberar puertos sin revisar su uso.
- **WSL sin memoria al cargar modelos:** reduce la concurrencia del worker a uno, desactiva el reranker o asigna más RAM a WSL según la [configuración de Microsoft](https://learn.microsoft.com/windows/wsl/wsl-config).

Si conservas un volumen de caché creado por una imagen anterior con propietario root, corrige únicamente ese volumen del proyecto antes de activar ML:

```bash
docker run --rm --user 0 --cap-drop ALL --cap-add CHOWN -v supportops_model_cache:/cache supportops-api:local chown -R 10001:10001 /cache
```

Las imágenes actuales crean el directorio con el UID 10001 antes de montar el volumen; la CI verifica que la aplicación pueda escribir en él sin root.
