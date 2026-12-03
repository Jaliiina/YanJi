"""One report document model drives web editing, DOCX, PDF and reproduction."""

from __future__ import annotations

import json
import zipfile
from xml.sax.saxutils import escape

from . import db
from .agent import model_json
from .config import FONT, ROOT, runtime_root
from .discussion import WRITING_VERSION


def create_report(project_id, run_id, objective, results, snapshot, plan=None):
    existing = next(
        (r for r in db.list_records("report", project_id) if r["run_id"] == run_id), None
    )
    if existing:
        return existing
    values = compose_report(project_id, run_id, objective, results, snapshot, plan=plan)
    return db.create("report", project_id, **values)


def compose_report(project_id, run_id, objective, results, snapshot, plan=None, writer_model=None):
    """Author a scientific report from analysis evidence — not a skill-log template."""
    writer_model = writer_model or model_json
    from .interpretation import (
        extract_findings,
        figure_manifest,
        finalize_citations,
        literature_bundle,
        plan_interpretation,
        result_contexts,
        retrieve_discussion_literature,
    )
    from .report_writing import (
        build_dossier,
        incomplete_report,
        write_scientific_report,
    )
    from .research_context import is_meta_objective, research_theme

    project = db.get(project_id, "project")
    if not plan:
        try:
            plan = db.get(run_id, "run").get("plan") or {}
        except KeyError:
            plan = {}
    objective = research_theme(
        message=objective or "",
        intent=(plan or {}).get("intent") or "explicit",
        plan=plan,
        prior_theme=(plan or {}).get("research_theme") or "",
    )
    if is_meta_objective(objective):
        objective = (plan or {}).get("summary") or project.get("name") or "研究报告"

    evidence = [e for r in results for e in r.get("evidence", [])]
    warnings = list(
        dict.fromkeys(
            w
            for r in results
            for w in r.get("warnings", [])
            if w != "程序已通过输出检查和模型目标审核；统计结论仍需结合研究设计与方法进行核查。"
        )
    )
    warnings += [r["summary"] for r in results if r.get("status") in {"skipped", "failed"}]
    inputs = [db.get(identifier, "dataset") for identifier in snapshot["datasets"].values()]
    provenance = "\n".join(
        f"{d['filename']} · 版本 {d['revision']} · "
        + (
            f"{d['summary']['rows']} 行"
            if d["data_type"] == "table"
            else f"{len(d['samples'])} 样本"
        )
        + f" · SHA256 {d['source_sha256'][:16]}"
        for d in inputs
    )
    if project.get("synthetic"):
        provenance = "合成示例，不能作为真实研究发现。\n" + provenance

    dataset_fields = []
    for dataset_id in snapshot.get("datasets", {}).values():
        try:
            dataset = db.get(dataset_id, "dataset")
        except KeyError:
            continue
        understanding = dataset.get("understanding") or {}
        if understanding:
            dataset_fields.append(
                {
                    "id": dataset_id,
                    "understanding": understanding,
                    "fields": understanding.get("fields", []),
                }
            )
    study_context = {
        "study": snapshot.get("study", {}),
        "data_dictionary": snapshot.get("understanding", {}),
        "datasets": dataset_fields,
    }
    findings = extract_findings(
        results, project_id, objective=objective, plan=plan, study_context=study_context, limit=12
    )
    contexts = result_contexts(results, project_id)
    findings = plan_interpretation(findings, contexts, objective, writer_model)
    literature_items, retrieval, literature_warnings = retrieve_discussion_literature(
        project_id, objective, findings, writer_model, plan=plan
    )
    literature_evidence, references = literature_bundle(literature_items, retrieval)
    evidence = evidence + literature_evidence
    figures = figure_manifest(results, findings)

    dossier = build_dossier(
        project=project,
        objective=objective,
        plan=plan,
        results=results,
        findings=findings,
        contexts=contexts,
        figures=figures,
        study_context=study_context,
        literature_evidence=literature_evidence,
        provenance=provenance,
        warnings=warnings,
        run_id=run_id,
    )
    draft, write_error = write_scientific_report(dossier, writer_model)
    ai_warning = "；".join(filter(None, [*literature_warnings, write_error]))

    if draft is None:
        # Honest incomplete document: keep analysis + retrieved literature available,
        # but never splice skill summaries into a fake finished paper.
        analysis_summaries = [
            result["summary"].strip()
            for result in results
            if result.get("status") not in {"failed", "skipped"}
            and isinstance(result.get("summary"), str)
            and result["summary"].strip()
        ]
        incomplete = incomplete_report(
            objective, provenance, run_id, write_error, analysis_summaries
        )
        sections = incomplete["sections"]
        title = project["name"] + " · " + incomplete["title"]
        ai_status = "template"
        body_status = "failed"
        discussion_status = "failed"
        discussion_empty = True
        cited_count = 0
        generation_status = "partial" if literature_evidence else "failed"
    else:
        sections = list(draft["sections"])
        if draft.get("summary"):
            sections.insert(
                0,
                {
                    "id": "key_findings",
                    "title": "摘要",
                    "text": draft["summary"],
                    # Keep the abstract free of evidence chips; citations belong in body sections.
                    "evidence_ids": [],
                    "artifact_ids": [],
                    "figure_captions": {},
                    "claims": [],
                },
            )
        # Append references only for papers actually cited after finalize.
        if literature_evidence:
            sections.append(references)
        # Provenance appendix — not the scientific body.
        if draft.get("supplement_note"):
            sections.append(
                {
                    "id": "supplement",
                    "title": "补充材料说明",
                    "text": draft["supplement_note"],
                    "evidence_ids": [],
                    "artifact_ids": [],
                    "figure_captions": {},
                    "claims": [],
                }
            )
        if warnings:
            # Only keep limitations if the model did not already write one.
            if not any(s["id"] == "limitations" or "局限" in s.get("title", "") for s in sections):
                sections.append(
                    {
                        "id": "limitations",
                        "title": "局限与说明",
                        "text": "\n".join(warnings),
                        "evidence_ids": [],
                        "artifact_ids": [],
                        "figure_captions": {},
                        "claims": [],
                    }
                )
        sections.extend(
            [
                {
                    "id": "inputs",
                    "title": "附录：数据来源",
                    "text": provenance,
                    "evidence_ids": [],
                    "artifact_ids": [],
                    "figure_captions": {},
                    "claims": [],
                },
                {
                    "id": "reproduction",
                    "title": "附录：复现信息",
                    "text": f"运行编号：{run_id}\n完整结果表、中间矩阵与参数见分析复现包。",
                    "evidence_ids": [],
                    "artifact_ids": [],
                    "figure_captions": {},
                    "claims": [],
                },
            ]
        )
        title = project["name"] + " · " + draft["title"][:65]
        ai_status = "assisted"
        body_status = "complete"
        sections, evidence = finalize_citations(sections, evidence)
        references_used = next((s for s in sections if s["id"] == "references"), {})
        cited_count = len(references_used.get("evidence_ids", []))
        discussion_empty = not any(
            s.get("id") == "discussion"
            or "讨论" in s.get("title", "")
            or "解读" in s.get("title", "")
            for s in sections
            if str(s.get("text") or "").strip()
        )
        discussion_status = "failed" if discussion_empty else "complete"
        generation_status = (
            "complete"
            if body_status == "complete" and discussion_status == "complete"
            else "partial"
        )
        if literature_evidence and not cited_count:
            ai_warning = "；".join(
                filter(
                    None,
                    [
                        ai_warning,
                        "已检索到候选文献，但正文未形成通过核对的引用；可基于现有结果重新生成报告。",
                    ],
                )
            )
        elif not literature_evidence:
            ai_warning = "；".join(
                filter(
                    None,
                    [
                        ai_warning,
                        "未找到足够相关的文献证据，讨论未写入引用；可补充收藏文献后重新生成。",
                    ],
                )
            )

    if draft is None:
        sections, evidence = finalize_citations(sections, evidence)

    return {
        "run_id": run_id,
        "title": title,
        "sections": sections,
        "evidence": evidence,
        "snapshot": snapshot,
        "revision": 1,
        "ai_status": ai_status,
        "writing_version": WRITING_VERSION,
        "ai_warning": ai_warning,
        "findings": findings,
        "figures": figures,
        "literature_retrieval_id": retrieval["id"],
        "literature_status": "attached" if literature_evidence else "empty",
        "discussion_literature_ids": [e["id"] for e in literature_evidence],
        "selected_figure_ids": [aid for s in sections for aid in s.get("artifact_ids") or []],
        "generation_status": generation_status,
        "generation_details": {
            "body": {"status": body_status},
            "literature": {
                "status": "cited"
                if cited_count
                else "available"
                if literature_evidence
                else "no_relevant_evidence",
                "retrieved": len(literature_evidence),
                "cited": cited_count,
                "retrieval_id": retrieval["id"],
                "queries": retrieval.get("request", {}).get("queries", []),
                "gaps": retrieval.get("gaps", []),
                "project_library": retrieval.get("request", {}).get("project_library_ids", []),
            },
            "discussion": {
                "status": discussion_status,
                "error": write_error if draft is None else "",
                "unwritten": discussion_empty,
            },
            "pipeline": "scientific_dossier_v1",
        },
    }


def artifact_path(artifact_id, project_id):
    a = db.get(artifact_id, "artifact")
    if a["project_id"] != project_id:
        raise ValueError("产物不属于本项目。")
    path = (runtime_root() / a["storage"]).resolve()
    if not path.is_relative_to(runtime_root()) or not path.is_file():
        raise ValueError("产物不存在。")
    return path


def result_table(report, section_id):
    """Small checked numeric excerpts; complete precision remains in TSV artifacts."""
    if not section_id.startswith("result_"):
        return None
    import pandas as pd

    def label(name):
        return name.split("|")[-1].replace("s__", "").replace("g__", "").replace("_", " ")

    index = int(section_id.split("_")[-1])
    result = db.get(report["run_id"], "run")["results"][index]
    import re

    artifact = None
    for candidate in result.get("artifacts", []):
        if candidate.get("artifact_type") != "table":
            continue
        title = (candidate.get("title") or "") + " " + (candidate.get("filename") or "")
        if re.search(r"距离|distance|矩阵|matrix|pairwise|similarity|中间|raw|audit", title, re.I):
            continue
        artifact = candidate
        break
    if not artifact:
        return None
    table = pd.read_csv(
        artifact_path(artifact["id"], report["project_id"]),
        sep="\t",
        nrows=200,
        keep_default_na=False,
    )
    if table.columns[0] == "ID" and "文件" in table:
        table = table.drop(columns=["ID"])
    labels = [
        c
        for c in [
            "feature",
            "species",
            "taxon",
            "species_name",
            "gene",
            "protein",
            "metal",
            "compound",
            "analyte",
            "exposure",
            "pathway",
            "species_key",
            "predictor",
            "atec_score",
            "outcome",
            "variable",
            "field",
            "文件",
            "metric",
        ]
        if c in table
    ]
    labels = (
        labels[:2]
        if (
            ("pathway" in labels and "species_key" in labels)
            or "atec_score" in labels
            or "outcome" in labels
        )
        else labels[:1]
    )
    if not labels:
        labels = [table.columns[0]]
    preferred = [
        c
        for c in [
            "rho",
            "rho_adjusted",
            "rho_raw",
            "effect",
            "n",
            "p",
            "q",
            "median_a",
            "median_b",
            "statistic",
            "species_rho",
            "pathway_rho",
            "species_q",
            "pathway_q",
        ]
        if c in table and c not in labels
    ]
    columns = labels + (
        preferred[: 6 if "rho_adjusted" in preferred else 4]
        if preferred
        else [c for c in table.columns if c not in labels][:4]
    )
    from .interpretation import correction_context

    if correction_context(result) == "none" and "q" in columns and "p" in columns:
        columns.remove("q")
    table = table[columns]
    names = {
        "rho": "Spearman rho",
        "rho_adjusted": "调整后相关系数",
        "rho_raw": "未调整相关系数",
        "metal": "金属",
        "compound": "化合物",
        "analyte": "检测指标",
        "exposure": "暴露指标",
        "effect": "效应量",
        "predictor": "分析指标",
        "n": "有效样本",
        "median_a": "组 A 中位数",
        "median_b": "组 B 中位数",
        "p": "p 值",
        "q": "校正后 q 值",
        "statistic": "统计量",
        "ID": "条目",
        "feature": "特征",
        "metric": "指标",
        "test": "检验",
        "pathway": "通路",
        "species_key": "菌种",
        "species": "菌种",
        "taxon": "分类单元",
        "species_name": "菌种",
        "gene": "基因",
        "protein": "蛋白",
        "atec_score": "ATEC维度",
        "outcome": "结局指标",
        "species_rho": "菌种 rho",
        "pathway_rho": "通路 rho",
        "species_q": "菌种 BH q 值",
        "pathway_q": "通路 BH q 值",
    }
    # Body excerpts stay short; full tables live in the reproduction package.
    table = table.head(15)
    rows = [[names.get(str(c), str(c)) for c in table.columns]]
    for _, row in table.iterrows():
        cells = []
        for j, value in enumerate(row):
            if isinstance(value, (float, int)):
                cells.append(f"{value:.4g}")
            else:
                text = str(value)
                if j > 0:
                    try:
                        text = f"{float(text):.4g}"
                    except ValueError:
                        pass
                cells.append((label(text) if str(table.columns[j]) in labels else text)[:90])
        rows.append(cells)
    return rows


def evidence_label(report, ids):
    by_id = {e["id"]: e for e in report["evidence"]}
    return "；".join(
        f"[{by_id[eid]['citation_number']}] {by_id[eid]['statement']}"
        if by_id.get(eid, {}).get("citation_number")
        else eid
        for eid in ids
    )


def literature_excerpt(e):
    v = e["values"]
    return (
        f"[{e.get('citation_number', '?')}] {e['statement']}\n"
        f"来源：{v.get('url', '')}\n位置：{v.get('location', '未提供')} · {v.get('level', '')}\n"
        f"原文：{v.get('snippet', '')}\n"
        f"片段 SHA256：{v.get('content_sha256', '')}"
    )


def figure_caption(report, section, aid):
    figures = report.get("figures") or [
        {"artifact_id": identifier, "number": i + 1}
        for i, identifier in enumerate(
            dict.fromkeys(
                identifier for s in report["sections"] for identifier in s.get("artifact_ids", [])
            )
        )
    ]
    number = next((f["number"] for f in figures if f["artifact_id"] == aid), None)
    text = section.get("figure_captions", {}).get(aid) or db.get(aid)["title"]
    return (f"图 {number}：" if number else "") + text


def export_docx(report, path):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    document = Document()
    # The library template includes an ornamental Title border; remove it explicitly.
    for style in document.styles:
        for border in list(style.element.iter(qn("w:pBdr"))):
            border.getparent().remove(border)
    document.styles["Caption"].font.color.rgb = RGBColor.from_string("728078")
    document.styles["Caption"].font.bold = False
    document.styles["Caption"].font.name = "Noto Sans SC"
    document.styles["Caption"].element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Sans SC")
    section = document.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = section.right_margin = Inches(0.8)
    for name in ["Normal", "Title", "Heading 1", "Heading 2"]:
        style = document.styles[name]
        style.font.name = "Noto Sans SC"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Sans SC")
        style.font.color.rgb = RGBColor.from_string("172F2A")
    document.styles["Normal"].font.size = Pt(10)
    document.styles["Normal"].paragraph_format.space_after = Pt(7)
    document.styles["Normal"].paragraph_format.line_spacing = 1.4
    document.styles["Title"].font.color.rgb = RGBColor(0, 0, 0)
    document.add_paragraph(report["title"], "Title")
    document.add_paragraph("BioInsight · 研究报告")
    for entry in report["sections"]:
        document.add_heading(entry["title"], level=1)
        for line in entry["text"].splitlines():
            if line.strip():
                document.add_paragraph(line)
        table_rows = result_table(report, entry["id"])
        if table_rows:
            table = document.add_table(rows=1, cols=len(table_rows[0]))
            table.style = "Table Grid"
            table.autofit = False
            widths = (
                [2.4] + [3.8 / (len(table_rows[0]) - 1)] * (len(table_rows[0]) - 1)
                if len(table_rows[0]) > 1
                else [6.2]
            )
            for column, width in zip(table.columns, widths):
                column.width = Inches(width)
            for cell, value in zip(table.rows[0].cells, table_rows[0]):
                cell.text = value
            for values in table_rows[1:]:
                for cell, value in zip(table.add_row().cells, values):
                    cell.text = value
                    for paragraph in cell.paragraphs:
                        for run in paragraph.runs:
                            run.font.size = Pt(8)
            for row_index, row in enumerate(table.rows):
                properties = row._tr.get_or_add_trPr()
                properties.append(OxmlElement("w:cantSplit"))
                if row_index == 0:
                    properties.append(OxmlElement("w:tblHeader"))
                for column_index, cell in enumerate(row.cells):
                    cell.width = Inches(widths[column_index])
                    if row_index == 0 or row_index % 2 == 0:
                        shading = OxmlElement("w:shd")
                        shading.set(qn("w:fill"), "EAF0E5" if row_index == 0 else "F7F9F4")
                        cell._tc.get_or_add_tcPr().append(shading)
                    for paragraph in cell.paragraphs:
                        paragraph.paragraph_format.keep_with_next = row_index < len(table.rows) - 1
                        paragraph.paragraph_format.space_after = Pt(4)
                        for run in paragraph.runs:
                            run.font.size = Pt(8)
                            run.font.bold = row_index == 0
            document.add_paragraph("结果摘录，完整结果见复现包。", style="Caption")
        for aid in entry["artifact_ids"]:
            pth = artifact_path(aid, report["project_id"])
            if pth.suffix.lower() == ".png":
                from PIL import Image as PILImage

                with PILImage.open(pth) as image:
                    width = min(6.2, 6.7 * image.width / image.height)
                document.add_picture(str(pth), width=Inches(width))
                document.paragraphs[-1].paragraph_format.keep_with_next = True
                document.add_paragraph(figure_caption(report, entry, aid), style="Caption")
    document.save(path)
    _embed_font(path)


def _embed_font(path):
    """Embed an OFL font using ECMA-376 obfuscated font parts for portable Chinese."""
    if not FONT.exists():
        raise ValueError("中文字体未安装，请运行安装脚本。")
    from lxml import etree

    guid = "18A910B2-1C3E-4F70-90A1-5B304F6D8E22"
    key = bytes.fromhex(guid.replace("-", ""))[::-1]
    font = bytearray(FONT.read_bytes())
    for i in range(32):
        font[i] ^= key[i % 16]
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    REL = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    tree = etree.fromstring(parts["word/fontTable.xml"])
    entry = next((e for e in tree if e.get("{" + W + "}name") == "Noto Sans SC"), None)
    if entry is None:
        entry = etree.SubElement(tree, "{" + W + "}font", {"{" + W + "}name": "Noto Sans SC"})
    etree.SubElement(
        entry,
        "{" + W + "}embedRegular",
        {"{" + R + "}id": "rIdYanJiFont", "{" + W + "}fontKey": "{" + guid + "}"},
    )
    parts["word/fontTable.xml"] = etree.tostring(
        tree, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    relpath = "word/_rels/fontTable.xml.rels"
    rels = (
        etree.fromstring(parts[relpath])
        if relpath in parts
        else etree.Element("{" + REL + "}Relationships", nsmap={None: REL})
    )
    etree.SubElement(
        rels,
        "{" + REL + "}Relationship",
        Id="rIdYanJiFont",
        Type=R + "/font",
        Target="fonts/yanji.odttf",
    )
    parts[relpath] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8")
    parts["word/fonts/yanji.odttf"] = bytes(font)
    ct = etree.fromstring(parts["[Content_Types].xml"])
    NS = ct.nsmap[None]
    etree.SubElement(
        ct,
        "{" + NS + "}Default",
        Extension="odttf",
        ContentType="application/vnd.openxmlformats-officedocument.obfuscatedFont",
    )
    parts["[Content_Types].xml"] = etree.tostring(ct, xml_declaration=True, encoding="UTF-8")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, content in parts.items():
            z.writestr(name, content)


def export_pdf(report, path):
    from PIL import Image as PILImage
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer

    pdfmetrics.registerFont(TTFont("YanJi", str(FONT)))
    normal = ParagraphStyle(
        "body",
        fontName="YanJi",
        fontSize=10,
        leading=17,
        spaceAfter=8,
        wordWrap="CJK",
        textColor=HexColor("#243a34"),
    )
    title = ParagraphStyle(
        "title",
        parent=normal,
        fontSize=21,
        leading=30,
        spaceAfter=14,
        textColor=HexColor("#000000"),
    )
    heading = ParagraphStyle(
        "heading",
        parent=normal,
        fontSize=14,
        leading=22,
        spaceBefore=16,
        spaceAfter=8,
        keepWithNext=True,
    )
    caption = ParagraphStyle(
        "caption", parent=normal, fontSize=8, leading=12, textColor=HexColor("#65766e")
    )
    story = [
        Paragraph(escape(report["title"]), title),
        Paragraph("BioInsight · 研究报告", caption),
        Spacer(1, 14),
    ]
    for entry in report["sections"]:
        story.append(Paragraph(escape(entry["title"]), heading))
        for text in entry["text"].splitlines():
            if text.strip():
                story.append(Paragraph(escape(text), normal))
        table_rows = result_table(report, entry["id"])
        if table_rows:
            from reportlab.platypus import Table, TableStyle

            count = len(table_rows[0])
            widths = [180] + [(470 - 180) / (count - 1)] * (count - 1) if count > 1 else [470]
            cells = [
                [Paragraph(escape(str(value)), caption) for value in row] for row in table_rows
            ]
            table = Table(cells, colWidths=widths, repeatRows=1, hAlign="LEFT")
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#e9f0e5")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ("LINEBELOW", (0, 0), (-1, -1), 0.3, HexColor("#e2e8dd")),
                    ]
                )
            )
            story.append(
                KeepTogether(
                    [table, Spacer(1, 6), Paragraph("结果摘录，完整结果见复现包。", caption)]
                )
            )
        for aid in entry["artifact_ids"]:
            image = artifact_path(aid, report["project_id"])
            if image.suffix == ".png":
                with PILImage.open(image) as im:
                    w, h = im.size
                width = 470
                height = width * h / w
                if height > 500:
                    width *= 500 / height
                    height = 500
                story.append(
                    KeepTogether(
                        [
                            Image(str(image), width=width, height=height),
                            Paragraph(escape(figure_caption(report, entry, aid)), caption),
                        ]
                    )
                )

    def footer(canvas, doc):
        canvas.setFont("YanJi", 8)
        canvas.setFillColor(HexColor("#73827b"))
        canvas.drawString(45, 28, "BioInsight · " + report["run_id"][:12])
        canvas.drawRightString(A4[0] - 45, 28, str(doc.page))

    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        rightMargin=44,
        leftMargin=44,
        topMargin=44,
        bottomMargin=44,
        title=report["title"],
        author="BioInsight",
    ).build(story, onFirstPage=footer, onLaterPages=footer)


def export_repro(report, path):
    """Include application source, locked dependencies and immutable normalized inputs."""
    run = db.get(report["run_id"], "run")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "manifest.json",
            json.dumps(
                {
                    "report": report,
                    "plan": run["plan"],
                    "snapshot": run["snapshot"],
                    "results": run["results"],
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        dataset_records = []
        for dataset_id in run["snapshot"]["datasets"].values():
            d = db.get(dataset_id, "dataset")
            dataset_records.append(d)
            source = runtime_root() / d["storage"]
            z.write(source / "matrix.json.gz", f"inputs/{dataset_id}/matrix.json.gz")
        z.writestr("datasets.json", json.dumps(dataset_records, ensure_ascii=False))
        for result in run["results"]:
            for a in result.get("artifacts", []):
                p = artifact_path(a["id"], report["project_id"])
                z.write(p, f"artifacts/{a['id']}_{p.name}")
        for p in (ROOT / "src").rglob("*.py"):
            z.write(p, str(p.relative_to(ROOT)))
        for name in ("requirements.txt",):
            z.write(ROOT / name, name)
        z.write(ROOT / "assets/fonts/NotoSansSC.ttf", "assets/fonts/NotoSansSC.ttf")
        z.write(ROOT / "assets/fonts/OFL.txt", "assets/fonts/OFL.txt")
        z.write(ROOT / "scripts/reproduce.py", "reproduce.py")
        z.writestr(
            "README.md",
            "# BioInsight分析复现包\n\n此包包含所选标准化数据，可能含研究数据，请妥善保管。\n\n使用 Conda 与 Python 3.12：\n```bash\nconda create -y -n yj_env python=3.12\nconda activate yj_env\npip install -r requirements.txt\npython reproduce.py\n```\n无需配置模型接口。结果保存到 reproduced/。参数和原始运行记录见 manifest.json。不同平台浮点误差允许在数值容差内比较。\n",
        )


def export(report_id, kind):
    report = db.get(report_id, "report")
    directory = (
        runtime_root()
        / "projects"
        / report["project_id"]
        / "reports"
        / report_id
        / f"revision-{report['revision']}"
        / "layout-3"
    )
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"yanji-report.{kind}"
    # Each report revision gets its own artifact; edits never change an older download.
    if not path.exists():
        temp = directory / f".building-{db.uid()}.{kind}"
        try:
            {"docx": export_docx, "pdf": export_pdf, "zip": export_repro}[kind](report, temp)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return path
