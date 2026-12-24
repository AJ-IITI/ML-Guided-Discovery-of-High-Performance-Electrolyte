# Protected Electrolyte Atlas CPU deployment

GitHub is the source for `website-mvp`, the public OEDB snapshot and the release builder. The approved private model directories belong outside the Git checkout and outside the web server's static directory. The data retains its OEDB attribution. Put private weights only in an access-controlled deployment on an approved hosting account.

## Vercel

The [Electrolyte Atlas Vercel project](https://vercel.com/che240008004-8947/electrolyte-atlas-iiti) serves [production](https://electrolyte-atlas-iiti.vercel.app) and the [FastAPI API](https://electrolyte-atlas-iiti.vercel.app/docs) from the same deployment. Initial production release source is commit `5a75bc0fc2ebbbb49cd79379fcb9d0d37442a412`. The original bundles occupy about 38 MB combined. The deployment uses Python 3.12, NumPy 2.3.5, SciPy 1.17.0, scikit-learn 1.8.0, joblib 1.5.3 and threadpoolctl 3.6.0. The descriptor tables are already exported, so RDKit is unnecessary for serving this release. Use one worker or keep the numerical thread limits at one.

1. Check out the tested `website-mvp` commit and prepare a new private directory from the repository root.

   ```bash
   python website/prepare_private_release.py --platform vercel \
     --bundle PATH_TO_COORDINATION_BUNDLE --cpu-bundle PATH_TO_CPU_RELEASE \
     --output NEW_PRIVATE_OUTPUT_DIRECTORY
   ```

2. Set `ATLAS_PREVIEW_USER` and `ATLAS_PREVIEW_PASSWORD` as protected environment variables in the existing project. Verify that Deployment Protection is enabled and source visibility is private. Link the CLI from the generated directory to the existing project and run `vercel deploy` for a staging deployment. The two large tree ensembles are split for transport and reassembled in temporary storage before the original checksum checks and model loading. The function holds the app assets and the private weights. Keep the upload directory private.
3. Check `/healthz` and the API using the configured credentials, then deploy the verified source as production with `vercel deploy --prod`. The frontend and backend share the production domain listed in the Vercel project. `/api/models/status` should report HGB–SVR, viscosity and coordination as loaded, with SMI-TED unavailable.
4. To roll back, restore the last healthy production deployment in the Vercel project. Keep the tested Git SHA and original private bundles so the release can be rebuilt. The Vercel upload combines Git source with private weights, so deployments are explicit until a private artifact store or protected CI build environment is connected.

The deployment entry point sets `COORDINATION_BUNDLE`, `ATLAS_CPU_BUNDLE` and `ATLAS_REQUIRE_MODELS=1`. `ATLAS_REQUIRE_MODELS=1` makes readiness depend on both CPU bundles and the preview credentials. `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS` and `LOKY_MAX_CPU_COUNT` default to one in the Vercel release. `OEDB_DATA_PATH` is an optional dataset path override. The public health response contains only a readiness flag. Keep secrets in the hosting dashboard or in the local process environment.

## Railway fallback

A single Docker service can serve the same site and API if the Vercel Python package or runtime proves unsuitable. Check the [Railway plan and usage allowance](https://docs.railway.com/pricing/plans) before provisioning the service. The existing Railway workspace was on a trial when last checked. Hobby starts at USD 5/month with USD 5 of included usage and requires explicit approval if needed. Vercel Hobby has included usage for eligible projects. Confirm the applicable plan and available quota before deployment. [Vercel limits](https://vercel.com/docs/limits)

1. Run the same builder with `--platform railway`. It copies the original verified files into the private Docker build context and includes `railway.toml` with `/healthz` as the deployment check.
2. Configure the two preview credential variables on one Railway service. From the generated directory run `railway up --project PROJECT_ID --environment ENVIRONMENT_ID --service SERVICE_ID --detach`. Attach the Railway HTTPS domain after the deployment is healthy. Use the same domain for the website and API.
3. Verify authentication, model availability and prediction parity. Roll back to the previous healthy Railway deployment if needed. Use the Git release SHA and the same verified bundles when rebuilding.

## Run locally on Windows

From `website/`, use Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-coordination.txt
$env:COORDINATION_BUNDLE = 'C:\absolute\path\to\coordination\bundle'
$env:ATLAS_CPU_BUNDLE = 'C:\absolute\path\to\phase3\release'
$env:ATLAS_PREVIEW_USER = 'atlas'
$env:ATLAS_PREVIEW_PASSWORD = Read-Host 'Choose a private preview password'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Release verification and scope

- `/healthz` should return 200. `/api/models/status` should return 401 without Atlas credentials and list the three loaded CPU capabilities when authenticated. Requests for the model files should return 404.
- Verify 0.5, 0.75, 1.0, 1.23, 2.65, 3.87 and 4.0 mol/kg, with and without supplied viscosity. Check the same formulation and case against local inference using the original CPU releases. Values of 0.25 and 5.0 should return the extrapolation applicability error. Zero, negatives, invalid text and nonfinite values should return input validation errors.
- Check all four website views and the form on mobile and desktop. Verify dataset plots and CSV export. The browser regression command and model-bundle test environment are in [README.md](README.md#verification).
- For hosted numerical parity, `tests/verify_hosted_release.py` exercises the authenticated prediction, viscosity and coordination routes in-process. Run it from a private Vercel upload directory with the dev dependencies and local test credentials to produce reference JSON. A protected verification build can run `verify` inside the FastAPI lifespan after model startup. Keep the reference private and use existing hosting credentials inside the deployed process.
- The fitted models cover known single-salt, single-solvent OEDB chemistries at 298 K. Accuracy at intermediate molalities has no independent validation. The current release disables extrapolation. It does not include case G, SMI-TED or calibrated prediction intervals.

## Case A R2 and the SMI-TED worker

The original production image contains the rollback Case A with 40 features. Its Phase 3 and Coordination V1 packages continue to provide cases C and D, viscosity and coordination in the R2 release. The Phase 4 research archive has familiar and fold-0 Case G candidates with dedicated downstream fits and auxiliary models. Those evaluation candidates are not full-data release models. Case G stays disabled.

### Produce the private tabular release

From the repository root, with the pinned website numerical dependencies installed:

```text
python website/build_case_a.py PRIVATE_ATLAS_INPUTS NEW_CASE_A_DIR
python website/build_research_figures.py PRIVATE_ATLAS_INPUTS/reference PRIVATE_RESEARCH_JSON
python website/prepare_private_release.py --bundle PRIVATE_ATLAS_INPUTS/private/bundle --cpu-bundle PRIVATE_ATLAS_INPUTS/private/release --case-a NEW_CASE_A_DIR --research PRIVATE_RESEARCH_JSON --platform vercel --output PRIVATE_PORTAL_DIR
```

The builder checks all 5,616 rows against the archived feature matrix, replays the train-only 4,475-record fit and 560-record test, and only then fits the release on all 5,595 conductivity labels. The archived and replay metrics correspond to the held-out fit. The exported model manifest pins the dependency versions, model and lookup checksums, and verification fixtures. The research JSON is served through the authenticated API. Keep it and the model directories outside public static assets.

### Produce and serve the private SMI-TED release

`export_smited.py --help` lists the four inputs and output directory. The exporter checks the pretrained and selected weight hashes, restores the upper two layers and all fitted preprocessing, and replays the complete random test. Use the training package's matching Transformers, Tokenizers, RDKit, scikit-learn and NumPy versions with Torch 2.11.0. Install ONNX and ONNX Runtime 1.32.0 for the CPU export. The original `best.pt` stays intact. The derived ONNX graph stores large weight tensors in FP16 and evaluates in FP32. The private verification report records CPU vs archived GPU differences and ONNX vs restored CPU differences.

```text
python website/prepare_smited_worker.py --export PRIVATE_ONNX_EXPORT --features NEW_CASE_A_DIR --output PRIVATE_WORKER_DIR
```

Add `--split` for a private file-based deployment that needs upload-sized parts. The worker recombines the parts before checking the exported model SHA-256. Host it separately from the portal to keep Torch and the large checkpoint out of the main Vercel function. The ONNX worker uses FastAPI, NumPy and ONNX Runtime. Both its readiness and prediction routes require the dedicated bearer token. Set a sensitive `ATLAS_SMITED_TOKEN` on the worker. Configure that token and the worker HTTPS origin in `ATLAS_SMITED_URL` on the portal. The existing Atlas login variables are separate.

A new cloud worker must pass an authenticated readiness check, API comparison at grid and intermediate molalities, and frontend comparison before enabling production. Preserve the previous production deployment and test a protected portal preview first. For a local demonstration, use [Windows setup](LOCAL_WINDOWS.md). No additional paid host is required for the local package.

The 228 MB ONNX export exceeded the Vercel worker bundle limit after dependency optimization. Run `python website/compact_smited.py --help` to build the compact CPU variant. It stores the pooling matrix in blockwise INT8, retains FP16 storage for the other large matrices, and computes in FP32. The 560-row verification compares it with the larger export. Its ONNX graph is about 164 MB. The selected training checkpoint is unchanged.
