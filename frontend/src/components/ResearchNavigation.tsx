import { Select } from "./Select";
import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  BookOpen,
  ChartNoAxesCombined,
  Check,
  ChevronDown,
  Database,
  Dna,
  FolderOpen,
  Plus,
  Settings2,
} from "lucide-react";
import type { Project, Detail } from "../types";

type Tab =
  | "project"
  | "overview"
  | "data"
  | "analysis"
  | "report"
  | "skills"
  | "literature";
export function ResearchNavigation({
  projects,
  detail,
  selected,
  tab,
  onSelect,
  onHome,
  onCreate,
  onSettings,
  onNavigate,
}: {
  projects: Project[];
  detail: Detail | null;
  selected: string | null;
  tab: Tab;
  onSelect: (id: string) => void;
  onHome: () => void;
  onCreate: () => void;
  onSettings: () => void;
  onNavigate: (tab: Tab) => void;
}) {
  const items = [
    { id: "project", label: "研究概览", icon: FolderOpen },
    {
      id: "data",
      label: "准备数据",
      icon: Database,
      step: "01",
      done: !!detail?.datasets.length,
    },
    {
      id: "overview",
      label: "设计与分析",
      icon: Activity,
      step: "02",
      done: !!detail?.runs.length,
    },
    {
      id: "analysis",
      label: "结果与报告",
      icon: ChartNoAxesCombined,
      step: "03",
      done: !!detail?.reports.length,
    },
    { id: "literature", label: "文献", icon: BookOpen },
  ] as const;
  const active =
    tab === "skills" ? "overview" : tab === "report" ? "analysis" : tab;
  return (
    <aside className="sidebar research-sidebar">
      <button
        className="brand"
        onClick={onHome}
        aria-label="BioInsight 项目首页"
      >
        <span className="brand-mark">
          <Dna size={25} strokeWidth={1.5} />
        </span>
        <span>
          BioInsight<small>RESEARCH, CONNECTED.</small>
        </span>
      </button>
      <div className="project-context">
        <div className="nav-caption">
          研究项目
          <button onClick={onCreate} title="新建项目" aria-label="新建项目">
            <Plus size={16} />
          </button>
        </div>
        <div className="project-select-wrap">
          <FolderOpen size={17} />
          <Select
            aria-label="切换研究项目"
            value={selected || ""}
            onChange={(e) =>
              e.target.value ? onSelect(e.target.value) : onHome()
            }
          >
            <option value="">全部项目</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
          <ChevronDown size={14} />
        </div>
      </div>
      {detail ? (
        <>
          <nav className="section-nav" aria-label="研究工作流">
            {items.map((item) => (
              <button
                key={item.id}
                onClick={() => onNavigate(item.id)}
                className={active === item.id ? "selected" : ""}
                aria-current={active === item.id ? "page" : undefined}
              >
                <item.icon size={18} strokeWidth={1.6} />
                <span className="nav-name">{item.label}</span>
                {"step" in item && (
                  <span className={"nav-step " + (item.done ? "complete" : "")}>
                    {item.done ? <Check size={12} /> : item.step}
                  </span>
                )}
              </button>
            ))}
          </nav>
          <button className="back-projects" onClick={onHome}>
            <ArrowLeft size={15} /> 返回全部项目
          </button>
        </>
      ) : (
        <div className="sidebar-welcome">
          <span className="nav-caption">你的研究空间</span>
          <p>
            每个问题，
            <br />
            都值得一次探索。
          </p>
          <span>数据 · 分析 · 发现</span>
        </div>
      )}
      <div className="sidebar-bottom">
        <button onClick={onSettings}>
          <Settings2 size={17} strokeWidth={1.5} /> 模型与连接
          <ArrowUpRight size={14} />
        </button>
        <div className="sidebar-signature">
          <span className="environment-dot" />
          本地研究空间<span>BioInsight</span>
        </div>
      </div>
    </aside>
  );
}
