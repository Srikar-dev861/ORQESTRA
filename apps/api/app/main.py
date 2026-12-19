from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .core import errors
from .core.config import get_settings
from .core.db import check_runtime_roles


@asynccontextmanager
async def lifespan(_: FastAPI):
    await check_runtime_roles()
    yield


def create_app() -> FastAPI:
    from .identity.routes import router as identity
    from .tenancy.routes import router as tenancy
    from .workflows.routes import router as workflows
    from .triggers.routes import router as triggers
    from .tasks.routes import router as tasks
    from .runtime.routes import router as runs
    from .ai_builder.routes import router as ai
    from .demo import router as demo

    app = FastAPI(title="MINT Workflow Engine", version="1.0.0", lifespan=lifespan)
    errors.install(app)
    app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_list, allow_credentials=False,
                       allow_methods=["*"], allow_headers=["*"])
    for r in (identity, tenancy, workflows, runs, tasks, ai):
        app.include_router(r, prefix="/api")
    app.include_router(triggers, prefix="/api")
    app.include_router(demo)

    @app.get("/api/health", tags=["health"])
    async def health():
        return {"ok": True}

    return app


app = create_app()
