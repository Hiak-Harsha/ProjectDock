"use client";

import React, { useEffect, useState } from "react";
import {
  Activity,
  Bot,
  Box,
  Cpu,
  FolderGit2,
  Rocket,
  Settings,
  ShieldAlert,
} from "lucide-react";

type Section =
  | "overview"
  | "projects"
  | "deployments"
  | "infrastructure"
  | "monitoring"
  | "ai"
  | "settings";

interface Project {
  id: string;
  slug: string;
  name: string;
  source_type: string;
  architecture_kind: string;
  execution_target: string;
  status: string;
  local_path?: string | null;
  repo_url?: string | null;
}

interface Provider {
  id: string;
  display_name: string;
  kind: string;
  supports_always_on: boolean;
  sleeps_on_free_tier: boolean;
  sleep_policy_note: string;
  cost_tier_note: string;
  credentials_configured: boolean;
}

interface ManagedProcess {
  id: string;
  project_id: string;
  command: string;
  port?: number | null;
  pid?: number | null;
  status: string;
  restart_count: number;
}

interface Incident {
  id: string;
  project_id: string;
  severity: string;
  title: string;
  detail: string;
  status: string;
}

interface Agent {
  id: string;
  name: string;
  hostname: string;
  os_name: string;
  status: string;
  cpu_percent: number;
  memory_percent: number;
  disk_percent: number;
}

const API_BASE = process.env.NEXT_PUBLIC_PROJECTDOCK_API_URL || "http://127.0.0.1:8742";

export default function ProjectDockDashboard() {
  const [section, setSection] = useState<Section>("overview");
  const [token, setToken] = useState<string>("");
  const [username, setUsername] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [authError, setAuthError] = useState<string>("");

  const [projects, setProjects] = useState<Project[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [processes, setProcesses] = useState<ManagedProcess[]>([]);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [discoverPath, setDiscoverPath] = useState<string>("");
  const [aiReport, setAiReport] = useState<Record<string, unknown> | null>(null);
  const [statusMessage, setStatusMessage] = useState<string>("");

  useEffect(() => {
    const saved = window.localStorage.getItem("projectdock_token");
    if (saved) setToken(saved);
  }, []);

  async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init?.headers || {}),
      },
    });
    if (!res.ok) {
      const body = await res.text();
      throw new Error(`${res.status}: ${body}`);
    }
    return res.json() as Promise<T>;
  }

  async function refreshAll() {
    if (!token) return;
    try {
      const [p, prov, proc, inc, ag] = await Promise.all([
        apiFetch<Project[]>("/api/v1/projects"),
        apiFetch<Provider[]>("/api/v1/providers"),
        apiFetch<ManagedProcess[]>("/api/v1/processes"),
        apiFetch<Incident[]>("/api/v1/incidents"),
        apiFetch<Agent[]>("/api/v1/agents"),
      ]);
      setProjects(p);
      setProviders(prov);
      setProcesses(proc);
      setIncidents(inc);
      setAgents(ag);
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Failed to refresh control plane");
    }
  }

  useEffect(() => {
    void refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setAuthError("");
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) throw new Error("Invalid credentials");
      const data = await res.json();
      window.localStorage.setItem("projectdock_token", data.access_token);
      setToken(data.access_token);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Login failed");
    }
  }

  async function handleDiscoverLocal(e: React.FormEvent) {
    e.preventDefault();
    if (!discoverPath.trim()) return;
    try {
      await apiFetch("/api/v1/discover", {
        method: "POST",
        body: JSON.stringify({ path: discoverPath.trim(), register: true }),
      });
      setDiscoverPath("");
      setStatusMessage("Local project discovered and registered.");
      await refreshAll();
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Discovery failed");
    }
  }

  async function runAiDiagnosis(projectId: string) {
    try {
      const report = await apiFetch<Record<string, unknown>>(`/api/v1/ai/diagnose/${projectId}`, {
        method: "POST",
        body: JSON.stringify({ use_ollama: true }),
      });
      setAiReport(report);
      setSection("ai");
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Diagnosis failed");
    }
  }

  if (!token) {
    return (
      <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
        <form
          onSubmit={handleLogin}
          style={{
            width: "100%",
            maxWidth: 380,
            background: "var(--panel)",
            border: "1px solid var(--border)",
            borderRadius: 10,
            padding: 24,
            display: "grid",
            gap: 12,
          }}
        >
          <h1 style={{ margin: 0, fontSize: 20 }}>ProjectDock Control Plane</h1>
          <p style={{ margin: 0, color: "var(--muted)", fontSize: 13 }}>
            Sign in to manage local processes, deployments, and monitoring.
          </p>
          <input
            placeholder="Username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            style={{ padding: "10px 12px", background: "var(--bg)", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 6 }}
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            style={{ padding: "10px 12px", background: "var(--bg)", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 6 }}
          />
          {authError && <div style={{ color: "var(--err)", fontSize: 13 }}>{authError}</div>}
          <button
            type="submit"
            style={{ padding: "10px 12px", background: "var(--accent)", color: "#061018", border: 0, borderRadius: 6, fontWeight: 600, cursor: "pointer" }}
          >
            Sign In
          </button>
        </form>
      </main>
    );
  }

  const navItems: { id: Section; label: string; icon: React.ReactNode }[] = [
    { id: "overview", label: "Overview", icon: <Activity size={16} /> },
    { id: "projects", label: "Projects", icon: <FolderGit2 size={16} /> },
    { id: "deployments", label: "Deployments", icon: <Rocket size={16} /> },
    { id: "infrastructure", label: "Infrastructure", icon: <Cpu size={16} /> },
    { id: "monitoring", label: "Monitoring", icon: <ShieldAlert size={16} /> },
    { id: "ai", label: "AI Operations", icon: <Bot size={16} /> },
    { id: "settings", label: "Settings", icon: <Settings size={16} /> },
  ];

  const runningCount = processes.filter((p) => p.status === "running").length;
  const openIncidents = incidents.filter((i) => i.status === "open").length;

  return (
    <div style={{ display: "grid", gridTemplateColumns: "220px 1fr", minHeight: "100vh" }}>
      <aside style={{ background: "var(--panel)", borderRight: "1px solid var(--border)", padding: 16, display: "flex", flexDirection: "column", gap: 6 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 10px", fontWeight: 700, fontSize: 15 }}>
          <Box size={18} color="#38bdf8" />
          ProjectDock
        </div>
        {navItems.map((item) => (
          <button
            key={item.id}
            onClick={() => setSection(item.id)}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              padding: "9px 10px",
              borderRadius: 6,
              border: 0,
              cursor: "pointer",
              textAlign: "left",
              background: section === item.id ? "var(--panel-2)" : "transparent",
              color: section === item.id ? "var(--accent)" : "var(--text)",
              fontSize: 13,
            }}
          >
            {item.icon}
            {item.label}
          </button>
        ))}
        <button
          onClick={() => {
            window.localStorage.removeItem("projectdock_token");
            setToken("");
          }}
          style={{ marginTop: "auto", padding: "8px 10px", background: "transparent", color: "var(--muted)", border: "1px solid var(--border)", borderRadius: 6, cursor: "pointer", fontSize: 12 }}
        >
          Sign Out
        </button>
      </aside>

      <main style={{ padding: 24, display: "grid", gap: 20, alignContent: "start" }}>
        {statusMessage && (
          <div style={{ padding: "10px 14px", background: "var(--panel-2)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 13 }}>
            {statusMessage}
          </div>
        )}

        {section === "overview" && (
          <>
            <h2 style={{ margin: 0, fontSize: 18 }}>Overview</h2>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(4, minmax(140px, 1fr))", gap: 12 }}>
              <StatCard label="Total Projects" value={String(projects.length)} />
              <StatCard label="Running Local Services" value={String(runningCount)} />
              <StatCard label="Open Incidents" value={String(openIncidents)} />
              <StatCard label="Connected Agents" value={String(agents.length)} />
            </div>
            <form onSubmit={handleDiscoverLocal} style={{ display: "flex", gap: 8 }}>
              <input
                placeholder="Discover local project path (e.g. C:\Users\madha\SessionVault)"
                value={discoverPath}
                onChange={(e) => setDiscoverPath(e.target.value)}
                style={{ flex: 1, padding: "9px 12px", background: "var(--panel)", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 6 }}
              />
              <button type="submit" style={{ padding: "9px 16px", background: "var(--accent)", color: "#061018", border: 0, borderRadius: 6, fontWeight: 600, cursor: "pointer" }}>
                Discover & Register
              </button>
            </form>
          </>
        )}

        {section === "projects" && (
          <>
            <h2 style={{ margin: 0, fontSize: 18 }}>Projects ({projects.length})</h2>
            <div style={{ display: "grid", gap: 10 }}>
              {projects.map((p) => (
                <div key={p.id} style={{ background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 8, padding: 14, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div>
                    <div style={{ fontWeight: 600 }}>{p.name} <span style={{ color: "var(--muted)", fontSize: 12 }}>({p.slug})</span></div>
                    <div style={{ color: "var(--muted)", fontSize: 12 }}>
                      {p.architecture_kind} · {p.execution_target} · {p.local_path || p.repo_url || "no source"}
                    </div>
                  </div>
                  <button
                    onClick={() => runAiDiagnosis(p.id)}
                    style={{ padding: "6px 12px", background: "var(--panel-2)", color: "var(--accent)", border: "1px solid var(--border)", borderRadius: 6, cursor: "pointer", fontSize: 12 }}
                  >
                    AI Diagnose
                  </button>
                </div>
              ))}
            </div>
          </>
        )}

        {section === "infrastructure" && (
          <>
            <h2 style={{ margin: 0, fontSize: 18 }}>Providers & Local Agents</h2>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: 12 }}>
              {providers.map((prov) => (
                <div key={prov.id} style={{ background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 8, padding: 14 }}>
                  <div style={{ fontWeight: 600 }}>{prov.display_name}</div>
                  <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 4 }}>{prov.sleep_policy_note}</div>
                  <div style={{ fontSize: 12, color: "var(--accent)", marginTop: 6 }}>{prov.cost_tier_note}</div>
                </div>
              ))}
            </div>
          </>
        )}

        {section === "monitoring" && (
          <>
            <h2 style={{ margin: 0, fontSize: 18 }}>Incidents ({incidents.length})</h2>
            {incidents.map((inc) => (
              <div key={inc.id} style={{ background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 8, padding: 12 }}>
                <div style={{ fontWeight: 600 }}>{inc.title} [{inc.status}]</div>
                <div style={{ fontSize: 12, color: "var(--muted)" }}>{inc.detail}</div>
              </div>
            ))}
          </>
        )}

        {section === "deployments" && (
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Deployments</h2>
            <p style={{ color: "var(--muted)", fontSize: 13 }}>
              Select a project to plan, validate, execute, or roll back releases via `/api/v1/projects/&#123;id&#125;/deployments`.
            </p>
          </div>
        )}

        {section === "ai" && (
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>AI Operations</h2>
            <pre style={{ background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 8, padding: 14, fontSize: 12, overflowX: "auto" }}>
              {aiReport ? JSON.stringify(aiReport, null, 2) : "Select 'AI Diagnose' on any project to inspect diagnostics and tiered action proposals."}
            </pre>
          </div>
        )}

        {section === "settings" && (
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Settings</h2>
            <p style={{ color: "var(--muted)", fontSize: 13 }}>
              Control Plane Endpoint: <code>{API_BASE}</code>
            </p>
          </div>
        )}
      </main>
    </div>
  );
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 8, padding: 14 }}>
      <div style={{ fontSize: 12, color: "var(--muted)" }}>{label}</div>
      <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>{value}</div>
    </div>
  );
}
