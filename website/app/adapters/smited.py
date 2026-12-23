"""Atlas client for the separately packaged and authenticated SMI-TED worker."""
import json
import math
import os
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

CHECKPOINT = "65386d39b5b1ac146980901c78674efeba58ca6f6c4634963ce482c0844bea3f"
VERSION = "oedb-smited-case-a-r2-seed42"


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class SMITEDPredictor:
    key = "smited"
    name = "SMI-TED"

    def __init__(self):
        origin = os.environ.get("ATLAS_SMITED_URL", "").rstrip("/")
        url = urlsplit(origin)
        allowed = url.scheme == "https" or (url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost"})
        self.origin = origin if allowed and url.hostname and not any((url.path,url.query,url.fragment,url.username,url.password)) else ""
        self.token = os.environ.get("ATLAS_SMITED_TOKEN", "")
        self.expires = 0
        self.loaded = False
        self.opener = build_opener(NoRedirects())

    def call(self, path, payload=None):
        if not self.origin or not self.token:
            raise ValueError("SMI-TED worker is not configured")
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        with self.opener.open(Request(self.origin+path,data=data,headers=headers),timeout=45 if data else 8) as response:
            result = json.loads(response.read(4096))
        if result.get("checkpoint") != CHECKPOINT:
            raise ValueError("Unexpected SMI-TED checkpoint")
        return result

    def status(self):
        configured = bool(self.origin and self.token)
        if configured and monotonic() >= self.expires:
            try:
                self.loaded = self.call("/ready").get("loaded") is True
            except (OSError, ValueError):
                self.loaded = False
            self.expires = monotonic() + (60 if self.loaded else 15)
        state = "LOADED" if self.loaded else ("INFERENCE_UNAVAILABLE" if configured else "MODEL_NOT_LOADED")
        result = dict(model=self.name, loaded=self.loaded, status=state, version=None)
        if self.loaded:
            result.update(version=VERSION, descriptors=62, fit_rows=4475)
        return result

    def predict(self, form):
        result = self.call("/predict",form.model_dump(include={"cation","anion","solvent","concentration_mol_kg"}))
        value = float(result["conductivity_mS_cm"])
        if not math.isfinite(value) or value < 0:
            raise ValueError("Invalid SMI-TED prediction")
        self.loaded, self.expires = True, monotonic()+60
        return value
