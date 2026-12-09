"""Verify the private CPU release before executing any of its code."""
from dataclasses import dataclass
from hashlib import sha256
from importlib import metadata, util
import json
import logging
import os
from pathlib import Path
import sys

LOG = logging.getLogger(__name__)
MANIFEST_SHA = "062b32acc151eec78b51c2bcb5faacf3444fa4c2d213a7b76838cf89e518ba30"


def verify(directory):
    folder = Path(directory).resolve(strict=True)
    if folder.is_relative_to(Path(__file__).resolve().parents[2] / "static"):
        raise ValueError("Private model bundle must be outside static/")
    manifest = folder / "manifest.json"
    if manifest.is_symlink() or sha256(manifest.read_bytes()).hexdigest() != MANIFEST_SHA:
        raise ValueError("Unrecognized Phase 3 release manifest")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for name, digest in data["sha256"].items():
        p = folder / name
        if Path(name).name != name or p.is_symlink() or sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError("CPU artifact integrity failure")
    return folder, data


@dataclass
class CPURelease:
    viscosity: object = None
    predict: object = None
    version: str | None = None
    modes: tuple = ()
    state: str = "MODEL_NOT_LOADED"

    @classmethod
    def startup(cls):
        setting = os.environ.get("ATLAS_CPU_BUNDLE")
        if not setting:
            return cls()
        try:
            folder, meta = verify(setting)
            if sys.version_info[:2] != (3, 12):
                raise ValueError("CPU bundle requires Python 3.12")
            if any(metadata.version(n) != v for n,v in meta["dependencies"].items()):
                raise ValueError("CPU dependency version mismatch")
            spec = util.spec_from_file_location("atlas_cpu_inference", folder/"inference.py")
            mod = util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            viscosity, predict = mod.load(folder)
            viscosity("Li","PF6","EC",1.0)
            predict("A","Li","PF6","EC",1.0)
            return cls(viscosity,predict,meta["release"],tuple(meta["conductivity_modes"]),"LOADED")
        except Exception:
            LOG.exception("CPU release unavailable")
            return cls(state="MODEL_UNAVAILABLE")

    def status(self, name):
        d={"model":name,"loaded":self.predict is not None,"status":self.state}
        if self.version:
            d["version"]=self.version
        if self.modes and name=="HGB-SVR":
            d["configurations"]=list(self.modes)
        return d
