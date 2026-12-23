# Run the private Atlas release locally on Windows

Extract the private release ZIP into a directory outside Git. It contains the Atlas portal and a separate SMI-TED worker. Use Python 3.12 for both. The portal uses scikit-learn 1.8.0. The worker uses ONNX Runtime and its own numerical dependencies, so run them in separate virtual environments.

## 1. Start the SMI-TED worker

Open PowerShell in the extracted directory. Choose a long worker token and use the same token in the second terminal.

```powershell
Set-Location .\smited-worker
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ATLAS_SMITED_TOKEN = Read-Host "Private worker token"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8001
```

## 2. Start the Atlas portal

Open a second PowerShell window in the extracted directory. Set a dedicated local preview username and password. In PowerShell 7, use `Read-Host -MaskInput` if you want the inputs masked.

```powershell
Set-Location .\portal
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ATLAS_PREVIEW_USER = "atlas"
$env:ATLAS_PREVIEW_PASSWORD = Read-Host "Local Atlas password"
$env:ATLAS_SMITED_URL = "http://127.0.0.1:8001"
$env:ATLAS_SMITED_TOKEN = Read-Host "Same private worker token"
$env:OPENBLAS_NUM_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open [Predict](http://127.0.0.1:8000/predict). Enter the local Atlas credentials in the browser prompt. Choose Li, PF6 and EC and enter 1.0 or 1.25 mol/kg, then select **Compare both models**. At 1.0, Atlas also shows the exact OEDB MD reference. To run just the tabular and property models, leave the worker URL and token unset.

Use loopback bindings for both terminals. The output ZIP contains private model exports and guarded plot data. Keep it outside Git, public assets, and public file shares.
