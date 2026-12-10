# Faber 0.10.0 socket-permission backport

This branch starts at upstream release `v0.10.0`, commit
`135d09dd8b29f321f1725920d434864c4e512378`, and backports the Unix socket bind
fix from [upstream PR #2041](https://github.com/eclipse-iceoryx/iceoryx2/pull/2041),
commit `54138b3f3c941a3ed70aa4f06e9f85cd55f99a22`.

The only library source change is in
`iceoryx2-bb/posix/src/unix_datagram_socket.rs`: bind without modifying the
process-wide umask, then chmod the socket. Faber places these sockets inside a
private `0700` runtime directory, protecting access before chmod. The upstream
Windows PAL change is outside Faber's Unix-only carrier.

The POSIX crate's production dependencies use registry version requirements
instead of workspace paths. They match the published 0.10.0 manifest, so a Cargo
Git override of this crate retains all other crates.io package identities and
Faber's existing locked versions. The upstream workspace and test harness remain
available in this fork.

From this fork checkout, inspect the complete backport with:

```sh
git diff v0.10.0 HEAD -- FABER_BACKPORT.md iceoryx2-bb/posix/
```

From the Faber repository checkout, exercise the retained regression with:

```sh
export CARGO_TARGET_DIR="$RUNS_ROOT/sim-faber/<dated_run>/cargo-target"
cargo test --locked -p faber-rpc --lib native_listeners_preserve_process_permissions
```

Remove Faber's Cargo override when it upgrades to a released iceoryx2 version
containing the fix. Do not move the release tag or an already-consumed backport
commit; Faber pins the full commit hash.

## Retain refused response loans

[Faber issue #1658](https://github.com/FaberLabor/faber/issues/1658) adds
`ResponseMut::send_with_returned_loan`. On failure it returns a named
`ResponseSendFailure` with the original response and send error. Existing
`send` behavior remains unchanged. A caller can configure immediate queue
refusal, release the shared server lock and retry the same allocation under its
own deadline. Retrying inside the SDK callback holds that lock and blocks ingress.

The core crate's production dependencies also match its published 0.10.0
manifest. This permits a targeted Git override of `iceoryx2` while retaining the
existing registry identities and the separate POSIX backport pin. SDK main is
0.10.999, so this backport deliberately stays on the consumed 0.10.0 branch.

Run the actual consumer regression with Faber's lockfile:

```sh
uv run --no-project --python 3.11 internal/scripts/check_faber_response_loan.py \
  --output "$RUNS_ROOT/sim-faber/sdk-loan-check" --lockfile "$FABER_ROOT/Cargo.lock"
```

The checker reads Git overrides from the adjacent consumer `Cargo.toml` and
compares every selected dependency's version and source with the supplied lock.
Only the candidate core SDK is intentionally replaced by a path dependency.
Removing the consumer's FlatBuffers Git override is a negative control: Cargo
can still pass the native test using the registry crate, but the checker must
reject that source drift rather than report a check of Faber's pinned graph.

The output must be outside both SDK and consumer source directories. Each run
uses a temporary Cargo project and retains only the build cache under
`<output>/target`, preserving existing manifests and lockfiles. Check this
filesystem behavior without building the SDK:

```sh
uv run --no-project --python 3.11 -m unittest discover -s internal/scripts \
  -p test_check_faber_response_loan.py
```

The test exhausts the native queue twice, checks that the refused response keeps
the same allocation and loan slot, processes another client's request, then
retires the old response and retries the unchanged loan. This is software IPC
coverage on macOS arm64; it does not qualify the full SDK workspace or other hosts.

## Already-finished FlatBuffers request/response loans

The Faber language SDK bridge lets a foreign FlatBuffers builder construct directly
in the native loan. The typed Rust `assume_init` always finishes the internal Rust
builder, so it cannot consume such an already-finished buffer. The C FFI already
has serialization bookkeeping for this case. `assume_init_from_serialized` exposes
that existing mechanism for typed Rust requests and responses, consuming the loan
without copying or finishing a second root.

This is an unsafe ownership boundary: the complete buffer of the declared type
must start at the supplied pointer in this loan's latest allocation and end at
the allocation's end. Foreign builders and mutable views must retire before the
call and never access the allocation again. Faber's bridge must verify the whole
buffer and enforce exported-view retirement before entering this SDK method.

The native proof uses independent Rust builders with the same SDK allocator; it
does not yet qualify C++ or Python exporters. It tests request and response pointer
preservation, exact consumer values and port reuse twice. A second case exercises
ordinary and foreign finalization after allocation growth, checking exact finished
lengths at both sender and receiver for requests and responses, twice per path.
The growth bookkeeping now excludes service/user headers from its payload count,
matching the initial-allocation calculation; reconstructing a chunk adds them once.
Run with the same pinned
graph checker, adding `--flatc /absolute/path/to/flatc` to generate the existing
example's binary schema and include the new regression. Ordinary internal-builder
`assume_init` delegates to the same ownership transition after finishing its root.
