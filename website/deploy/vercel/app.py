"""Entry point in the generated private Vercel upload directory."""
import os
from pathlib import Path
from shutil import copyfile, copyfileobj
from tempfile import TemporaryDirectory

from website.app.main import app

root = Path(__file__).resolve().parent
source = root / "private-coordination"
coordination_cache = TemporaryDirectory(prefix="atlas-coordination-")
coordination = Path(coordination_cache.name)
for name in ("predict.py", "mapping.json", "metadata.json"):
    copyfile(source / name, coordination / name)
for name in ("ca.joblib", "cs.joblib"):
    whole = source / name
    if whole.is_file():
        copyfile(whole, coordination / name)
    else:
        with (coordination / name).open("wb") as merged:
            for part in sorted(source.glob(f"{name}.part*")):
                with part.open("rb") as handle:
                    copyfileobj(handle, merged)

os.environ["COORDINATION_BUNDLE"] = str(coordination)
os.environ["ATLAS_CPU_BUNDLE"] = str(root / "private-cpu")
os.environ["ATLAS_REQUIRE_MODELS"] = "1"
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "LOKY_MAX_CPU_COUNT"):
    os.environ.setdefault(key, "1")
