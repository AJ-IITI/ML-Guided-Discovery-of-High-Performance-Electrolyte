from contextlib import asynccontextmanager
import csv
import io
import os
import json
from functools import lru_cache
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
from .adapters.phase3 import CPURelease, LOG
from .access import protect
from .adapters.case_a import CaseA
from .adapters.smited import SMITEDPredictor

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
MOLALITY_RANGE = (0.5, 4.0)
EXTRAPOLATION_ERROR = (
    "This concentration is outside the model's training range of 0.5–4.0 mol/kg. "
    "Predictions at this concentration involve extrapolation and have not been validated. "
    "The current CPU release only serves predictions inside the training range."
)
APPLICABILITY = (
    "Known single-salt and single-solvent OEDB formulations at 298 K. "
    "Intermediate molalities use the entered value, with no independent accuracy validation."
)


@asynccontextmanager
async def lifespan(service: FastAPI):
    service.state.coordination = CoordinationPredictor.startup()
    service.state.cpu_release = CPURelease.startup()
    service.state.case_a = CaseA.startup()
    service.state.smited = SMITEDPredictor()
    try:
        yield
    finally:
        service.state.coordination = CoordinationPredictor()
        service.state.cpu_release = CPURelease()
        service.state.case_a = CaseA()


app = FastAPI(
    lifespan=lifespan,
    title="Electrolyte Atlas",
    version="4.0",
    description="OEDB data and CPU property prediction at continuous molalities of 0.5–4.0 mol/kg.",
)
app.middleware("http")(protect)


@app.get("/healthz")
def liveness(request: Request):
    # No private model status or identifiers in the public readiness probe.
    ds.dataset()
    if os.environ.get("ATLAS_REQUIRE_MODELS") == "1":
        release = cpu(request)
        auth_configured = bool(os.environ.get("ATLAS_PREVIEW_USER") and os.environ.get("ATLAS_PREVIEW_PASSWORD"))
        r2_ready = not os.environ.get("ATLAS_CASE_A_BUNDLE") or case_a(request).features is not None
        if not (release.viscosity and release.predict and engine(request).fn and auth_configured and r2_ready):
            return JSONResponse({"status": "unavailable"}, status_code=503)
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
    release = cpu(request)
    hgb = release.status("HGB-SVR")
    if case_a(request).features is not None:
        hgb.update(case_a_version=case_a(request).version, case_a_descriptors=62)
    return {"models": {"hgb_svr": hgb, "smited": neural(request).status()},
            "coordination": engine(request).status(), "viscosity": release.status("Viscosity")}


@lru_cache(maxsize=1)
def research_results(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@app.get("/api/research")
def research():
    source = os.environ.get("ATLAS_RESEARCH_DATA")
    if not source:
        raise HTTPException(404, "Research figures are not installed.")
    return research_results(source)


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
    if not MOLALITY_RANGE[0] <= form.concentration_mol_kg <= MOLALITY_RANGE[1]:
        raise HTTPException(422, EXTRAPOLATION_ERROR)
    if (form.cation, form.anion, form.solvent) not in ds.systems():
        raise HTTPException(422, "Choose a cation, anion and solvent combination present in the OEDB snapshot.")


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
        "training_molality_range_mol_kg": MOLALITY_RANGE,
        "intermediate_molalities_independently_validated": False,
        "unseen_solvents_validated": False,
    }
    return JSONResponse(status_code=200 if values["source"] == "model" else 503,
                        content={**values, "domain": domain, "formulation": form.model_dump()})


def cpu(request: Request):
    return getattr(request.app.state, "cpu_release", CPURelease())


def case_a(request: Request):
    return getattr(request.app.state, "case_a", CaseA())


def neural(request: Request):
    return request.app.state.smited if hasattr(request.app.state, "smited") else SMITEDPredictor()


def formulation_args(form):
    return (form.cation, form.anion, form.solvent, form.concentration_mol_kg)


@app.post("/api/viscosity")
def viscosity(form: Composition, request: Request):
    validate_domain(form)
    release=cpu(request)
    estimate=None
    status=release.status("Viscosity")
    if release.viscosity:
        try:
            estimate = release.viscosity(*formulation_args(form))
        except Exception:
            LOG.exception("Viscosity inference failed")
            status["status"]="INFERENCE_UNAVAILABLE"
    return JSONResponse(status_code=200 if estimate is not None else 503,
        content={**status,"viscosity_mpa_s":estimate,"source":"model" if estimate is not None else None,
                 "temperature_K":298,"domain":APPLICABILITY,"formulation":form.model_dump()})


class Formulation(Composition):
    viscosity_mpa_s: Positive | None = None
    coordination_mode: Literal["composition","automatic","manual","hierarchical"] = "automatic"
    coordination_cation_anion: Positive | None = None
    coordination_cation_solvent: Positive | None = None
    temperature_K: Literal[298] = 298
    models: list[Literal["hgb_svr","smited"]] = Field(default_factory=lambda:list(REGISTRY),min_length=1,max_length=2)


@app.post("/api/predict")
def predict(form: Formulation, request: Request):
    if len(form.models)!=len(set(form.models)):
        raise HTTPException(422,"Choose each model at most once.")
    validate_domain(form)
    ui_mode=form.coordination_mode
    key={"composition":"A","manual":"C","automatic":"D","hierarchical":"G"}[ui_mode]
    given=(form.coordination_cation_anion,form.coordination_cation_solvent)
    if ui_mode in ("manual","automatic") and form.viscosity_mpa_s is None:
        raise HTTPException(422,"Enter viscosity for this prediction mode.")
    if ui_mode in ("composition","hierarchical") and form.viscosity_mpa_s is not None:
        raise HTTPException(422,"Composition-only modes do not use supplied viscosity.")
    if ui_mode=="manual" and None in given:
        raise HTTPException(422,"Manual mode requires both positive coordination numbers.")
    if ui_mode!="manual" and any(v is not None for v in given):
        raise HTTPException(422,"Enter coordination values only in manual mode.")
    release=cpu(request)
    if key=="G" and key not in release.modes:
        raise HTTPException(422,"The hierarchical model is not released.")
    coordination={**dict.fromkeys(KEYS),"status":"NOT_REQUIRED","source":None}
    if ui_mode in ("automatic","hierarchical"):
        coordination=engine(request).predict(form)
    if ui_mode=="manual":
        coordination={**dict(zip(KEYS,given)),"model":None,"version":None,"status":"USER_SUPPLIED","source":"manual"}
    v=form.viscosity_mpa_s
    vp={"source":"manual" if v is not None else None,"viscosity_mpa_s":v}
    ca,cs=(coordination[k] for k in KEYS)
    warning=[APPLICABILITY]
    args = formulation_args(form)
    reference = ds.exact_reference().get(args)
    intermediate = form.concentration_mol_kg not in ds.sampled_molalities()
    if intermediate:
        warning.append("This molality is between sampled OEDB concentrations.")
    if "hgb_svr" in form.models:
        model={**release.status("HGB-SVR"),"configuration":key,"conductivity_mS_cm":None,"interval_mS_cm":None}
        upgraded = case_a(request)
        if key == "A" and upgraded.features is not None:
            try:
                value = upgraded.predict(*args)
                model.update(conductivity_mS_cm=value, version=upgraded.version, descriptors=62,
                             status="LOADED", loaded=True)
            except Exception:
                LOG.exception("Case A R2 inference failed")
                model["status"] = "INFERENCE_UNAVAILABLE"
        elif key == "A" and os.environ.get("ATLAS_CASE_A_BUNDLE"):
            model.update(status="INFERENCE_UNAVAILABLE", loaded=False)
        elif release.predict and key in release.modes and (key not in ("D","G") or coordination["source"]=="model"):
            try:
                predict_args=dict(viscosity_mpa_s=v,coordination=(ca,cs),coordination_predict=lambda *_:coordination)
                value=release.predict(key,*formulation_args(form),**predict_args)
                model["conductivity_mS_cm"]=value["conductivity_mS_cm"]
                if key=="G":
                    vp={"source":"model","viscosity_mpa_s":value["viscosity_mpa_s"]}
            except Exception:
                LOG.exception("Conductivity inference failed")
                model["status"]="INFERENCE_UNAVAILABLE"
        elif key in ("D","G") and release.predict:
            model["status"]="COORDINATION_REQUIRED"
    ranges=ds.physical_ranges()[form.solvent]
    for col,value,title in (
        ("viscosity_mpa_s",vp["viscosity_mpa_s"],"Viscosity"),
        ("coordination_cation_anion",ca,"Cation–anion coordination"),
        ("coordination_cation_solvent",cs,"Cation–solvent coordination"),
    ):
        low,high=ranges[col]
        if value is not None and not low<=value<=high:
            warning.append(f"{title} is outside the observed solvent range ({low:.4g}–{high:.4g}).")
    results={}
    for k in form.models:
        if k == "hgb_svr":
            results[k] = model
            continue
        smited = neural(request)
        item = {**smited.status(), "conductivity_mS_cm": None, "interval_mS_cm": None}
        if key == "A" and smited.origin and smited.token:
            try:
                value = smited.predict(form)
                item.update(smited.status(), configuration="A", conductivity_mS_cm=value)
            except (OSError, ValueError, KeyError, TypeError):
                LOG.warning("SMI-TED worker unavailable for requested formulation")
                item["status"] = "INFERENCE_UNAVAILABLE"
        elif key != "A" and item["loaded"]:
            item["status"] = "CASE_A_ONLY"
        results[k] = item
    both = [results.get(k, {}).get("conductivity_mS_cm") for k in ("hgb_svr", "smited")]
    difference = both[0] - both[1] if all(v is not None for v in both) else None
    has_value=any(p["conductivity_mS_cm"] is not None for p in results.values())
    partial=coordination["source"]=="model" and not has_value
    return JSONResponse(status_code=200 if has_value or partial else 503,content={
        "status":"RESULT" if has_value else ("COORDINATION_ONLY" if partial else "MODEL_NOT_LOADED"),
        "input_valid":True,"mode":ui_mode,"formulation":form.model_dump(exclude={"models","coordination_mode"},exclude_none=True),
        "coordination":coordination,"viscosity":vp,"predictions":results,"comparison_mS_cm":difference,"domain_warnings":warning,
        "oedb_reference":reference, "intermediate_molality":intermediate,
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
