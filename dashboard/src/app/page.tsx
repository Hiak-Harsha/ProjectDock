"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Bot,
  CheckCircle2,
  Command,
  Cpu,
  FolderGit2,
  KeyRound,
  Play,
  Plus,
  RefreshCw,
  Rocket,
  RotateCcw,
  Search,
  Server,
  Settings,
  ShieldAlert,
  Square,
  Terminal,
  X,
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
  description: string;
  source_type: string;
  architecture_kind: string;
  execution_target: string;
  status: string;
  local_path?: string | null;
  repo_url?: string | null;
  default_branch: string;
}

interface Deployment {
  id: string;
  project_id: string;
  environment_name: string;
  provider: string;
  status: string;
  branch: string;
  release_tag: string;
  endpoint_url?: string | null;
  build_logs: string;
  failure_reason?: string | null;
  triggered_by: string;
  created_at: string;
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
  working_dir: string;
  port?: number | null;
  pid?: number | null;
  status: string;
  restart_policy: string;
  restart_count: number;
}

interface Incident {
  id: string;
  project_id: string;
  severity: string;
  title: string;
  detail: string;
  status: string;
  created_at: string;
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

interface AuditEvent {
  id: string;
  actor_type: string;
  action: string;
  resource_type: string;
  status: string;
  created_at: string;
}

interface AiDiagnosis {
  provider_used: string;
  model: string;
  summary: string;
  root_cause: string;
  recommendations: string[];
  cost_note: string;
  proposed_actions: {
    title: string;
    action_type: string;
    tier: string;
    rationale: string;
    requires_approval: boolean;
  }[];
}

interface HealthCheck {
  id: string;
  project_id: string;
  environment_name: string;
  target_url: string;
  interval_seconds: number;
  failure_threshold: number;
  last_status: string;
  last_http_status?: number | null;
  last_latency_ms?: number | null;
  consecutive_failures: number;
  last_checked_at?: string | null;
}

interface SchedulerStatus {
  enabled: boolean;
  running: boolean;
  poll_seconds: number;
  total_runs: number;
  last_run_at?: string | null;
  last_checks_evaluated?: number;
  last_error?: string | null;
}

interface AiExecuteResult {
  ok: boolean;
  action_type: string;
  tier: string;
  approved: boolean;
  message: string;
  detail: Record<string, unknown>;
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
  const [audits, setAudits] = useState<AuditEvent[]>([]);

  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [planEnv, setPlanEnv] = useState<string>("local");
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [aiReport, setAiReport] = useState<AiDiagnosis | null>(null);
  const [aiActionResult, setAiActionResult] = useState<AiExecuteResult | null>(null);
  const [aiExecuting, setAiExecuting] = useState<string | null>(null);
  const [healthChecks, setHealthChecks] = useState<HealthCheck[]>([]);
  const [schedulerStatus, setSchedulerStatus] = useState<SchedulerStatus | null>(null);
  const [streamLogsModal, setStreamLogsModal] = useState<{ procId: string; title: string; lines: string[]; streaming: boolean } | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);

  const [searchQuery, setSearchQuery] = useState<string>("");
  const [targetFilter, setTargetFilter] = useState<string>("all");
  const [statusBanner, setStatusBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [busy, setBusy] = useState<boolean>(false);

  // Modals & Command Palette
  const [paletteOpen, setPaletteOpen] = useState<boolean>(false);
  const [paletteQuery, setPaletteQuery] = useState<string>("");
  const [discoverModalOpen, setDiscoverModalOpen] = useState<boolean>(false);
  const [discoverMode, setDiscoverMode] = useState<"local" | "github">("local");
  const [discoverInput, setDiscoverInput] = useState<string>("");
  const [discoverName, setDiscoverName] = useState<string>("");
  const [logsModal, setLogsModal] = useState<{ title: string; content: string } | null>(null);
  const [manifestModal, setManifestModal] = useState<{ title: string; data: unknown } | null>(null);

  // Health Check & Token forms
  const [hcUrl, setHcUrl] = useState<string>("http://127.0.0.1:8742/health");
  const [newTokenName, setNewTokenName] = useState<string>("desktop-companion");
  const [createdToken, setCreatedToken] = useState<string>("");
  const [credProvider, setCredProvider] = useState<string>("render");
  const [credSecret, setCredSecret] = useState<string>("");

  useEffect(() => {
    const saved = window.localStorage.getItem("projectdock_token");
    if (saved) setToken(saved);
  }, []);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
        setDiscoverModalOpen(false);
        setLogsModal(null);
        setManifestModal(null);
        stopLogStream();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const apiFetch = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<T> => {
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
    },
    [token]
  );

  const refreshAll = useCallback(async () => {
    if (!token) return;
    setBusy(true);
    try {
      const [p, prov, proc, inc, ag, aud, hcs, sched] = await Promise.all([
        apiFetch<Project[]>("/api/v1/projects"),
        apiFetch<Provider[]>("/api/v1/providers"),
        apiFetch<ManagedProcess[]>("/api/v1/processes"),
        apiFetch<Incident[]>("/api/v1/incidents"),
        apiFetch<Agent[]>("/api/v1/agents"),
        apiFetch<AuditEvent[]>("/api/v1/audit?limit=20"),
        apiFetch<HealthCheck[]>("/api/v1/health-checks"),
        apiFetch<SchedulerStatus>("/api/v1/monitoring/scheduler/status"),
      ]);
      setProjects(p);
      setProviders(prov);
      setProcesses(proc);
      setIncidents(inc);
      setAgents(ag);
      setAudits(aud);
      setHealthChecks(hcs);
      setSchedulerStatus(sched);
      if (!selectedProjectId && p.length > 0) {
        setSelectedProjectId(p[0].id);
      }
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Failed to sync control plane" });
    } finally {
      setBusy(false);
    }
  }, [apiFetch, selectedProjectId, token]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    if (!token || !selectedProjectId) return;
    apiFetch<Deployment[]>(`/api/v1/projects/${selectedProjectId}/deployments`)
      .then(setDeployments)
      .catch(() => setDeployments([]));
  }, [apiFetch, selectedProjectId, token]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setAuthError("");
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) throw new Error("Invalid username or password");
      const data = await res.json();
      window.localStorage.setItem("projectdock_token", data.access_token);
      setToken(data.access_token);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed");
    }
  }

  async function handleDiscoverSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!discoverInput.trim()) return;
    try {
      if (discoverMode === "local") {
        await apiFetch("/api/v1/discover", {
          method: "POST",
          body: JSON.stringify({
            path: discoverInput.trim(),
            register: true,
            name: discoverName.trim() || null,
          }),
        });
      } else {
        await apiFetch("/api/v1/github/register", {
          method: "POST",
          body: JSON.stringify({ repo: discoverInput.trim(), execution_target: "cloud" }),
        });
      }
      setDiscoverModalOpen(false);
      setDiscoverInput("");
      setDiscoverName("");
      setStatusBanner({ kind: "ok", text: "Project registered and manifest generated." });
      await refreshAll();
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Registration failed" });
    }
  }

  async function inspectManifest(project: Project) {
    try {
      const manifest = await apiFetch<unknown>(`/api/v1/projects/${project.id}/manifest`);
      setManifestModal({ title: `${project.name} — Operational Manifest`, data: manifest });
    } catch {
      setManifestModal({ title: `${project.name} — Metadata`, data: project });
    }
  }

  async function planDeployment(projectId: string, envName = "development") {
    try {
      await apiFetch(`/api/v1/projects/${projectId}/deployments/plan`, {
        method: "POST",
        body: JSON.stringify({ environment_name: envName }),
      });
      setSelectedProjectId(projectId);
      const updated = await apiFetch<Deployment[]>(`/api/v1/projects/${projectId}/deployments`);
      setDeployments(updated);
      setSection("deployments");
      setStatusBanner({ kind: "ok", text: `Deployment plan created for ${envName}.` });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Plan failed" });
    }
  }

  async function executeDeployment(projectId: string, depId: string) {
    try {
      const res = await apiFetch<Deployment>(`/api/v1/projects/${projectId}/deployments/${depId}/execute`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      const updated = await apiFetch<Deployment[]>(`/api/v1/projects/${projectId}/deployments`);
      setDeployments(updated);
      setStatusBanner({
        kind: res.status === "healthy" ? "ok" : "err",
        text: res.status === "healthy" ? `Release ${res.release_tag} healthy.` : res.failure_reason || "Deployment failed",
      });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Execution failed" });
    }
  }

  async function rollbackDeployment(projectId: string, depId: string) {
    try {
      const res = await apiFetch<Deployment>(`/api/v1/projects/${projectId}/deployments/${depId}/rollback`, {
        method: "POST",
      });
      const updated = await apiFetch<Deployment[]>(`/api/v1/projects/${projectId}/deployments`);
      setDeployments(updated);
      setStatusBanner({ kind: "ok", text: `Rolled back cleanly as ${res.release_tag}.` });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Rollback failed" });
    }
  }

  async function deployProjectCloud(projectId: string) {
    try {
      const dep = await apiFetch<Deployment>(`/api/v1/projects/${projectId}/deploy-cloud`, {
        method: "POST",
        body: JSON.stringify({ environment_name: "production" }),
      });
      await refreshAll();
      setStatusBanner({
        kind: dep.status === "healthy" ? "ok" : "err",
        text:
          dep.status === "healthy"
            ? `Cloud deploy (${dep.provider}) ${dep.release_tag}: ${dep.endpoint_url || "triggered"}`
            : dep.failure_reason || "Cloud deploy failed",
      });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Cloud deploy failed" });
    }
  }

  async function saveProviderCredentials(e: React.FormEvent) {
    e.preventDefault();
    if (!credSecret.trim()) return;
    const keyName = credProvider === "vercel" ? "VERCEL_TOKEN" : "RENDER_API_KEY";
    try {
      await apiFetch(`/api/v1/providers/${credProvider}/credentials`, {
        method: "PUT",
        body: JSON.stringify({ secrets: { [keyName]: credSecret.trim() } }),
      });
      setCredSecret("");
      await refreshAll();
      setStatusBanner({ kind: "ok", text: `Saved encrypted ${keyName} for ${credProvider}.` });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Failed to save credentials" });
    }
  }

  async function launchProjectLocally(projectId: string) {
    try {
      const proc = await apiFetch<ManagedProcess>(`/api/v1/projects/${projectId}/launch-local`, { method: "POST" });
      await refreshAll();
      setStatusBanner({
        kind: "ok",
        text: `Launched PID ${proc.pid ?? "running"}${proc.port ? ` on http://127.0.0.1:${proc.port}` : ""}.`,
      });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Local launch failed" });
    }
  }

  async function controlProcess(procId: string, action: "start" | "stop" | "supervise") {
    try {
      await apiFetch(`/api/v1/processes/${procId}/${action}`, { method: "POST" });
      await refreshAll();
      setStatusBanner({ kind: "ok", text: `Process ${action} completed.` });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : `Process ${action} failed` });
    }
  }

  async function viewProcessLogs(procId: string) {
    try {
      const data = await apiFetch<{ logs: string }>(`/api/v1/processes/${procId}/logs?tail=120`);
      setLogsModal({ title: `Process ${procId.slice(0, 8)} Logs (Redacted)`, content: data.logs || "(no output yet)" });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Failed to load logs" });
    }
  }

  function stopLogStream() {
    if (streamAbortRef.current) {
      streamAbortRef.current.abort();
      streamAbortRef.current = null;
    }
    setStreamLogsModal(null);
  }

  async function streamProcessLogs(procId: string) {
    stopLogStream();
    const controller = new AbortController();
    streamAbortRef.current = controller;
    setStreamLogsModal({
      procId,
      title: `Live Stream: Process ${procId.slice(0, 8)}`,
      lines: [],
      streaming: true,
    });

    try {
      const res = await fetch(`${API_BASE}/api/v1/processes/${procId}/logs/stream?tail=50`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        throw new Error(`Stream failed (${res.status})`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop() || "";
        const newLines: string[] = [];
        for (const evt of events) {
          for (const raw of evt.split("\n")) {
            if (raw.startsWith("data:")) {
              try {
                const parsed = JSON.parse(raw.slice(5).trim()) as { line?: string };
                if (parsed.line) newLines.push(parsed.line);
              } catch {
                // ignore keepalive/non-json lines
              }
            }
          }
        }
        if (newLines.length > 0) {
          setStreamLogsModal((prev) =>
            prev ? { ...prev, lines: [...prev.lines, ...newLines].slice(-300) } : prev
          );
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Live stream ended" });
      }
    } finally {
      setStreamLogsModal((prev) => (prev ? { ...prev, streaming: false } : prev));
    }
  }

  async function runAiDiagnosis(projectId: string) {
    try {
      setAiActionResult(null);
      const report = await apiFetch<AiDiagnosis>(`/api/v1/ai/diagnose/${projectId}`, {
        method: "POST",
        body: JSON.stringify({ use_ollama: true }),
      });
      setAiReport(report);
      setSection("ai");
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "AI diagnosis failed" });
    }
  }

  async function executeAiAction(
    projectId: string,
    act: AiDiagnosis["proposed_actions"][number]
  ) {
    if (act.requires_approval) {
      const confirmed = window.confirm(`Approve and execute destructive remediation: "${act.title}"?`);
      if (!confirmed) return;
    }
    setAiExecuting(act.action_type);
    try {
      const res = await apiFetch<AiExecuteResult>(`/api/v1/ai/execute/${projectId}`, {
        method: "POST",
        body: JSON.stringify({
          action_type: act.action_type,
          tier: act.tier,
          title: act.title,
          approved: act.requires_approval,
        }),
      });
      setAiActionResult(res);
      await refreshAll();
      setStatusBanner({ kind: "ok", text: res.message });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "AI remediation failed" });
    } finally {
      setAiExecuting(null);
    }
  }

  async function runDueHealthChecks() {
    try {
      const evaluated = await apiFetch<HealthCheck[]>("/api/v1/monitoring/health-checks/run-due", { method: "POST" });
      await refreshAll();
      setStatusBanner({ kind: "ok", text: `Evaluated ${evaluated.length} due health check(s).` });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Failed to run due checks" });
    }
  }

  async function createAndRunHealthCheck(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedProjectId || !hcUrl.trim()) return;
    try {
      const hc = await apiFetch<{ id: string }>("/api/v1/health-checks", {
        method: "POST",
        body: JSON.stringify({ project_id: selectedProjectId, target_url: hcUrl.trim(), failure_threshold: 2 }),
      });
      await apiFetch(`/api/v1/health-checks/${hc.id}/run`, { method: "POST" });
      await refreshAll();
      setStatusBanner({ kind: "ok", text: `Health check executed for ${hcUrl.trim()}.` });
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Health check failed" });
    }
  }

  async function createApiToken(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await apiFetch<{ token: string }>("/api/v1/auth/tokens", {
        method: "POST",
        body: JSON.stringify({ name: newTokenName.trim() || "cli-token", scopes: "read,write" }),
      });
      setCreatedToken(res.token);
    } catch (err) {
      setStatusBanner({ kind: "err", text: err instanceof Error ? err.message : "Token creation failed" });
    }
  }

  const filteredProjects = useMemo(() => {
    return projects.filter((p) => {
      const matchesTarget = targetFilter === "all" || p.execution_target === targetFilter;
      const needle = searchQuery.trim().toLowerCase();
      const matchesSearch =
        !needle ||
        p.name.toLowerCase().includes(needle) ||
        p.slug.toLowerCase().includes(needle) ||
        p.architecture_kind.toLowerCase().includes(needle);
      return matchesTarget && matchesSearch;
    });
  }, [projects, searchQuery, targetFilter]);

  if (!token) {
    return (
      <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
        <form
          onSubmit={handleLogin}
          style={{
            width: "100%",
            maxWidth: 400,
            background: "var(--surface)",
            border: "1px solid var(--border)",
            borderRadius: "var(--radius)",
            padding: 28,
            display: "grid",
            gap: 14,
          }}
        >
          <div style={{ borderBottom: "1px solid var(--border)", paddingBottom: 12 }}>
            <div className="font-mono" style={{ fontSize: 11, color: "var(--accent)", letterSpacing: "0.08em", textTransform: "uppercase" }}>
              Infrastructure Control Plane
            </div>
            <h1 className="font-display" style={{ margin: "4px 0 0", fontSize: 30, fontWeight: 400 }}>
              ProjectDock
            </h1>
          </div>
          <label style={{ display: "grid", gap: 6, fontSize: 12, color: "var(--muted)" }}>
            Operator Username
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="madhav"
              style={{ padding: "9px 11px", background: "var(--bg)", color: "var(--ink)", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}
            />
          </label>
          <label style={{ display: "grid", gap: 6, fontSize: 12, color: "var(--muted)" }}>
            Password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••••••"
              style={{ padding: "9px 11px", background: "var(--bg)", color: "var(--ink)", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}
            />
          </label>
          {authError && (
            <div style={{ padding: "8px 10px", background: "var(--err-soft)", color: "var(--err)", border: "1px solid #fecaca", borderRadius: "var(--radius)", fontSize: 12 }}>
              {authError}
            </div>
          )}
          <button
            type="submit"
            style={{ padding: "10px 14px", background: "var(--ink)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontWeight: 600, cursor: "pointer" }}
          >
            Sign In to Control Plane
          </button>
        </form>
      </main>
    );
  }

  const navItems: { id: Section; num: string; label: string; icon: React.ReactNode }[] = [
    { id: "overview", num: "01", label: "Overview", icon: <Activity size={15} /> },
    { id: "projects", num: "02", label: "Projects", icon: <FolderGit2 size={15} /> },
    { id: "deployments", num: "03", label: "Deployments", icon: <Rocket size={15} /> },
    { id: "infrastructure", num: "04", label: "Infrastructure", icon: <Server size={15} /> },
    { id: "monitoring", num: "05", label: "Monitoring", icon: <ShieldAlert size={15} /> },
    { id: "ai", num: "06", label: "AI Operations", icon: <Bot size={15} /> },
    { id: "settings", num: "07", label: "Settings", icon: <Settings size={15} /> },
  ];

  const runningCount = processes.filter((p) => p.status === "running").length;
  const crashedCount = processes.filter((p) => p.status === "crashed").length;
  const openIncidents = incidents.filter((i) => i.status === "open").length;

  return (
    <div style={{ minHeight: "100vh", display: "grid", gridTemplateColumns: "236px 1fr" }}>
      {/* Architectural Left Rail */}
      <aside style={{ background: "var(--surface)", borderRight: "1px solid var(--border)", padding: "18px 14px", display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ padding: "4px 8px 16px", borderBottom: "1px solid var(--border)", marginBottom: 8 }}>
          <div className="font-mono" style={{ fontSize: 10, color: "var(--accent)", letterSpacing: "0.08em", textTransform: "uppercase" }}>
            Control Plane v0.1
          </div>
          <div className="font-display" style={{ fontSize: 24, lineHeight: 1.1 }}>ProjectDock</div>
        </div>

        {navItems.map((item) => {
          const active = section === item.id;
          return (
            <button
              key={item.id}
              onClick={() => setSection(item.id)}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                padding: "9px 10px",
                borderRadius: "var(--radius)",
                border: active ? "1px solid var(--border)" : "1px solid transparent",
                background: active ? "var(--bg)" : "transparent",
                color: active ? "var(--ink)" : "var(--muted)",
                fontWeight: active ? 600 : 500,
                fontSize: 13,
                cursor: "pointer",
                textAlign: "left",
              }}
            >
              <span className="font-mono" style={{ fontSize: 11, color: active ? "var(--accent)" : "var(--muted)" }}>{item.num}</span>
              {item.icon}
              <span>{item.label}</span>
            </button>
          );
        })}

        <div style={{ marginTop: "auto", paddingTop: 12, borderTop: "1px solid var(--border)", display: "grid", gap: 8 }}>
          <button
            onClick={() => setPaletteOpen(true)}
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "7px 10px",
              background: "var(--bg)",
              border: "1px solid var(--border)",
              borderRadius: "var(--radius)",
              fontSize: 12,
              color: "var(--muted)",
              cursor: "pointer",
            }}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <Command size={13} /> Command
            </span>
            <kbd className="font-mono" style={{ fontSize: 10, padding: "1px 5px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 2 }}>
              Ctrl+K
            </kbd>
          </button>
          <button
            onClick={() => {
              window.localStorage.removeItem("projectdock_token");
              setToken("");
            }}
            style={{ padding: "7px 10px", background: "transparent", color: "var(--muted)", border: "1px solid var(--border)", borderRadius: "var(--radius)", cursor: "pointer", fontSize: 12 }}
          >
            Sign Out
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div style={{ display: "grid", gridTemplateRows: "56px 1fr" }}>
        {/* Top Utility Bar */}
        <header style={{ background: "var(--surface)", borderBottom: "1px solid var(--border)", padding: "0 24px", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <span className="font-mono" style={{ fontSize: 12, color: "var(--muted)", textTransform: "uppercase" }}>
              {section}
            </span>
            {agents.length > 0 && (
              <span className="font-mono" style={{ fontSize: 11, padding: "2px 8px", background: "var(--ok-soft)", color: "var(--ok)", border: "1px solid #bbf7d0", borderRadius: 2 }}>
                AGENT ONLINE · {agents[0].hostname}
              </span>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              onClick={() => setDiscoverModalOpen(true)}
              style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "7px 12px", background: "var(--accent)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontSize: 12, fontWeight: 600, cursor: "pointer" }}
            >
              <Plus size={14} /> Register Project
            </button>
            <button
              onClick={() => void refreshAll()}
              disabled={busy}
              style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "7px 10px", background: "var(--surface)", color: "var(--ink)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 12, cursor: "pointer" }}
            >
              <RefreshCw size={13} /> {busy ? "Syncing..." : "Sync"}
            </button>
          </div>
        </header>

        <main style={{ padding: 24, display: "grid", gap: 20, alignContent: "start", maxWidth: 1280 }}>
          {statusBanner && (
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "10px 14px",
                background: statusBanner.kind === "ok" ? "var(--ok-soft)" : "var(--err-soft)",
                color: statusBanner.kind === "ok" ? "var(--ok)" : "var(--err)",
                border: `1px solid ${statusBanner.kind === "ok" ? "#bbf7d0" : "#fecaca"}`,
                borderRadius: "var(--radius)",
                fontSize: 13,
              }}
            >
              <span>{statusBanner.text}</span>
              <button onClick={() => setStatusBanner(null)} style={{ background: "none", border: 0, cursor: "pointer", color: "inherit" }}>
                <X size={14} />
              </button>
            </div>
          )}

          {section === "overview" && (
            <>
              <div>
                <h1 className="font-display" style={{ margin: 0, fontSize: 32, fontWeight: 400 }}>System Overview</h1>
                <p style={{ margin: "4px 0 0", color: "var(--muted)", fontSize: 13 }}>
                  Unified operational state across local Windows services and cloud-hosted deployments.
                </p>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(4, minmax(150px, 1fr))", gap: 1, background: "var(--border)", border: "1px solid var(--border)" }}>
                <MetricCell label="Registered Projects" value={String(projects.length)} sub="Local & GitHub" />
                <MetricCell label="Running Processes" value={String(runningCount)} sub={`${crashedCount} crashed`} tone={crashedCount > 0 ? "warn" : "ok"} />
                <MetricCell label="Open Incidents" value={String(openIncidents)} sub={`${incidents.length} total`} tone={openIncidents > 0 ? "err" : "ok"} />
                <MetricCell label="Connected Agents" value={String(agents.length)} sub={agents[0] ? `CPU ${agents[0].cpu_percent}%` : "No agent"} />
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "1.3fr 1fr", gap: 16 }}>
                <section style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 16 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                    <h2 style={{ margin: 0, fontSize: 14, fontWeight: 600 }}>Projects by Execution Model</h2>
                    <button onClick={() => setSection("projects")} style={{ background: "none", border: 0, color: "var(--accent)", fontSize: 12, cursor: "pointer" }}>
                      View all →
                    </button>
                  </div>
                  {projects.length === 0 ? (
                    <EmptyState text="No projects registered yet. Click 'Register Project' to scan a local folder or GitHub repository." />
                  ) : (
                    <div style={{ display: "grid", gap: 8 }}>
                      {projects.slice(0, 5).map((p) => (
                        <div key={p.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 10px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}>
                          <div>
                            <div style={{ fontWeight: 600, fontSize: 13 }}>{p.name}</div>
                            <div className="font-mono" style={{ fontSize: 11, color: "var(--muted)" }}>{p.architecture_kind}</div>
                          </div>
                          <Badge text={p.execution_target} tone={p.execution_target === "cloud" ? "accent" : "neutral"} />
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                <section style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 16 }}>
                  <h2 style={{ margin: "0 0 12px", fontSize: 14, fontWeight: 600 }}>Recent Audit Activity</h2>
                  {audits.length === 0 ? (
                    <EmptyState text="No audit events recorded yet." />
                  ) : (
                    <div style={{ display: "grid", gap: 6 }}>
                      {audits.slice(0, 6).map((a) => (
                        <div key={a.id} style={{ display: "flex", justifyContent: "space-between", fontSize: 12, paddingBottom: 6, borderBottom: "1px solid var(--border)" }}>
                          <span className="font-mono">{a.action}</span>
                          <span style={{ color: a.status === "success" ? "var(--ok)" : "var(--err)" }}>{a.status}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              </div>
            </>
          )}

          {section === "projects" && (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "end", gap: 12 }}>
                <div>
                  <h1 className="font-display" style={{ margin: 0, fontSize: 30, fontWeight: 400 }}>Project Registry</h1>
                  <p style={{ margin: "4px 0 0", color: "var(--muted)", fontSize: 13 }}>
                    {projects.length} registered applications with portable operational manifests.
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <div style={{ position: "relative" }}>
                    <Search size={14} style={{ position: "absolute", left: 10, top: 10, color: "var(--muted)" }} />
                    <input
                      placeholder="Filter projects..."
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      style={{ padding: "8px 10px 8px 30px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                    />
                  </div>
                  <select
                    value={targetFilter}
                    onChange={(e) => setTargetFilter(e.target.value)}
                    style={{ padding: "8px 10px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                  >
                    <option value="all">All Targets</option>
                    <option value="local">Local</option>
                    <option value="cloud">Cloud</option>
                    <option value="hybrid">Hybrid</option>
                  </select>
                </div>
              </div>

              <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}>
                {filteredProjects.length === 0 ? (
                  <div style={{ padding: 24 }}>
                    <EmptyState text="No matching projects found." />
                  </div>
                ) : (
                  filteredProjects.map((p, idx) => {
                    const proc = processes.find((pr) => pr.project_id === p.id);
                    const isRunning = proc?.status === "running";
                    return (
                    <div
                      key={p.id}
                      style={{
                        padding: "14px 16px",
                        borderTop: idx === 0 ? 0 : "1px solid var(--border)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 12,
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <span style={{ fontWeight: 600, fontSize: 14 }}>{p.name}</span>
                          <Badge text={p.execution_target} tone={p.execution_target === "cloud" ? "accent" : "neutral"} />
                          {isRunning && <Badge text={`running${proc?.port ? ` :${proc.port}` : ""}`} tone="ok" />}
                          <span className="font-mono" style={{ fontSize: 11, color: "var(--muted)" }}>{p.architecture_kind}</span>
                        </div>
                        <div className="font-mono" style={{ fontSize: 11, color: "var(--muted)", marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {p.local_path || p.repo_url || p.slug}
                        </div>
                      </div>
                      <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                        {isRunning && proc?.port && (
                          <a
                            href={`http://127.0.0.1:${proc.port}`}
                            target="_blank"
                            rel="noreferrer"
                            style={{ display: "inline-flex", alignItems: "center", gap: 5, padding: "5px 10px", background: "var(--ok-soft)", color: "var(--ok)", border: "1px solid #bbf7d0", borderRadius: "var(--radius)", fontSize: 12, textDecoration: "none", fontWeight: 600 }}
                          >
                            Open :{proc.port}
                          </a>
                        )}
                        {p.local_path && (
                          isRunning && proc ? (
                            <ActionBtn label="Stop" icon={<Square size={12} />} onClick={() => void controlProcess(proc.id, "stop")} />
                          ) : (
                            <ActionBtn label="Launch Local" icon={<Play size={12} />} onClick={() => void launchProjectLocally(p.id)} />
                          )
                        )}
                        {p.repo_url && (
                          <ActionBtn label="Deploy Cloud" icon={<Rocket size={12} />} onClick={() => void deployProjectCloud(p.id)} />
                        )}
                        <ActionBtn label="Manifest" onClick={() => void inspectManifest(p)} />
                        <ActionBtn label="Plan Deploy" onClick={() => void planDeployment(p.id)} />
                        <ActionBtn label="AI Diagnose" onClick={() => void runAiDiagnosis(p.id)} />
                      </div>
                    </div>
                    );
                  })
                )}
              </div>
            </>
          )}

          {section === "deployments" && (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h1 className="font-display" style={{ margin: 0, fontSize: 30, fontWeight: 400 }}>Deployments & Releases</h1>
                <div style={{ display: "flex", gap: 8 }}>
                  <select
                    value={selectedProjectId}
                    onChange={(e) => setSelectedProjectId(e.target.value)}
                    style={{ padding: "8px 10px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                  <select
                    value={planEnv}
                    onChange={(e) => setPlanEnv(e.target.value)}
                    style={{ padding: "8px 10px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                  >
                    <option value="local">local</option>
                    <option value="development">development</option>
                    <option value="staging">staging</option>
                    <option value="production">production</option>
                  </select>
                  {selectedProjectId && (
                    <button
                      onClick={() => void planDeployment(selectedProjectId, planEnv)}
                      style={{ padding: "8px 12px", background: "var(--ink)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontSize: 12, fontWeight: 600, cursor: "pointer" }}
                    >
                      + Plan Release
                    </button>
                  )}
                </div>
              </div>

              <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}>
                {deployments.length === 0 ? (
                  <div style={{ padding: 24 }}>
                    <EmptyState text="No deployments planned for this project yet." />
                  </div>
                ) : (
                  deployments.map((d, idx) => (
                    <div key={d.id} style={{ padding: "14px 16px", borderTop: idx === 0 ? 0 : "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                      <div>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <span className="font-mono" style={{ fontWeight: 700, fontSize: 13 }}>{d.release_tag}</span>
                          <Badge text={d.status} tone={d.status === "healthy" ? "ok" : d.status === "failed" ? "err" : "warn"} />
                          <span className="font-mono" style={{ fontSize: 11, color: "var(--muted)" }}>
                            {d.environment_name} · {d.provider} · {d.branch}
                          </span>
                        </div>
                        {d.failure_reason && <div style={{ color: "var(--err)", fontSize: 12, marginTop: 4 }}>{d.failure_reason}</div>}
                      </div>
                      <div style={{ display: "flex", gap: 6 }}>
                        {d.status === "planned" && (
                          <ActionBtn label="Execute" onClick={() => void executeDeployment(d.project_id, d.id)} />
                        )}
                        {d.build_logs && (
                          <ActionBtn label="Logs" onClick={() => setLogsModal({ title: `${d.release_tag} Build Logs`, content: d.build_logs })} />
                        )}
                        {d.status === "healthy" && (
                          <ActionBtn label="Rollback to Here" icon={<RotateCcw size={12} />} onClick={() => void rollbackDeployment(d.project_id, d.id)} />
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </>
          )}

          {section === "infrastructure" && (
            <>
              <h1 className="font-display" style={{ margin: 0, fontSize: 30, fontWeight: 400 }}>Infrastructure & Local Agents</h1>

              <section style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 16 }}>
                <h2 style={{ margin: "0 0 12px", fontSize: 14, fontWeight: 600 }}>Windows Local Processes ({processes.length})</h2>
                {processes.length === 0 ? (
                  <EmptyState text="No local background processes registered yet." />
                ) : (
                  <div style={{ display: "grid", gap: 8 }}>
                    {processes.map((proc) => (
                      <div key={proc.id} style={{ padding: "10px 12px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                        <div>
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                            <Terminal size={14} />
                            <span className="font-mono" style={{ fontSize: 12, fontWeight: 600 }}>{proc.command}</span>
                            <Badge text={proc.status} tone={proc.status === "running" ? "ok" : proc.status === "crashed" ? "err" : "neutral"} />
                          </div>
                          <div className="font-mono" style={{ fontSize: 11, color: "var(--muted)", marginTop: 3 }}>
                            PID: {proc.pid ?? "—"} · Restarts: {proc.restart_count} · Policy: {proc.restart_policy}
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: 6 }}>
                          {proc.status !== "running" ? (
                            <ActionBtn label="Start" icon={<Play size={12} />} onClick={() => void controlProcess(proc.id, "start")} />
                          ) : (
                            <ActionBtn label="Stop" icon={<Square size={12} />} onClick={() => void controlProcess(proc.id, "stop")} />
                          )}
                          <ActionBtn label="Logs" onClick={() => void viewProcessLogs(proc.id)} />
                          <ActionBtn label="Live Stream" icon={<Activity size={12} />} onClick={() => void streamProcessLogs(proc.id)} />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section>
                <h2 style={{ margin: "0 0 10px", fontSize: 14, fontWeight: 600 }}>Hosting & Execution Providers</h2>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: 12 }}>
                  {providers.map((prov) => (
                    <div key={prov.id} style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 14 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <span style={{ fontWeight: 600, fontSize: 13 }}>{prov.display_name}</span>
                        <Badge text={prov.credentials_configured ? "Ready" : "Needs Creds"} tone={prov.credentials_configured ? "ok" : "warn"} />
                      </div>
                      <p style={{ margin: "6px 0", fontSize: 12, color: "var(--muted)", lineHeight: 1.4 }}>{prov.sleep_policy_note}</p>
                      <div className="font-mono" style={{ fontSize: 11, color: "var(--ink)" }}>{prov.cost_tier_note}</div>
                    </div>
                  ))}
                </div>
              </section>
            </>
          )}

          {section === "monitoring" && (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                <h1 className="font-display" style={{ margin: 0, fontSize: 30, fontWeight: 400 }}>Monitoring & Incidents</h1>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {schedulerStatus && (
                    <Badge
                      text={
                        schedulerStatus.running
                          ? `Scheduler: active (${schedulerStatus.poll_seconds}s · ${schedulerStatus.total_runs} runs)`
                          : "Scheduler: idle"
                      }
                      tone={schedulerStatus.running ? "ok" : "neutral"}
                    />
                  )}
                  <button
                    onClick={() => void runDueHealthChecks()}
                    style={{ padding: "8px 12px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 12, fontWeight: 600, cursor: "pointer" }}
                  >
                    Run Due Checks
                  </button>
                </div>
              </div>

              <form onSubmit={createAndRunHealthCheck} style={{ display: "flex", gap: 8, background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 12 }}>
                <select
                  value={selectedProjectId}
                  onChange={(e) => setSelectedProjectId(e.target.value)}
                  style={{ padding: "8px 10px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                >
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
                <input
                  value={hcUrl}
                  onChange={(e) => setHcUrl(e.target.value)}
                  placeholder="https://example.com/health"
                  style={{ flex: 1, padding: "8px 10px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                />
                <button type="submit" style={{ padding: "8px 14px", background: "var(--ink)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontSize: 12, fontWeight: 600, cursor: "pointer" }}>
                  Run HTTP Check
                </button>
              </form>

              {healthChecks.length > 0 && (
                <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}>
                  <div style={{ padding: "10px 16px", borderBottom: "1px solid var(--border)", fontSize: 12, fontWeight: 600, color: "var(--muted)" }}>
                    Registered Health Checks ({healthChecks.length})
                  </div>
                  {healthChecks.map((hc, idx) => (
                    <div key={hc.id} style={{ padding: "10px 16px", borderTop: idx === 0 ? 0 : "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <div>
                        <div className="font-mono" style={{ fontSize: 12 }}>{hc.target_url}</div>
                        <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
                          every {hc.interval_seconds}s · latency {hc.last_latency_ms ?? "—"} ms · failures {hc.consecutive_failures}/{hc.failure_threshold}
                        </div>
                      </div>
                      <Badge text={hc.last_status} tone={hc.last_status === "healthy" ? "ok" : hc.last_status === "unhealthy" ? "err" : "neutral"} />
                    </div>
                  ))}
                </div>
              )}

              <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)" }}>
                {incidents.length === 0 ? (
                  <div style={{ padding: 24 }}>
                    <EmptyState text="No incidents recorded. All monitored endpoints are healthy." />
                  </div>
                ) : (
                  incidents.map((inc, idx) => (
                    <div key={inc.id} style={{ padding: "12px 16px", borderTop: idx === 0 ? 0 : "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <div>
                        <div style={{ fontWeight: 600, fontSize: 13 }}>{inc.title}</div>
                        <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>{inc.detail}</div>
                      </div>
                      <Badge text={inc.status} tone={inc.status === "open" ? "err" : "ok"} />
                    </div>
                  ))
                )}
              </div>
            </>
          )}

          {section === "ai" && (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h1 className="font-display" style={{ margin: 0, fontSize: 30, fontWeight: 400 }}>AI Operations</h1>
                <div style={{ display: "flex", gap: 8 }}>
                  <select
                    value={selectedProjectId}
                    onChange={(e) => setSelectedProjectId(e.target.value)}
                    style={{ padding: "8px 10px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                  {selectedProjectId && (
                    <button
                      onClick={() => void runAiDiagnosis(selectedProjectId)}
                      style={{ padding: "8px 14px", background: "var(--accent)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontSize: 12, fontWeight: 600, cursor: "pointer" }}
                    >
                      Run Diagnosis
                    </button>
                  )}
                </div>
              </div>

              {!aiReport ? (
                <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 24 }}>
                  <EmptyState text="Select a project and click 'Run Diagnosis' to analyze logs, root causes, and tiered remediation proposals." />
                </div>
              ) : (
                <div style={{ display: "grid", gap: 14 }}>
                  <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 16 }}>
                    <div className="font-mono" style={{ fontSize: 11, color: "var(--accent)" }}>
                      PROVIDER: {aiReport.provider_used} ({aiReport.model})
                    </div>
                    <h2 style={{ margin: "6px 0", fontSize: 16 }}>{aiReport.summary}</h2>
                    <p style={{ margin: "6px 0", fontSize: 13 }}><strong>Root Cause:</strong> {aiReport.root_cause}</p>
                    <p style={{ margin: "6px 0", fontSize: 12, color: "var(--muted)" }}><strong>Cost Note:</strong> {aiReport.cost_note}</p>
                  </div>

                  <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 16 }}>
                    <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Tiered Action Proposals</h3>
                    <div style={{ display: "grid", gap: 8 }}>
                      {aiReport.proposed_actions.map((act, i) => (
                        <div key={i} style={{ padding: "10px 12px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                          <div>
                            <div style={{ fontWeight: 600, fontSize: 13 }}>{act.title}</div>
                            <div style={{ fontSize: 12, color: "var(--muted)" }}>{act.rationale}</div>
                          </div>
                          <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                            <Badge text={act.tier} tone={act.requires_approval ? "warn" : "ok"} />
                            <button
                              disabled={!selectedProjectId || aiExecuting === act.action_type}
                              onClick={() => selectedProjectId && void executeAiAction(selectedProjectId, act)}
                              style={{
                                padding: "6px 10px",
                                background: act.requires_approval ? "var(--accent)" : "var(--ink)",
                                color: "#fff",
                                border: 0,
                                borderRadius: "var(--radius)",
                                fontSize: 11,
                                fontWeight: 600,
                                cursor: "pointer",
                              }}
                            >
                              {aiExecuting === act.action_type
                                ? "Running..."
                                : act.requires_approval
                                  ? "Approve & Execute"
                                  : "Execute"}
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {aiActionResult && (
                    <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 14 }}>
                      <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 4 }}>
                        Remediation Result: {aiActionResult.message}
                      </div>
                      <pre className="font-mono" style={{ margin: 0, fontSize: 11, color: "var(--muted)", whiteSpace: "pre-wrap" }}>
                        {JSON.stringify(aiActionResult.detail, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>
              )}
            </>
          )}

          {section === "settings" && (
            <>
              <h1 className="font-display" style={{ margin: 0, fontSize: 30, fontWeight: 400 }}>Settings & API Tokens</h1>
              <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 16, display: "grid", gap: 12 }}>
                <div className="font-mono" style={{ fontSize: 12 }}>Control Plane API: {API_BASE}</div>
                <form onSubmit={createApiToken} style={{ display: "flex", gap: 8 }}>
                  <input
                    value={newTokenName}
                    onChange={(e) => setNewTokenName(e.target.value)}
                    placeholder="Token name (e.g. desktop-companion)"
                    style={{ flex: 1, padding: "8px 10px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                  />
                  <button type="submit" style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "8px 14px", background: "var(--ink)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontSize: 12, fontWeight: 600, cursor: "pointer" }}>
                    <KeyRound size={13} /> Generate API Token
                  </button>
                </form>
                {createdToken && (
                  <div className="font-mono" style={{ padding: 10, background: "var(--ok-soft)", border: "1px solid #bbf7d0", borderRadius: "var(--radius)", fontSize: 12, wordBreak: "break-all" }}>
                    Copy now (shown once): {createdToken}
                  </div>
                )}
              </div>

              <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", padding: 16, display: "grid", gap: 12 }}>
                <h2 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>Cloud Provider Credentials (Encrypted Vault)</h2>
                <p style={{ margin: 0, fontSize: 12, color: "var(--muted)" }}>
                  Save your Render or Vercel API token once to enable 1-click cloud deployments from Projects.
                </p>
                <form onSubmit={saveProviderCredentials} style={{ display: "flex", gap: 8 }}>
                  <select
                    value={credProvider}
                    onChange={(e) => setCredProvider(e.target.value)}
                    style={{ padding: "8px 10px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                  >
                    <option value="render">Render (RENDER_API_KEY)</option>
                    <option value="vercel">Vercel (VERCEL_TOKEN)</option>
                  </select>
                  <input
                    type="password"
                    value={credSecret}
                    onChange={(e) => setCredSecret(e.target.value)}
                    placeholder="Paste provider API token..."
                    style={{ flex: 1, padding: "8px 10px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
                  />
                  <button type="submit" style={{ padding: "8px 14px", background: "var(--accent)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontSize: 12, fontWeight: 600, cursor: "pointer" }}>
                    Save Encrypted
                  </button>
                </form>
              </div>
            </>
          )}
        </main>
      </div>

      {/* Modal: Discover / Register Project */}
      {discoverModalOpen && (
        <Modal title="Register Project" onClose={() => setDiscoverModalOpen(false)}>
          <form onSubmit={handleDiscoverSubmit} style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                onClick={() => setDiscoverMode("local")}
                style={{ flex: 1, padding: "8px", border: "1px solid var(--border)", borderRadius: "var(--radius)", background: discoverMode === "local" ? "var(--ink)" : "var(--bg)", color: discoverMode === "local" ? "#fff" : "var(--ink)", cursor: "pointer", fontSize: 12 }}
              >
                Local Directory
              </button>
              <button
                type="button"
                onClick={() => setDiscoverMode("github")}
                style={{ flex: 1, padding: "8px", border: "1px solid var(--border)", borderRadius: "var(--radius)", background: discoverMode === "github" ? "var(--ink)" : "var(--bg)", color: discoverMode === "github" ? "#fff" : "var(--ink)", cursor: "pointer", fontSize: 12 }}
              >
                GitHub Repository
              </button>
            </div>
            <input
              value={discoverInput}
              onChange={(e) => setDiscoverInput(e.target.value)}
              placeholder={discoverMode === "local" ? "C:\\Users\\madha\\SessionVault" : "https://github.com/Hiak-Harsha/oss-maintainer-os"}
              style={{ padding: "9px 11px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
            />
            {discoverMode === "local" && (
              <input
                value={discoverName}
                onChange={(e) => setDiscoverName(e.target.value)}
                placeholder="Optional display name override"
                style={{ padding: "9px 11px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
              />
            )}
            <button type="submit" style={{ padding: "9px 14px", background: "var(--accent)", color: "#fff", border: 0, borderRadius: "var(--radius)", fontWeight: 600, cursor: "pointer" }}>
              Discover & Register
            </button>
          </form>
        </Modal>
      )}

      {/* Modal: Logs / Manifest */}
      {logsModal && (
        <Modal title={logsModal.title} onClose={() => setLogsModal(null)} wide>
          <pre className="font-mono" style={{ margin: 0, maxHeight: "60vh", overflow: "auto", padding: 12, background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 12 }}>
            {logsModal.content}
          </pre>
        </Modal>
      )}

      {streamLogsModal && (
        <Modal title={streamLogsModal.title} onClose={stopLogStream} wide>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <Badge text={streamLogsModal.streaming ? "SSE Streaming Live" : "Stream Ended"} tone={streamLogsModal.streaming ? "ok" : "neutral"} />
            <button
              onClick={stopLogStream}
              style={{ padding: "4px 10px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 11, cursor: "pointer" }}
            >
              Close Stream
            </button>
          </div>
          <pre className="font-mono" style={{ margin: 0, maxHeight: "60vh", overflow: "auto", padding: 12, background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 12 }}>
            {streamLogsModal.lines.length > 0 ? streamLogsModal.lines.join("\n") : "(waiting for log output...)"}
          </pre>
        </Modal>
      )}

      {manifestModal && (
        <Modal title={manifestModal.title} onClose={() => setManifestModal(null)} wide>
          <pre className="font-mono" style={{ margin: 0, maxHeight: "60vh", overflow: "auto", padding: 12, background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 12 }}>
            {JSON.stringify(manifestModal.data, null, 2)}
          </pre>
        </Modal>
      )}

      {/* Ctrl+K Command Palette */}
      {paletteOpen && (
        <Modal title="Command Palette (Ctrl+K)" onClose={() => setPaletteOpen(false)}>
          <div style={{ display: "grid", gap: 8 }}>
            <input
              autoFocus
              value={paletteQuery}
              onChange={(e) => setPaletteQuery(e.target.value)}
              placeholder="Jump to section or action..."
              style={{ padding: "9px 11px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 13 }}
            />
            {[
              { label: "Register New Project (Local or GitHub)", run: () => { setPaletteOpen(false); setDiscoverModalOpen(true); } },
              { label: "Sync Control Plane State", run: () => { setPaletteOpen(false); void refreshAll(); } },
              ...navItems.map((n) => ({ label: `Go to ${n.label}`, run: () => { setSection(n.id); setPaletteOpen(false); } })),
            ]
              .filter((cmd) => cmd.label.toLowerCase().includes(paletteQuery.trim().toLowerCase()))
              .map((cmd, idx) => (
                <button
                  key={idx}
                  onClick={cmd.run}
                  style={{ textAlign: "left", padding: "8px 10px", background: "var(--bg)", border: "1px solid var(--border)", borderRadius: "var(--radius)", cursor: "pointer", fontSize: 13 }}
                >
                  {cmd.label}
                </button>
              ))}
          </div>
        </Modal>
      )}
    </div>
  );
}

function MetricCell({ label, value, sub, tone = "neutral" }: { label: string; value: string; sub: string; tone?: "neutral" | "ok" | "warn" | "err" }) {
  const color = tone === "ok" ? "var(--ok)" : tone === "warn" ? "var(--warn)" : tone === "err" ? "var(--err)" : "var(--ink)";
  return (
    <div style={{ background: "var(--surface)", padding: 16 }}>
      <div className="font-mono" style={{ fontSize: 11, color: "var(--muted)", textTransform: "uppercase" }}>{label}</div>
      <div className="font-mono" style={{ fontSize: 28, fontWeight: 700, color, marginTop: 4 }}>{value}</div>
      <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>{sub}</div>
    </div>
  );
}

function Badge({ text, tone }: { text: string; tone: "ok" | "warn" | "err" | "accent" | "neutral" }) {
  const styles: Record<string, { bg: string; fg: string; bd: string }> = {
    ok: { bg: "var(--ok-soft)", fg: "var(--ok)", bd: "#bbf7d0" },
    warn: { bg: "var(--warn-soft)", fg: "var(--warn)", bd: "#fde68a" },
    err: { bg: "var(--err-soft)", fg: "var(--err)", bd: "#fecaca" },
    accent: { bg: "var(--accent-soft)", fg: "var(--accent)", bd: "#fed7aa" },
    neutral: { bg: "var(--surface-muted)", fg: "var(--muted)", bd: "var(--border)" },
  };
  const s = styles[tone];
  return (
    <span className="font-mono" style={{ fontSize: 11, padding: "2px 7px", background: s.bg, color: s.fg, border: `1px solid ${s.bd}`, borderRadius: 2 }}>
      {text}
    </span>
  );
}

function ActionBtn({ label, onClick, icon }: { label: string; onClick: () => void; icon?: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      style={{ display: "inline-flex", alignItems: "center", gap: 5, padding: "5px 10px", background: "var(--surface)", color: "var(--ink)", border: "1px solid var(--border)", borderRadius: "var(--radius)", fontSize: 12, cursor: "pointer" }}
    >
      {icon}
      {label}
    </button>
  );
}

function EmptyState({ text }: { text: string }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--muted)", fontSize: 13 }}>
      <CheckCircle2 size={15} />
      <span>{text}</span>
    </div>
  );
}

function Modal({ title, onClose, children, wide = false }: { title: string; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  return (
    <div
      onClick={onClose}
      style={{ position: "fixed", inset: 0, background: "rgba(20, 20, 19, 0.45)", display: "grid", placeItems: "center", padding: 20, zIndex: 50 }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: "100%",
          maxWidth: wide ? 780 : 460,
          background: "var(--surface)",
          border: "1px solid var(--border-strong)",
          borderRadius: "var(--radius)",
          padding: 18,
          display: "grid",
          gap: 14,
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", borderBottom: "1px solid var(--border)", paddingBottom: 10 }}>
          <strong style={{ fontSize: 14 }}>{title}</strong>
          <button onClick={onClose} style={{ background: "none", border: 0, cursor: "pointer", color: "var(--muted)" }}>
            <X size={16} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
