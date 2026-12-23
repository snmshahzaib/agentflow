#!/usr/bin/env python3
"""Check the documentation against the implementation.

Documentation rots silently. This fails loudly instead, on the claims that can
be checked mechanically:

1. every relative link in a Markdown file resolves to something that exists;
2. every script the docs tell a reader to run exists and is executable;
3. every image referenced exists;
4. `.env.example` documents every settings field, and documents no field that
   no longer exists;
5. the test counts quoted in the docs match what the suites actually collect.

Run it from the repository root:

    python3 scripts/audit-docs.py

Checks that need a database are deliberately absent -- this must be runnable
from a clean checkout with nothing started.

The test-count checks each need a toolchain: pytest for the backend figure,
pnpm and Playwright for the browser figure. No single CI job has both, so the
counts are split with ``--skip-browser-counts`` and ``--only-browser-counts``
and each job runs the one it can actually collect. **A count that cannot be
collected is a failure, never a skip** -- it used to print a note and pass,
which is how a stale browser figure sat in the README while CI stayed green.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]

LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")

failures: list[str] = []
checks = 0


def fail(message: str) -> None:
    failures.append(message)


def check_links() -> None:
    """Relative links and images must point at something that exists."""
    global checks
    for doc in DOCS:
        text = doc.read_text(encoding="utf-8")
        for match in LINK.finditer(text):
            target = match.group(1).split("#")[0].strip()
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            checks += 1
            resolved = (doc.parent / target).resolve()
            if not resolved.exists():
                line = text[: match.start()].count("\n") + 1
                fail(f"{doc.relative_to(ROOT)}:{line} broken link -> {target}")


def check_referenced_scripts() -> None:
    """A documented command must exist and be runnable."""
    global checks
    pattern = re.compile(r"scripts/[a-z0-9-]+\.(?:sh|py)")
    referenced: set[str] = set()
    for doc in DOCS:
        referenced.update(pattern.findall(doc.read_text(encoding="utf-8")))
    for name in sorted(referenced):
        checks += 1
        path = ROOT / name
        if not path.exists():
            fail(f"documented script does not exist: {name}")
        elif path.suffix == ".sh" and not path.stat().st_mode & 0o111:
            fail(f"documented script is not executable: {name}")


def check_env_example() -> None:
    """`.env.example` must document every settings field, and no stale ones."""
    global checks
    sys.path.insert(0, str(ROOT / "backend"))
    try:
        from app.core.config import Settings
    except Exception as exc:  # pragma: no cover - import guard
        fail(
            f"could not import Settings to audit .env.example ({exc}). "
            "Run this with the backend environment: "
            "cd backend && uv run python ../scripts/audit-docs.py"
        )
        return

    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    # A commented `# KEY=` counts as documented: that is how an optional
    # override should appear, and demanding it be live would push every
    # per-node model override into the active configuration.
    # Strict: an environment key, optionally commented out. Prose inside a
    # comment often contains "=" and must not be mistaken for a key.
    key_line = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=")
    documented = {
        match.group(1)
        for line in example.splitlines()
        if (match := key_line.match(line.strip()))
    }
    # Compose-only knobs: published host ports have no settings field.
    compose_only = {
        "API_PORT",
        "FRONTEND_PORT",
        "POSTGRES_HOST_PORT",
        "REDIS_HOST_PORT",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
    }

    fields = {name.upper() for name in Settings.model_fields}
    checks += len(fields)

    for missing in sorted(fields - documented):
        fail(f".env.example does not document the setting {missing}")
    for stale in sorted(documented - fields - compose_only):
        fail(f".env.example documents {stale}, which is not a settings field")


def _collected(command: list[str], cwd: Path, pattern: re.Pattern[str]) -> int | None:
    try:
        result = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True, timeout=600, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = pattern.search(result.stdout) or pattern.search(result.stderr)
    return int(match.group(1)) if match else None


def _quoted_counts() -> dict[str, list[tuple[Path, int, int]]]:
    """Every test-count figure quoted in the living documents.

    Milestone reports are historical records: each states what was true at that
    milestone, and a figure that has since moved on is not an error to correct.
    Only the living documents are held to current reality.
    """
    quoted: dict[str, list[tuple[Path, int, int]]] = {"backend": [], "browser": []}
    backend_claim = re.compile(r"\*\*(\d{3})\s+(?:passed|backend)|(\d{3})\s+backend tests")
    browser_claim = re.compile(r"(\d{2})\s+(?:browser|Playwright)")

    for doc in (d for d in DOCS if "milestones" not in d.parts):
        text = doc.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for match in backend_claim.finditer(line):
                value = int(match.group(1) or match.group(2))
                quoted["backend"].append((doc, line_no, value))
            for match in browser_claim.finditer(line):
                quoted["browser"].append((doc, line_no, int(match.group(1))))
    return quoted


def _compare(kind: str, actual: int, claims: list[tuple[Path, int, int]]) -> None:
    global checks
    for doc, line_no, value in claims:
        checks += 1
        if value != actual:
            fail(
                f"{doc.relative_to(ROOT)}:{line_no} claims {value} {kind} tests, "
                f"but {actual} are collected"
            )


def check_backend_count() -> None:
    """The backend figure quoted in the docs must match what pytest collects."""
    # The offline suite, which is the figure the docs quote: live-provider
    # tests are collected but skipped without credentials.
    actual = _collected(
        ["uv", "run", "pytest", "--collect-only", "-m", "not live and not live_search"],
        ROOT / "backend",
        # "419/439 tests collected (20 deselected)" when a marker filter
        # applies; "439 tests collected" when none does.
        re.compile(r"(\d+)(?:/\d+)? tests? collected"),
    )
    if actual is None:
        fail(
            "could not collect the backend suite, so the backend test counts in "
            "the docs went unverified. Run this with the backend environment: "
            "cd backend && uv run python ../scripts/audit-docs.py"
        )
        return
    print(f"  backend suite: {actual} tests collected")
    _compare("backend", actual, _quoted_counts()["backend"])


def check_browser_count() -> None:
    """The browser figure quoted in the docs must match what Playwright collects.

    Per project as well as combined, because the combined total is the only
    figure the docs quote and a reader cannot tell from it whether the Firefox
    journey is still there. Printing all three makes the CI log show the
    arithmetic rather than a bare number.
    """
    total_pattern = re.compile(r"Total:\s+(\d+)\s+tests?")
    # Test projects only. The `screenshots` project is a capture tool that
    # writes documentation images, not a test, and counting it would make
    # every honest figure in the docs look wrong by one.
    projects = ("chromium", "firefox")
    per_project: dict[str, int | None] = {
        project: _collected(
            ["pnpm", "exec", "playwright", "test", "--list", f"--project={project}"],
            ROOT / "frontend",
            total_pattern,
        )
        for project in projects
    }
    actual = _collected(
        [
            "pnpm",
            "exec",
            "playwright",
            "test",
            "--list",
            *(f"--project={project}" for project in projects),
        ],
        ROOT / "frontend",
        total_pattern,
    )

    missing = [name for name, count in per_project.items() if count is None]
    if actual is None or missing:
        fail(
            "could not collect the browser suite "
            f"({', '.join(missing) or 'combined'} unavailable), so the browser "
            "test counts in the docs went unverified. This needs Node and the "
            "frontend dependencies: cd frontend && pnpm install --frozen-lockfile"
        )
        return

    counted = {name: count for name, count in per_project.items() if count is not None}
    print(
        "  browser suite: "
        + " + ".join(f"{name} {count}" for name, count in counted.items())
        + f" = {actual} tests collected"
    )
    # The parts must add up to the whole. If they ever disagree, one of the
    # three invocations is selecting something the others are not, and the
    # combined figure can no longer be trusted as the docs' reference.
    if sum(counted.values()) != actual:
        fail(
            f"the per-project browser counts {counted} do not sum to the "
            f"combined total of {actual}"
        )
        return
    _compare("browser", actual, _quoted_counts()["browser"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--skip-browser-counts",
        action="store_true",
        help="run every check except the browser test count, which needs Node "
        "and the frontend dependencies. For the backend CI job.",
    )
    scope.add_argument(
        "--only-browser-counts",
        action="store_true",
        help="run only the browser test count. For the frontend CI job, which "
        "has Node but no backend environment.",
    )
    args = parser.parse_args()

    # Named so the two CI jobs cannot be read as one having lost claims: the
    # backend job's total plus the frontend job's total is the whole audit.
    scope, note = "documentation claims", ""
    if args.only_browser_counts:
        scope = "browser-count claims"
        check_browser_count()
    else:
        check_links()
        check_referenced_scripts()
        check_env_example()
        check_backend_count()
        if args.skip_browser_counts:
            note = " (browser count delegated to the frontend job)"
            print("  browser count: delegated to the frontend CI job")
        else:
            check_browser_count()

    if failures:
        print(f"\n{len(failures)} documentation claim(s) do not match the implementation:\n")
        for failure in failures:
            print(f"  {failure}")
        return 1

    print(f"  {checks} {scope} check out{note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
