"""Compare the same authenticated FastAPI routes locally and on a hosted verification build."""
import asyncio
import json
import math
import os
from pathlib import Path

import httpx


CHEMISTRIES = (("Li", "PF6", "EC"), ("Na", "DFOB", "TMP"), ("K", "ClO4", "PC"))
MOLALITIES = (0.5, 0.75, 1.0, 1.23, 2.65, 3.87, 4.0)


async def samples(app):
    auth = (os.environ["ATLAS_PREVIEW_USER"], os.environ["ATLAS_PREVIEW_PASSWORD"])
    transport = httpx.ASGITransport(app=app)
    results = {}
    async with httpx.AsyncClient(transport=transport, base_url="https://atlas.test") as client:
        assert (await client.get("/api/models/status")).status_code == 401
        status = (await client.get("/api/models/status", auth=auth)).json()
        assert status["models"]["hgb_svr"]["loaded"] and status["coordination"]["loaded"] and status["viscosity"]["loaded"]
        assert not status["models"]["smited"]["loaded"]

        async def post(path, payload):
            response = await client.post(f"/api/{path}", json=payload, auth=auth)
            response.raise_for_status()
            record = response.json()
            assert record["formulation"]["concentration_mol_kg"] == payload["concentration_mol_kg"]
            return record

        for cation, anion, solvent in CHEMISTRIES:
            for concentration in MOLALITIES:
                form = dict(cation=cation, anion=anion, solvent=solvent, concentration_mol_kg=concentration)
                viscosity = (await post("viscosity", form))["viscosity_mpa_s"]
                coordination = await post("coordination", form)
                ca = coordination["cation_anion_coordination"]
                cs = coordination["cation_solvent_coordination"]
                predictions = [viscosity, ca, cs]
                for mode, inputs in (
                    ("composition", {}),
                    ("automatic", {"viscosity_mpa_s": 2.5}),
                    ("manual", {"viscosity_mpa_s": 2.5, "coordination_cation_anion": 1.5,
                                "coordination_cation_solvent": 4.5}),
                ):
                    data = await post("predict", form | inputs | {"coordination_mode": mode})
                    predictions.append(data["predictions"]["hgb_svr"]["conductivity_mS_cm"])
                results[f"{cation}/{anion}/{solvent}/{concentration}"] = predictions
    return results


async def verify(app, reference):
    expected = json.loads(Path(reference).read_text(encoding="utf-8"))
    actual = await samples(app)
    if actual.keys() != expected.keys():
        raise RuntimeError("Hosted Atlas verification formulations differ from the local reference")
    for key, values in actual.items():
        if len(values) != len(expected[key]) or not all(
            math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-10) for a, b in zip(values, expected[key])
        ):
            raise RuntimeError(f"Hosted Atlas numerical parity failed for {key}")
    print(f"Atlas hosted numerical parity passed for {len(actual)} formulations and {sum(map(len, actual.values()))} values", flush=True)


if __name__ == "__main__":
    from app import app

    async def local_reference():
        async with app.router.lifespan_context(app):
            print(json.dumps(await samples(app)))

    asyncio.run(local_reference())
