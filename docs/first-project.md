# Simulate a cooling fan

At 92 °C, should the fan run? That depends on whether the temperature
just rose from 89 °C or fell from 96 °C. In this
[example](../examples/first-project/), the fan switches on at 95 °C or
above and off at 90 °C or below. Between those thresholds it keeps its
previous state. This is called hysteresis.

You'll run eight seconds of simulated readings, then change one comparison
and catch a late start. The readings and thresholds are synthetic.
The script runs offline and never drives a physical fan.

## Get the example and evaluator

Open `examples/first-project` in this checkout. If you need a copy,
choose **Code > Download ZIP** at the repository root on GitHub and
extract it first. Keep the [project](../examples/first-project/Project.m1prj),
[script](../examples/first-project/Fan%20Update.m1scr) and
[scenario](../examples/first-project/scenario.toml) together.

You only need `m1-eval` and a text editor for the simulation. Choose the
files for your platform from the release pages below.

| Platform | [m1-eval](https://github.com/C-Nucifora/m1-eval/releases/latest) | [VS Code extension](https://github.com/nedlane/m1-vscode/releases/latest) (optional) |
| --- | --- | --- |
| Windows x64 | `m1-eval-x86_64-pc-windows-msvc.exe` | `m1-vscode-win32-x64.vsix` |
| Apple silicon | `m1-eval-aarch64-apple-darwin` | `m1-vscode-darwin-arm64.vsix` |
| Linux x64 | `m1-eval-x86_64-unknown-linux-gnu` | `m1-vscode-linux-x64.vsix` |

1. Check the downloaded binary against `SHA256SUMS` on the same release.
2. Rename it to `m1-eval.exe` on Windows or `m1-eval` on macOS and Linux.
   On macOS and Linux, run `chmod +x m1-eval` in the download folder.
3. Put the executable in a directory on your `PATH`. Open a new terminal
   in `examples/first-project` and run `m1-eval --version`. Run the rest
   of the commands from that folder.

### Open the project in VS Code (optional)

In the Command Palette, choose **Extensions: Install from VSIX...** and
select the `.vsix` from the table. The extension bundles the language
server and project tools. The terminal uses the separate `m1-eval`
executable you installed above.

Use **File > Open Folder** to open `examples/first-project`. In
`Fan Update.m1scr`, hover over `Temperature` to see the parameter
`Root.Fan.Temperature`. Press **F12** to find its declaration in
`Project.m1prj`. Run **M1: Validate Project** in the Command Palette,
then use **Terminal > New Terminal** for the simulation.

## Run the scenario

The project calls `Root.Fan.Update` once per second. The scenario supplies
the temperature for each call. Keep the `./` in the project path so the
evaluator can find the script directory.

```sh
m1-eval --project ./Project.m1prj --scenario scenario.toml --out baseline.csv
```

Open `baseline.csv`. A request of `1` means on. The start count increases
only when the request changes from `0` to `1`.

```csv
time,Root.Fan.Requested,Root.Fan.Starts,Root.Fan.Temperature
0,0,0,89
1,0,0,92
2,1,1,95
3,1,1,96
4,1,1,92
5,0,1,90
6,0,1,92
7,1,2,97
```

Compare seconds 1, 4 and 6. The same 92 °C reading gives requests
of `0`, `1` and `0`. The script's `static local` variables remember
the request and start count between calls. Each new run starts with
both at zero.

## Catch a one-second delay

In `Fan Update.m1scr`, change `Temperature >= 95.0` to
`Temperature > 95.0` and save. Leave `baseline.csv` alone. Run the
same scenario into a second file and compare the two with Git.

```sh
m1-eval --project ./Project.m1prj --scenario scenario.toml --out trial.csv
git diff --no-index baseline.csv trial.csv
```

Without Git, right-click `baseline.csv` in the VS Code Explorer, choose
**Select for Compare**, then right-click `trial.csv` and choose
**Compare with Selected**.

```diff
-2,1,1,95
+2,0,0,95
```

The script still runs, but it misses the exact threshold at second 2.
The fan starts at 96 °C a second later. Git exits with status 1 because
the files differ.

Undo the edit, save and repeat the two commands above. Git now prints
nothing and exits with status 0. You can delete both CSV files.

## Check the project from the command line

To check the script and project structure, install the release binaries for
[m1-fmt](https://github.com/C-Nucifora/m1-fmt/releases/latest),
[m1-lint](https://github.com/C-Nucifora/m1-lint/releases/latest),
[m1-typecheck](https://github.com/C-Nucifora/m1-typecheck/releases/latest)
and [m1-project](https://github.com/nedlane/m1-project/releases/latest)
on your `PATH` as you did for `m1-eval`.

```sh
m1-fmt --check .
m1-lint .
m1-typecheck --project ./Project.m1prj "Fan Update.m1scr"
m1-project validate --project ./Project.m1prj
```

All four should exit with status 0, even with the late start. The type
checker skips calibration and CAN checks because the example has no
`.m1cfg` or `.m1dbc`. The [CLI guide](cli.md) explains each check.

## Optional development checks

The following runners are under development in `m1-ci`. The released
workflow does not include them yet. If you have a sibling `m1-ci`
checkout with both scripts, Python 3.11 or newer and `m1-eval` on your
`PATH`, run these commands from `examples/first-project`.

```sh
python3 -I ../../../m1-ci/scripts/check-scenarios.py --details checks/scenarios.toml
python3 -I ../../../m1-ci/scripts/check-regression.py --details checks/regression.toml
```

The [scenario suite](../examples/first-project/checks/scenarios.toml)
checks the normal cycle, then freezes the input at 92 °C for seconds 2
and 3. That hides the first hot readings, so the fan starts only once,
at second 7. The [regression suite](../examples/first-project/checks/regression.toml)
compares both outputs at every tick with the
[approved samples](../examples/first-project/checks/approved.json).
Both runners catch the `>` edit at tick 2 and pass again after you restore `>=`.
