# app/main.py
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.db import init_db
from app.routes import admin, alerts, auth, comms, crew, dashboard, datasets, planner, scenario, status, supplies


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="BioAstra - anomaly detection API", lifespan=lifespan)
app.include_router(status.router)

app.include_router(crew.router)
app.include_router(datasets.router)

app.include_router(planner.router)
app.include_router(planner.frontend_router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(alerts.router)
app.include_router(comms.router)
app.include_router(scenario.router)
app.include_router(supplies.router)
app.include_router(dashboard.router)


@app.exception_handler(RequestValidationError)
async def readable_validation_errors(request: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    field = ".".join(str(p) for p in first["loc"] if p != "body")
    return JSONResponse(status_code=422, content={"detail": f"{field}: {first['msg']}" if field else first["msg"]})


@app.get("/health")
def health_check():
    return {"ok": True}
