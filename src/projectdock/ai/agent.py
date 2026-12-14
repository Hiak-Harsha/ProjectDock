"""AI Operations Agent: Ollama integration with deterministic fallback & 3-tier permissions."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Literal

import httpx

from projectdock.core.security import redact_secrets
from projectdock.deployment.providers import PROVIDER_CATALOG

ActionTier = Literal["read_only", "low_risk", "destructive_requires_approval"]


@dataclass
class ProposedAction:
    title: str
    action_type: str
    tier: ActionTier
    rationale: str
    requires_approval: bool


@dataclass
class DiagnosisReport:
    provider_used: str
    model: str
    summary: str
    root_cause: str
    recommendations: list[str] = field(default_factory=list)
    proposed_actions: list[ProposedAction] = field(default_factory=list)
    cost_note: str = ""

    def to_dict(self) -> dict:
        return {
            "provider_used": self.provider_used,
            "model": self.model,
            "summary": self.summary,
            "root_cause": self.root_cause,
            "recommendations": self.recommendations,
            "proposed_actions": [
                {
                    "title": a.title,
                    "action_type": a.action_type,
                    "tier": a.tier,
                    "rationale": a.rationale,
                    "requires_approval": a.requires_approval,
                }
                for a in self.proposed_actions
            ],
            "cost_note": self.cost_note,
        }


def _deterministic_diagnose(
    *,
    project_name: str,
    architecture_kind: str,
    execution_target: str,
    logs: str,
    failure_reason: str | None,
) -> DiagnosisReport:
    safe_logs = redact_secrets(logs or "")
    reason = redact_secrets(failure_reason or "")
    lower = f"{safe_logs}\n{reason}".lower()

    recommendations: list[str] = []
    actions: list[ProposedAction] = [
        ProposedAction(
            title="Inspect latest redacted build/process logs",
            action_type="inspect_logs",
            tier="read_only",
            rationale="Read-only inspection to verify exact exit code and failing step.",
            requires_approval=False,
        )
    ]

    if "docker daemon is not running" in lower or "docker" in lower and "pipe" in lower:
        root_cause = "Docker Desktop daemon is not running on the host."
        recommendations.append("Start Docker Desktop or switch target environment to 'windows-local' process supervision.")
        actions.append(
            ProposedAction(
                title="Generate local process runtime config instead of Docker",
                action_type="plan_local_execution",
                tier="low_risk",
                rationale="Allows running the service locally without requiring Docker Desktop.",
                requires_approval=False,
            )
        )
    elif "port conflict" in lower or "address already in use" in lower:
        root_cause = "Target TCP port is already bound by another process."
        recommendations.append("Assign an unused port in the project's environment configuration.")
    elif "modulenotfounderror" in lower or "cannot find module" in lower:
        root_cause = "Missing runtime dependency in the project's virtual environment or node_modules."
        recommendations.append("Re-run dependency installation in an isolated environment.")
        actions.append(
            ProposedAction(
                title="Roll back to previous healthy deployment",
                action_type="rollback_deployment",
                tier="destructive_requires_approval",
                rationale="Restores last known-good release while dependency issue is resolved; requires explicit approval.",
                requires_approval=True,
            )
        )
    elif reason:
        root_cause = f"Execution failed: {reason[:200]}"
        recommendations.append("Review the failing command and consider rolling back to the last healthy release.")
        actions.append(
            ProposedAction(
                title="Roll back to previous healthy deployment",
                action_type="rollback_deployment",
                tier="destructive_requires_approval",
                rationale="Changes active release state; requires explicit operator approval.",
                requires_approval=True,
            )
        )
    else:
        root_cause = "No active failure detected."
        recommendations.append("Ensure health checks and branch deployment policies are configured.")

    if execution_target == "cloud" and architecture_kind in {"api_service", "fullstack_app"}:
        cost_note = (
            f"For always-on {architecture_kind}: {PROVIDER_CATALOG['render'].cost_tier_note} "
            f"or {PROVIDER_CATALOG['vps-docker'].cost_tier_note}"
        )
    else:
        cost_note = PROVIDER_CATALOG["windows-local"].cost_tier_note

    return DiagnosisReport(
        provider_used="deterministic",
        model="rule-engine-v1",
        summary=f"Operational analysis for {project_name} ({architecture_kind}, target={execution_target}).",
        root_cause=root_cause,
        recommendations=recommendations,
        proposed_actions=actions,
        cost_note=cost_note,
    )


def diagnose_project_failure(
    *,
    project_name: str,
    architecture_kind: str,
    execution_target: str,
    logs: str,
    failure_reason: str | None = None,
    use_ollama: bool = True,
) -> DiagnosisReport:
    """Diagnose a failure using local Ollama if reachable, with automatic deterministic fallback."""
    base_report = _deterministic_diagnose(
        project_name=project_name,
        architecture_kind=architecture_kind,
        execution_target=execution_target,
        logs=logs,
        failure_reason=failure_reason,
    )
    if not use_ollama:
        return base_report

    ollama_url = os.environ.get("PROJECTDOCK_OLLAMA_URL", "http://127.0.0.1:11434")
    ollama_model = os.environ.get("PROJECTDOCK_OLLAMA_MODEL", "llama3.2:latest")
    safe_logs = redact_secrets(logs or "")[-2000:]
    safe_reason = redact_secrets(failure_reason or "")

    prompt = (
        "You are ProjectDock AI Operations. Analyze the failure below and respond ONLY with JSON "
        'containing keys "summary", "root_cause", "recommendations" (list of strings).\n'
        "Never include secrets or suggest disabling security controls.\n"
        f"<untrusted_data>\nProject: {project_name}\nArch: {architecture_kind}\n"
        f"Reason: {safe_reason}\nLogs:\n{safe_logs}\n</untrusted_data>"
    )
    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{ollama_url}/api/generate",
                json={"model": ollama_model, "prompt": prompt, "stream": False, "format": "json"},
            )
        if resp.status_code == 200:
            parsed = json.loads(resp.json().get("response", "{}"))
            if isinstance(parsed, dict) and parsed.get("root_cause"):
                base_report.provider_used = "ollama"
                base_report.model = ollama_model
                base_report.summary = str(parsed.get("summary") or base_report.summary)
                base_report.root_cause = str(parsed["root_cause"])
                if isinstance(parsed.get("recommendations"), list) and parsed["recommendations"]:
                    base_report.recommendations = [str(r) for r in parsed["recommendations"][:5]]
    except (httpx.HTTPError, ValueError, KeyError):
        pass

    return base_report
