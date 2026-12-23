"""Private CPU inference worker for the verified Case A SMI-TED export."""
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import secrets
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from website.app.adapters.case_a import R2Features, digest, raw_target
from website.app.adapters.smited import CHECKPOINT
from website.app.adapters.smited_runtime import inputs_for


ROOT = Path(__file__).resolve().parent / "private-smited"
REQUIRED = {"inputs.json", "model.onnx", "verification.json", "features/mapping.json",
            "features/schema.json", "features/solvent.json", "features/anion.json"}


def authenticate(authorization: Annotated[str, Header()] = ""):
    secret = os.environ.get("ATLAS_SMITED_TOKEN", "")
    if not secret:
        raise HTTPException(503, "Worker access is not configured.")
    if not secrets.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "SMI-TED worker authorization required.")


@asynccontextmanager
async def lifespan(service):
    import onnxruntime as ort
    manifest = ROOT/"manifest.json"
    expected = (ROOT/"pin.sha256").read_text(encoding="ascii").strip()
    if digest(manifest) != expected:
        raise RuntimeError("SMI-TED manifest checksum mismatch")
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    if meta["checkpoint"] != CHECKPOINT or set(meta["sha256"]) != REQUIRED or meta["onnxruntime"] != ort.__version__:
        raise RuntimeError("Unexpected SMI-TED release or runtime version")
    with TemporaryDirectory(prefix="atlas-smited-") as temp:
        model = ROOT/"model.onnx"
        if not model.is_file():
            parts = sorted(ROOT.glob("model.onnx.part*"))
            if not parts:
                raise RuntimeError("SMI-TED model bytes missing")
            model = Path(temp)/"model.onnx"
            with model.open("wb") as out:
                for part in parts:
                    with part.open("rb") as src:
                        copyfileobj(src,out)
        for name, checksum in meta["sha256"].items():
            path = model if name == "model.onnx" else ROOT/name
            if digest(path) != checksum:
                raise RuntimeError(f"SMI-TED artifact checksum mismatch: {name}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        service.state.session = ort.InferenceSession(str(model), sess_options=options,
                                                     providers=["CPUExecutionProvider"])
        service.state.features = R2Features.from_folder(ROOT/"features")
        service.state.inputs = json.loads((ROOT/"inputs.json").read_text(encoding="utf-8"))
        service.state.lock = Lock()
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cation: str
    anion: str
    solvent: str
    concentration_mol_kg: Annotated[float, Field(strict=True, ge=0.5, le=4.0, allow_inf_nan=False)]


@app.get("/ready", dependencies=[Depends(authenticate)])
def ready():
    return {"loaded": True, "checkpoint": CHECKPOINT}


@app.post("/predict", dependencies=[Depends(authenticate)])
def predict(form: Form):
    try:
        row = inputs_for(app.state.inputs, app.state.features, form.cation, form.anion,
                         form.solvent, form.concentration_mol_kg)
    except (ValueError, KeyError):
        raise HTTPException(422, "Formulation outside the verified SMI-TED catalogue.") from None
    with app.state.lock:
        z = app.state.session.run(None, row)[0]
    return {"checkpoint": CHECKPOINT, "conductivity_mS_cm": float(raw_target(z)[0])}
