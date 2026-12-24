# Bloodwork

[![Tests](https://github.com/gothammm/bloodwork/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/gothammm/bloodwork/actions/workflows/test.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Test coverage for the [Blood](https://github.com/anomalyco/blood) language. It shows which lines of your project the tests run, and which they never reach.

```text
$ bloodwork core
file                   lines  covered  missed lines
core/files.blood          71    91.5%  39-40, 42, 73, 77, 116
core/router.blood         64    96.8%  54, 58
core/supervisor.blood     20   100.0%
```

Blood is pre-alpha and changes often. Bloodwork is tested on Blood 0.0.19.

## Use it

It is one Python file with no dependencies. You need Python 3.9 or later, and `blood` on your `PATH`.

```sh
curl -fsSLO https://raw.githubusercontent.com/gothammm/bloodwork/main/bloodwork.py
python3 bloodwork.py
```

Or install it as a command:

```sh
pipx install git+https://github.com/gothammm/bloodwork
bloodwork
```

Run it from the folder that holds your `workspace.blood` or `package.blood`. Name files or folders to measure only those: `bloodwork core server`.

| Option | What it does |
|---|---|
| `--exclude GLOB` | leaves out matching files, such as `'core/bench.blood'` |
| `--test TARGET` | runs only these `blood test` targets |
| `--fail-under PERCENT` | exits with 1 when total coverage is lower |
| `--lcov FILE` | writes an LCOV report, for editors and services such as Codecov |
| `--badge FILE` | writes a [shields.io endpoint](https://shields.io/badges/endpoint-badge) file |
| `--root DIR` | the project to measure, when it is not the current folder |
| `--keep` | keeps the marked copy, to see what was run |

It exits with 0 when all is well, 1 when coverage is under the limit, and 2 when a test fails or the project cannot be measured.

## How it works

1. Copies your project to a temporary folder. Your own files are never changed.
2. Puts a numbered `dbg(..)` at the start of every stretch of code that runs as a unit: a function, a branch, a `match` arm, a closure, or whatever follows a `?`.
3. Runs `blood check`. If the compiler refuses a marker, removes it and tells you how many places could not be measured.
4. Runs `blood test`, and collects the numbers that were printed.

## What the numbers mean

- A line is covered when everything that starts on it ran. In `if n < 2 { fail .Small }`, the line is missed until a test makes it fail.
- Test blocks, and files named `*_tests.blood`, are not measured.
- Percentages are rounded down, so 100% means every line.
- Covered means that a line ran. It does not mean that a test would notice if it were wrong.

## Limits

- **Simulated time.** Markers make a test run natively, where `Tasks.Deterministic` and `SimClock` do not advance. A test that depends on them can stop early. Bloodwork runs it again without markers, and if it passes, prints a note instead of a failure. What it covers may be undercounted.
- **Functions that a `const` calls** are not measured. The compiler runs them itself, and it cannot print. They are found by name, so another function with the same name is left out too.
- **Speed.** Expect a run to take a few times longer than `blood test`, because the copy is compiled from scratch.
- **Dependencies outside the project folder**, such as `.Path { path: "../../elsewhere" }`, are not copied.

## Work on it

```sh
python3 -m unittest discover tests
```

`tests/sample/shapes.blood` holds the awkward syntax. Every line there that should be reported as missed ends in `// miss`.

## License

[MIT](LICENSE)
