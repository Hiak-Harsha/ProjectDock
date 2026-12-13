"""Real cloud deployment adapters for Render and Vercel REST APIs."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from projectdock.core.security import redact_secrets
from projectdock.integrations.github import parse_github_repo


@dataclass
class CloudDeployResult:
    ok: bool
    provider: str
    endpoint_url: str | None = None
    external_id: str | None = None
    logs: str = ""
    error: str | None = None


def select_best_cloud_provider(architecture_kind: str) -> str:
    """Choose the best-matched cloud provider for a project's architecture."""
    if architecture_kind in {"frontend_app", "static_site"}:
        return "vercel"
    return "render"


def deploy_to_render(
    *,
    api_key: str,
    repo_url: str,
    branch: str,
    service_name: str,
    languages: list[str],
    build_cmd: str = "",
    start_cmd: str = "",
) -> CloudDeployResult:
    """Trigger or create+deploy a Web Service on Render via the documented v1 REST API."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    base = "https://api.render.com/v1"
    logs: list[str] = []

    try:
        with httpx.Client(timeout=20.0) as client:
            # 1. Check if service already exists
            list_resp = client.get(f"{base}/services", headers=headers, params={"name": service_name, "limit": 5})
            if list_resp.status_code >= 400:
                return CloudDeployResult(
                    ok=False,
                    provider="render",
                    logs=redact_secrets(list_resp.text),
                    error=f"Render API auth/list error ({list_resp.status_code})",
                )
            items = list_resp.json()
            existing = next((it.get("service", it) for it in items if (it.get("service", it)).get("name") == service_name), None)

            if existing:
                svc_id = existing["id"]
                svc_url = (existing.get("serviceDetails") or {}).get("url")
                logs.append(f"Found existing Render service {svc_id} ({svc_url or 'pending URL'})")
                dep_resp = client.post(f"{base}/services/{svc_id}/deploys", headers=headers, json={})
                if dep_resp.status_code >= 400:
                    return CloudDeployResult(
                        ok=False,
                        provider="render",
                        endpoint_url=svc_url,
                        logs=redact_secrets("\n".join(logs) + "\n" + dep_resp.text),
                        error=f"Render deploy trigger failed ({dep_resp.status_code})",
                    )
                dep_data = dep_resp.json()
                logs.append(f"Triggered Render deploy {dep_data.get('id')} (status: {dep_data.get('status')})")
                return CloudDeployResult(
                    ok=True,
                    provider="render",
                    endpoint_url=svc_url,
                    external_id=dep_data.get("id"),
                    logs="\n".join(logs),
                )

            # 2. Fetch ownerId for creating a new service
            owners_resp = client.get(f"{base}/owners", headers=headers, params={"limit": 1})
            if owners_resp.status_code >= 400 or not owners_resp.json():
                return CloudDeployResult(
                    ok=False,
                    provider="render",
                    logs=redact_secrets(owners_resp.text),
                    error=f"Unable to resolve Render owner ({owners_resp.status_code})",
                )
            owner_id = owners_resp.json()[0]["owner"]["id"]

            env_runtime = "python" if "Python" in languages else "node"
            default_build = build_cmd or ("pip install -r requirements.txt" if env_runtime == "python" else "npm install && npm run build")
            default_start = start_cmd or ("uvicorn main:app --host 0.0.0.0 --port $PORT" if env_runtime == "python" else "npm start")

            create_payload = {
                "type": "web_service",
                "name": service_name,
                "ownerId": owner_id,
                "repo": repo_url,
                "branch": branch,
                "autoDeploy": "yes",
                "serviceDetails": {
                    "env": env_runtime,
                    "plan": "free",
                    "envSpecificDetails": {
                        "buildCommand": default_build,
                        "startCommand": default_start,
                    },
                },
            }
            create_resp = client.post(f"{base}/services", headers=headers, json=create_payload)
            if create_resp.status_code >= 400:
                return CloudDeployResult(
                    ok=False,
                    provider="render",
                    logs=redact_secrets(create_resp.text),
                    error=f"Render service creation failed ({create_resp.status_code})",
                )
            created = create_resp.json()
            svc = created.get("service", created)
            svc_url = (svc.get("serviceDetails") or {}).get("url")
            logs.append(f"Created Render service {svc.get('id')} -> {svc_url}")
            return CloudDeployResult(
                ok=True,
                provider="render",
                endpoint_url=svc_url,
                external_id=created.get("deployId") or svc.get("id"),
                logs="\n".join(logs),
            )
    except httpx.HTTPError as exc:
        return CloudDeployResult(ok=False, provider="render", error=f"Render network error: {exc}")


def deploy_to_vercel(
    *,
    token: str,
    repo_url: str,
    branch: str,
    project_name: str,
) -> CloudDeployResult:
    """Trigger a real Vercel deployment from a GitHub repository via Vercel REST API."""
    owner, repo = parse_github_repo(repo_url)
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "name": project_name,
        "gitSource": {
            "type": "github",
            "org": owner,
            "repo": repo,
            "ref": branch,
        },
        "target": "production",
    }
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post("https://api.vercel.com/v13/deployments", headers=headers, json=payload)
        if resp.status_code >= 400:
            return CloudDeployResult(
                ok=False,
                provider="vercel",
                logs=redact_secrets(resp.text),
                error=f"Vercel deployment failed ({resp.status_code})",
            )
        data = resp.json()
        raw_url = data.get("url")
        endpoint = f"https://{raw_url}" if raw_url and not str(raw_url).startswith("http") else raw_url
        return CloudDeployResult(
            ok=True,
            provider="vercel",
            endpoint_url=endpoint,
            external_id=data.get("id"),
            logs=f"Triggered Vercel deployment {data.get('id')} -> {endpoint}",
        )
    except httpx.HTTPError as exc:
        return CloudDeployResult(ok=False, provider="vercel", error=f"Vercel network error: {exc}")
