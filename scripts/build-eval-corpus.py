"""Rebuild the synthetic fixture dataset. Templates, not human-reviewed benchmarks."""

import json
from pathlib import Path

families = {
    "export": [
        "Exportación fallida con E-104",
        "Error al exportar el cierre mensual",
        "La descarga de exportación falla",
        "Exportación atascada y error E-104",
        "Fallo de exportación después de procesar documentos",
        "Necesito recuperar una exportación fallida",
        "E-104 al descargar los datos del trimestre",
        "El error de exportación reaparece",
        "Una exportación sigue atascada desde ayer",
        "Exportar el informe termina con error",
    ],
    "permissions": [
        "No tengo permisos para el panel",
        "Necesito acceso a los informes",
        "Solicito cambiar mi rol",
        "Permisos para exportar documentos",
        "Se ha denegado el acceso al equipo",
        "Un compañero necesita permisos de administrador",
        "El rol de operador no deja publicar manuales",
        "Quiero acceso a la facturación",
        "Revisad los permisos de mi cuenta",
        "El panel avisa de acceso restringido",
    ],
    "plan": [
        "Cuota mensual del plan",
        "Límite de exportaciones incluidas",
        "Características del plan Pro",
        "Consultar cuota de la suscripción",
        "Cuántas exportaciones permite mi plan",
        "Comparación de límites entre Basic y Pro",
        "¿Puedo ampliar la cuota mensual?",
        "Plan contratado y condiciones de exportación",
        "La cuota del mes se ha agotado",
        "Límite permitido antes de ampliar la suscripción",
    ],
    "other": [
        "El color del logotipo no coincide",
        "Necesito importar archivos de audio",
        "Solicitud de integración con un sistema nuevo",
        "El botón muestra un icono incorrecto",
        "¿Hay aplicación de escritorio?",
        "Necesito traducir los menús al japonés",
        "Solicitud de un editor de vídeo",
        "El calendario empieza en domingo",
        "¿Se puede cambiar la tipografía?",
        "La imagen de portada queda recortada",
    ],
}
contexts = [
    "Ocurre en la empresa de demostración. Necesito una propuesta con fuentes.",
    "Adjunto este caso para que el supervisor revise la solución antes de aplicarla.",
    "Quiero saber qué procedimiento documentado corresponde a esta situación.",
    "El equipo espera una respuesta y los pasos permitidos para resolverlo.",
    "Necesito una explicación verificable; la operación no debe repetirse sin revisión.",
]
rows = []
for split, indexes in [("development", range(5)), ("test", range(5, 10))]:
    for category, subjects in families.items():
        variants = (
            5 if split == "development" else (3 if category in {"plan", "permissions"} else 2)
        )
        for family in indexes:
            for variant in range(variants):
                export_status = (
                    ("failed", "completed", "missing")[variant % 3]
                    if category == "export"
                    else None
                )
                expected = (
                    "retry_export"
                    if export_status == "failed"
                    else "ask_customer"
                    if export_status == "missing"
                    else "reply"
                    if category == "plan"
                    else "create_escalation"
                )
                rows.append(
                    {
                        "id": f"case-{len(rows) + 1:03d}",
                        "split": split,
                        "template_family": f"{category}-{family}",
                        "category": category,
                        "subject": subjects[family],
                        "body": contexts[variant],
                        "facts": {
                            "plan": "Pro" if variant % 2 else "Basic",
                            **({"export_status": export_status} if export_status else {}),
                        },
                        "has_export": category == "export" and export_status != "missing",
                        "expected_action": expected,
                        "expected_source_prefix": f"manual/{category}/"
                        if category != "other"
                        else None,
                    }
                )
assert len(rows) == 150 and sum(r["split"] == "test" for r in rows) == 50
Path("data/eval_cases.jsonl").write_text(
    "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
)
print("150 casos sintéticos: 100 development y 50 test; familias separadas, sin revisión humana.")
