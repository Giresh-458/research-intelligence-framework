"""Batch-level acceptance assessment for Funding Agent audit artifacts.

This is deliberately separate from process/test success: a scan can run
successfully while its data is not complete enough to accept.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

# Failures that are imposed by the remote publisher rather than caused by the
# crawler: robots.txt denials and anti-bot / challenge pages. No crawler budget,
# depth setting or code change can turn these into a successful fetch, so an
# audit that treats them as blocking can never pass. They are still recorded.
_EXTERNAL_REFUSAL = re.compile(
    r"robots(?:\.txt)?\s*(?:disallow|unverified|restriction)|robots_policy_|"
    r"anti-?bot|blocked by anti-bot|captcha|challenge|security checkpoint|"
    r"minimal_text|http\s*(?:403|429|451)|forbidden|access denied|"
    r"rate.?limit(?:ed)?|too many requests|datadome",
    re.IGNORECASE,
)

# Gap reasons that mean "the publisher refused us", not "the crawler gave up".
_EXTERNAL_GAP_REASONS = {
    "robots_policy_disallowed",
    "robots_policy_unverified",
    "robots_policy_restriction",  # legacy audit label
    "anti_bot",
    "anti_bot_challenge",
}


def _is_external_refusal(value: Any) -> bool:
    """True when a gap reason or error message is a publisher-side refusal."""
    if isinstance(value, dict):
        value = value.get("reason") or value.get("error") or ""
    return bool(_EXTERNAL_REFUSAL.search(str(value or "")))


def assess_batch_acceptance(
    *,
    run_status: str | None,
    raw_records_count: int,
    selected_actionable_count: int,
    selected_quality_flags: Iterable[dict[str, Any]] = (),
    selected_manual_review_flags: Iterable[dict[str, Any]] = (),
    source_summary: Iterable[dict[str, Any]] = (),
    expected_source_ids: Iterable[str] | None = None,
    record_accounting: dict[str, Any] | None = None,
    allow_empty_actionable_result: bool = False,
    excuse_external_refusals: bool = False,
) -> dict[str, Any]:
    """Return ACCEPTED/BLOCKED plus explicit, deterministic blockers.

    A batch is blocked when the scan failed, no records were emitted, selected calls
    have quality/manual-review flags, or a source has unresolved evidence of
    incomplete acquisition. Callers may explicitly accept a zero-result selector
    outcome; this never relaxes source coverage, evidence, currentness, or accounting
    checks. This function does not infer that a source is complete from a successful
    HTTP response.

    ``excuse_external_refusals`` (default off) lets a source pass when its *only*
    outstanding problems are publisher-side refusals — robots.txt denials or
    anti-bot challenge pages — which no crawl budget or code change can resolve.
    It never excuses truncation, fetch failures, pagination gaps or record-level
    problems, and every excused source is reported back under
    ``documented_limitations`` so the audit still states what was not read.
    """
    blockers: list[dict[str, str]] = []
    documented_limitations: list[dict[str, Any]] = []

    def add(code: str, message: str, source_id: str | None = None) -> None:
        item = {"code": code, "message": message}
        if source_id:
            item["source_id"] = source_id
        if item not in blockers:
            blockers.append(item)

    if run_status != "success":
        add("funding_scan_not_successful", f"Funding scan status is {run_status!r}, not 'success'.")
    if raw_records_count <= 0:
        add("no_records_discovered", "The scan emitted no raw funding records.")
    if selected_actionable_count <= 0 and not allow_empty_actionable_result:
        add("no_actionable_calls", "The strict selector emitted no actionable funding calls.")

    if not isinstance(record_accounting, dict):
        add(
            "record_accounting_missing",
            "The audit did not provide source-to-output record accounting.",
        )
    elif not record_accounting.get("reconciled"):
        add(
            "record_accounting_unreconciled",
            "Source-stage records do not reconcile with processed/emitted records: "
            f"source-to-documents delta={record_accounting.get('unaccounted_source_to_documents_delta')!r}, "
            f"documents-to-output delta={record_accounting.get('unaccounted_documents_to_outputs_delta')!r}.",
        )

    for entry in selected_quality_flags or ():
        title = str(entry.get("title") or "(untitled selected record)")
        issues = entry.get("issues") or []
        add(
            "selected_record_quality_failure",
            f"{title}: " + ", ".join(str(issue) for issue in issues or ["unspecified quality failure"]),
        )

    for entry in selected_manual_review_flags or ():
        title = str(entry.get("title") or "(untitled selected record)")
        flags = entry.get("flags") or []
        add(
            "selected_record_requires_manual_review",
            f"{title}: " + ", ".join(str(flag) for flag in flags or ["manual review required"]),
        )

    sources = list(source_summary or ())
    if not sources:
        add(
            "source_coverage_telemetry_missing",
            "No source-level coverage/verification summary was provided.",
        )

    provided_ids = [str(source.get("source_id") or "").strip() for source in sources]
    provided_id_set = {source_id for source_id in provided_ids if source_id}
    expected_ids = {str(source_id).strip() for source_id in (expected_source_ids or ()) if str(source_id).strip()}
    if expected_ids:
        for missing_id in sorted(expected_ids - provided_id_set):
            add(
                "source_coverage_telemetry_missing",
                "Configured source is missing from the source-level audit summary.",
                missing_id,
            )
        duplicate_ids = sorted({source_id for source_id in provided_ids if source_id and provided_ids.count(source_id) > 1})
        for duplicate_id in duplicate_ids:
            add(
                "source_coverage_telemetry_duplicate",
                "Configured source appears more than once in the source-level audit summary.",
                duplicate_id,
            )

    for source in sources:
        source_id = str(source.get("source_id") or "(unknown source)")
        status = str(source.get("final_status") or "UNKNOWN").upper()
        gaps = int(source.get("coverage_gaps_count") or len(source.get("coverage_gaps") or []))
        skipped = int(source.get("relevant_urls_skipped") or 0)
        failed_pages = int(source.get("pages_failed") or 0)
        failed_details = int(source.get("detail_pages_failed") or 0)
        failed_documents = int(source.get("documents_failed") or 0)
        failed_records = int(source.get("records_failed") or 0)
        truncated = bool(source.get("truncated"))
        pagination_detected = bool(source.get("pagination_detected"))
        pagination_complete = bool(source.get("pagination_complete"))
        exhausted = bool(source.get("discovery_exhausted"))
        errors = source.get("errors") or []
        evidence_verified = source.get("evidence_verified") is True
        currentness_verified = source.get("currentness_verified") is True

        incomplete_reasons: list[str] = []
        # Reasons the publisher imposed and the crawler cannot overcome. Only used
        # when excuse_external_refusals is on and nothing else is outstanding.
        external_reasons: list[str] = []
        if status in {"", "UNKNOWN"}:
            incomplete_reasons.append("source status unknown")
        if not evidence_verified:
            incomplete_reasons.append("evidence not verified")
        if not currentness_verified:
            incomplete_reasons.append("currentness not verified")
        if status in {"PARTIAL", "FAIL", "ERROR", "TEST_TRUNCATED"}:
            incomplete_reasons.append(f"source status={status}")
        if gaps:
            incomplete_reasons.append(f"{gaps} coverage gap(s)")
        if skipped:
            incomplete_reasons.append(f"{skipped} relevant URL(s) skipped")
        if failed_pages or failed_details or failed_documents or failed_records:
            incomplete_reasons.append(
                f"fetch/processing failures: pages={failed_pages}, details={failed_details}, "
                f"documents={failed_documents}, records={failed_records}"
            )
        if truncated:
            incomplete_reasons.append("truncated")
        if pagination_detected and not pagination_complete:
            incomplete_reasons.append("pagination incomplete")
        if not exhausted and status not in {"NOT_APPLICABLE"}:
            incomplete_reasons.append("discovery not exhausted")
        if errors:
            incomplete_reasons.append(f"{len(errors)} reported error(s)")

        # Classify: a source is externally blocked when every gap is a publisher
        # refusal, every error is a publisher refusal, it was not truncated, and it
        # had no fetch/processing failures. Then the only reasons left standing are
        # the derived status/verification ones, which are consequences of the same
        # refusal rather than independent defects.
        if excuse_external_refusals:
            gap_entries = [g for g in (source.get("coverage_gaps") or []) if isinstance(g, dict)]
            error_entries = [e for e in errors if isinstance(e, dict)]
            gaps_ok = all(
                str(gap.get("reason") or "") in _EXTERNAL_GAP_REASONS
                or _is_external_refusal(gap)
                for gap in gap_entries
            )
            errors_ok = all(_is_external_refusal(error) for error in error_entries)

            # A skipped URL or a failed page that IS the refused URL is a consequence
            # of the same refusal, not an independent defect. Count only the parts we
            # cannot attribute to it: a refusal of one page must not excuse a
            # different page that timed out.
            refused_urls = {
                str(entry.get("url") or "").strip()
                for entry in (gap_entries + error_entries)
                if str(entry.get("url") or "").strip()
            }

            def _unattributed(getter) -> list[str]:
                return [
                    str(url) for url in (getter() or [])
                    if str(url or "").strip() and str(url).strip() not in refused_urls
                ]

            unattributed_skipped = _unattributed(lambda: source.get("skipped_urls"))
            unattributed_failed = _unattributed(lambda: source.get("failed_urls"))
            # Fall back to the raw counts when the audit did not carry URL lists:
            # then we cannot prove the failure is the refusal, so it still blocks.
            has_url_detail = bool(
                source.get("skipped_urls") is not None
                or source.get("failed_urls") is not None
            )
            skipped_unexplained = (
                len(unattributed_skipped) if has_url_detail else skipped
            )
            failed_unexplained = (
                len(unattributed_failed) if has_url_detail else (failed_pages + failed_details)
            )
            no_own_failures = not (
                truncated
                or failed_unexplained
                or failed_documents
                or failed_records
                or skipped_unexplained
                or (pagination_detected and not pagination_complete)
            )
            # A refusal must actually be present; an otherwise clean source is not
            # excused via this path.
            refusal_present = bool(gap_entries or error_entries)
            if no_own_failures and refusal_present and gaps_ok and errors_ok:
                # Anything not derived from the refusal still blocks.
                residual = [
                    reason
                    for reason in incomplete_reasons
                    if reason not in {
                        f"source status={status}",
                        "currentness not verified",
                        "discovery not exhausted",
                        # Derived from the same refusal: the fetch never succeeded,
                        # so no per-record evidence could be collected from it.
                        "evidence not verified",
                        f"{skipped} relevant URL(s) skipped",
                        (
                            f"fetch/processing failures: pages={failed_pages}, details={failed_details}, "
                            f"documents={failed_documents}, records={failed_records}"
                        ),
                    }
                    and not reason.endswith("coverage gap(s)")
                    and not reason.endswith("reported error(s)")
                ]
                if not residual:
                    external_reasons = list(dict.fromkeys(
                        [
                            f"{g.get('url') or '(page)'} — {g.get('reason') or 'refused'}"
                            for g in gap_entries
                        ]
                        + [
                            f"{e.get('url') or '(page)'} — {str(e.get('error') or 'refused')[:120]}"
                            for e in error_entries
                        ]
                    ))
                    incomplete_reasons = []

        # Even statuses such as VERIFIED/NO_ACTIVE_OPPORTUNITIES must not
        # conceal evidence of incomplete acquisition.
        if incomplete_reasons:
            add(
                "source_coverage_incomplete",
                "; ".join(incomplete_reasons),
                source_id,
            )
        elif external_reasons:
            documented_limitations.append({
                "source_id": source_id,
                "reason": "publisher_refused_access",
                "detail": external_reasons,
                "final_status": status,
            })

    return {
        "status": "ACCEPTED" if not blockers else "BLOCKED",
        "accepted": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "documented_limitations": documented_limitations,
    }
