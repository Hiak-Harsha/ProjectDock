"""Provider-independent cloud and local execution adapters with honest limits & cost metadata."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class ProviderCapabilities:
    id: str
    display_name: str
    kind: str  # cloud | self_hosted | local
    supports_always_on: bool
    sleeps_on_free_tier: bool
    sleep_policy_note: str
    cost_tier_note: str
    required_env_vars: list[str] = field(default_factory=list)

    def credentials_configured(self) -> bool:
        if not self.required_env_vars:
            return True
        return all(bool(os.environ.get(var)) for var in self.required_env_vars)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "display_name": self.display_name,
            "kind": self.kind,
            "supports_always_on": self.supports_always_on,
            "sleeps_on_free_tier": self.sleeps_on_free_tier,
            "sleep_policy_note": self.sleep_policy_note,
            "cost_tier_note": self.cost_tier_note,
            "required_env_vars": self.required_env_vars,
            "credentials_configured": self.credentials_configured(),
        }


PROVIDER_CATALOG: dict[str, ProviderCapabilities] = {
    "windows-local": ProviderCapabilities(
        id="windows-local",
        display_name="Windows Local Execution Agent",
        kind="local",
        supports_always_on=False,
        sleeps_on_free_tier=False,
        sleep_policy_note="Runs while Windows host is powered on; stops when laptop sleeps or shuts down.",
        cost_tier_note="$0 (uses local machine resources).",
        required_env_vars=[],
    ),
    "local-docker": ProviderCapabilities(
        id="local-docker",
        display_name="Self-Hosted Docker Engine",
        kind="self_hosted",
        supports_always_on=False,
        sleeps_on_free_tier=False,
        sleep_policy_note="Runs while Docker host is online; use a VPS for 24/7 uptime.",
        cost_tier_note="$0 locally, or VPS monthly cost ($4-$12/mo).",
        required_env_vars=[],
    ),
    "vercel": ProviderCapabilities(
        id="vercel",
        display_name="Vercel",
        kind="cloud",
        supports_always_on=False,
        sleeps_on_free_tier=False,
        sleep_policy_note="Serverless functions have execution timeouts; not suitable for persistent background workers.",
        cost_tier_note="Hobby free tier for non-commercial; Pro starts ~$20/seat/mo + usage.",
        required_env_vars=["VERCEL_TOKEN"],
    ),
    "cloudflare": ProviderCapabilities(
        id="cloudflare",
        display_name="Cloudflare Pages / Workers",
        kind="cloud",
        supports_always_on=False,
        sleeps_on_free_tier=False,
        sleep_policy_note="Edge request-driven Workers with CPU time limits per invocation.",
        cost_tier_note="Free tier (100k req/day); Workers Paid starts at $5/mo.",
        required_env_vars=["CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"],
    ),
    "railway": ProviderCapabilities(
        id="railway",
        display_name="Railway",
        kind="cloud",
        supports_always_on=True,
        sleeps_on_free_tier=True,
        sleep_policy_note="Trial credits expire; always-on services require active usage-based billing.",
        cost_tier_note="Hobby plan $5/mo + metered CPU/RAM/egress.",
        required_env_vars=["RAILWAY_TOKEN"],
    ),
    "render": ProviderCapabilities(
        id="render",
        display_name="Render",
        kind="cloud",
        supports_always_on=True,
        sleeps_on_free_tier=True,
        sleep_policy_note="Free web services spin down after 15 minutes of inactivity (~50s cold start).",
        cost_tier_note="Free tier spins down; Starter always-on instances start at $7/mo.",
        required_env_vars=["RENDER_API_KEY"],
    ),
    "fly.io": ProviderCapabilities(
        id="fly.io",
        display_name="Fly.io",
        kind="cloud",
        supports_always_on=True,
        sleeps_on_free_tier=True,
        sleep_policy_note="Auto-stop/auto-start machines sleep on idle unless min_machines_running >= 1.",
        cost_tier_note="Pay-as-you-go compute/volumes; requires billing card on file.",
        required_env_vars=["FLY_API_TOKEN"],
    ),
    "vps-docker": ProviderCapabilities(
        id="vps-docker",
        display_name="User-Managed VPS (SSH + Docker)",
        kind="self_hosted",
        supports_always_on=True,
        sleeps_on_free_tier=False,
        sleep_policy_note="True 24/7 execution controlled by user-managed systemd + Docker.",
        cost_tier_note="Fixed VPS cost (typically $4-$10/mo).",
        required_env_vars=["VPS_HOST", "VPS_USER"],
    ),
}


def list_providers() -> list[dict]:
    return [p.to_dict() for p in PROVIDER_CATALOG.values()]


def verify_endpoint_url(url: str, timeout_seconds: float = 8.0) -> dict:
    """Verify actual HTTP availability of a deployed URL without fabricating results."""
    try:
        with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
            resp = client.get(url)
        return {
            "url": url,
            "reachable": 200 <= resp.status_code < 400,
            "status_code": resp.status_code,
            "error": None,
        }
    except httpx.HTTPError as exc:
        return {
            "url": url,
            "reachable": False,
            "status_code": None,
            "error": str(exc),
        }
