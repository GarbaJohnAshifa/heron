"""Command-line interface: ``python -m heron <path>``.

``--assess`` adds an LLM second opinion per email (Module 8). It degrades gracefully:
without ``GEMINI_API_KEY`` or the ``[ai]`` extra it warns and shows the heuristic
verdicts only, and a failed model call never hides the heuristic result.
"""

import argparse
import json
import logging
import sys
import uuid
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from pydantic import ValidationError

from heron.config import Settings
from heron.logs import configure_logging, request_id
from heron.models import ParsedEmail, TriageResult, Verdict
from heron.parser import parse_eml
from heron.scorer import triage
from heron.storage import VerdictStore

logger = logging.getLogger("heron")


def build_parser() -> argparse.ArgumentParser:
    """Return the parser of the command-line arguments."""
    parser = argparse.ArgumentParser(prog="heron", description="Triage phishing emails.")
    parser.add_argument("path", type=Path, help="an .eml file or a folder of .eml files")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--db", help="also store the verdicts in this SQLite file ($HERON_DB)")
    parser.add_argument("--assess", action="store_true", help="add an LLM second opinion")
    parser.add_argument("-v", "--verbose", action="store_true", help="log every verdict")
    return parser


def read_mail(path: Path) -> list[ParsedEmail]:
    """Parse one .eml file, or every .eml file in a folder, in name order."""
    files = sorted(path.glob("*.eml")) if path.is_dir() else [path]
    emails = []
    for file in files:
        with open(file, encoding="utf-8", errors="ignore") as f:
            emails.append(parse_eml(f.read(), file.name))
    return emails


def check_mail(path: Path) -> list[TriageResult]:
    """Triage one .eml file, or every .eml file in a folder, in name order."""
    return [triage(email) for email in read_mail(path)]


def assess(emails: list[ParsedEmail], settings: Settings) -> dict[str, dict[str, object]]:
    """LLM assessments by email id; empty, with a warning, when the AI layer is unavailable."""
    if settings.gemini_api_key is None:
        print("warning: --assess needs GEMINI_API_KEY; heuristic verdicts only", file=sys.stderr)
        return {}
    try:
        from heron.ai.classify import AssessmentError, generate_assessment
        from heron.ai.gemini import GeminiClient, LLMResponseError, LLMTransportError
    except ImportError:  # the [ai] extra (google-genai, httpx, pydantic) is not installed
        print("warning: --assess needs the [ai] extra; heuristic verdicts only", file=sys.stderr)
        return {}
    client = GeminiClient.from_settings(settings)
    out: dict[str, dict[str, object]] = {}
    for email in emails:
        try:
            out[email.email_id] = generate_assessment(email, client).model_dump()
        except (AssessmentError, LLMResponseError, LLMTransportError) as exc:
            print(f"warning: no AI assessment for {email.email_id}: {exc}", file=sys.stderr)
    return out


def report(results: list[TriageResult], assessments: dict[str, dict[str, object]]) -> None:
    """Print each verdict with the findings behind it, then a summary."""
    for r in results:
        print(f"{r.email_id:<28} {r.verdict:<10} score={r.score}")
        for f in r.findings:
            print(f"    - {f.code} (+{f.weight}): {f.detail}")
        if (ai := assessments.get(r.email_id)) is not None:
            print(f"    AI second opinion: {ai['verdict']} (confidence {ai['confidence']})")
    counts = Counter(r.verdict for r in results)
    print(
        f"{len(results)} emails: {counts[Verdict.PHISHING]} phishing, "
        f"{counts[Verdict.SUSPICIOUS]} suspicious, {counts[Verdict.BENIGN]} benign"
    )


def main(argv: list[str] | None = None) -> int:
    """Run the triage on the path given on the command line; return the exit code."""
    try:
        settings = Settings()
    except ValidationError as exc:
        print(f"error: invalid configuration:\n{exc}", file=sys.stderr)
        return 2
    args = build_parser().parse_args(argv)
    configure_logging("DEBUG" if args.verbose else settings.log_level)
    request_id.set(uuid.uuid4().hex[:12])
    try:
        emails = read_mail(args.path)
    except FileNotFoundError:
        print("error: no such file or folder:", args.path, file=sys.stderr)
        return 2
    results = [triage(email) for email in emails]
    assessments = assess(emails, settings) if args.assess else {}
    for r in results:
        logger.debug(
            "verdict", extra={"email_id": r.email_id, "verdict": r.verdict, "score": r.score}
        )
    flagged = sum(1 for r in results if r.verdict != Verdict.BENIGN)
    logger.info("triaged %d emails, %d flagged", len(results), flagged, extra={"flagged": flagged})
    db = args.db or settings.db
    if db:
        store = VerdictStore(db)
        saved = store.save(results)
        store.close()
        logger.info("stored %d verdicts", saved, extra={"db": db})
    if args.json:
        rows = [asdict(r) for r in results]
        if args.assess:
            for row in rows:
                row["assessment"] = assessments.get(row["email_id"])
        print(json.dumps(rows, indent=2))
    else:
        report(results, assessments)
    return 0
