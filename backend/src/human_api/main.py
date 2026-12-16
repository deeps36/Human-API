from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from human_api.config import settings

app = FastAPI(title="Human API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
