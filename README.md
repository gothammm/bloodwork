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

Blood is pre-alpha and changes often. Bloodwork is tested on Blood 0.0.23.

## Use it

Bloodwork is written in Blood and needs nothing else. Build it from source:

```sh
git clone https://github.com/gothammm/bloodwork
cd bloodwork
blood build bloodwork.main --release -o bloodwork
```

Put the `bloodwork` program that this makes anywhere on your `PATH`, next to `blood`.

Run it from the folder that holds your `workspace.blood` or `package.blood`. Name files or folders to measure only those: `bloodwork core server`.

| Option | What it does |
|---|---|
| `--exclude GLOB` | leaves out matching files, such as `'core/bench.blood'` or `'*_gen.blood'` |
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
5. Runs a test again when its own markers stopped it. A busy loop can print millions of them, and `blood test` gives up on that. Each round leaves out the markers already seen, and halves the rest until the busy ones are found.

## What the numbers mean

- A line is covered when everything that starts on it ran. In `if n < 2 { fail .Small }`, the line is missed until a test makes it fail.
- Test blocks, and files named `tests.blood`, `*_tests.blood` or `*_spec.blood`, are not measured.
- The hits in an LCOV report are the least that a line ran, because markers in busy loops are left out once seen.
- Percentages are rounded down, so 100% means every line.
- Covered means that a line ran. It does not mean that a test would notice if it were wrong.

## Limits

- **Simulated time.** Markers make a test run natively, where `Tasks.Deterministic` and `SimClock` do not advance. A test that depends on them can stop early. Bloodwork runs it again without markers, and if it passes, prints a note instead of a failure. What it covers may be undercounted.
- **Functions that a `const` calls** are not measured. The compiler runs them itself, and it cannot print. They are found by name, in tests and excluded files too. A method of another type with the same name is left out as well.
- **Speed.** Expect a run to take a few times longer than `blood test`, because the copy is compiled from scratch. Tests with busy loops take minutes: each round compiles again.
- **Links** are copied, but the files behind them are not measured.
- **Stopping it with Ctrl-C** leaves its copy in the temporary folder.
- **Dependencies outside the project folder**, such as `.Path { path: "../../elsewhere" }`, are not copied.

## Work on it

```sh
blood check
blood test
```

`src/lex.blood` and `src/read.blood` find the places to mark, `src/run.blood` runs them, and `src/report.blood` prints what they showed. `tests/sample/shapes.blood` holds the awkward syntax. Every line there that should be reported as missed ends in `// miss`.

## License

[MIT](LICENSE)
