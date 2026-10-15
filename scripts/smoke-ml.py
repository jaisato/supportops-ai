"""Exercise optional CPU adapters with tiny local models; no model quality claims."""

import json
import math
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

import torch
from sentence_transformers import SentenceTransformer
from sentence_transformers.sentence_transformer import modules
from tokenizers import Tokenizer
from tokenizers.models import WordPiece
from tokenizers.pre_tokenizers import Whitespace
from tokenizers.processors import TemplateProcessing
from transformers import (
    BertConfig,
    BertForSequenceClassification,
    BertModel,
    PreTrainedTokenizerFast,
)

from supportops.domain.model import Evidence
from supportops.infrastructure.ai import CrossEncoderReranker, SentenceEmbedder


def main():
    assert torch.version.cuda is None, "The optional runtime must use CPU PyTorch"
    assert find_spec("ragas") is None and find_spec("diskcache") is None
    torch.set_num_threads(2)
    torch.manual_seed(7)
    tokens = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "query", "passage", ":", "plan"]
    tokenizer = Tokenizer(
        WordPiece({token: i for i, token in enumerate(tokens)}, unk_token="[UNK]")
    )
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.post_processor = TemplateProcessing(
        single="[CLS] $A [SEP]",
        pair="[CLS] $A [SEP] $B:1 [SEP]:1",
        special_tokens=[("[CLS]", 2), ("[SEP]", 3)],
    )
    fast_tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        unk_token="[UNK]",
        pad_token="[PAD]",
        cls_token="[CLS]",
        sep_token="[SEP]",
        mask_token="[MASK]",
        model_max_length=64,
    )
    config = BertConfig(
        vocab_size=len(tokens),
        hidden_size=384,
        num_hidden_layers=1,
        num_attention_heads=6,
        intermediate_size=32,
        max_position_embeddings=64,
        num_labels=1,
    )
    with TemporaryDirectory() as directory:
        root = Path(directory)
        encoder_path, sentence_path, reranker_path = (
            root / "encoder",
            root / "sentence",
            root / "reranker",
        )
        BertModel(config).save_pretrained(encoder_path)
        fast_tokenizer.save_pretrained(encoder_path)
        model = SentenceTransformer(
            modules=[modules.Transformer(str(encoder_path)), modules.Pooling(384)], device="cpu"
        )
        model.save(str(sentence_path))
        embedder = SentenceEmbedder(str(sentence_path))
        vectors = embedder.embed(["plan", "permiso"], query=True)
        vectors += embedder.embed(["El plan incluye exportaciones"])
        assert len(vectors) == 3
        for vector in vectors:
            assert len(vector) == 384 and all(math.isfinite(value) for value in vector)
            assert math.isclose(sum(value * value for value in vector), 1, abs_tol=1e-5)

        BertForSequenceClassification(config).save_pretrained(reranker_path)
        fast_tokenizer.save_pretrained(reranker_path)
        reranker = CrossEncoderReranker(str(reranker_path))
        evidence = [Evidence("a", "Plan", "Límites del plan"), Evidence("b", "Roles", "Permisos")]
        ranked = reranker.rank("plan", evidence)
        assert {item.id for item in ranked} == {"a", "b"}
        assert all(math.isfinite(item.score) for item in ranked)
        assert ranked[0].score >= ranked[1].score
        assert reranker.rank("plan", []) == []
    print(
        json.dumps(
            {
                "sentence_transformers": version("sentence-transformers"),
                "torch": version("torch"),
                "device": "cpu",
                "embedding_dimension": 384,
                "reranking": "passed",
                "scope": "Random local model weights; API compatibility only, not retrieval quality",
            }
        )
    )


if __name__ == "__main__":
    main()
