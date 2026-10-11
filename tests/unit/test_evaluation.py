import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from supportops.domain.model import DomainError, Evidence
from supportops.infrastructure.config import Settings
from supportops.infrastructure.evaluation import FaithfulnessJudge


def judge_result(claims):
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text=json.dumps({"claims": claims})
    )
    return FaithfulnessJudge(Settings(_env_file=None), client)


def test_judge_reports_partial_support_and_keeps_empty_judgment_unknown():
    judge = judge_result(
        [
            {"claim": "Plan Pro", "supported": True, "source_ids": ["doc"]},
            {"claim": "Cuota infinita", "supported": False, "source_ids": []},
        ]
    )
    result = judge.score("Plan Pro y cuota infinita", [Evidence("doc", "Plan", "Cuota 1000")])
    assert result["faithfulness_estimate"] == 0.5
    assert judge_result([]).score("Hola", [])["faithfulness_estimate"] is None


@pytest.mark.parametrize("ids", [[], ["invented"]])
def test_judge_rejects_unverifiable_positive_claims(ids):
    judge = judge_result([{"claim": "Cuota", "supported": True, "source_ids": ids}])
    with pytest.raises(DomainError, match="referencias"):
        judge.score("Texto", [Evidence("doc", "Plan", "Cuota 1000")])
