"""Report generation (Markdown + PDF). Content is assembled only from stored tool outputs."""

from __future__ import annotations

import base64
import io
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import ValidationFailed  # noqa: E402
from app.core.principal import Principal  # noqa: E402
from app.db import models as m  # noqa: E402
from app.db.ownership import get_owned, owned_select  # noqa: E402
from app.services import datasets as dsvc  # noqa: E402
from app.services import ml as mlsvc  # noqa: E402

INK, ACCENT, MUTED, GRID = "#1C2430", "#1F6F6B", "#8A94A3", "#E6E3DC"


@dataclass
class Section:
    heading: str
    paragraphs: list[str] = field(default_factory=list)
    table: tuple[list[str], list[list[Any]]] | None = None
    chart_png: bytes | None = None
    chart_caption: str | None = None


@dataclass
class ReportDoc:
    title: str
    kind: str
    summary: str
    sections: list[Section]
    sources: list[dict[str, Any]]


def _style(ax: Any) -> None:
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(MUTED)
    ax.tick_params(colors=INK, labelsize=8)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def bar_png(labels: list[str], values: list[float], xlabel: str) -> bytes:
    fig, ax = plt.subplots(figsize=(6.4, 0.32 * max(4, len(labels)) + 0.8), dpi=150)
    ax.barh(labels[::-1], values[::-1], color=ACCENT, height=0.6)
    ax.set_xlabel(xlabel, color=INK, fontsize=8)
    _style(ax)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.4f}" if abs(v) < 1000 else f"{v:,.1f}"
    if isinstance(v, int):
        return f"{v:,}"
    return "" if v is None else str(v)


# builders ------------------------------------------------------------------
def dataset_report(db: Session, p: Principal, dataset_id: int) -> ReportDoc:
    ds = dsvc.get(db, p, dataset_id)
    prof = dsvc.latest_profile(db, ds)
    st = prof.stats
    secs = [Section("Overview", [f"Rows: {st['rows']:,}. Columns: {st['columns']}. Missing cells: "
                                 f"{st['missing_cells_pct']}%. Duplicate rows: {st['duplicate_rows']:,}."])]
    cols = prof.columns
    secs.append(Section("Columns", table=(["Column", "Type", "Missing %", "Unique"],
                                          [[c["name"], c["kind"], f"{c['missing_pct']:.2f}", c["unique"]] for c in cols[:40]])))
    miss = sorted([c for c in cols if c["missing_pct"] > 0], key=lambda c: -c["missing_pct"])[:12]
    if miss:
        secs.append(Section("Missing values", chart_png=bar_png([c["name"] for c in miss],
                                                                [c["missing_pct"] for c in miss], "% missing"),
                            chart_caption="Columns with missing values, % of rows"))
    num = [c for c in cols if c.get("stats")][:15]
    if num:
        secs.append(Section("Numeric statistics", table=(["Column", "Mean", "Median", "Min", "Max", "Std"], [
            [c["name"], c["stats"].get("mean"), c["stats"].get("median"), c["stats"].get("min"), c["stats"].get("max"),
             c["stats"].get("std")] for c in num])))
    if prof.insights:
        secs.append(Section("Computed findings", ["\n".join(f"- {i['message']}" for i in prof.insights[:15])]))
    if prof.llm_summary:
        meta = prof.llm_summary_meta or {}
        note = ("All numbers in this summary were matched to computed statistics."
                if meta.get("grounded") else
                f"Unverified numbers flagged: {', '.join(meta.get('unverified_numbers', []))}.")
        secs.append(Section(f"Narrative summary ({meta.get('provider', 'unknown')})", [prof.llm_summary, note]))
    return ReportDoc(f"Dataset analysis: {ds.name} v{ds.version}", "dataset",
                     f"{st['rows']:,} rows, {st['columns']} columns, {len(prof.insights)} computed findings.",
                     secs, [{"type": "dataset", "id": ds.id, "version": ds.version, "sha256": ds.content_sha256}])


def model_report(db: Session, p: Principal, model_id: int) -> ReportDoc:
    model = mlsvc.get(db, p, model_id)
    ev = mlsvc.evaluation(db, model)
    if ev is None:
        raise ValidationFailed("model has no evaluation yet")
    metrics = {k: v for k, v in ev.metrics.items() if isinstance(v, (int, float))}
    secs = [Section("Model", [f"{model.name} v{model.version}. Algorithm: {model.algorithm} ({model.framework}). "
                              f"Task: {model.task_type}. Target: {model.target_column or 'n/a'}.",
                              f"Trained on dataset {model.dataset_id} version {model.dataset_version} "
                              f"(sha256 {model.dataset_sha256[:12]}...). Seed {model.random_seed}. "
                              f"Split: {ev.split_info}."]),
            Section("Test-set metrics", table=(["Metric", "Value"], [[k, v] for k, v in metrics.items()]))]
    if ev.confusion_matrix:
        labels = ev.confusion_matrix["labels"]
        secs.append(Section("Confusion matrix (rows = actual, columns = predicted)",
                            table=(["actual \\ predicted", *labels],
                                   [[labels[i], *row] for i, row in enumerate(ev.confusion_matrix["matrix"])])))
    imp = ev.details.get("feature_importance") or []
    if imp:
        secs.append(Section("Feature importance", chart_png=bar_png([i["feature"][:40] for i in imp[:12]],
                                                                    [i["importance"] for i in imp[:12]], "importance"),
                            chart_caption="Model-native importance (impurity or |coefficient|)"))
    prof = ev.details.get("cluster_profiles")
    if prof:
        secs.append(Section("Cluster profiles", table=(["Cluster", "Size", "Share %"],
                                                       [[c["cluster"], c["size"], c["share_pct"]] for c in prof])))
    secs.append(Section("Limitations", [
        "Metrics are measured on a single held-out split and can vary with a different seed.",
        "The model reflects patterns in the training data only; it does not establish causation."]))
    return ReportDoc(f"Model evaluation: {model.name} v{model.version}", "model",
                     ", ".join(f"{k}={_fmt(v)}" for k, v in list(metrics.items())[:4]), secs,
                     [{"type": "model", "id": model.id, "artifact_sha256": model.artifact_sha256},
                      {"type": "dataset", "id": model.dataset_id, "version": model.dataset_version}])


def rag_report(question: str, result: dict[str, Any]) -> ReportDoc:
    secs = [Section("Question", [question]), Section("Answer", [result["answer"]])]
    if result.get("citations"):
        secs.append(Section("Verified sources", table=(["#", "Document", "Page", "Quote"], [
            [c["block"], c["filename"], c["page_number"] or "-", c["quote"][:160]] for c in result["citations"]])))
    secs.append(Section("Method", [f"Mode: {result.get('mode')}. Provider: {result.get('provider')}. "
                                   f"Verification: {result.get('verification', 'n/a')}. "
                                   f"Distance threshold {result['threshold']['value']} "
                                   f"({'calibrated' if result['threshold']['calibrated'] else 'uncalibrated default'})."]))
    return ReportDoc(f"Document findings: {question[:80]}", "rag", result["answer"][:300], secs,
                     [{"type": "document", "id": c["document_id"], "page": c["page_number"], "chunk_id": c["chunk_id"]}
                      for c in result.get("citations", [])])


def agent_report(title: str, request: str, results: list[dict[str, Any]], run_id: int | None) -> ReportDoc:
    secs = [Section("Request", [request])]
    sources: list[dict[str, Any]] = []
    for r in results:
        paras = [r.get("summary", "")]
        for w in r.get("warnings", [])[:5]:
            paras.append(f"Warning: {w}")
        sec = Section(f"{r.get('agent', 'agent')}: {r.get('title', '')}".strip(": "), paras)
        tbl = r.get("table")
        if tbl:
            sec.table = (tbl["columns"], tbl["rows"][:30])
        secs.append(sec)
        sources += r.get("sources", [])
    secs.append(Section("Provenance", ["Every section above was produced by a registered tool in agent run "
                                       f"{run_id}. Numbers come from computations; document claims carry citations."]))
    return ReportDoc(title, "agent", f"{len(results)} verified result(s) from agent run {run_id}.", secs, sources)


# rendering -----------------------------------------------------------------
def source_label(src: dict[str, Any]) -> str:
    """Readable provenance line, e.g. 'dataset #1, version 1, sha256 377de4a4f08f...'."""
    parts = [f"{src.get('type', 'source')} #{src.get('id', '?')}"]
    for key in ("version", "page", "chunk_id"):
        if src.get(key) is not None:
            parts.append(f"{key.replace('_', ' ')} {src[key]}")
    for key in ("sha256", "artifact_sha256"):
        if src.get(key):
            parts.append(f"{key.replace('_', ' ')} {str(src[key])[:16]}...")
    return ", ".join(parts)


def to_markdown(doc: ReportDoc) -> str:
    lines = [f"# {doc.title}", "", f"_Generated {datetime.now(UTC):%Y-%m-%d %H:%M UTC} by NexusAI._", "",
             f"**Summary.** {doc.summary}", ""]
    for s in doc.sections:
        lines += [f"## {s.heading}", ""]
        for para in s.paragraphs:
            lines += [para, ""]
        if s.table:
            head, rows = s.table
            lines.append("| " + " | ".join(head) + " |")
            lines.append("|" + "---|" * len(head))
            lines += ["| " + " | ".join(_fmt(v).replace("|", "/") for v in r) + " |" for r in rows]
            lines.append("")
        if s.chart_png:
            lines += [f"![{s.chart_caption or s.heading}](data:image/png;base64,"
                      f"{base64.b64encode(s.chart_png).decode()})", ""]
    if doc.sources:
        lines += ["## Sources", ""] + [f"- {source_label(src)}" for src in doc.sources] + [""]
    return "\n".join(lines)


def to_pdf(doc: ReportDoc, path: Path) -> None:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=18, textColor=INK,
                        alignment=0, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, textColor=ACCENT,
                        spaceBefore=10, spaceAfter=4)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontName="Helvetica", fontSize=9.5, leading=13, textColor=INK)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=9.5)
    story: list[Any] = [Paragraph(escape(doc.title), h1),
                        Paragraph(f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M UTC} by NexusAI", small),
                        Spacer(1, 4 * mm), Paragraph(f"<b>Summary.</b> {escape(doc.summary)}", body)]
    for s in doc.sections:
        story.append(Paragraph(escape(s.heading), h2))
        for para in s.paragraphs:
            story.append(Paragraph(escape(para), body))
        if s.table:
            head, rows = s.table
            data = [[Paragraph(f"<b>{escape(str(h))}</b>", small) for h in head]] + \
                   [[Paragraph(escape(_fmt(v)), small) for v in r] for r in rows]
            t = Table(data, repeatRows=1, hAlign="LEFT")
            t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(INK)),
                                   ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor(GRID)),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
            story.append(t)
        if s.chart_png:
            img = Image(io.BytesIO(s.chart_png))
            ratio = img.imageHeight / img.imageWidth
            img.drawWidth, img.drawHeight = 160 * mm, 160 * mm * ratio
            story += [Spacer(1, 2 * mm), img]
            if s.chart_caption:
                story.append(Paragraph(escape(s.chart_caption), small))
    if doc.sources:
        story.append(Paragraph("Sources", h2))
        for src in doc.sources:
            story.append(Paragraph(escape(source_label(src)), small))
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                      bottomMargin=16 * mm, title=doc.title, author="NexusAI").build(story)


def save(db: Session, p: Principal, doc: ReportDoc, run_id: int | None = None) -> m.Report:
    folder = get_settings().path("reports", str(p.owner_id))
    stem = uuid.uuid4().hex
    md_path, pdf_path = folder / f"{stem}.md", folder / f"{stem}.pdf"
    md_path.write_text(to_markdown(doc), encoding="utf-8")
    to_pdf(doc, pdf_path)
    rep = m.Report(owner_id=p.owner_id, run_id=run_id, kind=doc.kind, title=doc.title[:200],
                   markdown_path=str(md_path), pdf_path=str(pdf_path), sources=doc.sources, summary=doc.summary[:2000])
    db.add(rep)
    db.commit()
    return rep


def get(db: Session, p: Principal, report_id: int, *, admin_override: bool = False) -> m.Report:
    return get_owned(db, m.Report, report_id, p, admin_override=admin_override)


def list_for(db: Session, p: Principal) -> list[m.Report]:
    return list(db.execute(owned_select(m.Report, p).order_by(m.Report.created_at.desc())).scalars())


