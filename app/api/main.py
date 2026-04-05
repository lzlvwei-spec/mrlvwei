from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse

from agents.orchestrator import PipelineOrchestrator
from app.api.routes import novels, outputs, prompts, runs, settings as model_settings
from config import get_settings
from services.artifact_presenter import ArtifactPresenter
from services.model_resolver import ModelResolver
from services.openai_client import OpenAIResponsesClient
from services.persistence import PersistenceService
from services.prompt_service import PromptService
from services.storage import LocalStorage


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    persistence = PersistenceService(settings)
    storage = LocalStorage(settings)
    model_resolver = ModelResolver(settings=settings, persistence=persistence)
    openai_client = OpenAIResponsesClient(settings=settings, model_resolver=model_resolver)
    prompt_service = PromptService(settings=settings)
    artifact_presenter = ArtifactPresenter(persistence=persistence, settings=settings)
    orchestrator = PipelineOrchestrator(persistence=persistence, storage=storage, settings=settings)
    app.state.settings = settings
    app.state.persistence = persistence
    app.state.storage = storage
    app.state.model_resolver = model_resolver
    app.state.openai_client = openai_client
    app.state.prompt_service = prompt_service
    app.state.artifact_presenter = artifact_presenter
    app.state.orchestrator = orchestrator
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="drama-agent-factory API",
        version="0.1.0",
        description="MVP scaffold for novel-to-short-drama multi-agent orchestration.",
        lifespan=lifespan,
    )
    app.include_router(novels.router)
    app.include_router(runs.router)
    app.include_router(outputs.router)
    app.include_router(model_settings.router)
    app.include_router(prompts.router)

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return """
        <html>
          <body style="font-family: sans-serif; max-width: 720px; margin: 40px auto;">
            <h1>drama-agent-factory</h1>
            <p>API scaffold is running.</p>
            <ul>
              <li><a href="/docs">OpenAPI Docs</a></li>
              <li><a href="/web">Web Console</a></li>
            </ul>
          </body>
        </html>
        """

    @app.get("/web", response_class=HTMLResponse)
    async def web_console() -> str:
        return (app.state.settings.prompt_dir.parent / "app" / "web" / "index.html").read_text(encoding="utf-8")

    @app.get("/web/placeholder", response_class=PlainTextResponse)
    async def web_placeholder() -> str:
        return (app.state.settings.prompt_dir.parent / "app" / "web" / "placeholder.md").read_text(encoding="utf-8")

    return app


app = create_app()
