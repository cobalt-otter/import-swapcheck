"""Compare top-level Python source entries under two declared project/site pairs."""
import sys


def diagnostic(message):
    # A closed fd 2 makes sys.stderr None. print(file=None) uses stdout.
    if sys.stderr is not None:
        try:
            print(message, file=sys.stderr, flush=True)
        except OSError:
            # Avoid another flush of a closed diagnostic pipe at shutdown.
            sys.stderr = None


if __name__ == "__main__" and not (
    sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
):
    diagnostic("Run with python -I -S -B import_swapcheck.py --help")
    sys.exit(2)

import _imp
import base64
import csv
import hashlib
import io
import json
import keyword
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass, field

HELP = r"""usage: python -I -S -B import_swapcheck.py [--json]
       [--name-file FILE] [--out NEW.json]
       [--markdown] [--csv] [--exclude NAME]
       [--only-different]
       --left PROJECT SITE --right PROJECT SITE
       [NAME ...]

Compare entry files without importing the requested code.
Requires POSIX CPython 3.10+.

PROJECT  Directory containing your script
SITE     One site-packages directory for that project
NAME     Top-level ASCII identifier; no dot or keyword.
         1-256 raw tokens total; duplicates collapse.
--json   Print a JSON receipt
--name-file  Read comma or whitespace separated names
             from a non-symlink UTF-8 file (<=64 KiB).
             A leading UTF-8 BOM is accepted.
--out    Exclusively write JSON receipt to a new file;
         never overwrite an existing file or symlink.
--markdown  Print a Markdown table (not with --json/--csv)
--csv    Print a CSV table (not with --json/--markdown)
--only-different  Hide same rows in text/table views only
--exclude NAME  Exclude NAME after merging (repeatable)

Run the quiz from the repository root. Expect exit 1.
python -I -S -B import_swapcheck.py \
  --left examples/left/project examples/left/site \
  --right examples/right/project examples/right/site \
  lesson_math grading

Exit 0 same, 1 different, 2 usage, runner or output error,
     3 unknown (takes priority over differences)."""
SCOPE = ("Static project then site, exact case. Entry bytes only. Excludes runtime "
         "hooks, other paths, caches and package contents beyond __init__.py. "
         "RECORD is a local claim, not authentication.")
LIMIT = 8 * 1024 * 1024
MAX_ENTRIES = 100_000
MAX_RECORDS = 4096
RECORD_BUDGET = 64 * 1024 * 1024
STARTUP_HOOKS = ("sitecustomize", "usercustomize")


class UsageError(ValueError):
    """Only fixed messages and known option labels may reach stderr."""


def is_venv_root(path):
    try:
        marker = os.lstat(os.path.join(path, "pyvenv.cfg"))
    except OSError:
        return False
    return stat.S_ISREG(marker.st_mode)


NAME_FILE_LIMIT = 64 * 1024


def read_name_tokens(path):
    try:
        before = os.stat(path, follow_symlinks=False)
        if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode):
            raise OSError
        if before.st_size > NAME_FILE_LIMIT:
            raise OSError
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            opened = os.fstat(fd)
            if (not stat.S_ISREG(opened.st_mode)
                    or not os.path.samestat(before, opened)):
                raise OSError
            data = bytearray()
            while len(data) <= NAME_FILE_LIMIT:
                chunk = os.read(
                    fd, min(65536, NAME_FILE_LIMIT + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            raw = bytes(data)
            if len(raw) > NAME_FILE_LIMIT or len(raw) != opened.st_size:
                raise OSError
        finally:
            os.close(fd)
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise UsageError(
            "invalid --name-file (UTF-8 regular file, <=64 KiB).") from None
    return [token for token in re.split(r"[\s,]+", text) if token]


def arguments(args, extras=None):
    roots = {}
    names = []
    machine = False
    name_file = None
    out = None
    markdown = False
    csv_mode = False
    only_different = False
    excluded = []

    def add_name(token):
        # Keep the pre-existing raw-token cap before deduplication.
        if len(names) == 256:
            raise UsageError("supply at most 256 names.")
        if token.startswith("-"):
            raise UsageError(
                f"NAME {len(names) + 1} must be a non-keyword ASCII identifier.")
        if "." in token:
            raise UsageError(
                f"for NAME {len(names) + 1} use the part before the first dot.")
        if (not token.isascii() or not token.isidentifier()
                or keyword.iskeyword(token)):
            raise UsageError(
                f"NAME {len(names) + 1} must be a non-keyword ASCII identifier.")
        names.append(token)

    it = iter(args)
    for arg in it:
        if arg in roots or (arg == "--json" and machine):
            raise UsageError(f"supply {arg} only once.")
        if arg == "--name-file" and name_file is not None:
            raise UsageError("supply --name-file only once.")
        if arg == "--out" and out is not None:
            raise UsageError("supply --out only once.")
        if arg == "--markdown" and markdown:
            raise UsageError("supply --markdown only once.")
        if arg == "--csv" and csv_mode:
            raise UsageError("supply --csv only once.")
        if arg == "--only-different" and only_different:
            raise UsageError("supply --only-different only once.")
        if arg in ("--left", "--right"):
            pair = next(it, ""), next(it, "")
            for role, path in zip(("PROJECT", "SITE"), pair):
                if not path or path.startswith("-") or not os.path.isdir(path):
                    raise UsageError(f"{arg} {role} must be an existing directory.")
            if is_venv_root(pair[1]):
                raise UsageError(f"{arg} SITE looks like a virtual environment root.\n"
                                 "Use its site-packages directory.")
            roots[arg] = pair
        elif arg == "--json":
            machine = True
        elif arg == "--markdown":
            markdown = True
        elif arg == "--csv":
            csv_mode = True
        elif arg == "--only-different":
            only_different = True
        elif arg == "--exclude":
            value = next(it, "")
            if not value or value.startswith("-"):
                raise UsageError(
                    "--exclude needs a NAME not starting with '-'.")
            if "." in value:
                raise UsageError("--exclude NAME cannot contain a dot.")
            if (not value.isascii() or not value.isidentifier()
                    or keyword.iskeyword(value)):
                raise UsageError(
                    "--exclude needs a non-keyword ASCII identifier.")
            excluded.append(value)
        elif arg == "--name-file":
            value = next(it, "")
            if not value or value.startswith("-"):
                raise UsageError(
                    "--name-file needs a path not starting with '-'.")
            name_file = value
            for token in read_name_tokens(value):
                add_name(token)
        elif arg == "--out":
            value = next(it, "")
            if not value or value.startswith("-"):
                raise UsageError("--out needs a path not starting with '-'.")
            out = value
        elif arg.startswith("-"):
            raise UsageError("unknown option (see --help).")
        else:
            add_name(arg)
    for side in ("--left", "--right"):
        if side not in roots:
            raise UsageError(f"supply {side} PROJECT SITE.")
    if sum((machine, markdown, csv_mode)) > 1:
        raise UsageError("choose only one of --json, --markdown, --csv.")
    if not names:
        raise UsageError("supply at least one top-level module name.")
    merged = list(dict.fromkeys(names))
    if excluded:
        drop = set(excluded)
        merged = [name for name in merged if name not in drop]
    if not merged:
        raise UsageError("all names excluded.")
    if extras is not None:
        extras["markdown"] = markdown
        extras["csv"] = csv_mode
        extras["only_different"] = only_different
    return roots["--left"], roots["--right"], merged, machine, out


@contextmanager
def directory(path, parent=None):
    # Explicit roots are trusted. Descendants must never redirect reads.
    flags = os.O_RDONLY | os.O_DIRECTORY
    if parent is not None:
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def listing(fd):
    with os.scandir(fd) as entries:
        for index, item in enumerate(entries):
            if index >= MAX_ENTRIES:
                raise OSError
            yield item.name


class RefusedFile(OSError):
    """Contains only a fixed reason safe for the receipt."""


def read_file(fd, name, limit=LIMIT):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if stat.S_ISLNK(info.st_mode):
        raise RefusedFile("symlink")
    if not stat.S_ISREG(info.st_mode):
        raise RefusedFile("non-regular")
    if info.st_size > limit:
        raise RefusedFile("oversized")
    raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(raw, "rb") as stream:
        opened = os.fstat(raw)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
            raise RefusedFile("changed-during-read")
        content = stream.read(limit + 1)
        if len(content) > limit or len(content) != opened.st_size:
            raise RefusedFile("changed-during-read")
        return content


@dataclass(frozen=True)
class Entry:
    kind: str
    digest: bytes = b""
    size: int = 0
    reason: str = ""
    # Root identity affects shadowing only, never form or byte comparisons.
    # Defer this annotation so older runners reach the version diagnostic.
    root_id: "tuple[int, int] | None" = field(default=None, compare=False, repr=False)

    @property
    def concrete(self):
        return bool(self.digest)


def unsupported(reason):
    return Entry("unsupported", reason=reason)


MISSING = Entry("missing")
NAMESPACE = Entry("namespace")


def candidates(files, names):
    found = {name: set() for name in names}
    for filename in files:
        stem, _, tail = filename.partition(".")
        if stem in found:
            if tail in ("", "py", "pyc") or filename.endswith((".so", ".pyd")):
                found[stem].add(filename[len(stem):])
    return found


def source(fd, stem, suffixes, kind, root_id):
    if any(s.endswith((".so", ".pyd")) for s in suffixes):
        return unsupported("extension")
    if ".py" in suffixes:
        data = read_file(fd, stem + ".py")
        return Entry(kind, hashlib.sha256(data).digest(), len(data), root_id=root_id)
    return unsupported("legacy-bytecode") if ".pyc" in suffixes else MISSING


def inspect_entry(fd, name, suffixes, root_id):
    if name in STARTUP_HOOKS:
        return unsupported("startup-hook")
    if name == "__main__":
        return unsupported("main-module")
    if name in sys.stdlib_module_names or name in sys.builtin_module_names:
        return unsupported("stdlib")
    if _imp.is_frozen(name):
        return unsupported("frozen")
    try:
        bare = False
        if "" in suffixes:
            mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                return unsupported("symlink")
            if stat.S_ISDIR(mode):
                with directory(name, fd) as child:
                    init = candidates(listing(child), ["__init__"])["__init__"]
                    package = source(child, "__init__", init, "package", root_id)
                    if package != MISSING:
                        return package
                    bare = True
        module = source(fd, name, suffixes, "module", root_id)
        return NAMESPACE if bare and module == MISSING else module
    except RefusedFile as exc:
        return unsupported(str(exc))
    except OSError:
        return unsupported("unreadable-or-over-limit")


def release_label(folder):
    label, sep, version = folder[:-len(".dist-info")].rpartition("-")
    if (not sep or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", label)
            or not re.fullmatch(r"[0-9][a-zA-Z0-9.!+_]*", version)):
        return None
    return re.sub(r"[-_.]+", "-", label).lower(), version


def verify(entry, encoded, size):
    if size and not re.fullmatch(r"[0-9]{1,20}", size):
        return "unknown"
    if not encoded:
        return "no-hash"
    if not re.fullmatch(r"sha256=[A-Za-z0-9_-]{43}", encoded):
        return "unknown"
    token = encoded[7:].encode("ascii")
    digest = base64.urlsafe_b64decode(token + b"=")
    if base64.urlsafe_b64encode(digest).rstrip(b"=") != token:
        return "unknown"
    return "match" if digest == entry.digest and (not size or int(size) == entry.size) else "mismatch"


def claims(fd, root, folders, entries):
    """Look up strings only. No path supplied by a CSV row is ever opened."""
    evidence = {n: ("unknown" if e.concrete else "unavailable", None)
                for n, e in entries.items()}
    if not any(e.concrete for e in entries.values()):
        return evidence, False
    targets = {}
    # Lexically collapsing link/.. may name an unrelated directory.
    try:
        resolved = os.path.realpath(root, strict=True)
        if not os.path.samestat(os.stat(resolved), os.fstat(fd)):
            raise OSError
        prefixes = {resolved}
        if os.pardir not in root.split(os.sep):
            prefixes.add(os.path.abspath(root))
    except (OSError, RecursionError):
        return evidence, True
    for name, entry in entries.items():
        if not entry.concrete:
            continue
        path = name + (".py" if entry.kind == "module" else "/__init__.py")
        targets[path] = targets["./" + path] = name
        for prefix in prefixes:
            targets[os.path.join(prefix, path)] = name
        evidence[name] = ("unclaimed", None)
    remaining = RECORD_BUDGET
    incomplete = False
    if len(folders) > MAX_RECORDS:
        incomplete = True
        folders = []
    for folder in folders:
        try:
            with directory(folder, fd) as dist:
                if "RECORD" not in listing(dist):
                    raise OSError
                data = read_file(dist, "RECORD", min(remaining, LIMIT))
                remaining -= len(data)
            text = data.decode("utf-8-sig")
            if not text:
                raise ValueError
            for row in csv.reader(io.StringIO(text, newline=""), strict=True):
                if len(row) != 3 or not row[0] or "\0" in row[0]:
                    raise ValueError
                path, encoded, size = row
                name = targets.get(path)
                if name is None:
                    continue
                if evidence[name][0] != "unclaimed":
                    evidence[name] = ("ambiguous", None)
                else:
                    evidence[name] = (verify(entries[name], encoded, size), release_label(folder))
        except (OSError, ValueError, csv.Error):
            incomplete = True
    if incomplete:
        for name, (state, _) in evidence.items():
            if state not in ("unavailable", "ambiguous"):
                evidence[name] = ("unknown", None)
    return evidence, incomplete


def scan(root, names, site=False):
    warnings = set()
    folders = []

    def filenames(fd):
        for filename in listing(fd):
            if site:
                if filename.endswith(".dist-info") and len(folders) <= MAX_RECORDS:
                    folders.append(filename)
                for suffix in (".pth", ".start"):
                    if filename.endswith(suffix):
                        warnings.add(suffix)
                stem = filename.partition(".")[0]
                if stem in STARTUP_HOOKS:
                    warnings.add(stem)
            yield filename

    try:
        with directory(root) as fd:
            info = os.fstat(fd)
            root_id = (info.st_dev, info.st_ino)
            found = candidates(filenames(fd), names)
            entries = {n: inspect_entry(fd, n, found[n], root_id) for n in names}
            records = {}
            if site:
                records, incomplete = claims(fd, root, folders, entries)
                if incomplete:
                    warnings.add("RECORD-incomplete")
            return entries, records, sorted(warnings)
    except OSError:
        return ({n: unsupported("root-unreadable-or-over-limit") for n in names},
                {n: ("unavailable", None) for n in names}, ["unreadable"])


def select(project, site):
    if project.reason in ("stdlib", "startup-hook", "main-module", "frozen"):
        return "none", project
    if project.concrete or project.reason:
        return "project", project
    if site.concrete or site.reason:
        return "site", site
    return "none", NAMESPACE if NAMESPACE in (project, site) else MISSING


def compare(a, b):
    if not (a.concrete and b.concrete):
        return "unknown"
    return "same" if a.digest == b.digest else "different"


def result(name, lp, ls, rp, rs, left_record, right_record):
    pairs = {"LL": select(lp, ls), "LR": select(lp, rs),
             "RL": select(rp, ls), "RR": select(rp, rs)}
    left, right = pairs["LL"][1], pairs["RR"][1]
    content = compare(left, right)
    status = content
    if content == "same" and pairs["LL"] != pairs["RR"]:
        status = "different"

    def matches(key):
        swapped = pairs[key][1]
        if status != "unknown" and swapped.concrete:
            return swapped == right
        return None

    def describe(role, entry):
        cell = {"origin": role, "kind": entry.kind}
        if entry.reason:
            cell["reason"] = entry.reason
        return cell

    def shadowed(project, site):
        return project.concrete and site.concrete and project.root_id != site.root_id

    lstate, llabel = left_record
    rstate, rlabel = right_record
    return {
        "name": name, "status": status, "bytes": content,
        "cells": {k: describe(role, entry)
                  for k, (role, entry) in pairs.items()},
        "project_swap_matches_right": matches("RL"),
        "site_swap_matches_right": matches("LR"),
        "shadowed": {"left": shadowed(lp, ls), "right": shadowed(rp, rs)},
        "installed": {"bytes": compare(ls, rs), "left": lstate, "right": rstate,
                      "left_kind": ls.kind, "right_kind": rs.kind,
                      "left_reason": ls.reason or None, "right_reason": rs.reason or None,
                      "same_release": llabel == rlabel if llabel and rlabel else None},
    }


def human(report):
    from textwrap import fill

    print("LL = left pair. RR = right pair.")
    print("From LL, swap only the project (RL) or the site (LR).")
    print("Swaps compare kind and bytes to RR, ignoring role.")
    for side, warnings in report["warnings"].items():
        if warnings:
            print(fill(f"{side} site warnings: {', '.join(warnings)}", width=60,
                       subsequent_indent="  ", break_on_hyphens=False))
    answer = {True: "yes", False: "no", None: "unknown"}
    for item in report["results"]:
        print(f"\n{item['name']}: {item['status']} (bytes: {item['bytes']})")
        print("  Matches RR: project swap", answer[item["project_swap_matches_right"]],
              "| site swap", answer[item["site_swap_matches_right"]])
        cells = {}
        for key, cell in item["cells"].items():
            detail = f"({cell['reason']})" if "reason" in cell else ""
            cells[key] = f"{key}={cell['origin']}/{cell['kind']}{detail}"
        for a, b in (("LL", "RR"), ("RL", "LR")):
            print(fill(f"{cells[a]}  {cells[b]}", width=60, initial_indent="  ",
                       subsequent_indent="  ", break_on_hyphens=False))
        hidden = [side for side, flag in item["shadowed"].items() if flag]
        if hidden:
            print("  Project shadows installed source:", ", ".join(hidden))
        installed = item["installed"]
        for side in ("left", "right"):
            reason = installed[side + "_reason"]
            if reason:
                print("  Installed", side, "unsupported:", reason)
        print("  Installed bytes:", installed["bytes"], "| same release labels:",
              answer[installed["same_release"]])
        print("  RECORD left:", installed["left"], "right:", installed["right"])
    print()
    print(fill(SCOPE, width=60))


def markdown_escape(value):
    text = str(value).replace("&", "&amp;")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return text.replace("`", "&#96;").replace("|", r"\|")


def markdown(report):
    print("| name | status | LL | LR | RL | RR |")
    print("| --- | --- | --- | --- | --- | --- |")
    for row in report["results"]:
        cells = []
        for key in ("LL", "LR", "RL", "RR"):
            cell = row["cells"][key]
            label = f"{cell['origin']}/{cell['kind']}"
            if cell.get("reason"):
                label += f" ({cell['reason']})"
            cells.append(markdown_escape(label))
        values = [markdown_escape(row["name"]),
                  markdown_escape(row["status"]), *cells]
        print("| " + " | ".join(values) + " |")


def csv_cell(value):
    text = str(value)
    if text.startswith(("=", "+", "-", "@")):
        text = "'" + text
    return text


def csv_text(report):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        ["name", "status", "LL_kind", "LR_kind", "RL_kind", "RR_kind", "bytes"])
    for row in report["results"]:
        values = [row["name"], row["status"]]
        values.extend(row["cells"][key]["kind"]
                      for key in ("LL", "LR", "RL", "RR"))
        values.append(row["bytes"])
        writer.writerow([csv_cell(value) for value in values])
    return buffer.getvalue()


def write_new(path, text):
    # O_EXCL refuses existing regular files and symlinks (including dangling).
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def main():
    if sys.argv[1:] in (["--help"], ["-h"]):
        print(HELP)
        return 0
    if os.name != "posix" or sys.version_info < (3, 10) or sys.implementation.name != "cpython":
        diagnostic("Requires POSIX CPython 3.10+.")
        return 2
    if len(sys.argv) == 1:
        diagnostic(HELP)
        return 2
    extras = {}
    try:
        left, right, names, machine, out = arguments(sys.argv[1:], extras)
    except UsageError as exc:
        diagnostic(f"error: {exc}\nRun python -I -S -B import_swapcheck.py --help")
        return 2
    lp, _, _ = scan(left[0], names)
    ls, lrecords, lw = scan(left[1], names, True)
    # Reuse only identical inputs within a role. An alias can change
    # which absolute path spellings match the site's RECORD rows.
    rp = lp if right[0] == left[0] else scan(right[0], names)[0]
    if right[1] == left[1]:
        rs, rrecords, rw = ls, lrecords, lw
    else:
        rs, rrecords, rw = scan(right[1], names, True)
    rows = [result(n, lp[n], ls[n], rp[n], rs[n], lrecords[n], rrecords[n]) for n in names]
    report = {"schema": 1, "scope": SCOPE, "warnings": {"left": lw, "right": rw}, "results": rows}
    payload = json.dumps(report, ensure_ascii=True)
    if out is not None:
        try:
            write_new(out, payload + "\n")
        except OSError:
            # Fixed message, and stdout has not been touched yet.
            diagnostic("error: could not write --out file exclusively.")
            return 2
    if machine:
        print(payload)
    else:
        view = report
        if extras.get("only_different"):
            view = {**report, "results": [
                row for row in rows if row["status"] != "same"]}
        if extras.get("markdown"):
            markdown(view)
        elif extras.get("csv"):
            sys.stdout.write(csv_text(view))
        else:
            human(view)
    states = {row["status"] for row in rows}
    return 3 if "unknown" in states else 1 if "different" in states else 0


if __name__ == "__main__":
    if sys.stdout is None:
        sys.exit(2)
    try:
        code = main()
        sys.stdout.flush()
    except KeyboardInterrupt:
        # Never retry a blocked write or expose local paths in a traceback.
        os._exit(130)
    except OSError:
        # Avoid a second failed flush and interpreter diagnostics at shutdown.
        os._exit(2)
    sys.exit(code)
