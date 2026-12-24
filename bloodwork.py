#!/usr/bin/env python3
"""Bloodwork: test coverage for the Blood language. One file, standard library only.

How it works: copy the project to a temporary folder, put a numbered `dbg(..)` marker at the start
of every stretch of code that runs as a unit, run `blood test` there, and read the numbers back.
Markers never add lines, so positions in the copy match the original.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

__version__ = "0.1.0"
BASE = 770_000_000_000  # marker numbers start here, so a project's own dbg output is not mistaken for one
SKIP_DIRS = {".git", ".blood", ".claude", "node_modules", "target"}


# ── reading Blood ──

class Token:
    __slots__ = ("text", "at", "end", "line", "fresh", "mate")

    def __init__(self, text, at, line, fresh):
        self.text, self.at, self.end, self.line, self.fresh, self.mate = text, at, at + len(text), line, fresh, None


def string_end(src, i):
    """The index after the string whose opening quote is at `i`, holes included."""
    if src.startswith('"""', i):
        quote, i = '"""', i + 3
    else:
        quote, i = '"', i + 1
    while i < len(src):
        if src[i] == "\\":
            i += 2
        elif src.startswith("$${", i):
            i += 2
        elif src.startswith("${", i):
            i, depth = i + 2, 1
            while i < len(src) and depth:
                if src[i] == '"':
                    i = string_end(src, i)
                    continue
                depth += (src[i] == "{") - (src[i] == "}")
                i += 1
        elif src.startswith(quote, i):
            return i + len(quote)
        else:
            i += 1
    return i


OPERATORS = re.compile(r"=>|->|\?\?|&&|\|\||==|!=|<=|>=|\.\.=|\.\.|<<=|>>=|[-+*/%|&^]=|.", re.S)


def lex(src):
    tokens, stack, i, line, fresh = [], [], 0, 1, True
    while i < len(src):
        c = src[i]
        if c == "\n":
            line, fresh, i = line + 1, True, i + 1
            continue
        if c.isspace():
            i += 1
            continue
        if src.startswith("//", i):
            i = src.find("\n", i)
            if i < 0:
                break
            continue
        raw = re.compile(r'r(#*)"').match(src, i)
        word = re.compile(r"r#[A-Za-z_]\w*|[A-Za-z_]\w*|\d\w*").match(src, i)
        if raw:
            end = src.index('"' + raw[1], raw.end()) + 1 + len(raw[1])
        elif c == '"' or src.startswith('b"', i):
            end = string_end(src, i + (c == "b"))
        elif c == "'":
            end = i + (4 if src[i + 1] == "\\" else 3)
        elif word:
            end = word.end()
        else:
            end = OPERATORS.match(src, i).end()
        token = Token(src[i:end], i, line, fresh)
        tokens.append(token)
        if token.text in ("(", "[", "{"):
            stack.append(len(tokens) - 1)
        elif token.text in (")", "]", "}") and stack:
            mate = stack.pop()
            tokens[mate].mate, token.mate = len(tokens) - 1, mate
        line, fresh, i = line + src.count("\n", i, end), False, end
    if stack:
        raise ValueError(f"line {tokens[stack[-1]].line}: `{tokens[stack[-1]].text}` is never closed")
    return tokens


# ── placing markers ──

class Marker:
    """A stretch of code that runs as a unit. `lines` are the source lines it accounts for."""

    def __init__(self, at, line, close=None):
        self.at, self.line, self.close, self.lines, self.id, self.hits = at, line, close, set(), None, 0


SPLITS = {"?", "{", "return", "fail", "break", "continue"}
JOINS_NEXT = {"=", "=>", "->", ",", "(", "[", "&&", "||", "??", "+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">=",
              "&", "|", "^", ":", ".", "in", "is", "move", "mut", "return", "fail", "try", "if", "match", "while", "for"}
JOINS_PREVIOUS = {"&&", "||", "??", "+", "*", "/", "%", "==", "!=", "<=", ">=", "=", "=>", "is", "else", "catch",
                  ")", "]", ","}
ROWS = {"needs", "fails", "from"}


class Reader:
    def __init__(self, src):
        self.t = lex(src)
        self.markers = []
        self.functions = []  # (name, its markers, the names it calls)
        self.constants = set()  # the names that `const` values call

    def text(self, i):
        return self.t[i].text if 0 <= i < len(self.t) else ""

    def starts_statement(self, i, first):
        if i == first:
            return True
        tok, before = self.t[i], self.text(i - 1)
        if before == ";":
            return True
        if not tok.fresh or before in JOINS_NEXT or tok.text in JOINS_PREVIOUS:
            return False
        if tok.text == ".":  # `.with_header(..)` continues a chain; `.Ok(..)` is a new value
            return self.text(i + 1)[:1].isupper()
        if tok.text in ("-", "|"):  # Blood reads `- x` as subtraction and `-x` as a new statement
            return self.t[i + 1].at == tok.end
        return True

    def items(self, i, end):
        """Definitions: find function bodies, step into containers, and leave tests alone."""
        while i < end:
            word = self.text(i)
            if word == "test" and self.text(i + 1).startswith('"'):
                i = self.next_brace(i, end)
                i = self.t[i].mate + 1 if i is not None else end
            elif word == "fn":
                body = self.body_of(i, end)
                if body is None:
                    i += 1
                else:
                    first, close = len(self.markers), self.t[body].mate
                    self.block(body + 1, close)
                    self.functions.append((self.text(i + 1), self.markers[first:], self.calls(body, close)))
                    i = close + 1
            elif word == "const":
                start = i
                i += 1
                while i < end and not self.starts_statement(i, start):
                    i = self.t[i].mate + 1 if self.t[i].mate is not None and self.t[i].mate > i else i + 1
                self.constants |= self.calls(start, i)
            elif word in ("layer", "impl", "trait", "service"):
                body = self.body_of(i, end)
                if body is None:
                    i += 1
                elif self.text(body - 1) == "=":
                    i = self.t[body].mate + 1
                else:
                    self.items(body + 1, self.t[body].mate)
                    i = self.t[body].mate + 1
            elif self.t[i].mate is not None and self.t[i].mate > i:
                i = self.t[i].mate + 1
            else:
                i += 1

    def calls(self, i, end):
        """The names called between two tokens: `twice` in `math.twice(2)`."""
        return {self.text(k) for k in range(i, end) if self.text(k + 1) == "(" and re.fullmatch(r"[a-z_]\w*", self.text(k))}

    def next_brace(self, i, end):
        while i < end and self.text(i) != "{":
            i += 1
        return i if i < end else None

    def body_of(self, i, end):
        """The `{` that opens a definition's body, past `needs { .. }` and the like."""
        start = i
        i += 1
        while i < end:
            word = self.text(i)
            if word == "{":
                if self.text(i - 1) in ROWS or self.text(i - 1) == "ensures":
                    i = self.t[i].mate + 1
                    continue
                return i
            if word == "}" or word == ";":
                return None
            if i > start + 1 and self.t[i].fresh and word in ("fn", "pub", "priv", "test", "struct", "enum", "@", "const", "namespace"):
                return None
            i = self.t[i].mate + 1 if word in ("(", "[") else i + 1
        return None

    def block(self, start, end):
        """Statements. Each gets a marker unless the one before it was sure to reach it."""
        if start >= end:
            return
        marker, must_mark, i = None, True, start
        while i < end:
            if self.text(i) == ";":
                i += 1
                continue
            stop = i + 1
            j = i
            while j < end:
                if j > i and self.starts_statement(j, i):
                    break
                j = self.t[j].mate + 1 if self.t[j].mate is not None and self.t[j].mate > j else j + 1
                stop = j
            if must_mark:
                marker = self.mark(i)
            must_mark = any(self.text(k) in SPLITS for k in range(i, stop))
            self.expression(i, stop, marker)
            i = stop

    def mark(self, i, close=None):
        marker = Marker(self.t[i].at, self.t[i].line, close)
        self.markers.append(marker)
        return marker

    def own(self, i, marker):
        if self.text(i) not in ("}", ")", "]", "{", "else", ","):
            marker.lines.add(self.t[i].line)

    def expression(self, i, end, marker):
        """Walks code that belongs to `marker`, handing nested blocks, arms and closures their own."""
        header = None  # the keyword whose `{` is still to come
        while i < end:
            word = self.text(i)
            self.own(i, marker)
            if word in ("if", "while", "for", "match", "loop") and self.text(i - 1) != ".":
                header = word
            elif word == "{":
                close, before = self.t[i].mate, self.text(i - 1)
                after = self.text(close + 1)
                closure = self.closure_body(i, close)
                if before == "provide" or before in ROWS:
                    pass
                elif before == "catch" or (header == "match" and not self.is_pattern(i, after)):
                    self.arms(i + 1, close)
                    header = None
                elif closure is not None:
                    self.block(closure, close)
                elif header and not self.is_pattern(i, after):
                    self.block(i + 1, close)
                    header = None
                elif before in ("else", "try", "defer", "errdefer", "scope", "fork", "=>", "=", "(", ",", "}", ")", "??", "|"):
                    self.block(i + 1, close)
                else:
                    self.expression(i + 1, close, marker)  # a struct literal, `all { .. }` or `race { .. }`
                i = close + 1
                continue
            elif word in ("(", "["):
                self.expression(i + 1, self.t[i].mate, marker)
                i = self.t[i].mate + 1
                continue
            i += 1

    def is_pattern(self, i, after):
        """`if x is .Note { score, .. } {`: braces in a header that are not its body."""
        return self.text(i - 1)[:1].isupper() and after in ("{", "&&", "||", ")")

    def closure_body(self, i, close):
        """The first token after `{ a, b =>`, or None when this brace is not a closure."""
        j = i + 1
        while j < close and j < i + 40:
            word = self.text(j)
            if word == "=>":
                return j + 1
            if word == "(":
                j = self.t[j].mate + 1
                continue
            if not (re.fullmatch(r"\w+", word) or word in (",", ":", ".", "->", "<", ">", "[", "]")):
                return None
            if j > i + 1 and self.t[j].fresh:
                return None
            j += 1
        return None

    def arms(self, i, end):
        while i < end:
            while i < end and self.text(i) != "=>":
                i = self.t[i].mate + 1 if self.t[i].mate is not None and self.t[i].mate > i else i + 1
            i += 1
            if i >= end:
                return
            start = i
            while i < end:
                if self.text(i) == "," or (i > start and self.starts_statement(i, start)):
                    break
                i = self.t[i].mate + 1 if self.t[i].mate is not None and self.t[i].mate > i else i + 1
            if self.text(start) == "{" and self.t[start].mate == i - 1:
                self.block(start + 1, i - 1)
            elif self.text(start) != "?":  # `_ => ?` passes a failure on and is not an expression
                self.expression(start, i, self.mark(start, close=self.t[i - 1].end))


def read(src):
    reader = Reader(src)
    reader.items(0, len(reader.t))
    return reader


def run_by_constants(readers):
    """Markers in functions that a `const` calls, directly or not. Constants are worked out by the
    compiler, which cannot print, and `blood check` does not notice. Goes by name alone, so a
    function that shares its name with one of these is left out too."""
    todo, seen, found = set().union(*(r.constants for r in readers)), set(), []
    while todo:
        seen |= todo
        called = [f for r in readers for f in r.functions if f[0] in todo]
        found += [m for _, markers, _ in called for m in markers]
        todo = set().union(*(names for _, _, names in called)) - seen
    return found


def insert(src, markers):
    edits = []
    for m in markers:
        if m.close is None:
            edits.append((m.at, 1, f"dbg({BASE + m.id}u64); "))
        else:
            edits.append((m.at, 1, f"{{ dbg({BASE + m.id}u64); "))
            edits.append((m.close, 0, " }"))
    out, at = [], 0
    for where, _, text in sorted(edits, key=lambda e: (e[0], e[1])):
        out += [src[at:where], text]
        at = where
    return "".join(out) + src[at:]


# ── running ──

class Failed(Exception):
    pass


def blood(args, cwd):
    try:
        done = subprocess.run(["blood", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    except FileNotFoundError:
        raise Failed("`blood` is not on your PATH") from None
    return done.returncode, done.stdout + done.stderr


def sources(root, paths, exclude=()):
    chosen = []
    for path in paths:
        base = (root / path).resolve()
        if not base.exists():
            raise Failed(f"no such path: {path}")
        if not base.is_relative_to(root):
            raise Failed(f"{path} is outside {root}")
        found = [base] if base.is_file() else sorted(p for p in base.rglob("*.blood") if p.is_file())
        chosen += [p for p in found if not SKIP_DIRS & set(p.relative_to(root).parts)]
    names = ("package.blood", "workspace.blood")
    return [p for p in dict.fromkeys(chosen) if p.name not in names and not p.stem.endswith(("_test", "_tests"))
            and not any(p.relative_to(root).match(pattern) for pattern in exclude)]


def copy_project(root, work):
    def skip(folder, names):
        return [n for n in names if n in SKIP_DIRS]
    shutil.copytree(root, work, ignore=skip, symlinks=True)
    if (work / "package.lock").exists():
        code, out = blood(["pkg", "fetch"], work)
        if code:
            raise Failed("cannot fetch the locked packages:\n" + out.strip()[-1500:])


def restore(work, files):
    for path, (src, _) in files.items():
        (work / path).write_text(src)


def settle(work, files, say):
    """Checks the marked copy, and removes markers the compiler refuses until it is accepted."""
    dropped = 0
    for _ in range(12):
        for path, (src, markers) in files.items():
            (work / path).write_text(insert(src, markers))
        code, out = blood(["check", "--all-errors"], work)
        if code == 0:
            return dropped
        if not dropped:  # is it the markers, or was the project broken before?
            restore(work, files)
            code, original = blood(["check"], work)
            if code:
                raise Failed("the project does not pass `blood check`:\n" + original.strip()[-1500:])
        places = {(p, int(line)) for p, line in re.findall(r"(?:-->|\bat) ([^\s:]+\.blood):(\d+)", out)}
        removed = 0
        for path, line in places:
            if path not in files:
                continue
            src, markers = files[path]
            near = [m for m in markers if m.line == line or line in m.lines]
            if not near:  # the error is about the whole function: give up on the closest marker above
                near = [m for m in markers if m.line <= line][-1:]
            for m in near:
                markers.remove(m)
            removed += len(near)
        if not removed:
            raise Failed("the marked copy does not compile, and no marker is to blame:\n" + out.strip()[-1500:])
        dropped += removed
        say(f"{removed} markers refused by the compiler, trying without them")
    raise Failed("gave up removing refused markers")


def test_results(work, targets):
    _, out = blood(["--json", "test", "--show-output", *targets], work)
    line = next((l for l in out.splitlines() if l.startswith('{"route"')), None)
    if line is None:
        raise Failed("`blood test` gave no result:\n" + out.strip()[-1500:])
    return json.loads(line)["choices"]


def broken(test):
    """Why a test did not pass, or None."""
    if test.get("refusal"):
        return test["refusal"]
    stop = (test.get("observation") or {}).get("stop")
    return None if stop == "Complete" or test.get("cached") else f"{stop or 'no result'}".lower()


def run_tests(work, targets, by_id, files):
    """Counts what each test ran. Returns the passes, the tests only markers break, and the failures."""
    passed, suspects = 0, {}
    for test in test_results(work, targets):
        output = (test.get("observation") or {}).get("stderr") or ""
        for number in re.findall(rf"\b({str(BASE)[:3]}\d{{9}})\b", output):
            marker = by_id.get(int(number) - BASE)
            if marker:
                marker.hits += 1
        why = broken(test)
        if why:
            suspects[test["name"]] = why
        else:
            passed += 1
    if not suspects:
        return passed, [], []
    # Markers make a test run natively, where simulated time stands still. Ask the original code.
    restore(work, files)
    again = {t["name"]: broken(t) for t in test_results(work, list(suspects))}
    failures = [f"{name}: {again.get(name, 'no result')}" for name in suspects if again.get(name, "no result")]
    return passed, [name for name in suspects if name in again and not again[name]], failures


# ── reporting ──

def line_hits(markers):
    """Hits per line. A line where several markers start counts only when all of them ran."""
    hits, starts = {}, {}
    for m in markers:
        starts.setdefault(m.line, []).append(m.hits)
        for line in m.lines:
            hits[line] = max(hits.get(line, 0), m.hits)
    hits.update({line: min(counts) for line, counts in starts.items()})
    return hits


def ranges(numbers):
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def percent(covered, total):
    """Rounded down, so 100 always means every line."""
    return 100.0 if not total else int(1000 * covered / total) / 10


def table(report):
    rows = [(p, len(h), sum(1 for n in h.values() if n), ranges(l for l, n in h.items() if not n)) for p, h in report.items() if h]
    rows.append(("total", sum(r[1] for r in rows), sum(r[2] for r in rows), ""))
    width = max(len(r[0]) for r in rows)
    out = [f"{'file':<{width}}  lines  covered  missed lines"]
    for name, total, covered, missed in rows:
        out.append(f"{name:<{width}}  {total:>5}  {percent(covered, total):>6.1f}%  {missed}".rstrip())
    return "\n".join(out), percent(rows[-1][2], rows[-1][1])


def lcov(report):
    out = []
    for path, hits in report.items():
        out += ["TN:", f"SF:{path}", *(f"DA:{line},{n}" for line, n in sorted(hits.items())),
                f"LF:{len(hits)}", f"LH:{sum(1 for n in hits.values() if n)}", "end_of_record"]
    return "\n".join(out) + "\n"


def badge(total):
    color = next(c for floor, c in ((90, "brightgreen"), (75, "green"), (60, "yellow"), (0, "red")) if total >= floor)
    return json.dumps({"schemaVersion": 1, "label": "coverage", "message": f"{total:.0f}%" if total == int(total) else f"{total}%", "color": color})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bloodwork", description="Measure which lines of a Blood project its tests run.")
    ap.add_argument("paths", nargs="*", default=["."], help="files or folders to measure (default: everything)")
    ap.add_argument("--root", default=".", help="the project: the folder with workspace.blood or package.blood")
    ap.add_argument("--test", action="append", default=[], metavar="TARGET", help="run only these `blood test` targets")
    ap.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="leave out files such as 'core/bench.blood'")
    ap.add_argument("--lcov", metavar="FILE", help="write an LCOV report")
    ap.add_argument("--badge", metavar="FILE", help="write a shields.io endpoint file")
    ap.add_argument("--fail-under", type=float, metavar="PERCENT", help="exit with 1 when total coverage is lower")
    ap.add_argument("--keep", action="store_true", help="keep the marked copy and print where it is")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)
    say = lambda text: print(f"bloodwork: {text}", file=sys.stderr)

    root = Path(args.root).resolve()
    temp = Path(tempfile.mkdtemp(prefix="bloodwork-"))
    try:
        if not any((root / n).exists() for n in ("workspace.blood", "package.blood")):
            raise Failed(f"{root} has no workspace.blood or package.blood")
        files, by_id, readers = {}, {}, []
        for path in sources(root, args.paths, args.exclude):
            src = path.read_text()
            try:
                readers.append(read(src))
            except (ValueError, IndexError) as e:
                raise Failed(f"cannot read {path.relative_to(root)}: {e}") from None
            markers = readers[-1].markers
            for m in markers:
                m.id = len(by_id)
                by_id[m.id] = m
            if markers:
                files[str(path.relative_to(root))] = (src, markers)
        if not by_id:
            raise Failed("found no functions to measure")
        unmarkable = set(run_by_constants(readers))
        for _, markers in files.values():
            markers[:] = [m for m in markers if m not in unmarkable]
        work = temp / root.name
        copy_project(root, work)
        dropped = len(unmarkable) + settle(work, files, say)
        passed, disturbed, failures = run_tests(work, args.test, by_id, files)
        report = {path: line_hits(markers) for path, (_, markers) in files.items()}
        text, total = table(report)
        print(text)
        if dropped:
            say(f"{dropped} of {len(by_id)} places could not be measured and are left out")
        if args.lcov:
            Path(args.lcov).write_text(lcov(report))
        if args.badge:
            Path(args.badge).write_text(badge(total) + "\n")
        if args.keep:
            say(f"marked copy: {work}")
        for name in disturbed:
            say(f"note: `{name}` passes, but stops early with markers in place, so what it covers may be undercounted")
        if failures:
            raise Failed(f"{len(failures)} tests failed:\n  " + "\n  ".join(failures[:20]))
        say(f"{passed + len(disturbed)} tests passed")
        if args.fail_under is not None and total < args.fail_under:
            say(f"{total}% is under the required {args.fail_under}%")
            return 1
        return 0
    except Failed as e:
        say(str(e))
        return 2
    finally:
        if not args.keep:
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
