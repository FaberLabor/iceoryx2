# Copyright (c) 2026 Contributors to the Eclipse Foundation
#
# See the NOTICE file(s) distributed with this work for additional
# information regarding copyright ownership.
#
# This program and the accompanying materials are made available under the
# terms of the Apache Software License 2.0 which is available at
# https://www.apache.org/licenses/LICENSE-2.0, or the MIT license
# which is available at https://opensource.org/licenses/MIT.
#
# SPDX-License-Identifier: Apache-2.0 OR MIT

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
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONSUMER = "faber-sdk-loan-check"


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    source: str | None


def packages(path: Path) -> set[Package]:
    """Parse opaque Cargo lock data once, preserving version and source identity."""
    records = tomllib.loads(path.read_text()).get("package")
    if not isinstance(records, list):
        raise ValueError("Cargo lockfile has no package records")
    result: set[Package] = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("invalid Cargo package record")
        name, version, source = (
            record.get("name"),
            record.get("version"),
            record.get("source"),
        )
        if (
            not isinstance(name, str)
            or not isinstance(version, str)
            or not (source is None or isinstance(source, str))
        ):
            raise ValueError("invalid Cargo package identity")
        result.add(Package(name, version, source))
    return result


@dataclass(frozen=True)
class GitPatch:
    name: str
    repository: str
    revision: str


def patches(manifest: Path) -> tuple[GitPatch, ...]:
    """Reuse the consumer's Git overrides; the candidate core SDK is a path input."""
    section = tomllib.loads(manifest.read_text()).get("patch", {})
    if not isinstance(section, dict):
        raise ValueError("invalid consumer patch table")
    records = section.get("crates-io", {})
    if not isinstance(records, dict):
        raise ValueError("invalid crates.io patch table")
    result: list[GitPatch] = []
    for name, record in records.items():
        if name == "iceoryx2":
            continue
        if not isinstance(name, str) or not isinstance(record, dict):
            raise ValueError("invalid consumer Git patch")
        repository, revision = record.get("git"), record.get("rev")
        if (
            not isinstance(repository, str)
            or not isinstance(revision, str)
            or set(record) != {"git", "rev"}
        ):
            raise ValueError("consumer patches must pin a Git repository and revision")
        result.append(GitPatch(name, repository, revision))
    return tuple(result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lockfile", type=Path, required=True)
    parser.add_argument(
        "--flatc", type=Path, help="Also check already-finished FlatBuffer loans"
    )
    args = parser.parse_args()
    output = args.output.resolve()
    lockfile = args.lockfile.resolve(strict=True)
    if output.is_relative_to(ROOT) or output.is_relative_to(lockfile.parent):
        raise ValueError(
            "test artifacts must be outside the SDK and consumer directories"
        )
    expected = packages(lockfile)
    overrides = "".join(
        f"[patch.crates-io.{json.dumps(patch.name)}]\ngit = {json.dumps(patch.repository)}\nrev = {json.dumps(patch.revision)}\n"
        for patch in patches(lockfile.with_name("Cargo.toml"))
    )
    output.mkdir(parents=True, exist_ok=True)
    # A fresh project preserves existing Cargo files, including on repeated runs.
    with tempfile.TemporaryDirectory(
        prefix="faber-sdk-loan-check-", dir=output
    ) as temporary:
        project = Path(temporary)
        manifest = project / "Cargo.toml"
        foreign_test = ""
        if args.flatc is not None:
            subprocess.run(
                [
                    str(args.flatc),
                    "--binary",
                    "--schema",
                    "-o",
                    str(project),
                    str(
                        ROOT
                        / "examples/rust/flatbuffer_request_response/data_props.fbs"
                    ),
                ],
                check=True,
            )
            foreign_test = (
                '[dependencies.flatbuffers]\nversion = "=25.12.19"\n'
                '[[test]]\nname = "foreign-flatbuffer-loan"\npath = '
                + json.dumps(str(ROOT / "iceoryx2/tests/foreign_flatbuffer_loan.rs"))
                + "\n"
            )
        manifest.write_text(
            f'[package]\nname = "{CONSUMER}"\nversion = "0.0.0"\nedition = "2024"\n'
            "[workspace]\n[dependencies]\niceoryx2 = { path = "
            + json.dumps(str(ROOT / "iceoryx2"))
            + " }\n"
            + overrides
            + '[[test]]\nname = "retained-response-loan"\npath = '
            + json.dumps(str(ROOT / "iceoryx2/tests/retained_response_loan.rs"))
            + "\n"
            + foreign_test
        )
        shutil.copyfile(lockfile, project / "Cargo.lock")
        environment = {**os.environ, "CARGO_TARGET_DIR": str(output / "target")}
        if args.flatc is not None:
            environment["IOX2_FOREIGN_FLATBUFFER_SCHEMA"] = str(
                project / "data_props.bfbs"
            )
        subprocess.run(
            [
                "cargo",
                "test",
                "--manifest-path",
                str(manifest),
                "--test",
                "retained-response-loan",
                *(
                    ["--test", "foreign-flatbuffer-loan"]
                    if args.flatc is not None
                    else []
                ),
            ],
            env=environment,
            check=True,
        )
        for package in packages(project / "Cargo.lock"):
            if package.name.startswith("iceoryx2") and package.version != "0.10.0":
                raise ValueError(f"SDK version drift: {package}")
            if package.name not in {CONSUMER, "iceoryx2"} and package not in expected:
                raise ValueError(f"consumer version/source drift: {package}")
    print(
        "Retained-response regression passed with unchanged dependency versions/sources except the candidate core SDK"
    )


if __name__ == "__main__":
    main()
