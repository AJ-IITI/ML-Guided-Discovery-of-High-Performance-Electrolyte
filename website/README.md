# Electrolyte Atlas

A FastAPI research portal for predicting electrolyte properties at 298 K and exploring the Open Electrolyte Database (OEDB). The site serves the frontend and `/api` from the same origin. The CPU release includes HGB–SVR conductivity cases A, C and D, viscosity, and Coordination V1.

## Deployment

[Electrolyte Atlas](https://electrolyte-atlas-iiti.vercel.app) runs on Vercel. The frontend and [API documentation](https://electrolyte-atlas-iiti.vercel.app/docs) share that domain and use the Atlas preview credentials. [DEPLOYMENT.md](DEPLOYMENT.md) covers private artifact packaging, environment variables, redeployment, verification and rollback.

## Run locally

From `website/`, use Python 3.12 for the CPU release. The same setup without model variables serves the dataset and model availability views.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-coordination.txt
export COORDINATION_BUNDLE=/absolute/path/to/coordination/bundle
export ATLAS_CPU_BUNDLE=/absolute/path/to/phase3/release
export ATLAS_PREVIEW_USER=atlas
read -rs ATLAS_PREVIEW_PASSWORD
export ATLAS_PREVIEW_PASSWORD
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The [Windows setup](DEPLOYMENT.md#run-locally-on-windows) uses the same bundles. Open [Home](http://127.0.0.1:8000/), [Explore](http://127.0.0.1:8000/explore), [Predict](http://127.0.0.1:8000/predict) or [Models](http://127.0.0.1:8000/models). The [interactive API schema](http://127.0.0.1:8000/docs) is also available.

## Predictions and data

- Predict accepts the exact entered molality from 0.5–4.0 mol/kg of solvent, including decimals between the eight training levels. Values outside the training range return an applicability error. Accuracy at intermediate values has no independent validation. The chemistry must appear in the OEDB catalog as a single salt and a single solvent.
- Case A estimates conductivity from composition. Case D takes supplied viscosity and predicts coordination for the entered composition and molality. Case C takes supplied viscosity and both coordination numbers. The separate viscosity and coordination buttons run their models at the same entered molality. The original deployed package lacks Case G and SMI-TED. The R2 package supports a separate SMI-TED worker.
- Coordination predictions estimate dimensionless RDF-derived cation–anion and cation–solvent coordination numbers under the OEDB definition.
- Explore shows records from the [11 May 2026 OEDB snapshot](../data/raw/oedb_electrolytes_v2026_05_11.csv). It includes 5,616 records across Li, Na and K, nine anions and 26 solvents. There are 5,595 reported conductivity values and 21 missing values. The sampled molalities are 0.5 through 4.0 mol/kg in steps of 0.5. Set `OEDB_DATA_PATH` to override the snapshot path and restart the service.
- Conductivity in the snapshot comes from molecular dynamics. `exp-ID` links a row to a related experiment. Plots use all filtered records, independently of pagination. Blank conductivity remains null in JSON and blank in CSV. [OEDB dataset paper](https://doi.org/10.1038/s41524-026-02093-y)

## API

| Method and path | Returns |
| --- | --- |
| GET `/healthz` | Readiness probe |
| GET `/api/health`, `/api/models/status` | Dataset and model availability |
| GET `/api/dataset/summary` | Counts, chemistry choices and sampled molalities |
| GET `/api/dataset/records` | Filtered source rows in stable ID order, with pagination |
| GET `/api/dataset/figures` | Summary statistics and plot values for filtered rows |
| GET `/api/dataset/export.csv` | All filtered source rows |
| POST `/api/predict` | Requested conductivity predictions and any physical inputs or estimates used |
| POST `/api/viscosity`, `/api/coordination` | Independent ML estimates for the submitted formulation |

The prediction endpoints return 422 for invalid inputs or out-of-range molality and 503 when the required models are unavailable. In authenticated mode, `/api` and website pages require the preview credentials. Dataset filters include `q`, `cation`, `anion`, `solvent`, `concentration` and `availability=reported|missing`. Records support `offset` and `limit` (1–200).

## Verification

```bash
python -m pip install -r requirements-dev.txt -r requirements-coordination.txt
export TEST_COORDINATION_BUNDLE=/absolute/path/to/coordination/bundle
export TEST_CPU_BUNDLE=/absolute/path/to/phase3/release
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m unittest discover -s tests -v
```

For a browser regression check, install Playwright and Chromium and run `python tests/check_layout.py http://127.0.0.1:8000` while the service is running. The browser test uses `ATLAS_PREVIEW_USER` and `ATLAS_PREVIEW_PASSWORD` when set. Set `CHROMIUM_PATH` to use an existing Chromium installation.

## Case A R2 release

The R2 update adds 22 frozen molecular graph descriptors to the 40 existing composition descriptors. It keeps the same 298 K applicability domain and uses the exact submitted molality. Compare mode displays HGB–SVR and the optional SMI-TED worker's predictions independently alongside any exact OEDB MD record. Cases C, D and the standalone property models still load the pinned Phase 3 and Coordination V1 bundles.

Use [the Windows setup](LOCAL_WINDOWS.md) for the private dual-service package. The [release notes](DEPLOYMENT.md#case-a-r2-and-the-smited-worker) describe the model export, verification and hosting requirements.
