import pytest

from app.core.errors import UpstreamError
from app.services.llm import FallbackLLM


class Scripted:
    def __init__(self, model, fail=None, tokens=("a ", "b")):
        self.model, self.fail, self.tokens, self.calls = model, fail, tokens, 0

    async def complete(self, prompt, **kw):
        self.calls += 1
        if self.fail:
            raise UpstreamError(self.fail)
        return self.model

    async def stream(self, prompt, **kw):
        self.calls += 1
        for i, t in enumerate(self.tokens):
            if self.fail and i == (1 if self.fail.startswith("mid") else 0):
                raise UpstreamError(self.fail)
            yield t

    async def ping(self):
        return not self.fail


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


async def test_uses_primary_when_healthy():
    llm = FallbackLLM(Scripted("primary"), Scripted("backup"))
    assert await llm.complete("q") == "primary"


async def test_falls_back_and_skips_primary_during_cooldown():
    clock = Clock()
    primary, backup = Scripted("primary", fail="Error code: 429 - rate limited"), Scripted("backup")
    llm = FallbackLLM(primary, backup, clock=clock)
    assert await llm.complete("q") == "backup"
    assert await llm.complete("q") == "backup"
    assert primary.calls == 1            # second call skipped the failing primary

    clock.t = 61                          # transient errors cool down after a minute
    primary.fail = None
    assert await llm.complete("q") == "primary"


async def test_daily_quota_cools_down_for_an_hour():
    clock = Clock()
    primary = Scripted("primary", fail="429 Rate limit exceeded: free-models-per-day")
    llm = FallbackLLM(primary, Scripted("backup"), clock=clock)
    await llm.complete("q")
    clock.t = 600
    await llm.complete("q")
    assert primary.calls == 1


async def test_stream_switches_only_before_first_token():
    llm = FallbackLLM(Scripted("p", fail="429 before start"), Scripted("b", tokens=("x", "y")))
    assert [t async for t in llm.stream("q")] == ["x", "y"]

    llm = FallbackLLM(Scripted("p", fail="mid-stream outage"), Scripted("b"))
    with pytest.raises(UpstreamError):
        [t async for t in llm.stream("q")]  # half an answer is never finished by another model


async def test_missing_model_cools_down_for_an_hour():
    clock = Clock()
    primary = Scripted("primary", fail="Error code: 404 - This model is unavailable for free")
    llm = FallbackLLM(primary, Scripted("backup"), clock=clock)
    await llm.complete("q")
    clock.t = 600
    await llm.complete("q")
    assert primary.calls == 1
