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

"""Check that the external-consumer helper preserves existing project files.

From the SDK root, run:
uv run --no-project --python 3.11 -m unittest discover -s internal/scripts \
    -p test_check_faber_response_loan.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HELPER = Path(__file__).with_name("check_faber_response_loan.py")


class ConsumerOutputTests(unittest.TestCase):
    def test_consumer_output_is_rejected_before_any_write(self) -> None:
        # Precondition: a consumer project and an alias to its source directory.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            consumer = root / "consumer"
            consumer.mkdir()
            manifest = consumer / "Cargo.toml"
            manifest.write_bytes(b"original consumer manifest\n")
            lockfile = consumer / "Cargo.lock"
            lockfile.write_bytes(b"original consumer lockfile\n")
            alias = root / "consumer-alias"
            alias.symlink_to(consumer, target_is_directory=True)

            for output in (consumer, consumer / "runs", alias):
                with self.subTest(output=output):
                    # Test: invoke the real CLI with an overlapping output path.
                    result = subprocess.run(
                        [
                            sys.executable,
                            str(HELPER),
                            "--output",
                            str(output),
                            "--lockfile",
                            str(lockfile),
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )

                    # Postcondition: rejection preserves both files and creates nothing.
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(
                        "outside the SDK and consumer directories", result.stderr
                    )
                    self.assertEqual(
                        manifest.read_bytes(), b"original consumer manifest\n"
                    )
                    self.assertEqual(
                        lockfile.read_bytes(), b"original consumer lockfile\n"
                    )
                    self.assertEqual(
                        sorted(path.name for path in consumer.iterdir()),
                        ["Cargo.lock", "Cargo.toml"],
                    )

    def test_existing_output_project_survives_repeated_runs(self) -> None:
        # Precondition: separate consumer/output projects and a stand-in for Cargo.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            consumer = root / "consumer"
            consumer.mkdir()
            lockfile = consumer / "Cargo.lock"
            lock_bytes = b"version = 4\npackage = []\n"
            lockfile.write_bytes(lock_bytes)
            (consumer / "Cargo.toml").write_text("[patch.crates-io]\n")
            output = root / "output"
            output.mkdir()
            manifest = output / "Cargo.toml"
            manifest.write_bytes(b"original output manifest\n")
            output_lock = output / "Cargo.lock"
            output_lock.write_bytes(b"original output lockfile\n")
            commands = root / "commands"
            commands.mkdir()
            cargo = commands / "cargo"
            cargo.write_text('#!/bin/sh\nprintf "called\\n" >> "$CARGO_CALLS"\n')
            cargo.chmod(0o700)
            calls = root / "cargo-calls"
            environment = {
                **os.environ,
                "PATH": str(commands),
                "CARGO_CALLS": str(calls),
            }

            # Test: run twice, exercising the CLI and filesystem with Cargo isolated.
            results = [
                subprocess.run(
                    [
                        sys.executable,
                        str(HELPER),
                        "--output",
                        str(output),
                        "--lockfile",
                        str(lockfile),
                    ],
                    env=environment,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                for _ in range(2)
            ]

            # Postcondition: both runs reach Cargo without changing existing files.
            for result in results:
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(calls.read_text(), "called\ncalled\n")
            self.assertEqual(manifest.read_bytes(), b"original output manifest\n")
            self.assertEqual(output_lock.read_bytes(), b"original output lockfile\n")
            self.assertEqual(lockfile.read_bytes(), lock_bytes)
            self.assertEqual(
                sorted(path.name for path in output.iterdir()),
                ["Cargo.lock", "Cargo.toml"],
            )

    def test_missing_lockfile_leaves_output_absent(self) -> None:
        # Precondition: a missing input lockfile and an output that does not exist.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            lockfile = root / "consumer" / "Cargo.lock"
            output = root / "output"

            # Test: invoke the CLI with an unreadable input.
            result = subprocess.run(
                [
                    sys.executable,
                    str(HELPER),
                    "--output",
                    str(output),
                    "--lockfile",
                    str(lockfile),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

            # Postcondition: input failure is reported before creating any output.
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("FileNotFoundError", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
