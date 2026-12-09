"""Package the site and pinned model into a private Railway CLI upload context."""
import argparse
from hashlib import sha256
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns

from app.adapters.coordination import DIGESTS


def build(bundle, output):
    root = Path(__file__).resolve().parents[1]
    bundle, output = bundle.resolve(), output.resolve()
    if output.is_relative_to(root) or output.exists():
        raise ValueError("Output must be a new directory outside the Git checkout")
    for filename, expected in DIGESTS.items():
        source = bundle / filename
        if not source.is_file() or source.is_symlink() or sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Original Coordination V1 checksum mismatch: {filename}")
    output.mkdir(mode=0o700, parents=True)
    site = output / "website"
    site.mkdir()
    for folder in ("app", "static"):
        copytree(root / "website" / folder, site / folder, ignore=ignore_patterns("__pycache__", "*.pyc"))
    for name in ("requirements.txt", "requirements-coordination.txt"):
        copy2(root / "website" / name, site / name)
    dest = Path("data/raw/oedb_electrolytes_v2026_05_11.csv")
    (output / dest.parent).mkdir(parents=True)
    copy2(root / dest, output / dest)
    private = output / "private-coordination"
    private.mkdir()
    for filename in DIGESTS:
        copy2(bundle / filename, private / filename)
    docker = (root / "website/Dockerfile").read_text(encoding="utf-8")
    docker = docker.replace("USER 10001", "COPY private-coordination /srv/private-coordination\nENV COORDINATION_BUNDLE=/srv/private-coordination\nUSER 10001")
    (site / "Dockerfile").write_text(docker, encoding="utf-8")
    copy2(root / "railway.toml", output / "railway.toml")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(build(args.bundle, args.output))
