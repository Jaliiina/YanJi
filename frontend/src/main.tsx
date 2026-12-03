import {
  ChevronRight,
  Download,
  FileText,
  LoaderCircle,
  Plus,
  RefreshCw,
  Settings2,
  X,
} from "lucide-react";
import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { artifactUrl, post, put, request } from "./api";
import { AnalysisPage } from "./pages/AnalysisPage";
import { DataPage } from "./pages/DataPage";
import { ProjectHome } from "./pages/ProjectHome";
import { OverviewPage } from "./pages/OverviewPage";
import { SkillsPage } from "./pages/SkillsPage";
import "./styles.css";
import "./design.css";
import type {
  ChatBody,
  DatasetDetail,
  Detail,
  Evidence,
  Parameters,
  Plan,
  Project,
  Run,
  Skill,
} from "./types";

import { Modal } from "./components/Common";
import { ResearchNavigation } from "./components/ResearchNavigation";
import { DatasetPanel, UploadPanel } from "./components/DataWorkspace";
import { ReportEditor } from "./components/ReportEditor";
import { ProjectPage } from "./pages/ProjectPage";
import { ProjectForm } from "./components/ProjectForm";
import { LiteraturePanel } from "./components/LiteraturePanel";
import { SettingsPanel } from "./components/SettingsPanel";
type Tab =
  | "project"
  | "overview"
  | "data"
  | "analysis"
  | "report"
  | "skills"
  | "literature";
const defaults: Parameters = {
  rank: "species",
  top_n: 15,
  palette: "forest",
  title: "",
  group_order: [],
  pathway: null,
  prevalence: 0.1,
  permutations: 999,
  seed: 42,
  group_a: null,
  group_b: null,
  variable: null,
  fields: [],
  samples: [],
  group_values: [],
  group_by: null,
};
function App() {
  const [projects, setProjects] = useState<Project[]>([]),
    [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null),
    [tab, setTab] = useState<Tab>("project"),
    [skills, setSkills] = useState<Skill[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [modal, setModal] = useState<"new" | "upload" | "settings" | null>(null);
  const [editingProject, setEditingProject] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Pick<
    Project,
    "id" | "name"
  > | null>(null);
  const [deleteRunTarget, setDeleteRunTarget] = useState<Run | null>(null);
  const [deleteRunError, setDeleteRunError] = useState("");
  const [deleteError, setDeleteError] = useState("");
  function askDelete(project: Pick<Project, "id" | "name">) {
    setDeleteError("");
    setDeleteTarget(project);
  }
  async function deleteProject() {
    if (!deleteTarget) return;
    const target = deleteTarget;
    await action("delete-project", async () => {
      try {
        await request(`/projects/${target.id}`, { method: "DELETE" });
      } catch (error) {
        setDeleteError(error instanceof Error ? error.message : String(error));
        return;
      }
      if (detailRef.current === target.id) goHome();
      setProjects((previous) =>
        previous.filter((project) => project.id !== target.id),
      );
      setDeleteTarget(null);
      setNotice(`已删除项目「${target.name}」。`);
    });
  }
  const [busy, setBusy] = useState(""),
    [dataset, setDataset] = useState<DatasetDetail | null>(null);
  const [fileId, setFileId] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null),
    [evidence, setEvidence] = useState<Evidence | null>(null);
  const detailRef = useRef(selected);
  useEffect(() => {
    const updated = (event: Event) => {
      if (event instanceof CustomEvent && event.detail?.datasetId)
        setFileId(event.detail.datasetId);
      setDataset(null);
      refresh().catch((e) => setError(e.message));
    };
    window.addEventListener("yanji:dataset-updated", updated);
    return () => window.removeEventListener("yanji:dataset-updated", updated);
  }, [selected]);
  detailRef.current = selected;
  async function refresh() {
    const ps = await request<Project[]>("/projects");
    if (detailRef.current !== selected) return;
    setProjects(ps.filter((p) => !p.synthetic));
    if (ps.find((p) => p.id === selected)?.synthetic) {
      setSelected(null);
      localStorage.removeItem("yanji-project");
      setDetail(null);
      return;
    }
    if (selected && !ps.some((p) => p.id === selected)) {
      setSelected(null);
      localStorage.removeItem("yanji-project");
      setDetail(null);
      return;
    }
    if (selected) {
      const d = await request<Detail>(`/projects/${selected}`);
      if (detailRef.current === selected) setDetail(d);
    } else setDetail(null);
  }
  useEffect(() => {
    refresh()
      .catch((e) => setError(e.message))
      .finally(() => {
        if (detailRef.current === selected) setLoading(false);
      });
    request<Skill[]>("/skills")
      .then(setSkills)
      .catch((e) => setError(e.message));
  }, [selected]);
  useEffect(() => {
    if (!detail?.runs.some((r) => ["running", "queued"].includes(r.status)))
      return;
    const id = setInterval(() => refresh().catch(() => {}), 1800);
    return () => clearInterval(id);
  }, [detail?.runs.map((r) => r.status).join(","), selected]);
  function select(id: string) {
    detailRef.current = id;
    setLoading(true);
    setDetail(null);
    setNotice("");
    setEvidence(null);
    setSelected(id);
    setRunId(null);
    setDataset(null);
    setFileId(null);
    setTab("project");
    setError("");
  }
  function goHome() {
    detailRef.current = null;
    setLoading(true);
    setSelected(null);
    setDetail(null);
    setRunId(null);
    setDataset(null);
    setEvidence(null);
    setFileId(null);
    setModal(null);
    setError("");
    setNotice("");
    setTab("data");
    localStorage.removeItem("yanji-project");
  }
  async function action(key: string, fn: () => Promise<void>) {
    setBusy(key);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  }
  function startResearch() {
    setEditingProject(false);
    setModal("new");
  }
  function editProject() {
    setEditingProject(true);
    setModal("new");
  }
  async function plan(
    mode: ChatBody["mode"],
    message: string,
    parameters = defaults,
    skillId?: string,
    datasetIds?: string[],
    study?: Project["study"],
  ) {
    if (!selected) return;
    await action("plan", async () => {
      await post<Plan>(`/projects/${selected}/chat`, {
        mode,
        message,
        include_report: false,
        dataset_ids: datasetIds || detail?.datasets.map((d) => d.id),
        ...(study ? { study } : {}),
        parameters:
          mode === "agent" || mode === "recommend"
            ? Object.fromEntries(
                Object.entries(parameters).filter(
                  ([key, value]) =>
                    JSON.stringify(value) !==
                    JSON.stringify(defaults[key as keyof Parameters]),
                ),
              )
            : parameters,
        ...(skillId ? { skill_id: skillId } : {}),
      });
      await refresh();
      if (detailRef.current === selected) {
        setRunId(null);
        setTab("overview");
      }
    });
  }
  async function confirm(p: Plan) {
    if (!selected) return;
    await action("run", async () => {
      const run = await post<Run>(`/projects/${selected}/runs`, {
        plan_id: p.id,
      });
      if (detailRef.current !== selected) return;
      setRunId(run.id);
      setTab("analysis");
      await refresh();
    });
  }
  async function openDataset(id: string) {
    if (!selected) return;
    await action("dataset", async () =>
      setDataset(
        await request<DatasetDetail>(`/projects/${selected}/datasets/${id}`),
      ),
    );
  }
  const currentRun =
    detail?.runs.find((r) => r.id === runId) || detail?.runs.at(-1);
  const latestReport = currentRun
    ? detail?.reports.find((r) => r.run_id === currentRun?.id)
    : detail?.reports.at(-1);
  const names = Object.fromEntries(skills.map((s) => [s.id, s.name]));
  const pageProps = {
    detail: detail!,
    fileId,
    setFileId,
    busy,
    confirm,
    setModal,
    plan,
    setTab,
    setRunId,
    selected,
    refresh,
    setNotice,
    setError,
    names,
    action,
    currentRun,
    setEvidence,
    skills,
    defaults,
    openDataset,
    onDeleteRun: (run: Run) => {
      setDeleteRunError("");
      setDeleteRunTarget(run);
    },
  };
  return (
    <div className="app-shell">
      <ResearchNavigation
        projects={projects}
        detail={detail}
        selected={selected}
        tab={tab}
        onSelect={select}
        onHome={goHome}
        onCreate={startResearch}
        onSettings={() => setModal("settings")}
        onNavigate={setTab}
      />
      <main className="workspace">
        <header className="topbar">
          <div className="breadcrumb">
            <button onClick={goHome}>研究空间</button>
            {detail && (
              <>
                <ChevronRight size={13} />
                <strong>{detail.name}</strong>
                <ChevronRight size={13} />
                <span className="breadcrumb-current">
                  {
                    {
                      project: "概览",
                      data: "数据",
                      overview: "分析",
                      skills: "分析工具",
                      analysis: "研究结果",
                      report: "研究报告",
                      literature: "文献",
                    }[tab]
                  }
                </span>
              </>
            )}
          </div>
          <div className="top-actions">
            <button
              className="mobile-settings"
              aria-label="模型与连接"
              onClick={() => setModal("settings")}
            >
              <Settings2 size={17} />
            </button>
            <button
              className="mobile-new-project"
              aria-label="新建项目"
              onClick={() => void startResearch()}
            >
              <Plus size={17} />
            </button>
            <span className="saved">
              <span /> 数据保存在本地
            </span>
            <button
              aria-label="刷新项目"
              title="刷新"
              onClick={() => refresh().catch((e) => setError(e.message))}
            >
              <RefreshCw size={16} />
            </button>
          </div>
        </header>
        {error && (
          <div role="alert" className="alert error">
            <span>{error}</span>
            <button aria-label="关闭错误提示" onClick={() => setError("")}>
              <X size={16} />
            </button>
          </div>
        )}
        {notice && (
          <div role="status" className="alert info">
            <span>{notice}</span>
            <button aria-label="关闭提示" onClick={() => setNotice("")}>
              <X size={16} />
            </button>
          </div>
        )}
        {loading ? (
          <div className="workspace-loading" role="status">
            <LoaderCircle size={24} className="spin" />
            <p>正在打开研究空间…</p>
          </div>
        ) : !detail ? (
          <ProjectHome
            projects={projects}
            busy={busy}
            onCreate={startResearch}
            onOpen={select}
            onDelete={askDelete}
          />
        ) : (
          <div className="work-columns full">
            <div className={"main-scroll page-" + tab}>
              {tab === "project" && (
                <ProjectPage
                  {...pageProps}
                  onEdit={editProject}
                  onDelete={() => askDelete(detail)}
                />
              )}
              {tab !== "project" && (
                <>
                  {tab === "overview" && (
                    <OverviewPage key={detail.id} {...pageProps} />
                  )}
                  {tab === "data" && <DataPage {...pageProps} />}
                  {tab === "literature" && (
                    <LiteraturePanel
                      key={detail.id}
                      pid={detail.id}
                      standalone
                      report={latestReport}
                      reports={detail.reports}
                      runs={detail.runs}
                      analysisRun={currentRun}
                      onDeleteRun={(run) => {
                        setDeleteRunError("");
                        setDeleteRunTarget(run);
                      }}
                      onEvidence={setEvidence}
                      onSelectRun={setRunId}
                      onOpenReport={(runId) => {
                        if (runId) setRunId(runId);
                        setTab("report");
                      }}
                    />
                  )}
                  {tab === "analysis" && <AnalysisPage {...pageProps} />}
                  {tab === "report" && (
                    <>
                      <div className="page-heading report-page-heading">
                        <div>
                          <div className="eyebrow">RESULTS & REPORT</div>
                          <h1>
                            研究成果<span className="heading-period">.</span>
                          </h1>
                        </div>
                      </div>
                      <div className="workspace-switch">
                        <button onClick={() => setTab("analysis")}>
                          分析结果
                        </button>
                        <button className="selected">论文与报告</button>
                      </div>
                      {latestReport ? (
                        <ReportEditor
                          key={`${detail.id}-${currentRun?.id || "latest"}`}
                          initialRunId={currentRun?.id}
                          reports={detail.reports}
                          pid={detail.id}
                          onSave={refresh}
                          onError={setError}
                          onEvidence={setEvidence}
                          onOpenLiterature={() => setTab("literature")}
                        />
                      ) : (
                        <div className="writing-start">
                          <FileText size={34} />
                          <h2>生成完整研究报告</h2>
                          <p className="muted">
                            一次生成研究主题、已执行方案、图文结果和文献支持的结果解读。
                            系统会自动检索并筛选文献，在正文用 [1][2] 标注引用。
                            检索、写作与核查可能需要数分钟。
                          </p>
                          {currentRun?.status === "completed" ? (
                            <button
                              className="primary"
                              disabled={!!busy}
                              onClick={() =>
                                void action("report", async () => {
                                  await post(
                                    `/projects/${detail.id}/runs/${currentRun.id}/report`,
                                  );
                                  await refresh();
                                })
                              }
                            >
                              {busy === "report"
                                ? "正在检索文献并生成报告…"
                                : "生成完整研究报告"}
                            </button>
                          ) : (
                            <button
                              className="secondary"
                              onClick={() => setTab("overview")}
                            >
                              先完成一次分析
                            </button>
                          )}
                        </div>
                      )}
                    </>
                  )}
                  {tab === "skills" && <SkillsPage {...pageProps} />}
                </>
              )}
            </div>
          </div>
        )}
      </main>
      {deleteRunTarget && selected && (
        <Modal
          title="删除分析 case"
          onClose={() => {
            if (busy !== "delete-run") setDeleteRunTarget(null);
          }}
        >
          <p className="delete-case-objective">
            {deleteRunTarget.plan.objective}
          </p>
          <p className="project-delete-note">
            此分析及其关联报告将被删除，原始数据和其他 case
            保留。此操作不能撤销。
          </p>
          {deleteRunError && (
            <p className="form-error" role="alert">
              {deleteRunError}
            </p>
          )}
          <div className="form-actions">
            <button
              className="secondary"
              disabled={busy === "delete-run"}
              onClick={() => setDeleteRunTarget(null)}
            >
              取消
            </button>
            <button
              className="danger-button"
              disabled={!!busy}
              onClick={() =>
                void action("delete-run", async () => {
                  const target = deleteRunTarget;
                  const projectId = selected;
                  try {
                    await request(`/projects/${projectId}/runs/${target.id}`, {
                      method: "DELETE",
                    });
                  } catch (error) {
                    setDeleteRunError(
                      error instanceof Error ? error.message : String(error),
                    );
                    return;
                  }
                  setDeleteRunTarget(null);
                  if (detailRef.current === projectId) {
                    setRunId((previous) =>
                      previous === target.id ? null : previous,
                    );
                    setEvidence(null);
                    setDetail((previous) =>
                      previous && previous.id === projectId
                        ? {
                            ...previous,
                            runs: previous.runs.filter(
                              (run) => run.id !== target.id,
                            ),
                            reports: previous.reports.filter(
                              (report) => report.run_id !== target.id,
                            ),
                            plans: previous.plans.filter(
                              (plan) => plan.id !== target.plan_id,
                            ),
                          }
                        : previous,
                    );
                    setNotice("已删除分析 case 及其关联报告。");
                    await refresh();
                  }
                })
              }
            >
              {busy === "delete-run" ? "正在删除…" : "删除 case"}
            </button>
          </div>
        </Modal>
      )}
      {deleteTarget && (
        <Modal
          title="删除项目"
          onClose={() => {
            if (!busy) setDeleteTarget(null);
          }}
        >
          <p>删除项目「{deleteTarget.name}」？</p>
          <p className="project-delete-note">
            项目、上传文件、分析结果和报告会从本机删除，不能恢复。
          </p>
          {deleteError && (
            <p role="alert" className="small-warning">
              {deleteError}
            </p>
          )}
          <div className="form-actions">
            <button
              className="secondary"
              disabled={!!busy}
              onClick={() => setDeleteTarget(null)}
            >
              取消
            </button>
            <button
              className="danger-button"
              disabled={!!busy}
              onClick={() => void deleteProject()}
            >
              {busy === "delete-project" ? "正在删除…" : "确认删除"}
            </button>
          </div>
        </Modal>
      )}
      {modal === "new" && (
        <Modal
          title={editingProject ? "编辑项目" : "新建项目"}
          onClose={() => setModal(null)}
        >
          <ProjectForm
            initial={editingProject ? detail : null}
            onSubmit={async (name, description) => {
              if (editingProject && selected) {
                await put(`/projects/${selected}`, { name, description });
                await refresh();
                setModal(null);
              } else {
                const p = await post<Project>("/projects", {
                  name,
                  description,
                });
                select(p.id);
                setModal(null);
              }
            }}
          />
        </Modal>
      )}
      {modal === "upload" && selected && (
        <Modal title="添加项目文件" onClose={() => setModal(null)}>
          <UploadPanel
            pid={selected}
            onDone={async () => {
              await refresh();
              setModal(null);
              setTab("data");
              setNotice("");
            }}
          />
        </Modal>
      )}
      {modal === "settings" && (
        <Modal title="模型与连接" onClose={() => setModal(null)}>
          <SettingsPanel />
        </Modal>
      )}
      {dataset && selected && (
        <Modal
          wide
          title="文件读取设置"
          subtitle={dataset.filename + " · 版本 " + dataset.revision}
          onClose={() => setDataset(null)}
        >
          <DatasetPanel
            dataset={dataset}
            onConfirm={async (mapping, excluded) => {
              const mapped = await post<DatasetDetail>(
                `/projects/${selected}/datasets/${dataset.id}/mapping`,
                { mapping, excluded_samples: excluded },
              );
              setFileId(mapped.id);
              await refresh();
              setDataset(null);
              setNotice("已保存新的数据版本。");
            }}
            onRemove={async () => {
              await request(`/projects/${selected}/datasets/${dataset.id}`, {
                method: "DELETE",
              });
              await refresh();
              setDataset(null);
            }}
          />
        </Modal>
      )}
      {evidence && (
        <Modal
          wide
          title="结论依据"
          subtitle="来源与实际结果"
          onClose={() => setEvidence(null)}
        >
          <p className="evidence-statement">{evidence.statement}</p>
          {evidence.parameters?.source === "literature" ? (
            <>
              <p>
                {String(evidence.values.level || "")} ·{" "}
                {String(evidence.values.location || "")}
              </p>
              <blockquote className="literature-quote">
                {String(evidence.values.snippet || "")}
              </blockquote>
              {evidence.values.url && (
                <a
                  href={String(evidence.values.url)}
                  target="_blank"
                  rel="noreferrer"
                >
                  打开文献来源 ↗
                </a>
              )}
              <details className="details">
                <summary>来源与检索记录</summary>
                <p>
                  DOI：{String(evidence.values.doi || "未提供")} · PMID：
                  {String(evidence.values.pmid || "未提供")}
                </p>
                <p>检索记录：{String(evidence.values.retrieval_id || "")}</p>
                <p>内容校验：{String(evidence.values.content_sha256 || "")}</p>
              </details>
            </>
          ) : (
            <>
              <h3>计算结果</h3>
              <pre>{JSON.stringify(evidence.values, null, 2)}</pre>
              <h3>参数</h3>
              <pre>{JSON.stringify(evidence.parameters, null, 2)}</pre>
            </>
          )}
          <div className="template-row">
            {evidence.artifact_ids.map((id) => (
              <a className="secondary" href={artifactUrl(id)} download key={id}>
                <Download size={14} />
                结果表
              </a>
            ))}
          </div>
          <details className="details">
            <summary>数据版本</summary>
            <p>{evidence.dataset_ids.join(" · ")}</p>
          </details>
        </Modal>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
