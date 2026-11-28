from pathlib import Path

import httpx
import pytest
from qdrant_client import AsyncQdrantClient

from app.container import Container
from app.core.config import Settings
from app.main import create_app
from app.services.vector_store import VectorStore
from tests.conftest import ask
from tests.fakes import FakeEmbedder, FakeLLM, FakeSandbox

BACKEND = Path(__file__).resolve().parents[1]


async def _client(settings: Settings):
    embedder = FakeEmbedder()

    async def factory(s: Settings) -> Container:
        store = VectorStore(AsyncQdrantClient(location=":memory:"), "t", embedder.dimension)
        return await Container.build(s, llm=FakeLLM(), embedder=embedder, store=store,
                                     sandbox=FakeSandbox())  # type: ignore[arg-type]

    app = create_app(settings, container_factory=factory)
    return app, factory


@pytest.fixture
def demo_settings(settings: Settings, tmp_path: Path) -> Settings:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html>spa</html>")
    (static / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("do not serve")
    return settings.model_copy(update={
        "DEMO_MODE": True,
        "DEMO_DOCUMENTS_DIR": BACKEND / "eval" / "corpus",
        "DEMO_DATASET": BACKEND / "demo" / "larkspur_deployments.csv",
        "STATIC_DIR": static,
    })


async def _run(settings: Settings, fn):
    app, _ = await _client(settings)
    transport = httpx.ASGITransport(app=app)
    async with (app.router.lifespan_context(app),
                httpx.AsyncClient(transport=transport, base_url="http://test") as c):
        c.app = app  # type: ignore[attr-defined]
        await app.state.container.ingestion.wait_idle()
        await fn(c)


async def test_demo_seeds_sample_content_and_reports_config(demo_settings):
    async def check(c):
        docs = (await c.get("/api/v1/documents")).json()
        assert len(docs) == 8 and all(d["status"] == "ready" for d in docs)
        assert [d["filename"] for d in (await c.get("/api/v1/datasets")).json()] == [
            "larkspur_deployments.csv"]
        cfg = (await c.get("/api/v1/health/config")).json()
        assert cfg["demo"] is True and cfg["uploads"] is False and cfg["deletes"] is False

    await _run(demo_settings, check)


async def test_demo_blocks_uploads_and_deletes(demo_settings):
    async def check(c):
        r = await c.post("/api/v1/documents", files=[("files", ("a.txt", b"hello", "text/plain"))])
        assert r.status_code == 403 and r.json()["error"]["code"] == "demo_read_only"
        assert (await c.post("/api/v1/documents/url", json={"url": "https://x.example"})
                ).status_code == 403
        doc_id = (await c.get("/api/v1/documents")).json()[0]["id"]
        assert (await c.delete(f"/api/v1/documents/{doc_id}")).status_code == 403
        assert (await c.delete("/api/v1/knowledge-base")).status_code == 403
        ds_id = (await c.get("/api/v1/datasets")).json()[0]["id"]
        assert (await c.delete(f"/api/v1/datasets/{ds_id}")).status_code == 403

    await _run(demo_settings, check)


async def test_demo_uploads_can_be_enabled_with_a_size_cap(demo_settings):
    settings = demo_settings.model_copy(update={"DEMO_UPLOADS": True, "MAX_UPLOAD_MB": 1})

    async def check(c):
        ok = await c.post("/api/v1/documents", files=[("files", ("a.txt", b"hello", "text/plain"))])
        assert ok.status_code == 202
        big = b"x" * (1024 * 1024 + 1)
        r = await c.post("/api/v1/documents", files=[("files", ("b.txt", big, "text/plain"))])
        assert r.status_code == 413
        assert (await c.delete("/api/v1/knowledge-base")).status_code == 403  # still shared

    await _run(settings, check)


async def test_demo_visitors_only_see_their_own_conversations(demo_settings):
    async def check(c):
        mine = (await ask(c, "How many vacation days?", mode="documents"))[0]["conversation_id"]
        theirs = (await ask(c, "What is E4031?", mode="documents"))[0]["conversation_id"]
        assert (await c.get("/api/v1/conversations")).json() == []
        listed = (await c.get("/api/v1/conversations", params={"ids": mine})).json()
        assert [x["id"] for x in listed] == [mine]
        assert theirs not in {x["id"] for x in listed}

    await _run(demo_settings, check)


async def test_frontend_is_served_with_spa_fallback(demo_settings):
    async def check(c):
        assert (await c.get("/knowledge")).text == "<html>spa</html>"       # client route
        r = await c.get("/assets/app.js")
        assert r.text == "console.log(1)" and "immutable" in r.headers["cache-control"]
        assert "do not serve" not in (await c.get("/../secret.txt")).text  # no traversal
        assert "do not serve" not in (await c.get("/%2e%2e/secret.txt")).text
        r = await c.get("/api/v1/nope")
        assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")

    await _run(demo_settings, check)
