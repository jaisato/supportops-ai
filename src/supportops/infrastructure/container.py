from functools import lru_cache

from supportops.application.cases import CaseService
from supportops.application.services import SupportService
from supportops.infrastructure.ai import (
    CrossEncoderReranker,
    DemoAnalyst,
    GeminiAnalyst,
    HashEmbedder,
    PassthroughReranker,
    SentenceEmbedder,
)
from supportops.infrastructure.config import Settings, settings
from supportops.infrastructure.persistence import Database


class Container:
    def __init__(self, config: Settings):
        self.config = config
        self.db = Database(config)
        self.embedder = (
            HashEmbedder()
            if config.embedding_backend == "hash"
            else SentenceEmbedder(config.embedding_model)
        )
        self.analyst = DemoAnalyst() if config.provider == "demo" else GeminiAnalyst(config)
        self.reranker = (
            CrossEncoderReranker(config.reranker_model)
            if config.reranker_model
            else PassthroughReranker()
        )
        self.support = SupportService(self.db, self.analyst, self.embedder, self.reranker)
        self.cases = CaseService(self.db)


@lru_cache
def container() -> Container:
    return Container(settings())
