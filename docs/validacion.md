# Evidencia de validación

Validación de la implementación realizada el 11 de octubre de 2026 en Ubuntu 24.04 WSL2 con Docker Engine nativo. Esta página describe comprobaciones ejecutadas, no una certificación de producción.

| Comprobación | Resultado observado |
| --- | --- |
| Backend con PostgreSQL y Redis reales | 61 tests pasados; 94,10 % de cobertura de líneas y ramas |
| Dominio | 100 % en el informe de cobertura |
| Arquitectura | Contrato de capas de import-linter conservado; mypy estricto del núcleo sin errores |
| Ruff | Lint y formato correctos |
| Chromium | 3 escenarios pasados: aprobar, rechazar/buscar y vista móvil |
| Producción en entorno local aislado | Caddy con TLS local, API disponible y restauración de un marcador comprobada |
| Embeddings reales CPU | E5 multilingüe devuelve 384 dimensiones y ordena primero el documento pertinente en un smoke test de dos documentos |
| Evaluación demo, 50 casos test | Categoría 100 %, acción 92 %, argumentos 98 %, Category Hit@5 87,5 %, cero infracciones de la política comprobada |
| Auditoría Python con extra ML | Sin vulnerabilidades conocidas encontradas; paquete local y variante CPU de torch no auditables en PyPI |
| Auditoría npm | Sin vulnerabilidades conocidas encontradas |

Los informes regenerables están en `reports/` y en los artefactos de GitHub Actions. Las métricas demo corresponden a reglas y hashing sobre un corpus sintético con plantillas. No son una medición de Gemini, de rendimiento bajo carga ni de calidad sobre consultas reales de clientes.

No se han usado claves para llamar a Gemini ni al juez externo. El adaptador se verifica mediante contratos de SDK simulados; los embeddings sí se han ejecutado con pesos reales en CPU. No se ha validado un receptor OTLP externo ni se ha conectado un SaaS comercial.

El despliegue público en Hetzner requiere el destino SSH. La consulta pública de `https://jasato.com` durante esta sesión devolvió HTTP 526 de Cloudflare antes de desplegar este proyecto; no se modificó su DNS ni su servidor. El certificado local de la prueba no representa un certificado público emitido para ese dominio.

El estado de CI y las referencias de imágenes se consultan directamente en [GitHub Actions](https://github.com/jaisato/supportops-ai/actions). Los resultados locales no se presentan como un resultado remoto de CI.
