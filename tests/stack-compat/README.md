# Check the toolchain together

Use this local test before a release or when changing a report format.
It uses Python 3.11 or newer, Bash and trusted tool binaries. Run it from
the `m1-tools` checkout with sibling repositories laid out as in the
[manifest](../../m1-tools.repos).

Both modes need a local `m1-ci` checkout containing the impact and CAN load
tests. The candidate run also uses the synthetic hardware fixtures from
`m1-eval`. Build those branches locally while the features are in review.
The test runs code from these checkouts. It does not fetch PRs, install
tools or send results to a service.

## Choose the binaries

Put the released executables together in a directory using their regular
command names. The runner checks the versions of the seven tools in
`m1-ci/tools.env` and the `m1-cfg-export` binary from the pinned typecheck
release. Include `m1-doc` as well. M1-CI has no version pin for it, so the
test checks its JSON output. Use releases whose provenance you have verified.

```sh
python3 -I -B tests/stack-compat/run.py --release-dir ../release-bins
```

Candidates need the same nine executables plus `m1-lsp` and `m1-mcp`.
Build the project comparison command, CAN load checks, debug evaluator,
trace visualiser, language diagnostics and both servers together. Use
`--sibling-builds debug` for Cargo's default per-repository output or
`--sibling-builds release` for optimised builds. If the executables share
a directory, use `--candidate-dir`.

```sh
python3 -I -B tests/stack-compat/run.py --sibling-builds debug
python3 -I -B tests/stack-compat/run.py \
  --release-dir ../release-bins --candidate-dir ../candidate-bins
```

Pass `--workspace DIR` if the sibling repositories live elsewhere.
A missing binary, incompatible report or unexpected result fails the run.
The weekly release workflow remains independent of unpublished branches.

## What the check exercises

- Run the [language corpus](../language-compat/README.md), introduce a type
  error and compare the multi-rate simulation with its reference.
- Check scheduled and simulated CAN traffic, calibration coverage, project
  documentation and paired impact reports. Exercise receive overflow on
  candidates. Synthetic fixtures must fail the M1 Sim evidence gate.
- In a temporary copy, raise a controller limit from 40 to 45. The runner
  checks that the first failure identifies tick 1 and that the second
  regression case still runs.
- On candidates, check the assignment and its inputs, the graph's first
  selected tick and the channel deltas. Replay the receipt over the local
  language server and request the same channel through MCP. The default
  MCP summary must omit channel values.

The runner deletes temporary traces and reports when it exits normally.
Its checks use synthetic values. A passing run shows these builds agree
on the tested cases. Hardware and simulator equivalence need independent
measurements.
