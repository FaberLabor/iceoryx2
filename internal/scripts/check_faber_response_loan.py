"""Exercise the backport as an external consumer with Faber's existing lock pins.

uv run --no-project --python 3.11 internal/scripts/check_faber_response_loan.py \
    --output "$RUNS_ROOT/sim-faber/sdk-loan-check" --lockfile "$FABER_ROOT/Cargo.lock"
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lockfile", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    lockfile = args.lockfile.resolve(strict=True)
    if output.is_relative_to(ROOT) or output.is_relative_to(lockfile.parent):
        raise ValueError("test artifacts must be outside the SDK and consumer directories")
    output.mkdir(parents=True, exist_ok=True)
    # A fresh project prevents overwriting existing Cargo files on repeated runs.
    with tempfile.TemporaryDirectory(prefix="faber-sdk-loan-check-", dir=output) as temporary:
        project = Path(temporary)
        manifest = project / "Cargo.toml"
        manifest.write_text(
            '[package]\nname = "faber-sdk-loan-check"\nversion = "0.0.0"\nedition = "2024"\n'
            '[workspace]\n[dependencies]\niceoryx2 = { path = '
            + json.dumps(str(ROOT / "iceoryx2"))
            + ' }\n[patch.crates-io]\niceoryx2-bb-posix = { git = "https://github.com/FaberLabor/iceoryx2.git", '
            'rev = "dc4ecfc18b2618c70181f5d5252550af466bacec" }\n'
            '[[test]]\nname = "retained-response-loan"\npath = '
            + json.dumps(str(ROOT / "iceoryx2/tests/retained_response_loan.rs"))
            + "\n"
        )
        shutil.copyfile(lockfile, project / "Cargo.lock")
        environment = {**os.environ, "CARGO_TARGET_DIR": str(output / "target")}
        subprocess.run(["cargo", "test", "--manifest-path", str(manifest), "--test", "retained-response-loan"], env=environment, check=True)
        lock = tomllib.loads((project / "Cargo.lock").read_text())
        for package in lock["package"]:
            if package["name"].startswith("iceoryx2") and package["version"] != "0.10.0":
                raise ValueError(f"SDK version drift: {package['name']} {package['version']}")
    print("Retained-response regression passed with all SDK crates at 0.10.0")


if __name__ == "__main__":
    main()
