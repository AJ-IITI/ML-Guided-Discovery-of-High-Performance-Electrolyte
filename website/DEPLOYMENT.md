# Coordination V1 deployment

The source branch is public. Do not check in or upload the fitted bundle to that repository. The public-source Dockerfile contains the public OEDB dataset and UI and does not contain any model artifacts. HGB-SVR and SMI-TED have no production weights and remain explicitly unavailable.

## Run the actual models locally

Use Python 3.12. Extract the private Coordination Research ZIP separately from the Git checkout. Run from `website/` in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-coordination.txt
$env:COORDINATION_BUNDLE = 'C:\absolute\path\to\OEDB_Coordination_Research\bundle'
$env:ATLAS_PREVIEW_USER = 'atlas'
$env:ATLAS_PREVIEW_PASSWORD = Read-Host 'Choose a private preview password'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/, complete the browser's Basic Auth prompt, and choose **Predict → Estimate coordination only**. The four inputs are cation, anion, solvent and molality (the API field is `concentration_mol_kg`). To evaluate a formulation for conductivity, add viscosity in mPa·s. You can also switch to Manual and supply coordination values. Both conductivity adapters still return null. Configure no secrets to explore the public data only.

At service startup, each worker verifies the pinned SHA-256 of the original five files and exact distribution versions before executing the trusted loader. Leave the model directory read-only for the service. The standalone predictor and API support the eight sampled OEDB molalities only, at 298 K for known single-salt, single-solvent formulations. The deployed pair was refitted on all 5,616 rows after evaluation; it is not used to generate validation features for conductivity.

## Prepare a protected Railway deployment

1. Confirm the workspace's no-charge plan and limits in [Railway pricing](https://docs.railway.com/pricing/plans). Keep the deployment pending if a hard no-charge ceiling or private artifact path cannot be confirmed.
2. From the repository root, run `python website/prepare_private_release.py --bundle PATH_TO_PRIVATE_BUNDLE --output PATH_OUTSIDE_REPO`. This creates a minimal **private** Docker build context with the approved bundle outside the static directory. Do not commit, share publicly or push the resulting files to a public image registry. The GitHub checkout alone intentionally cannot serve the fitted models.
3. In an authorized Railway project, create or choose an empty FastAPI service and set `ATLAS_PREVIEW_USER` and a strong random `ATLAS_PREVIEW_PASSWORD` as protected service variables. Deploy the generated context through Railway's private source upload using `railway up --project PROJECT_ID --environment ENVIRONMENT_ID --service SERVICE_ID --detach -m "Atlas Coordination V1"`. Execute from the generated context. No database or persistent volume is required. Railway sets `PORT`; the image runs one Uvicorn worker. Use HTTPS for browser access. Do not disclose the password in URLs or committed files.
4. Wait for **SUCCESS**, then check `/healthz` and generate or attach the HTTPS domain. Unauthenticated application endpoints must return 401; only `/healthz` exposes a basic liveness result. Authenticated `/api/models/status` must show coordination LOADED. If the bundle is absent or fails integrity, the coordination endpoint returns 503 and never substitutes a simulated value.
5. Check the HTTPS deployment against standalone inference. For `Li/PF6/EC` at `1.0` mol/kg the expected values are approximately `0.085300813` and `5.088479675`. A valid `POST /api/coordination` returns version `oedb-cn-2026-12-09-v1`. An unsupported molality such as 0.75 returns 422. Check that `POST /api/predict` with viscosity in automatic mode returns coordination only; manual mode echoes supplied coordination and leaves both conductivities null.

## Verification before deployment

From `website/`, install `requirements-dev.txt` along with the optional coordination requirements, then set `TEST_COORDINATION_BUNDLE` to the bundle directory and run `python -m unittest discover -s tests -v`. Tests cover historical dataset behaviors, automatic and manual modes, exact standalone/API agreement, authorization, corruption (rejected before import), invalid ions and molality, and startup load count. Without the bundle, golden-artifact checks skip. This guide does not imply a live deployment.
