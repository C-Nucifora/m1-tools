# M1 language compatibility

Run the synthetic valve project with Python 3.11 or newer. The runner finds
`m1-fmt`, `m1-lint` and `m1-typecheck` on `PATH` by default.

```sh
python3 tests/language-compat/run.py
python3 tests/language-compat/run.py --bin-dir ./release-bins \
  --candidate m1-fmt=../m1-fmt/target/debug/m1-fmt
python3 tests/language-compat/run.py --strict \
  --candidate m1-lint=../m1-lint/target/debug/m1-lint \
  --candidate m1-typecheck=../m1-typecheck/target/debug/m1-typecheck
```

Use `--bin-dir` to select a directory of binaries. Each `--candidate`
overrides one tool, so a single candidate can run alongside released tools.
Build the consuming binaries with the parser and grammar versions you want
to compare. The runner exercises their linked `m1-core` and tree-sitter
grammar through the same scripts.

[The cases](cases.json) include valid and invalid scientific notation,
numeric comparisons, function calls and assignments. Each runs in a temporary
project. The runner checks exit codes, exact parser byte ranges, diagnostic
codes, the expected formatting and a second formatting pass. Syntax errors
must leave the source bytes intact. Lint and type checks run on both the
original and formatted scripts when the formatter changes them.

Use `--strict` with candidates that support whole-project file checks,
T007 and T008. This also covers local type inference and expansion counters.
The digit-led counter comparison isolates L006 and L014 while the checker
verifies parsing, assignments and call arguments. The separate float equality
case checks T002. A failed case or a missing executable makes the run fail.
