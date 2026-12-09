# Atlas Phase 3: protected CPU release

GitHub contains only application code and the public OEDB snapshot. Keep the two private model directories from the research package outside the repository and outside static web paths. The public instance remains functional as a data explorer without either bundle. Atlas does not deploy SMI-TED or display uncalibrated intervals.

## Run locally on Windows

From `website/`, using Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-coordination.txt
$env:COORDINATION_BUNDLE = 'C:\absolute\path\to\coordination_bundle'
$env:ATLAS_CPU_BUNDLE = 'C:\absolute\path\to\release'
$env:ATLAS_PREVIEW_USER = 'atlas'
$env:ATLAS_PREVIEW_PASSWORD = Read-Host 'Choose a private preview password'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Navigate to http://127.0.0.1:8000/ and log in with the preview credentials. Use **Predict → Composition only** for case A, **Viscosity + automatic coordination** for D, or **Advanced** for C. The independent viscosity and coordination buttons use only the four composition fields. All values are limited to the observed OEDB formulation grid at 298 K. These estimates describe MD-derived labels.

At startup each worker checks pinned SHA-256 digests and version pins before importing or deserializing any private models. Keep the directories read-only for the service. The new CPU release was refitted from Notebook 11's verified regression procedure; it does not contain historical cluster serialization. A failed bundle load leaves the affected endpoint unavailable.

## Prepare a private Railway service

1. In the Railway workspace billing view, verify the **Free** tier before creating a deployment. [Free plan terms](https://docs.railway.com/pricing/free-plan) list a monthly included allowance and suspension after it is exhausted, plus a 0.5 GB RAM limit. The connected workspace listing does not reveal the account's current plan. Do not create a paid plan without authorization.
2. From the repo root, generate a new private upload directory outside Git:
   `python website/prepare_private_release.py --bundle PATH_TO_COORDINATION_BUNDLE --cpu-bundle PATH_TO_CPU_RELEASE --output PRIVATE_OUTPUT_DIRECTORY`.
   The builder verifies both bundles and creates a minimal context with two private model directories.
3. Set `ATLAS_PREVIEW_USER` and a randomly generated `ATLAS_PREVIEW_PASSWORD` as protected variables on one service. Upload the generated directory from inside it using `railway up --project PROJECT_ID --environment ENVIRONMENT_ID --service SERVICE_ID --detach -m "Atlas Phase 3 CPU"`. Do not push this model-containing context or image to a public registry. No volume, database, extra service or custom domain is required.
4. Wait for deployed status SUCCESS, attach provider HTTPS, and verify public `/healthz` = 200; unauthenticated `/api/models/status` = 401; authenticated status lists coordination, viscosity and HGB-SVR loaded, SMI-TED unavailable. Compare `POST /api/viscosity`, `/api/coordination` and `/api/predict` to the local loopback JSON included with the research package. Check the 298 K/known-grid restriction, manual mode, invalid chemistry and invalid molality.
5. If Free is unavailable, the simplest fallback is the same one-service deployment on Hobby, with a user-approved spend cap and sleeping enabled. See [current rates and pricing](https://docs.railway.com/pricing/plans#resource-usage-pricing). Illustration: at 0.35 GB average RAM, 0.05 average vCPU and 1 GB monthly egress for a full month, metered usage is about USD 4.55; Hobby's subscription floor is USD 5/month with USD 5 included. This is an assumption-based estimate, not a quote. Unconfirmed plan, charges or policy prevents deployment; add no extra services.

## Test

Install `requirements-dev.txt` and `requirements-coordination.txt` in the same environment. Set `TEST_CPU_BUNDLE` and `TEST_COORDINATION_BUNDLE` to the approved private directories and run `python -m unittest discover -s tests -v` from `website/`. This tests actual standalone/API agreement for A, C, D and viscosity, independent Coordination V1 agreement, startup load count, malformed identifiers and molality, integrity failures, authentication and absence of SMI-TED/interval outputs. The public-data mode also has independent tests.
