"""Entry point in the generated private Vercel upload directory."""
import os
from pathlib import Path

from website.app.main import app

root = Path(__file__).resolve().parent
os.environ["COORDINATION_BUNDLE"] = str(root / "private-coordination")
os.environ["ATLAS_CPU_BUNDLE"] = str(root / "private-cpu")
os.environ["ATLAS_REQUIRE_MODELS"] = "1"
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "LOKY_MAX_CPU_COUNT"):
    os.environ.setdefault(key, "1")
