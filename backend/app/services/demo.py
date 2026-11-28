"""Public-demo helpers: seed sample content on an empty instance, and guard write endpoints."""

from fastapi import Depends
from sqlalchemy import func, select

from app.api.deps import get_container
from app.container import Container
from app.core.errors import AppError
from app.core.logging import get_logger
from app.db.models import Dataset, Document

logger = get_logger(__name__)


class DemoReadOnlyError(AppError):
    status_code = 403
    code = "demo_read_only"


async def seed(c: Container) -> None:
    """Load the sample documents and dataset when the instance starts empty."""
    s = c.settings
    async with c.db.sessionmaker() as session:
        docs = await session.scalar(select(func.count()).select_from(Document))
        datasets = await session.scalar(select(func.count()).select_from(Dataset))
    if not docs and s.DEMO_DOCUMENTS_DIR.is_dir():
        for path in sorted(s.DEMO_DOCUMENTS_DIR.glob("*.md")):
            await c.ingestion.register_upload(path.name, path.read_bytes())
        logger.info("Demo: seeded documents from %s", s.DEMO_DOCUMENTS_DIR)
    if not datasets and s.DEMO_DATASET.is_file():
        await c.datasets.create(s.DEMO_DATASET.name, s.DEMO_DATASET.read_bytes())
        logger.info("Demo: seeded dataset %s", s.DEMO_DATASET.name)


async def allow_uploads(c: Container = Depends(get_container)) -> None:
    if c.settings.DEMO_MODE and not c.settings.DEMO_UPLOADS:
        raise DemoReadOnlyError("Uploads are turned off in this public demo")


async def allow_deletes(c: Container = Depends(get_container)) -> None:
    if c.settings.DEMO_MODE:
        raise DemoReadOnlyError("Deleting shared content is turned off in this public demo")
