from contextlib import asynccontextmanager
import csv
import io
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import data_service as ds
from .model_registry import REGISTRY
from .adapters.coordination import CoordinationPredictor, KEYS
from .adapters.viscosity import ViscosityPredictor
from .access import protect

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
@asynccontextmanager
async def lifespan(service: FastAPI):
    service.state.coordination = CoordinationPredictor.startup()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Electrolyte Atlas",
    version="2.0",
    description="OEDB simulation records and checkpoint-independent formulation validation.",
)
app.middleware("http")(protect)
VISCOSITY = ViscosityPredictor()

@app.get("/healthz")
def liveness():
    # No private model status or identifiers in the public readiness probe.
    ds.dataset()
    return {"status": "ok"}

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(ds.DatasetError)
async def dataset_error(request, exc):
    return JSONResponse(
        status_code=503, content={"status": "DATASET_UNAVAILABLE", "detail": str(exc)}
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Avoid echoing untrusted input, including non-standard NaN/Infinity JSON.
    return JSONResponse(
        status_code=422,
        content={
            "status": "INVALID_INPUT",
            "detail": [
                {"field": str(e["loc"][-1]), "message": e["msg"]} for e in exc.errors()
            ],
        },
    )


@app.get("/api/health")
def health(request: Request):
    return {
        "status": "ok",
        "dataset": {"loaded": True, "rows": len(ds.dataset())},
        "models": statuses(request)["models"],
    }


@app.get("/api/models/status")
def statuses(request: Request):
    return {"models": {k: p.status() for k, p in REGISTRY.items()},
            "coordination": engine(request).status(), "viscosity": VISCOSITY.status()}


@app.get("/api/dataset/summary")
def summary():
    return ds.summary()


def filters(
    q: str = Query("", max_length=100),
    cation: str | None = None,
    anion: str | None = None,
    solvent: str | None = None,
    concentration: float | None = None,
    availability: Literal["reported", "missing"] | None = None,
):
    return {
        "q": q,
        "cation": cation,
        "anion": anion,
        "solvent": solvent,
        "concentration": concentration,
        "availability": availability,
    }


@app.get("/api/dataset/records")
def records(
    f: Annotated[dict, Depends(filters)],
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
):
    rows = list(ds.select(**f))
    return {
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "records": rows[offset : offset + limit],
    }


@app.get("/api/dataset/figures")
def figures(f: Annotated[dict, Depends(filters)]):
    return ds.figures(list(ds.select(**f)))


@app.get("/api/dataset/export.csv")
def export(f: Annotated[dict, Depends(filters)]):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=[*ds.FIELDS, "solvent_name"])
    writer.writeheader()
    writer.writerows(ds.select(**f))
    return Response(
        content=out.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="oedb-filtered-records.csv"'
        },
    )


Positive = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


class Composition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cation: str
    anion: str
    solvent: str
    concentration_mol_kg: Positive


def engine(request: Request):
    return getattr(request.app.state, "coordination", CoordinationPredictor())


def validate_domain(form: Composition):
    if (form.cation, form.anion, form.solvent, form.concentration_mol_kg) not in ds.domain():
        raise HTTPException(422, "Choose a cation, anion, solvent and molality combination present in this OEDB snapshot.")


@app.post("/api/coordination")
def coordination(form: Composition, request: Request):
    validate_domain(form)
    values = engine(request).predict(form)
    domain = {
        "catalog_only": True,
        "temperature_K": 298,
        "single_salt": True,
        "single_solvent": True,
        "observed_molalities_mol_kg": ds.summary()["choices"]["concentration_mol_kg"],
        "unseen_solvents_validated": False,
    }
    return JSONResponse(status_code=200 if values["source"] == "model" else 503,
                        content={**values, "domain": domain})


class Formulation(Composition):
    viscosity_mpa_s: Positive
    coordination_mode: Literal["automatic", "manual"] = "automatic"
    coordination_cation_anion: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)] | None = None
    coordination_cation_solvent: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)] | None = None
    temperature_K: Literal[298] = 298
    models: list[Literal["hgb_svr", "smited"]] = Field(
        default_factory=lambda: list(REGISTRY), min_length=1, max_length=2
    )


@app.post(
    "/api/predict",
    responses={503: {"description": "Valid formulation; model weights not loaded"}},
)
def predict(form: Formulation, request: Request):
    if len(form.models) != len(set(form.models)):
        raise HTTPException(422, "Choose each model at most once.")
    validate_domain(form)
    given = (form.coordination_cation_anion, form.coordination_cation_solvent)
    if form.coordination_mode == "manual" and None in given:
        raise HTTPException(422, "Manual mode requires both coordination numbers.")
    if form.coordination_mode == "automatic" and any(v is not None for v in given):
        raise HTTPException(422, "Automatic mode accepts no coordination values; use manual mode to supply them.")
    inputs = form.model_dump(exclude={"models", "coordination_mode"}, exclude_none=True)
    if form.coordination_mode == "automatic":
        coordination = engine(request).predict(form)
    else:
        coordination = {"model": None, "version": None, "status": "USER_SUPPLIED", "source": "manual",
                        **dict(zip(KEYS, given))}
    ca, cs = (coordination[k] for k in KEYS)
    warnings = ["Domain: a single solvent and salt at 298 K on the OEDB molality grid; interpolation within this catalog does not establish accuracy for new solvents."]
    ranges = ds.physical_ranges()[form.solvent]
    for field, value, title in (("viscosity_mpa_s", form.viscosity_mpa_s, "Viscosity"),
                                ("coordination_cation_anion", ca, "Cation–anion coordination"),
                                ("coordination_cation_solvent", cs, "Cation–solvent coordination")):
        low, high = ranges[field]
        if value is not None and not low <= value <= high:
            warnings.append(f"{title} is outside the observed range for this solvent ({low:.4g} to {high:.4g}).")
    complete = ca is not None and cs is not None and ca >= 0 and cs >= 0
    if complete:
        inputs.update(coordination_cation_anion=ca, coordination_cation_solvent=cs)
    elif ca is not None or cs is not None:
        warnings.append("A predicted coordination is physically implausible; downstream prediction is withheld.")
    results = {}
    for key in form.models:
        adapter = REGISTRY[key]
        if complete:
            results[key] = adapter.predict(inputs)
        else:
            results[key] = {**adapter.status(), "conductivity_mS_cm": None, "interval_mS_cm": None}
    has_value = any(v["conductivity_mS_cm"] is not None for v in results.values())
    partial = coordination.get("source") == "model" and not has_value
    comparison = None
    if len(results) == 2 and all(v["conductivity_mS_cm"] is not None for v in results.values()):
        comparison = results["hgb_svr"]["conductivity_mS_cm"] - results["smited"]["conductivity_mS_cm"]
    return JSONResponse(status_code=200 if has_value or partial else 503, content={
        "status": "RESULT" if has_value else ("COORDINATION_ONLY" if partial else "MODEL_NOT_LOADED"),
        "input_valid": True, "mode": form.coordination_mode, "formulation": form.model_dump(exclude={"models","coordination_mode"},exclude_none=True),
        "coordination": coordination, "predictions": results, "comparison_mS_cm": comparison,
        "domain_warnings": warnings,
    })


NAV = [
    ("home", "/", "Home"),
    ("predict", "/predict", "Predict"),
    ("explore", "/explore", "Explore"),
    ("models", "/models", "Models"),
]


def page(key):
    nav = "".join(
        f'<a href="{url}"'
        + (' aria-current="page"' if key == k else "")
        + f">{title}</a>"
        for k, url, title in NAV
    )
    shell = (STATIC / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(
        shell.replace("{{nav}}", nav)
        .replace("{{page}}", key)
        .replace("{{title}}", key.title())
        .replace("{{body}}", (STATIC / "pages" / f"{key}.html").read_text(encoding="utf-8"))
    )


@app.get("/", include_in_schema=False)
def home():
    return page("home")


@app.get("/predict", include_in_schema=False)
def predict_page():
    return page("predict")


@app.get("/explore", include_in_schema=False)
def explore_page():
    return page("explore")


@app.get("/models", include_in_schema=False)
def models_page():
    return page("models")
