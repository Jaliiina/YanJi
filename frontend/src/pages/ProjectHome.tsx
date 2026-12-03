import { useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  Folder,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import type { Project } from "../types";

export function ProjectHome({
  projects,
  busy,
  onCreate,
  onOpen,
  onDelete,
}: {
  projects: Project[];
  busy: string;
  onCreate: () => void;
  onOpen: (id: string) => void;
  onDelete: (project: Project) => void;
}) {
  const [query, setQuery] = useState("");
  const filtered = projects.filter((p) =>
    `${p.name} ${p.description || ""}`
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );
  return (
    <div className="welcome project-home">
      <section className="home-intro">
        <div className="home-hero-copy">
          <div className="eyebrow">
            <span /> A SPACE FOR YOUR NEXT DISCOVERY
          </div>
          <h1>
            从一个问题，
            <br />
            到一次发现<span className="heading-period">。</span>
          </h1>
          <p className="home-subtitle">
            你的数据、分析与科学证据，在这里连成一线。
          </p>
        </div>
        <div className="discovery-art" aria-hidden="true">
          <svg viewBox="0 0 350 250" fill="none">
            <defs>
              <linearGradient
                id="discovery-line"
                x1="30"
                y1="220"
                x2="320"
                y2="20"
                gradientUnits="userSpaceOnUse"
              >
                <stop stopColor="#d8e2d7" />
                <stop offset="1" stopColor="#527c68" />
              </linearGradient>
            </defs>
            <g stroke="#e0e6dc" strokeWidth="1">
              <path d="M15 60h320M15 120h320M15 180h320M80 15v220M150 15v220M220 15v220M290 15v220" />
            </g>
            <g stroke="url(#discovery-line)" strokeWidth="1.3">
              <path d="M20 210C70 210 80 75 150 120s55-80 150-80" />
              <path d="M20 180c70 0 65-90 130-60s60 60 150-80" />
              <path d="M20 150c70 0 80 0 130-30s105 0 150-80" />
            </g>
            <circle cx="150" cy="120" r="26" fill="#f8faf4" stroke="#b4c8b6" />
            <circle cx="150" cy="120" r="5" fill="#365d45" />
            <circle cx="300" cy="40" r="10" fill="#204d3e" />
            <circle cx="300" cy="40" r="3" fill="#d4ebba" />
            <g fill="#99af95">
              <circle cx="20" cy="150" r="3" />
              <circle cx="20" cy="180" r="3" />
              <circle cx="20" cy="210" r="3" />
            </g>
          </svg>
          <span>CONNECT THE DOTS.</span>
        </div>
      </section>
      <div className="projects-toolbar">
        <div className="projects-title">
          <h2>我的项目</h2>
          <span className="project-count">{projects.length}</span>
        </div>
        <div className="projects-tools">
          <div className="project-search">
            <Search size={16} />
            <input
              aria-label="搜索项目"
              placeholder="搜索项目…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            {query && (
              <button aria-label="清空搜索" onClick={() => setQuery("")}>
                <X size={14} />
              </button>
            )}
          </div>
          <button className="primary" onClick={onCreate}>
            <Plus size={17} /> 新建项目
          </button>
        </div>
      </div>
      {projects.length ? (
        filtered.length ? (
          <div className="project-home-grid">
            {filtered.map((p, index) => (
              <div className="project-card-shell" key={p.id}>
                <button
                  onClick={() => onOpen(p.id)}
                  className="project-home-card"
                >
                  <div className="project-card-top">
                    <span className="project-folder">
                      <Folder size={21} strokeWidth={1.5} />
                    </span>
                    <span className="project-index">
                      PROJECT {String(index + 1).padStart(2, "0")}
                    </span>
                  </div>
                  <h2>{p.name}</h2>
                  <p>
                    {p.description || "添加研究背景，让每一次探索都有迹可循。"}
                  </p>
                  <div className="project-card-footer">
                    <span>
                      更新于{" "}
                      {new Date(p.updated_at).toLocaleDateString("zh-CN", {
                        month: "short",
                        day: "numeric",
                      })}
                    </span>
                    <ArrowUpRight size={18} />
                  </div>
                </button>
                <button
                  className="project-card-delete"
                  aria-label={`删除项目「${p.name}」`}
                  title="删除项目"
                  disabled={!!busy}
                  onClick={() => onDelete(p)}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            ))}
          </div>
        ) : (
          <div className="project-search-empty">
            <Search size={26} />
            <h3>没有找到相关项目</h3>
            <button className="text-button" onClick={() => setQuery("")}>
              清空搜索，查看全部项目
            </button>
          </div>
        )
      ) : (
        <section className="first-project">
          <span className="empty-folder">
            <Folder size={28} strokeWidth={1.3} />
          </span>
          <h2>你的下一次发现，从这里开始</h2>
          <p>创建项目，将研究数据、分析过程和成果保存在一起。</p>
          <button className="primary" onClick={onCreate}>
            创建第一个项目 <ArrowRight size={16} />
          </button>
        </section>
      )}
    </div>
  );
}
