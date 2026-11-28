"""Provider-agnostic async LLM client.

Any OpenAI-compatible endpoint works: OpenRouter (default), Ollama (`http://host:11434/v1`),
vLLM, LM Studio, OpenAI itself, etc. Swapping providers is a config change only.
"""

import time
from collections.abc import AsyncIterator, Callable
from typing import Any, Protocol

from openai import APIError, APITimeoutError, AsyncOpenAI

from app.core.config import Settings
from app.core.errors import UpstreamError
from app.core.logging import get_logger
from app.services.metrics import LLM_LATENCY

logger = get_logger(__name__)


class LLMClient(Protocol):
    model: str

    async def complete(
        self, prompt: str, *, system: str = "", temperature: float | None = None,
        max_tokens: int | None = None, json_mode: bool = False,
    ) -> str: ...

    def stream(
        self, prompt: str, *, system: str = "", temperature: float | None = None,
    ) -> AsyncIterator[str]: ...

    async def ping(self) -> bool: ...


class OpenAICompatibleLLM:
    def __init__(self, settings: Settings):
        self.model = settings.LLM_MODEL
        self.temperature = settings.LLM_TEMPERATURE
        api_key = settings.LLM_API_KEY.get_secret_value() or "not-needed"
        self._client = AsyncOpenAI(
            base_url=settings.LLM_BASE_URL,
            api_key=api_key,
            timeout=settings.LLM_TIMEOUT_S,
            max_retries=settings.LLM_MAX_RETRIES,
            # OpenRouter uses these for attribution/rankings; harmless elsewhere.
            default_headers={"X-Title": settings.APP_NAME},
        )

    @staticmethod
    def _messages(prompt: str, system: str) -> list[dict[str, str]]:
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": prompt})
        return msgs

    async def complete(
        self, prompt: str, *, system: str = "", temperature: float | None = None,
        max_tokens: int | None = None, json_mode: bool = False,
    ) -> str:
        start = time.perf_counter()
        kwargs: dict = {}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            resp = await self._client.chat.completions.create(
                model=self.model,
                messages=self._messages(prompt, system),  # type: ignore[arg-type]
                temperature=self.temperature if temperature is None else temperature,
                max_tokens=max_tokens,
                **kwargs,
            )
        except APITimeoutError as e:
            raise UpstreamError("LLM request timed out") from e
        except APIError as e:
            if json_mode and getattr(e, "status_code", None) == 400:
                # Some models/providers reject response_format; retry without it.
                return await self.complete(prompt, system=system, temperature=temperature,
                                           max_tokens=max_tokens, json_mode=False)
            logger.warning("LLM API error: %s", e)
            raise UpstreamError(f"LLM provider error: {e.message}") from e
        finally:
            LLM_LATENCY.labels(mode="complete").observe(time.perf_counter() - start)

        if not resp.choices:
            raise UpstreamError("LLM returned no choices")
        return (resp.choices[0].message.content or "").strip()

    async def stream(
        self, prompt: str, *, system: str = "", temperature: float | None = None,
    ) -> AsyncIterator[str]:
        start = time.perf_counter()
        try:
            stream = await self._client.chat.completions.create(
                model=self.model,
                messages=self._messages(prompt, system),  # type: ignore[arg-type]
                temperature=self.temperature if temperature is None else temperature,
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and (delta := chunk.choices[0].delta.content):
                    yield delta
        except APITimeoutError as e:
            raise UpstreamError("LLM request timed out") from e
        except APIError as e:
            raise UpstreamError(f"LLM provider error: {e.message}") from e
        finally:
            LLM_LATENCY.labels(mode="stream").observe(time.perf_counter() - start)

    async def ping(self) -> bool:
        try:
            await self._client.models.list()
            return True
        except Exception:  # noqa: BLE001
            return False


class FallbackLLM:
    """A primary model with a backup (e.g. a free hosted model, then a local Ollama model).

    Any provider error on the primary (rate limit, daily quota, outage, timeout) retries the call on
    the fallback. After a failure the primary is skipped for a cooldown, so each question doesn't
    first wait on a request that is bound to fail. A stream switches over only if the primary
    failed before producing any text; a half-written answer is never silently continued by a
    different model.
    """

    def __init__(self, primary: LLMClient, fallback: LLMClient,
                 clock: Callable[[], float] = time.monotonic):
        self.primary, self.fallback = primary, fallback
        self.model = primary.model
        self._clock = clock
        self._skip_primary_until = 0.0

    def _primary_available(self) -> bool:
        return self._clock() >= self._skip_primary_until

    def _trip(self, err: UpstreamError) -> None:
        # Daily quota or a model that no longer exists won't recover soon; other errors might.
        lasting = "per-day" in err.message or "Error code: 404" in err.message
        cooldown = 3600 if lasting else 60
        self._skip_primary_until = self._clock() + cooldown
        logger.warning("Primary LLM failed (%s); using fallback %s for %ds",
                       err.message[:120], self.fallback.model, cooldown)

    async def complete(self, prompt: str, **kwargs: Any) -> str:
        if self._primary_available():
            try:
                return await self.primary.complete(prompt, **kwargs)
            except UpstreamError as e:
                self._trip(e)
        return await self.fallback.complete(prompt, **kwargs)

    async def stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        if self._primary_available():
            started = False
            try:
                async for token in self.primary.stream(prompt, **kwargs):
                    started = True
                    yield token
                return
            except UpstreamError as e:
                if started:
                    raise
                self._trip(e)
        async for token in self.fallback.stream(prompt, **kwargs):
            yield token

    async def ping(self) -> bool:
        return await self.primary.ping() or await self.fallback.ping()


def build_llm(settings: Settings) -> LLMClient:
    if not settings.LLM_FALLBACK_BASE_URL:
        return OpenAICompatibleLLM(settings)
    # With a fallback, don't spend time retrying the primary: switch over at once.
    primary = OpenAICompatibleLLM(settings.model_copy(update={"LLM_MAX_RETRIES": 0}))
    fallback = OpenAICompatibleLLM(settings.model_copy(update={
        "LLM_BASE_URL": settings.LLM_FALLBACK_BASE_URL,
        "LLM_MODEL": settings.LLM_FALLBACK_MODEL,
        "LLM_API_KEY": settings.LLM_FALLBACK_API_KEY,
        "LLM_TIMEOUT_S": settings.LLM_FALLBACK_TIMEOUT_S,
    }))
    return FallbackLLM(primary, fallback)
