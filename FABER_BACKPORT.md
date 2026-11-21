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
