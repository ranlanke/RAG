"""Apply an explicit editorial review to a single industry delivery snapshot."""
from hashlib import sha256
import json
import re


VERSION = "industry-editorial-acceptance-v1"
_CHAPTER = re.compile(r"(?m)^##\s+(1[0-6]|[1-9])[.、．]\s+[^\n]+$")


def _sha(text):
    return sha256(text.encode("utf-8")).hexdigest()


def chapter_hashes(report):
    matches = list(_CHAPTER.finditer(report))
    numbers = [int(match[1]) for match in matches]
    if numbers != list(range(1, 17)):
        raise ValueError("行业复核稿须包含顺序完整的16章。")
    return {
        str(number): _sha(report[match.start():matches[i + 1].start() if i + 1 < len(matches) else len(report)].rstrip())
        for i, (number, match) in enumerate(zip(numbers, matches))
    }


def evidence_hash(payload):
    return _sha(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def _assert_accepted(receipt, review, diagnostic, payload, risk_json):
    if (receipt.get("version") != VERSION or not str(receipt.get("reviewed_by") or "").strip()
            or not str(receipt.get("reviewed_at") or "").strip()):
        raise ValueError("缺少明确的行业报告复核记录。")
    if (receipt.get("review_report_sha256") != _sha(review)
            or receipt.get("evidence_sha256") != evidence_hash(payload)
            or receipt.get("risk_sha256") != _sha(risk_json)):
        raise ValueError("正文、事实或风险评估已变化，必须复核当前版本。")
    chapters = receipt.get("chapters") or {}
    hashes = chapter_hashes(review)
    if set(chapters) != set(hashes) or any(
        chapters[n].get("sha256") != checksum
        or chapters[n].get("decision") not in {"accepted", "accepted_with_disclosed_limits"}
        or not str(chapters[n].get("evidence") or "").strip()
        for n, checksum in hashes.items()
    ):
        raise ValueError("16章的验收决定、依据或正文指纹不完整。")
    if not re.fullmatch(r"[a-f0-9]{64}", str(receipt.get("reviewed_word_sha256") or "")):
        raise ValueError("缺少已检查Word版本的文件指纹。")
    if not diagnostic.get("template_validation", {}).get("structure_passed") or diagnostic.get("quality_issues"):
        raise ValueError("编辑复核无法豁免结构或证据校验问题。")
    reasons = diagnostic.get("delivery_review_reasons") or []
    if any(reason.get("code") != "chapter_analysis_pending_review" for reason in reasons):
        raise ValueError("编辑复核无法豁免事实、评分或其他未完成的自动校验。")
    return {reason["chapter"] for reason in reasons}


_EDITORIAL_WORDING = (
    ("和风险研判自动生成，正式交付前建议人工复核。", "和风险研判编制，已完成逐章验收。"),
    ("当前判断的证据支持、统计口径与成立条件仍需人工确认。", "各项判断的适用范围见正文，仍待补证的事项见第16章。"),
    ("复核原文与跨章判断，按第16章完成条件逐项确认。", "按第16章列明的口径及资料要求补证。"),
)


def set_editorial_wording(report, *, accepted):
    chapter_two = next((m.start() for m in _CHAPTER.finditer(report) if m[1] == "2"), None)
    if chapter_two is None:
        return report
    intro, body = report[:chapter_two], report[chapter_two:]
    for pending, checked in _EDITORIAL_WORDING:
        old, new = (pending, checked) if accepted else (checked, pending)
        intro = intro.replace(old, new, 1)
    return intro + body


def matching_editorial_snapshot(report, metadata, payload, risk_json):
    receipt = metadata.get("editorial_acceptance")
    return (isinstance(receipt, dict) and receipt.get("version") == VERSION
            and bool(receipt.get("reviewed_by") and receipt.get("reviewed_at"))
            and metadata.get("delivery_status") == "final_candidate"
            and not metadata.get("delivery_review_reasons") and not metadata.get("quality_issues")
            and metadata.get("reasoning_report_sha256") == _sha(report)
            and receipt.get("evidence_sha256") == evidence_hash(payload)
            and receipt.get("risk_sha256") == _sha(risk_json))


def finalize_editorial_delivery(workflow, project, draft, risk_json, receipt):
    """Close only the reviewed writing notices. Reuse every ordinary delivery check."""
    review, review_diagnostic = workflow._prepare_industry_delivery(project, draft, risk_json)
    payload = project.industry_evidence_payload
    reviewed_chapters = _assert_accepted(receipt, review, review_diagnostic, payload, risk_json)
    notes = project.industry_report_degradations
    final_notes = []
    consumed_limits = set()
    for note in notes:
        chapter = note.get("chapter")
        if note.get("review_type") != "statement_synthesis_review" or chapter not in reviewed_chapters:
            final_notes.append(note)
            continue
        selected = receipt["chapters"][str(chapter)].get("research_limits") or {}
        preserved = []
        for question in note.get("content_coverage", []):
            topic = question.get("question")
            if topic in selected:
                preserved.append({**question, "accepted_scope_limit": selected[topic]})
                consumed_limits.add((str(chapter), topic))
        if preserved:
            final_notes.append({**note, "review_type": "accepted_research_limits",
                                "content_coverage": preserved})
    if consumed_limits != {(n, topic) for n, section in receipt["chapters"].items()
                           for topic in (section.get("research_limits") or {})}:
        raise ValueError("验收记录的研究限制未与当前章节问题匹配。")
    project.industry_report_degradations = final_notes
    try:
        final, diagnostic = workflow._prepare_industry_delivery(project, draft, risk_json)
    finally:
        project.industry_report_degradations = notes
    final = set_editorial_wording(final, accepted=True)
    before, after = chapter_hashes(review), chapter_hashes(final)
    if (diagnostic["delivery_status"] != "final_candidate" or diagnostic["delivery_review_reasons"]
            or any(before[str(i)] != after[str(i)] for i in range(2, 16))):
        raise ValueError("移除复核待办后出现门槛告警或正文变化，须复验新版本。")
    diagnostic["reasoning_report_sha256"] = _sha(final)
    diagnostic["editorial_acceptance"] = receipt
    return final, diagnostic
