import { Select } from "./Select";
import { useEffect, useMemo, useState } from "react";
import {
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronLeft,
  ChevronRight,
  Compass,
  FileText,
  FolderInput,
  LoaderCircle,
  Search,
  Star,
  Trash2,
  X,
} from "lucide-react";
import { Modal } from "./Common";
import { post, put, request } from "../api";
import type { Evidence, Report, Run } from "../types";

type Paper = {
  id: string;
  provider?: string;
  read_status?: string;
  read_error?: string;
  title: string;
  authors?: string;
  year?: string;
  journal?: string;
  abstract?: string;
  url?: string;
  doi?: string;
  pmid?: string;
  level: string;
  snippet?: string;
  chunk_id?: string;
  location?: string;
  selected?: boolean;
  note?: string;
  tags?: string[];
  passages?: { chunk_id: string; location: string; snippet: string }[];
  chunks?: { id: string; location: string; text: string }[];
};
type Task = {
  id: string;
  kind: string;
  query?: string;
  mode?: string;
  source?: string;
  status: string;
  error?: string;
  finish_reason?: string;
  gaps?: string[];
  items?: Paper[];
  duration_ms?: number;
  progress?: {
    processed?: number;
    updated?: number;
    errors?: { file: string; error: string }[];
    skipped?: number;
  };
};
type Corpus = {
  total: number;
  fulltext: number;
  abstract_only: number;
  source_available: boolean;
  source_directory: string;
};

type View = "discover" | "shelf" | "citations";

function literaturePool(report?: Report) {
  return (report?.evidence || []).filter(
    (e) =>
      (e.parameters as { source?: string } | undefined)?.source ===
      "literature",
  );
}

/** In-text citations only — same set as the report's 参考文献 section. */
function inTextLiterature(report?: Report) {
  const pool = literaturePool(report);
  if (!report || !pool.length) return [] as Evidence[];
  const refs = report.sections.find((s) => s.id === "references");
  if (refs?.evidence_ids?.length) {
    const ids = new Set(refs.evidence_ids);
    return pool
      .filter((e) => ids.has(e.id))
      .sort((a, b) => (a.citation_number || 999) - (b.citation_number || 999));
  }
  const used = new Set<number>();
  for (const section of report.sections) {
    if (section.id === "references") continue;
    for (const match of section.text.matchAll(/\[(\d+)\]/g)) {
      used.add(Number(match[1]));
    }
  }
  const byNumber = new Map<number, Evidence>();
  for (const e of pool) {
    if (!e.citation_number || !used.has(e.citation_number)) continue;
    if (!byNumber.has(e.citation_number)) byNumber.set(e.citation_number, e);
  }
  return [...byNumber.entries()].sort(([a], [b]) => a - b).map(([, e]) => e);
}

function evidencePaperId(e: Evidence) {
  return String((e.values as { id?: string } | undefined)?.id || "");
}

function paperRoles(
  paper: Paper,
  cited: Map<string, number>,
): { kind: "cited" | "starred"; label: string }[] {
  const roles: { kind: "cited" | "starred"; label: string }[] = [];
  const citation = cited.get(paper.id);
  if (citation) roles.push({ kind: "cited", label: `引用 [${citation}]` });
  if (paper.selected) roles.push({ kind: "starred", label: "已收藏" });
  return roles;
}

function runTime(s: string) {
  return new Date(s.endsWith("Z") ? s : s + "Z").toLocaleString("zh-CN", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function LiteraturePanel({
  pid,
  report,
  reports = [],
  runs = [],
  analysisRun,
  standalone = false,
  onEvidence,
  onOpenReport,
  onSelectRun,
  onDeleteRun,
  initialView,
}: {
  pid: string;
  report?: Report;
  reports?: Report[];
  runs?: Run[];
  analysisRun?: Run;
  standalone?: boolean;
  onEvidence?: (e: Evidence) => void;
  onOpenReport?: (runId?: string) => void;
  onSelectRun?: (runId: string) => void;
  onDeleteRun?: (run: Run) => void;
  initialView?: View;
}) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("agent");
  const [source, setSource] = useState("pubmed");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [taskId, setTaskId] = useState("");
  const [corpus, setCorpus] = useState<Corpus | null>(null);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const [view, setView] = useState<View>(initialView || "discover");
  const [reader, setReader] = useState<Paper | null>(null);
  const [note, setNote] = useState("");
  const [tags, setTags] = useState("");
  const [path, setPath] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [papersLoading, setPapersLoading] = useState(true);
  const [importOpen, setImportOpen] = useState(false);

  const task = tasks.find((x) => x.id === taskId);
  const active = tasks.some((x) => ["queued", "running"].includes(x.status));
  const orderedRuns = useMemo(() => [...runs].reverse(), [runs]);
  const contextRun = analysisRun || runs.at(-1);
  const contextObjective = contextRun?.plan.objective.split("\n")[0] || "";
  const caseReport =
    reports.find((r) => r.run_id === contextRun?.id) ||
    (report?.run_id === contextRun?.id ? report : undefined);
  const focusCited = useMemo(() => inTextLiterature(caseReport), [caseReport]);
  const citedMap = useMemo(() => {
    const map = new Map<string, number>();
    for (const e of focusCited) {
      const id = evidencePaperId(e);
      if (id && e.citation_number) map.set(id, e.citation_number);
    }
    return map;
  }, [focusCited]);
  async function refreshTasks() {
    const [ts, cs] = await Promise.all([
      request<Task[]>(`/projects/${pid}/literature/tasks`),
      request<Corpus>("/literature/status"),
    ]);
    setTasks(ts);
    setCorpus(cs);
    setTaskId((previous) => previous || ts.at(-1)?.id || "");
  }
  async function refreshPapers(showLoading = false) {
    if (showLoading) setPapersLoading(true);
    try {
      const data = await request<{ items: Paper[]; total: number }>(
        `/projects/${pid}/papers?offset=${offset}&limit=30&selected=true&q=${encodeURIComponent(filter)}`,
      );
      setPapers(data.items);
      setTotal(data.total);
    } finally {
      setPapersLoading(false);
    }
  }
  useEffect(() => {
    void refreshTasks().catch((e) => setError(e.message));
  }, [pid]);
  useEffect(() => {
    if (view !== "shelf") return;
    void refreshPapers(true).catch((e) => setError(e.message));
  }, [pid, offset, filter, view]);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      void refreshTasks()
        .then(() => {
          if (view === "shelf") return refreshPapers();
        })
        .catch(() => undefined);
    }, 2000);
    return () => clearInterval(timer);
  }, [active, pid, view, offset, filter]);
  async function action(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  async function choose(paper: Paper, selected: boolean) {
    await put(`/projects/${pid}/papers/${paper.id}`, {
      selected,
      note: note || paper.note || "",
      tags: (tags || paper.tags?.join(",") || "")
        .split(/[,，]/)
        .map((x) => x.trim())
        .filter(Boolean),
    });
    if (view === "shelf") await refreshPapers();
    else if (view === "discover" && task?.items) {
      setTasks((ts) =>
        ts.map((t) =>
          t.id === taskId
            ? {
                ...t,
                items: (t.items || []).map((item) =>
                  item.id === paper.id ? { ...item, selected } : item,
                ),
              }
            : t,
        ),
      );
    }
  }
  async function openPaper(item: Paper) {
    const detail = await request<Paper>(`/projects/${pid}/papers/${item.id}`);
    setReader({ ...item, ...detail });
    setNote(item.note || detail.note || "");
    setTags((item.tags || detail.tags || []).join(", "));
  }

  const visiblePapers = view === "discover" ? task?.items || [] : papers;

  function renderPaperRow(item: Paper, index: number) {
    const roles = paperRoles(item, citedMap);
    return (
      <article className="paper-row" key={item.id + (item.chunk_id || "")}>
        <div className="paper-number" aria-hidden="true">
          {String((view === "shelf" ? offset : 0) + index + 1).padStart(2, "0")}
        </div>
        <div className="paper-content">
          <div className="paper-meta">
            {item.year && <span className="paper-year">{item.year}</span>}
            {item.journal && (
              <span className="paper-journal">{item.journal}</span>
            )}
            {item.level && <span className="paper-level">{item.level}</span>}
          </div>
          <h3>
            <button
              onClick={() => void action(() => openPaper(item))}
              disabled={busy}
            >
              {item.title}
            </button>
          </h3>
          {(item.note || item.snippet) && (
            <p className="paper-excerpt">
              {(item.note || item.snippet || "").slice(0, 280)}
            </p>
          )}
          {!!roles.length && (
            <div className="paper-roles">
              {roles.map((role) => (
                <span key={role.label} className={"paper-role " + role.kind}>
                  {role.kind === "starred" ? (
                    <Star size={11} fill="currentColor" />
                  ) : (
                    <Check size={11} />
                  )}
                  {role.label}
                </span>
              ))}
            </div>
          )}
        </div>
        <div className="paper-actions">
          <button
            className="paper-read"
            disabled={busy}
            onClick={() => void action(() => openPaper(item))}
          >
            阅读 <ArrowUpRight size={15} />
          </button>
          <button
            className={"paper-star " + (item.selected ? "is-saved" : "")}
            title={item.selected ? "取消收藏" : "收藏"}
            aria-label={`${item.selected ? "取消收藏" : "收藏"}：${item.title}`}
            aria-pressed={!!item.selected}
            disabled={busy}
            onClick={() =>
              void action(async () => {
                const next = !item.selected;
                await choose(item, next);
                setNotice(next ? "已收藏" : "已取消收藏");
              })
            }
          >
            <Star
              size={17}
              fill={item.selected ? "currentColor" : "none"}
              strokeWidth={1.6}
            />
          </button>
        </div>
      </article>
    );
  }

  return (
    <div
      className={
        "literature-panel" + (standalone ? " standalone" : " embedded")
      }
    >
      <header className="library-heading">
        <h1>文献</h1>
        <div className="library-heading-actions">
          <div
            className={"library-case" + (!contextRun ? " is-empty" : "")}
            aria-label="当前分析"
          >
            <span className="library-case-label">当前分析</span>
            {contextRun ? (
              orderedRuns.length > 1 ? (
                <Select
                  aria-label="切换分析"
                  title={contextObjective}
                  value={contextRun.id}
                  onChange={(e) => onSelectRun?.(e.target.value)}
                >
                  {orderedRuns.map((run) => (
                    <option key={run.id} value={run.id}>
                      {runTime(run.created_at)} ·{" "}
                      {run.plan.objective.split("\n")[0]}
                    </option>
                  ))}
                </Select>
              ) : (
                <p title={contextObjective}>{contextObjective}</p>
              )
            ) : (
              <p>尚未选择分析</p>
            )}
          </div>
          {contextRun && onDeleteRun && (
            <button
              className="case-delete-button compact"
              aria-label="删除当前分析 case"
              title={
                ["queued", "running"].includes(contextRun.status)
                  ? "先停止分析，再删除 case"
                  : "删除当前分析 case"
              }
              disabled={
                busy || ["queued", "running"].includes(contextRun.status)
              }
              onClick={() => onDeleteRun(contextRun)}
            >
              <Trash2 size={14} />
            </button>
          )}
          {contextRun && onOpenReport && caseReport && (
            <button
              className="text-button library-open-report"
              onClick={() => onOpenReport(contextRun.id)}
            >
              打开报告 <ArrowUpRight size={14} />
            </button>
          )}
          <button
            className="secondary library-import"
            onClick={() => {
              setError("");
              setImportOpen(true);
            }}
          >
            <FolderInput size={16} /> 导入
          </button>
        </div>
      </header>

      <div className="library-navigation">
        <div className="library-tabs" role="tablist" aria-label="文献视图">
          {(
            [
              ["discover", "检索", Compass],
              ["shelf", "收藏", BookOpen],
              ["citations", "引用", FileText],
            ] as [View, string, typeof Compass][]
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              role="tab"
              aria-selected={view === id}
              className={view === id ? "selected" : ""}
              onClick={() => {
                setView(id);
                setOffset(0);
                setNotice("");
              }}
            >
              <Icon size={14} strokeWidth={1.7} />
              {label}
              {id === "citations" && focusCited.length > 0 && (
                <span>{focusCited.length}</span>
              )}
            </button>
          ))}
        </div>
        {view === "shelf" && (
          <span className="library-count">{total.toLocaleString()} 篇</span>
        )}
      </div>

      {view === "discover" && (
        <section className="literature-discovery">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () => {
                const t = await post<Task>(`/projects/${pid}/literature`, {
                  query,
                  mode,
                  source,
                  run_id: contextRun?.id || report?.run_id || null,
                });
                setTasks((ts) => [...ts, t]);
                setTaskId(t.id);
              });
            }}
          >
            <div className="discovery-query">
              <Search size={21} strokeWidth={1.5} />
              <input
                id={`paper-query-${pid}`}
                aria-label="文献检索问题"
                placeholder="研究主题、机制，或想解释的分析结果"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <button className="primary" disabled={busy || !query.trim()}>
                {busy ? (
                  <LoaderCircle size={16} className="spin" />
                ) : (
                  <ArrowUpRight size={17} />
                )}{" "}
                检索
              </button>
            </div>
            <div className="discovery-options">
              <label>
                来源
                <Select
                  aria-label="检索来源"
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                >
                  <option value="pubmed">PubMed</option>
                  <option value="local">本地文献库</option>
                </Select>
              </label>
              <label>
                方式
                <Select
                  aria-label="检索方式"
                  value={mode}
                  onChange={(e) => setMode(e.target.value)}
                >
                  <option value="agent">智能检索</option>
                  <option value="fixed">固定检索</option>
                </Select>
              </label>
            </div>
          </form>
          {task && ["queued", "running"].includes(task.status) && (
            <button
              className="text-button"
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  await post(
                    `/projects/${pid}/literature/tasks/${task.id}/cancel`,
                  );
                  await refreshTasks();
                })
              }
            >
              取消检索
            </button>
          )}
          {task?.error && (
            <p className="form-error" role="alert">
              {task.error}
            </p>
          )}
        </section>
      )}

      {view === "shelf" && (
        <div className="library-filter shelf-search">
          <Search size={18} strokeWidth={1.5} />
          <input
            aria-label="搜索收藏"
            placeholder="搜索收藏"
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setOffset(0);
            }}
          />
          {filter && (
            <button
              className="icon-button"
              aria-label="清空搜索"
              onClick={() => {
                setFilter("");
                setOffset(0);
              }}
            >
              <X size={15} />
            </button>
          )}
        </div>
      )}

      {view === "citations" && (
        <section className="citation-atlas">
          {!contextRun || !caseReport ? (
            <div className="library-empty">
              <FileText size={33} strokeWidth={1.2} />
              <h2>暂无分析报告</h2>
              {onOpenReport && (
                <button className="secondary" onClick={() => onOpenReport()}>
                  打开报告 <ArrowUpRight size={15} />
                </button>
              )}
            </div>
          ) : !focusCited.length ? (
            <div className="library-empty">
              <FileText size={33} strokeWidth={1.2} />
              <h2>该分析暂无引用</h2>
            </div>
          ) : (
            <div className="citation-cards">
              {focusCited.map((e) => {
                const values = (e.values || {}) as Paper & {
                  snippet?: string;
                };
                return (
                  <article className="citation-card" key={e.id}>
                    <div className="citation-card-index">
                      [{e.citation_number ?? "—"}]
                    </div>
                    <div className="citation-card-body">
                      <div className="paper-meta">
                        {values.year && (
                          <span className="paper-year">{values.year}</span>
                        )}
                        {values.journal && (
                          <span className="paper-journal">
                            {values.journal}
                          </span>
                        )}
                        {values.level && (
                          <span className="paper-level">{values.level}</span>
                        )}
                      </div>
                      <h3>
                        <button
                          disabled={busy || !values.id}
                          onClick={() => {
                            if (!values.id) return;
                            void action(() =>
                              openPaper({
                                id: values.id!,
                                title: values.title || e.statement,
                                level: values.level || "摘要",
                                year: values.year,
                                journal: values.journal,
                                snippet: values.snippet,
                                url: values.url,
                                doi: values.doi,
                                pmid: values.pmid,
                              }),
                            );
                          }}
                        >
                          {values.title || e.statement}
                        </button>
                      </h3>
                      {values.snippet && (
                        <p className="citation-excerpt">
                          {values.snippet.slice(0, 220)}
                          {values.snippet.length > 220 ? "…" : ""}
                        </p>
                      )}
                      <div className="citation-card-actions">
                        {onEvidence && (
                          <button
                            className="text-button"
                            onClick={() => onEvidence(e)}
                          >
                            来源详情
                          </button>
                        )}
                        {(values.url || values.id) && (
                          <button
                            className="text-button"
                            disabled={busy}
                            onClick={() => {
                              if (values.url) {
                                window.open(values.url, "_blank", "noreferrer");
                                return;
                              }
                              if (!values.id) return;
                              void action(() =>
                                openPaper({
                                  id: values.id!,
                                  title: values.title || e.statement,
                                  level: values.level || "摘要",
                                  year: values.year,
                                  journal: values.journal,
                                  snippet: values.snippet,
                                  url: values.url,
                                  doi: values.doi,
                                  pmid: values.pmid,
                                }),
                              );
                            }}
                          >
                            打开原文 <ArrowUpRight size={14} />
                          </button>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {error && (
        <div className="library-feedback error" role="alert">
          <span>{error}</span>
          <button
            className="icon-button"
            aria-label="关闭错误"
            onClick={() => setError("")}
          >
            <X size={15} />
          </button>
        </div>
      )}
      {notice && (
        <div className="library-feedback" role="status">
          <Check size={15} />
          <span>{notice}</span>
          <button
            className="icon-button"
            aria-label="关闭提示"
            onClick={() => setNotice("")}
          >
            <X size={15} />
          </button>
        </div>
      )}

      {view !== "citations" && (
        <section
          className="paper-list"
          aria-label="文献列表"
          aria-busy={papersLoading && view === "shelf"}
        >
          {papersLoading && view === "shelf" ? (
            <div className="paper-loading" role="status">
              <LoaderCircle className="spin" size={20} />
              <span>加载中…</span>
            </div>
          ) : !visiblePapers.length ? (
            <div className="library-empty">
              <BookOpen size={33} strokeWidth={1.2} />
              <h2>
                {view === "discover"
                  ? active
                    ? "检索中…"
                    : "开始检索"
                  : filter
                    ? "无匹配结果"
                    : "暂无收藏"}
              </h2>
              {view === "shelf" && !filter && (
                <button
                  className="secondary"
                  onClick={() => setView("discover")}
                >
                  去检索 <ArrowUpRight size={15} />
                </button>
              )}
            </div>
          ) : (
            visiblePapers.map((item, index) => renderPaperRow(item, index))
          )}
        </section>
      )}

      {view === "shelf" && total > 0 && (
        <footer className="library-pagination">
          <span>
            第 {offset + 1}–{Math.min(offset + 30, total)} 篇，共{" "}
            {total.toLocaleString()} 篇
          </span>
          <div>
            <button
              className="secondary"
              disabled={offset === 0 || papersLoading}
              onClick={() => setOffset((x) => Math.max(0, x - 30))}
            >
              <ChevronLeft size={15} /> 上一页
            </button>
            <button
              className="secondary"
              disabled={offset + 30 >= total || papersLoading}
              onClick={() => setOffset((x) => x + 30)}
            >
              下一页 <ChevronRight size={15} />
            </button>
          </div>
        </footer>
      )}

      {importOpen && (
        <Modal title="导入本地文献" onClose={() => setImportOpen(false)}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () => {
                const t = await post<Task>(
                  `/projects/${pid}/literature/import`,
                  { path },
                );
                setTasks((ts) => [...ts, t]);
                setTaskId(t.id);
                setView("discover");
                setImportOpen(false);
              });
            }}
          >
            <label>
              文件夹路径
              <input
                aria-label="文献目录"
                placeholder="留空则使用默认目录"
                value={path}
                onChange={(e) => setPath(e.target.value)}
              />
            </label>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
            {corpus && (
              <p className="muted">本地库 {corpus.total.toLocaleString()} 篇</p>
            )}
            <div className="form-actions">
              <button
                type="button"
                className="secondary"
                onClick={() => setImportOpen(false)}
              >
                取消
              </button>
              <button className="primary" disabled={busy || active}>
                <FolderInput size={15} /> 开始导入
              </button>
            </div>
          </form>
        </Modal>
      )}

      {reader && (
        <Modal wide title="阅读" onClose={() => setReader(null)}>
          <div className="paper-reader">
            <div className="paper-meta">
              {[
                reader.year,
                reader.journal,
                reader.pmid && `PMID ${reader.pmid}`,
              ]
                .filter(Boolean)
                .join(" · ")}
            </div>
            <h2>{reader.title}</h2>
            {reader.abstract && (
              <section className="reader-section">
                <h3>摘要</h3>
                <p>{reader.abstract}</p>
              </section>
            )}
            {(reader.chunks || []).slice(0, 4).map((chunk) => (
              <section key={chunk.id} className="reader-section">
                <h3>{chunk.location}</h3>
                <p>{chunk.text.slice(0, 500)}</p>
              </section>
            ))}
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
            <div className="reader-notes">
              <label>
                笔记
                <textarea
                  rows={3}
                  placeholder="与当前研究相关的笔记"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              </label>
              <label>
                标签
                <input
                  placeholder="逗号分隔"
                  value={tags}
                  onChange={(e) => setTags(e.target.value)}
                />
              </label>
            </div>
            <div className="form-actions reader-actions">
              {reader.url && (
                <a
                  className="secondary"
                  href={reader.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  原文 <ArrowUpRight size={15} />
                </a>
              )}
              <button
                className="secondary"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    await choose(reader, !reader.selected);
                    setNotice(reader.selected ? "已取消收藏" : "已收藏");
                    setReader(null);
                  })
                }
              >
                <Star
                  size={15}
                  fill={reader.selected ? "currentColor" : "none"}
                />
                {reader.selected ? "取消收藏" : "收藏"}
              </button>
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    await choose(reader, !!reader.selected);
                    setNotice("已保存");
                    setReader(null);
                  })
                }
              >
                <Check size={15} /> 保存笔记
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
