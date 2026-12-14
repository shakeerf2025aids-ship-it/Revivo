from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.fea import router as fea_router
from app.api.routes.health import router as health_router
from app.api.routes.products import router as products_router
from app.api.routes.reconstructions import router as reconstructions_router
from app.core.config import settings
from app.schemas.health import RootResponse


app = FastAPI(title=settings.app_name, version=settings.app_version)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(products_router)
app.include_router(reconstructions_router)
app.include_router(fea_router)


@app.get("/", response_model=RootResponse, tags=["system"])
def read_root() -> RootResponse:
    return RootResponse(
        status="ready",
        service=settings.app_name,
        health_url="/health",
        docs_url="/docs",
    )
