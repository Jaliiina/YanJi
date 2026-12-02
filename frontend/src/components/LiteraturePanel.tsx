import { useEffect, useMemo, useState } from "react";
import { BookOpen, Search, Star } from "lucide-react";
import { Modal } from "./Common";
import { post, put, request } from "../api";
import type { Report, Run } from "../types";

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

type View = "library" | "starred" | "cited" | "search";

const statusLabel: Record<string, string> = {
  queued: "排队中",
  running: "检索中",
  completed: "已完成",
  no_results: "无结果",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
  budget_exhausted: "已结束",
  time_limit: "已结束",
};

function paperRole(paper: Paper, citedIds: Set<string>) {
  if (citedIds.has(paper.id)) return "报告已引用";
  if (paper.tags?.includes("report_evidence")) return "报告证据候选";
  if (paper.selected) return "已收藏";
  return "";
}

export function LiteraturePanel({
  pid,
  report,
  onUpdate,
  disabled = false,
  analysisRun,
  standalone = false,
  compact = false,
}: {
  pid: string;
  report?: Report;
  onUpdate?: (r: Report) => void;
  disabled?: boolean;
  analysisRun?: Run;
  standalone?: boolean;
  compact?: boolean;
}) {
  const [query, setQuery] = useState(analysisRun?.plan.objective || "");
  const [mode, setMode] = useState("agent");
  const [source, setSource] = useState("pubmed");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [taskId, setTaskId] = useState("");
  const [corpus, setCorpus] = useState<Corpus | null>(null);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const [view, setView] = useState<View>(compact ? "cited" : "library");
  const [reader, setReader] = useState<Paper | null>(null);
  const [note, setNote] = useState("");
  const [tags, setTags] = useState("");
  const [path, setPath] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const task = tasks.find((x) => x.id === taskId);
  const active = tasks.some((x) => ["queued", "running"].includes(x.status));

  const citedEvidence = useMemo(
    () =>
      (report?.evidence || []).filter(
        (e) => (e.parameters as { source?: string } | undefined)?.source === "literature",
      ),
    [report],
  );
  const citedPaperIds = useMemo(() => {
    const ids = new Set<string>();
    for (const e of citedEvidence) {
      const values = e.values as { id?: string } | undefined;
      if (values?.id) ids.add(values.id);
    }
    return ids;
  }, [citedEvidence]);

  async function refreshTasks() {
    const [ts, cs] = await Promise.all([
      request<Task[]>(`/projects/${pid}/literature/tasks`),
      request<Corpus>("/literature/status"),
    ]);
    setTasks(ts);
    setCorpus(cs);
    setTaskId((previous) => previous || ts.at(-1)?.id || "");
  }
  async function refreshPapers() {
    const selectedOnly = view === "starred";
    const data = await request<{ items: Paper[]; total: number }>(
      `/projects/${pid}/papers?offset=${offset}&limit=30&selected=${selectedOnly ? "1" : "0"}&q=${encodeURIComponent(filter)}`,
    );
    setPapers(data.items);
    setTotal(data.total);
  }
  useEffect(() => {
    void refreshTasks().catch((e) => setError(e.message));
  }, [pid]);
  useEffect(() => {
    if (view === "search" || view === "cited") return;
    void refreshPapers().catch((e) => setError(e.message));
  }, [pid, offset, filter, view]);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      void refreshTasks()
        .then(() => {
          if (view !== "search" && view !== "cited") return refreshPapers();
        })
        .catch(() => undefined);
    }, 2000);
    return () => clearInterval(timer);
  }, [active, pid, view]);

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
  async function choose(paper: Paper, selected = true) {
    await put(`/projects/${pid}/papers/${paper.id}`, {
      selected,
      note: note || paper.note || "",
      tags: (tags || paper.tags?.join(",") || "")
        .split(/[,，]/)
        .map((x) => x.trim())
        .filter(Boolean),
    });
    await refreshPapers();
  }
  async function openPaper(item: Paper) {
    const detail = await request<Paper>(`/papers/${item.id}`);
    setReader({ ...item, ...detail });
    setNote(item.note || "");
    setTags((item.tags || []).join(", "));
  }
  async function attach(item: Paper) {
    if (!report || !onUpdate) return;
    await action(async () => {
      const updated = taskId
        ? await post<Report>(`/projects/${pid}/reports/${report.id}/literature`, {
            retrieval_id: taskId,
            paper_id: item.id,
            chunk_id: item.chunk_id,
            expected_revision: report.revision,
          })
        : await post<Report>(`/projects/${pid}/reports/${report.id}/papers`, {
            paper_id: item.id,
            chunk_id: item.chunk_id,
            expected_revision: report.revision,
          });
      onUpdate(updated);
      setNotice("已加入报告证据，可在正文中引用。");
    });
  }

  const citedCards = citedEvidence.map((e) => {
    const values = (e.values || {}) as Paper & { snippet?: string };
    return {
      id: values.id || e.id,
      title: e.statement || values.title || "文献",
      year: values.year,
      journal: values.journal,
      level: values.level || "摘要",
      snippet: values.snippet || "",
      selected: true,
      tags: ["报告引用"],
      note: `支持论述：${e.statement}`,
    } as Paper;
  });

  const visiblePapers =
    view === "cited"
      ? citedCards
      : view === "search"
        ? task?.items || []
        : papers;

  if (compact && report) {
    return (
      <section className="literature-compact">
        <div className="section-title">
          <h2>报告引用的科学证据</h2>
          <span className="badge">{citedCards.length} 篇</span>
        </div>
        {!citedCards.length ? (
          <p className="muted">
            报告生成时会自动检索并尝试引用相关文献。也可在「项目文献」中收藏资料，供后续写作使用。
          </p>
        ) : (
          citedCards.map((item) => (
            <article className="literature-item" key={item.id}>
              <h3>{item.title}</h3>
              <p className="muted">
                {[item.year, item.journal].filter(Boolean).join(" · ")}
              </p>
              {item.snippet && <p>{item.snippet.slice(0, 220)}</p>}
            </article>
          ))
        )}
      </section>
    );
  }

  return (
    <div className={"literature-panel" + (standalone ? " standalone" : "")}>
      <div className="page-intro">
        <BookOpen size={18} />
        <div>
          <strong>项目科学证据库</strong>
          <p className="muted">
            管理本项目相关文献，并在研究报告中作为可追溯的科学证据使用。Agent
            在报告生成时也会自动检索并沉淀相关文献。
          </p>
        </div>
      </div>
      <div className="workspace-switch">
        {(
          [
            ["library", "全部文献"],
            ["starred", "已收藏"],
            ["cited", "报告已引用"],
            ["search", "检索"],
          ] as [View, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            className={view === id ? "selected" : ""}
            onClick={() => {
              setView(id);
              setOffset(0);
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {view === "search" && (
        <section>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () => {
                const t = await post<Task>(`/projects/${pid}/literature`, {
                  query,
                  mode,
                  source,
                  run_id: analysisRun?.id || report?.run_id || null,
                });
                setTasks((ts) => [...ts, t]);
                setTaskId(t.id);
              });
            }}
          >
            <div className="literature-query">
              <input
                aria-label="文献检索问题"
                placeholder="围绕当前研究问题或具体发现检索"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <select
                aria-label="检索来源"
                value={source}
                onChange={(e) => setSource(e.target.value)}
              >
                <option value="pubmed">PubMed</option>
                <option value="local">本地文献库</option>
              </select>
              <select
                aria-label="检索方式"
                value={mode}
                onChange={(e) => setMode(e.target.value)}
              >
                <option value="agent">智能检索</option>
                <option value="fixed">固定检索</option>
              </select>
              <button className="primary" disabled={busy || !query.trim()}>
                <Search size={16} />
                检索
              </button>
            </div>
          </form>
          {!!tasks.length && (
            <div className="section-title">
              <select
                aria-label="检索记录"
                value={taskId}
                onChange={(e) => setTaskId(e.target.value)}
              >
                {[...tasks].reverse().map((t) => (
                  <option key={t.id} value={t.id}>
                    {(t.query || "导入").slice(0, 40)} · {statusLabel[t.status] || t.status}
                  </option>
                ))}
              </select>
              {task && ["queued", "running"].includes(task.status) && (
                <button
                  disabled={busy}
                  onClick={() =>
                    void action(async () => {
                      await post(`/projects/${pid}/literature/tasks/${task.id}/cancel`);
                      await refreshTasks();
                    })
                  }
                >
                  取消
                </button>
              )}
            </div>
          )}
          {task?.error && <p className="form-error">{task.error}</p>}
        </section>
      )}

      {(view === "library" || view === "starred") && (
        <section>
          <div className="section-title">
            <input
              aria-label="筛选文献"
              placeholder="按关键词筛选"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setOffset(0);
              }}
            />
            <span className="muted">
              {corpus?.total ?? "—"} 篇可用 · 本页 {visiblePapers.length}/{total}
            </span>
          </div>
          <details className="details">
            <summary>导入本地文献</summary>
            <form
              className="literature-query"
              onSubmit={(e) => {
                e.preventDefault();
                void action(async () => {
                  const t = await post<Task>(`/projects/${pid}/literature/import`, {
                    path,
                  });
                  setTasks((ts) => [...ts, t]);
                  setTaskId(t.id);
                  setView("search");
                });
              }}
            >
              <input
                aria-label="文献目录"
                placeholder="本地文献目录路径（可选）"
                value={path}
                onChange={(e) => setPath(e.target.value)}
              />
              <button className="secondary" disabled={busy || active}>
                导入
              </button>
            </form>
          </details>
        </section>
      )}

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="alert info">
          {notice}
        </p>
      )}

      <section>
        {!visiblePapers.length ? (
          <p className="muted">
            {view === "cited"
              ? "当前报告还没有形成通过核对的文献引用。"
              : view === "starred"
                ? "尚未收藏文献。检索后可收藏，供后续报告写作使用。"
                : "暂无文献。可检索 PubMed，或导入本地文献库。"}
          </p>
        ) : (
          visiblePapers.map((item) => {
            const role = paperRole(item, citedPaperIds);
            return (
              <article className="literature-item" key={item.id + (item.chunk_id || "")}>
                <h3>{item.title}</h3>
                <p className="muted">
                  {[item.year, item.journal].filter(Boolean).join(" · ")}
                  {role && <span className="badge">{role}</span>}
                  {item.level && <span className="badge">{item.level}</span>}
                </p>
                {(item.note || item.snippet) && (
                  <p>{(item.note || item.snippet || "").slice(0, 280)}</p>
                )}
                <div className="form-actions">
                  <button disabled={busy} onClick={() => void openPaper(item)}>
                    阅读
                  </button>
                  {view !== "cited" && (
                    <button
                      disabled={busy}
                      onClick={() =>
                        void action(async () => {
                          await choose(item, true);
                          setNotice("已加入项目文献资产。");
                        })
                      }
                    >
                      <Star size={14} />
                      收藏
                    </button>
                  )}
                  {report && view !== "cited" && (
                    <button
                      disabled={busy || disabled || item.level === "仅题名"}
                      onClick={() => void attach(item)}
                    >
                      用于报告证据
                    </button>
                  )}
                </div>
              </article>
            );
          })
        )}
        {(view === "library" || view === "starred") && total > offset + 30 && (
          <button className="secondary" onClick={() => setOffset((x) => x + 30)}>
            加载更多
          </button>
        )}
      </section>

      {reader && (
        <Modal title={reader.title} onClose={() => setReader(null)}>
          <p className="muted">
            {[reader.year, reader.journal, reader.pmid && `PMID ${reader.pmid}`]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {reader.abstract && <p>{reader.abstract}</p>}
          {(reader.chunks || []).slice(0, 4).map((chunk) => (
            <div key={chunk.id} className="literature-item">
              <strong>{chunk.location}</strong>
              <p>{chunk.text.slice(0, 500)}</p>
            </div>
          ))}
          <label>
            备注
            <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <label>
            标签
            <input value={tags} onChange={(e) => setTags(e.target.value)} />
          </label>
          <div className="form-actions">
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  await choose(reader, true);
                  setNotice("已保存到项目文献。");
                  setReader(null);
                })
              }
            >
              保存到项目
            </button>
            {reader.url && (
              <a className="secondary" href={reader.url} target="_blank" rel="noreferrer">
                打开原文
              </a>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}
