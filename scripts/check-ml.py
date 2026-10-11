"""Opt-in smoke test downloading a real CPU embedding model; no paid API calls."""

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from supportops.infrastructure.ai import SentenceEmbedder

model = SentenceEmbedder("intfloat/multilingual-e5-small")
queries = np.array(model.embed(["¿Cuál es la cuota del plan Pro?"], query=True))
documents = np.array(
    model.embed(
        ["El plan Pro permite mil exportaciones al mes.", "La portada muestra un logotipo azul."]
    )
)
scores = (queries @ documents.T)[0]
assert queries.shape == (1, 384) and documents.shape == (2, 384)
assert scores[0] > scores[1], scores
result = {
    "timestamp_utc": datetime.now(UTC).isoformat(),
    "model": model.space,
    "dimensions": 384,
    "relevant_document_rank": 1,
    "scope": "Real CPU inference smoke test; two documents, not a quality benchmark",
}
Path("reports").mkdir(exist_ok=True)
Path("reports/ml-smoke.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, indent=2))
