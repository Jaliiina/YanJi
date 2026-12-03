import { Select } from "./Select";
import { useEffect, useState } from "react";
import { post, request } from "../api";
import { Modal } from "./Common";
import type { CitationClaim, Run } from "../types";

import {
  ArrowDown,
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  Download,
  Plus,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { API, artifactUrl, put } from "../api";
import type { Evidence, Report, ReportSection } from "../types";

function time(s: string) {
  return new Date(s.endsWith("Z") ? s : s + "Z").toLocaleString("zh-CN", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
export function ReportEditor({
  reports,
  initialRunId,
  pid,
  onSave,
  onError,
  onEvidence,
  onOpenLiterature,
}: {
  reports: Report[];
  initialRunId?: string;
  pid: string;
  onSave: () => Promise<void>;
  onError: (s: string) => void;
  onEvidence: (e: Evidence) => void;
  onOpenLiterature?: () => void;
}) {
  const [report, setReport] = useState(
      reports.find((r) => r.run_id === initialRunId) || reports.at(-1)!,
    ),
    [edited, setEdited] = useState(false),
    [saving, setSaving] = useState(false),
    [polishing, setPolishing] = useState(false),
    [editMode, setEditMode] = useState(false);
  const [draft, setDraft] = useState<{
      section: string;
      text: string;
      evidence_ids: string[];
      report_revision: number;
      claims?: CitationClaim[];
    } | null>(null),
    [drafting, setDrafting] = useState("");
  const [rewriteSection, setRewriteSection] = useState<string | null>(null);
  const [rewriteInstruction, setRewriteInstruction] = useState("");
  const [rewriteError, setRewriteError] = useState("");
  const [writingEvidence, setWritingEvidence] = useState<string[] | null>(null);
  const literatureEvidence = report.evidence.filter(
    (e) => e.parameters?.source === "literature",
  );
  const chosenEvidence = writingEvidence ?? literatureEvidence.map((e) => e.id);
  const options = [...reports].reverse();
  const citedNumbers = new Set(
    report.sections
      .filter((s) => s.id !== "references")
      .flatMap((s) =>
        [...s.text.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1])),
      ),
  );
  const citedCount = new Set(
    literatureEvidence
      .filter((e) => e.citation_number && citedNumbers.has(e.citation_number))
      .map((e) => e.citation_number),
  ).size;
  function citedText(text: string, ids: string[]) {
    return text.split(/(\[\d+\])/).map((part, index) => {
      const match = part.match(/^\[(\d+)\]$/);
      if (!match) return part;
      const number = Number(match[1]);
      const e =
        report.evidence.find(
          (x) => x.citation_number === number && ids.includes(x.id),
        ) ||
        // Fall back to global citation lookup so [n] still opens the paper
        // when a section omitted evidence_ids (e.g. cleaned abstract).
        report.evidence.find((x) => x.citation_number === number);
      return e ? (
        <button
          key={index}
          className="inline-citation"
          title={e.statement}
          onClick={() => onEvidence(e)}
        >
          {part}
        </button>
      ) : (
        part
      );
    });
  }
  function reportParagraphs(text: string, ids: string[]) {
    const blocks = text
      .split(/\n{2,}/)
      .map((block) => block.trim())
      .filter(Boolean);
    const parts = blocks.length ? blocks : [text];
    return parts.map((block, index) => (
      <p className="report-text" key={index}>
        {citedText(block, ids)}
      </p>
    ));
  }
  const [availableFigures, setAvailableFigures] = useState<string[]>([]);
  const stale = reports.find((r) => r.id === report.id)?.stale ?? report.stale;
  useEffect(() => {
    request<Run>(`/projects/${pid}/runs/${report.run_id}`)
      .then((run) =>
        setAvailableFigures(
          Array.from(
            new Set(
              run.results.flatMap((r) =>
                r.artifacts
                  .filter((a) => a.artifact_type === "png")
                  .map((a) => a.id),
              ),
            ),
          ),
        ),
      )
      .catch(() =>
        setAvailableFigures(
          Array.from(new Set(report.sections.flatMap((s) => s.artifact_ids))),
        ),
      );
  }, [pid, report.run_id]);
  function change(index: number, patch: Partial<ReportSection>) {
    setReport({
      ...report,
      sections: report.sections.map((s, i) =>
        i === index
          ? {
              ...s,
              ...(patch.text !== undefined && patch.claims === undefined
                ? { claims: [] }
                : {}),
              ...patch,
            }
          : s,
      ),
    });
    setEdited(true);
  }
  function move(i: number, d: number) {
    const ss = [...report.sections];
    [ss[i], ss[i + d]] = [ss[i + d], ss[i]];
    setReport({ ...report, sections: ss });
    setEdited(true);
  }
  return (
    <>
      <div className="report-toolbar">
        <Select
          value={report.id}
          disabled={!!drafting || saving || polishing}
          onChange={(e) => {
            if (edited && !confirm("切换会放弃未保存修改，继续吗？")) return;
            setReport(reports.find((r) => r.id === e.target.value)!);
            setEdited(false);
            setWritingEvidence(null);
            setDraft(null);
          }}
        >
          {options.map((r) => (
            <option key={r.id} value={r.id}>
              {time(r.created_at)} · {r.title} · 运行 {r.run_id.slice(0, 8)} ·
              版本 {r.revision}
            </option>
          ))}
        </Select>
        <button
          className="secondary"
          disabled={polishing}
          onClick={() => setEditMode((x) => !x)}
        >
          {editMode ? "阅读模式" : "编辑报告"}
        </button>
        {editMode && (
          <button
            className="primary"
            disabled={saving || !edited}
            onClick={async () => {
              setSaving(true);
              try {
                const updated = await put<Report>(
                  `/projects/${pid}/reports/${report.id}`,
                  {
                    title: report.title,
                    sections: report.sections,
                    expected_revision: report.revision,
                  },
                );
                setReport({ ...updated, stale: report.stale });
                setEdited(false);
                await onSave();
              } catch (e) {
                onError((e as Error).message);
              } finally {
                setSaving(false);
              }
            }}
          >
            保存修改
          </button>
        )}
      </div>
      {edited && (
        <p className="small-warning">有未保存修改，请保存后再导出。</p>
      )}
      <div className="export-row">
        {[
          ["docx", "Word 文档"],
          ["pdf", "PDF 报告"],
          ["zip", "分析复现包"],
        ].map(([kind, t]) => (
          <a
            className={"secondary " + (edited ? "disabled" : "")}
            href={`${API}/projects/${pid}/reports/${report.id}/export/${kind}`}
            key={kind}
          >
            <Download size={15} />
            {t}
          </a>
        ))}
      </div>
      {onOpenLiterature && (
        <div className="report-literature-cue">
          <span>
            {citedCount > 0 ? `引用 ${citedCount} 篇` : "暂无正文引用"}
          </span>
          <button className="text-button" onClick={onOpenLiterature}>
            <BookOpen size={15} /> 文献
            <ArrowUpRight size={14} />
          </button>
        </div>
      )}
      {editMode && !!literatureEvidence.length && (
        <details className="details" open>
          <summary>选择本次起草使用的文献证据</summary>
          {literatureEvidence.map((e) => (
            <label className="check-label" key={e.id}>
              <input
                type="checkbox"
                checked={chosenEvidence.includes(e.id)}
                onChange={(event) =>
                  setWritingEvidence(
                    event.target.checked
                      ? [...chosenEvidence, e.id]
                      : chosenEvidence.filter((id) => id !== e.id),
                  )
                }
              />
              [{e.citation_number}] {e.statement} ·{" "}
              {String(e.values.location || "")}
            </label>
          ))}
        </details>
      )}
      <article className="report-paper">
        {editMode ? (
          <input
            className="report-title-input"
            value={report.title}
            onChange={(e) => {
              setReport({ ...report, title: e.target.value });
              setEdited(true);
            }}
          />
        ) : (
          <h1>{report.title}</h1>
        )}
        <div className="report-subtitle">
          BioInsight · 专业研究报告 <span>版本 {report.revision}</span>
        </div>
        {report.sections.map((s, i) => (
          <section className="report-section" key={s.id}>
            {editMode ? (
              <>
                <div className="edit-section-head">
                  <input
                    value={s.title}
                    onChange={(e) => change(i, { title: e.target.value })}
                  />
                  <button
                    disabled={i === 0}
                    onClick={() => move(i, -1)}
                    title="上移"
                  >
                    <ArrowUp size={15} />
                  </button>
                  <button
                    disabled={i === report.sections.length - 1}
                    onClick={() => move(i, 1)}
                    title="下移"
                  >
                    <ArrowDown size={15} />
                  </button>
                  <button
                    title="删除章节"
                    onClick={() => {
                      setReport({
                        ...report,
                        sections: report.sections.filter((_, j) => j !== i),
                      });
                      setEdited(true);
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
                <div className="section-writing-actions">
                  <button
                    className="text-button"
                    disabled={edited || !!drafting || polishing}
                    onClick={() => {
                      setRewriteSection(s.id);
                      setRewriteInstruction("");
                      setRewriteError("");
                    }}
                  >
                    {drafting === s.id ? "正在修改…" : "按要求修改本节"}
                  </button>
                </div>
                {draft?.section === s.id && (
                  <div className="writing-draft">
                    <h3>待审核草稿</h3>
                    <p>{citedText(draft.text, draft.evidence_ids)}</p>
                    {draft.claims?.map((claim, n) => (
                      <blockquote key={n} className="literature-quote">
                        <p>{claim.text}</p>
                        <p>原文：{claim.quote}</p>
                        <small>引用待审核</small>
                      </blockquote>
                    ))}
                    <div className="form-actions">
                      <button
                        className="secondary"
                        onClick={() => setDraft(null)}
                      >
                        不用这稿
                      </button>
                      <button
                        className="primary"
                        disabled={
                          edited || draft.report_revision !== report.revision
                        }
                        onClick={() => {
                          change(i, {
                            text: draft.text,
                            evidence_ids: draft.evidence_ids,
                            claims: draft.claims,
                          });
                          setDraft(null);
                        }}
                      >
                        采用并继续编辑
                      </button>
                    </div>
                  </div>
                )}
                <textarea
                  rows={Math.max(
                    3,
                    Math.min(12, s.text.split("\n").length + 2),
                  )}
                  value={s.text}
                  onChange={(e) => change(i, { text: e.target.value })}
                />
              </>
            ) : (
              <>
                <h2>{s.title}</h2>
                {reportParagraphs(s.text, s.evidence_ids)}
              </>
            )}
            {!!s.claims?.length && (
              <details className="details">
                <summary>论述与原文对应 · {s.claims.length} 条</summary>
                {s.claims.map((claim, n) => (
                  <div key={n} className="literature-passage">
                    <p>{claim.text}</p>
                    <blockquote>{claim.quote}</blockquote>
                    <span className="badge">
                      {
                        {
                          pending: "待审核",
                          accepted: "人工已核对",
                          rejected: "需修改",
                        }[claim.review_status]
                      }
                    </span>
                    {editMode && (
                      <>
                        <button
                          onClick={() =>
                            change(i, {
                              claims: s.claims!.map((c, j) =>
                                j === n
                                  ? { ...c, review_status: "accepted" }
                                  : c,
                              ),
                            })
                          }
                        >
                          确认支持
                        </button>
                        <button
                          onClick={() =>
                            change(i, {
                              claims: s.claims!.map((c, j) =>
                                j === n
                                  ? { ...c, review_status: "rejected" }
                                  : c,
                              ),
                            })
                          }
                        >
                          标记需修改
                        </button>
                      </>
                    )}
                  </div>
                ))}
              </details>
            )}
            {editMode && (
              <details className="details">
                <summary>调整本节引用</summary>
                {literatureEvidence.map((e) => (
                  <label className="check-label" key={e.id}>
                    <input
                      type="checkbox"
                      checked={s.evidence_ids.includes(e.id)}
                      onChange={(event) =>
                        change(i, {
                          evidence_ids: event.target.checked
                            ? [...s.evidence_ids, e.id]
                            : s.evidence_ids.filter((id) => id !== e.id),
                          claims: [],
                        })
                      }
                    />
                    [{e.citation_number}] {e.statement}
                  </label>
                ))}
                <p className="muted">
                  修改引用后，请同步调整正文中的 [编号] 并重新审核论述。
                </p>
              </details>
            )}
            {editMode && availableFigures.length > 0 && (
              <details className="details">
                <summary>选择本节图表</summary>
                <div className="figure-picker">
                  {availableFigures.map((aid, index) => (
                    <label className="check-label" key={aid}>
                      <input
                        type="checkbox"
                        checked={s.artifact_ids.includes(aid)}
                        onChange={(e) =>
                          change(i, {
                            artifact_ids: e.target.checked
                              ? [...s.artifact_ids, aid]
                              : s.artifact_ids.filter((x) => x !== aid),
                          })
                        }
                      />
                      <img src={artifactUrl(aid)} alt={"图表 " + (index + 1)} />
                      <span>图表 {index + 1}</span>
                    </label>
                  ))}
                </div>
              </details>
            )}
            {s.id !== "key_findings" &&
              s.id !== "references" &&
              !!s.evidence_ids.length && (
                <details className="details evidence-trace">
                  <summary>证据追溯 · {s.evidence_ids.length}</summary>
                  <div className="evidence-buttons">
                    {s.evidence_ids.map((id) => {
                      const e = report.evidence.find((x) => x.id === id);
                      return (
                        e && (
                          <button
                            key={id}
                            className="evidence-ref"
                            onClick={() => onEvidence(e)}
                          >
                            <ShieldCheck size={12} />
                            {e.parameters?.source === "literature"
                              ? `[${e.citation_number ?? "?"}] ${e.statement}`
                              : "计算依据"}
                          </button>
                        )
                      );
                    })}
                  </div>
                  <p className="muted">
                    正文中的 [编号]
                    可直接打开对应文献；此处保留计算依据与证据映射供核对。
                  </p>
                </details>
              )}
            {s.artifact_ids.map((id) => (
              <div className="report-figure" key={id}>
                <img src={artifactUrl(id)} alt={s.title} />
                <p className="figure-caption">
                  图{" "}
                  {report.figures?.find((f) => f.artifact_id === id)?.number ??
                    availableFigures.indexOf(id) + 1}
                  ：{s.figure_captions?.[id] || s.title}
                </p>
                {editMode && (
                  <textarea
                    aria-label="图注"
                    value={s.figure_captions?.[id] || ""}
                    onChange={(e) =>
                      change(i, {
                        figure_captions: {
                          ...s.figure_captions,
                          [id]: e.target.value,
                        },
                      })
                    }
                  />
                )}
                {editMode && (
                  <button
                    className="text-button"
                    onClick={() =>
                      change(i, {
                        artifact_ids: s.artifact_ids.filter((x) => x !== id),
                      })
                    }
                  >
                    <X size={13} />
                    从本节移除图表
                  </button>
                )}
              </div>
            ))}
          </section>
        ))}
        {editMode && (
          <div className="form-actions">
            {[
              ["background", "研究背景"],
              ["discussion", "结果解读"],
            ].map(([id, title]) => (
              <button
                key={id}
                className="secondary"
                disabled={report.sections.some((s) => s.id === id)}
                onClick={() => {
                  setReport({
                    ...report,
                    sections: [
                      ...report.sections,
                      {
                        id,
                        title,
                        text: "",
                        evidence_ids: [],
                        artifact_ids: [],
                      },
                    ],
                  });
                  setEdited(true);
                }}
              >
                添加{title}
              </button>
            ))}
          </div>
        )}
        {editMode && (
          <button
            className="secondary"
            onClick={() => {
              setReport({
                ...report,
                sections: [
                  ...report.sections,
                  {
                    id: "custom_" + crypto.randomUUID().slice(0, 8),
                    title: "补充说明",
                    text: "",
                    evidence_ids: [],
                    artifact_ids: [],
                  },
                ],
              });
              setEdited(true);
            }}
          >
            <Plus size={15} />
            添加章节
          </button>
        )}
      </article>
      <details className="report-records">
        <summary>版本与生成记录</summary>
        <div className="report-records-body">
          <p>
            报告版本 {report.revision} · {time(report.created_at)}
          </p>
          {stale && (
            <p>
              本报告使用生成时的数据版本；当前项目的数据或样本设置已有更新。
            </p>
          )}
          {report.ai_warning && (
            <p className="muted" role="status">
              {report.ai_warning
                .replace(/详见 generation_details[；;]?/g, "")
                .replace(/generation_details/g, "生成详情")
                .trim()}
            </p>
          )}
          {report.generation_details &&
            report.generation_status !== "complete" && (
              <details className="details">
                <summary>报告尚未全部完成的原因</summary>
                <p>
                  {report.generation_details.body.status !== "complete"
                    ? "正文仍需完善。"
                    : "正文已完成。"}
                  {report.generation_details.literature.cited
                    ? ` 已引用 ${report.generation_details.literature.cited} 篇文献。`
                    : " 尚未写入通过检查的文献引用。"}
                  {report.generation_details.discussion.status === "complete"
                    ? " 结果解读已完成。"
                    : " 结果解读未完成。"}
                </p>
                {report.generation_details.discussion.error && (
                  <p>{report.generation_details.discussion.error}</p>
                )}
              </details>
            )}
          <div className="report-recovery-action">
            <p>
              仅在报告生成中断或需要重试时使用。此操作会按原分析重新生成并替换当前报告，不接受定向修改要求。
            </p>
            <button
              className="secondary"
              disabled={polishing || saving || edited || !!drafting || editMode}
              onClick={async () => {
                setPolishing(true);
                try {
                  const updated = await post<Report>(
                    `/projects/${pid}/reports/${report.id}/regenerate`,
                    { expected_revision: report.revision },
                  );
                  setReport({ ...updated, stale });
                  await onSave();
                } catch (error) {
                  onError((error as Error).message);
                } finally {
                  setPolishing(false);
                }
              }}
            >
              {polishing ? "正在生成正文、文献与解读…" : "按原分析重新生成"}
            </button>
          </div>
        </div>
      </details>

      {rewriteSection && (
        <Modal
          title={`修改${report.sections.find((section) => section.id === rewriteSection)?.title || "章节"}`}
          onClose={() => {
            if (!drafting) setRewriteSection(null);
          }}
        >
          <form
            onSubmit={async (event) => {
              event.preventDefault();
              if (!rewriteInstruction.trim() || drafting) return;
              setDrafting(rewriteSection);
              setRewriteError("");
              try {
                const result = await post<{
                  text: string;
                  evidence_ids: string[];
                  report_revision: number;
                  claims?: CitationClaim[];
                }>(`/projects/${pid}/reports/${report.id}/draft`, {
                  section_id: rewriteSection,
                  instruction: rewriteInstruction.trim(),
                  expected_revision: report.revision,
                  evidence_ids: chosenEvidence,
                });
                setDraft({ section: rewriteSection, ...result });
                setRewriteSection(null);
              } catch (error) {
                setRewriteError(
                  error instanceof Error ? error.message : String(error),
                );
              } finally {
                setDrafting("");
              }
            }}
          >
            <label>
              希望怎么改？
              <textarea
                autoFocus
                rows={4}
                maxLength={3000}
                required
                value={rewriteInstruction}
                onChange={(event) => setRewriteInstruction(event.target.value)}
                placeholder="例如：用更容易理解的语言解释主要结果，保留具体数据和引用。"
              />
            </label>
            <p className="muted">先生成草稿，确认采用后才会替换本节。</p>
            {rewriteError && (
              <p className="form-error" role="alert">
                {rewriteError}
              </p>
            )}
            <div className="form-actions">
              <button
                type="button"
                className="secondary"
                disabled={!!drafting}
                onClick={() => setRewriteSection(null)}
              >
                取消
              </button>
              <button
                className="primary"
                disabled={!!drafting || !rewriteInstruction.trim()}
              >
                {drafting ? "正在修改…" : "生成修改草稿"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
