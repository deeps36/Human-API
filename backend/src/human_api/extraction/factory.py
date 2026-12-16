from human_api.config import Settings
from human_api.extraction.extractor import (
    Extractor,
    FallbackExtractor,
    HeuristicExtractor,
    LLMExtractor,
)


def build_extractor(settings: Settings) -> Extractor:
    if settings.llm_provider == "claude":
        from human_api.extraction.providers import ClaudeProvider

        provider = ClaudeProvider(settings.claude_model, effort=settings.claude_effort)
        llm = LLMExtractor(provider, max_attempts=settings.extraction_max_attempts)
        return FallbackExtractor(llm, HeuristicExtractor())
    return HeuristicExtractor()
