"""Unified custom API provider & model discovery/parsing for Codex and Pi Agent."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tomllib
from typing import Any
from urllib.parse import urlsplit

from ..discovery import _default_codex_home


CUSTOM_CODEX_RUNTIME_ID = "__codex_custom__"
CUSTOM_CODEX_RUNTIME_PREFIX = "__codex_custom__:"
CODEX_POOL_PROVIDER_NAMES = frozenset({"openai", "openai-codex", "agy_router"})
_PROVIDER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_PI_LIST_ROW_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,63})\s+(\S+)")


def custom_codex_runtime_id(provider_id: str | None = None) -> str:
    """Return an isolated virtual runtime ID scoped to a single custom Codex provider."""
    clean = (provider_id or "").strip().lower()
    if clean and _PROVIDER_ID_RE.fullmatch(clean):
        return f"{CUSTOM_CODEX_RUNTIME_PREFIX}{clean}"
    return CUSTOM_CODEX_RUNTIME_ID


def is_custom_codex_runtime_id(account_id: str | None) -> bool:
    """Return True if account_id identifies a virtual custom Codex provider runtime."""
    if not isinstance(account_id, str):
        return False
    return account_id == CUSTOM_CODEX_RUNTIME_ID or account_id.startswith(CUSTOM_CODEX_RUNTIME_PREFIX)


def sanitize_provider_base_url(raw_url: Any) -> str:
    """Return a secret-free base URL (scheme://host[:port]/path), stripping userinfo, query, and fragment."""
    if not isinstance(raw_url, str):
        return ""
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    try:
        parts = urlsplit(cleaned)
        scheme = (parts.scheme or "").lower()
        if scheme not in ("http", "https"):
            return ""
        host = parts.hostname
        if not host:
            return ""
        port = parts.port
    except ValueError:
        return ""
    host_display = f"[{host}]" if ":" in host else host
    netloc = f"{host_display}:{port}" if port is not None else host_display
    path = parts.path or ""
    return f"{scheme}://{netloc}{path}"[:200]


def split_provider_model(raw_model: str | None) -> tuple[str | None, str]:
    """Split '<provider>/<model>' on the first slash. Returns (provider_or_none, bare_model)."""
    if not isinstance(raw_model, str):
        return None, ""
    cleaned = raw_model.strip()
    if not cleaned or "\0" in cleaned:
        return None, ""
    if "/" not in cleaned:
        return None, cleaned
    prov, bare = cleaned.split("/", 1)
    prov = prov.strip()
    bare = bare.strip()
    if not prov or not bare or not _PROVIDER_ID_RE.fullmatch(prov):
        return None, cleaned
    return prov, bare


def is_custom_provider_model(raw_model: str | None) -> bool:
    """Return True iff raw_model explicitly targets a non-Codex-pool '<provider>/<model>'."""
    prov, bare = split_provider_model(raw_model)
    if not prov or not bare:
        return False
    return prov.lower() not in CODEX_POOL_PROVIDER_NAMES


def normalize_custom_provider_model(raw_model: str | None) -> str | None:
    """Validate and normalize a custom '<provider>/<model>' identifier, or return None."""
    if not isinstance(raw_model, str):
        return None
    cleaned = raw_model.strip()
    if not cleaned or "\0" in cleaned or "/" not in cleaned:
        return None
    prov, bare = cleaned.split("/", 1)
    prov = prov.strip()
    bare = bare.strip()
    if not prov or not bare or not _PROVIDER_ID_RE.fullmatch(prov):
        return None
    if prov.lower() in CODEX_POOL_PROVIDER_NAMES:
        return None
    if any(ch.isspace() for ch in bare):
        return None
    return f"{prov}/{bare}"


def default_user_pi_agent_dir(home_dir: Path | None = None) -> Path:
    """Return the user's native Pi agent directory (never the isolated ~/.codex/pi-agents subdir)."""
    env_dir = os.environ.get("PI_CODING_AGENT_DIR", "").strip()
    if env_dir:
        norm = env_dir.replace("\\", "/").lower()
        if "/.codex/pi-agents/" not in norm and not norm.endswith("/.codex/pi-agents"):
            return Path(env_dir).expanduser()
    base = Path(os.path.abspath(home_dir or Path.home()))
    return base / ".pi" / "agent"


def _dedupe(items: list[str], limit: int = 120) -> list[str]:
    return list(dict.fromkeys(m for m in items if isinstance(m, str) and m.strip()))[:limit]


def _read_catalog_model_ids(path: Path) -> list[str]:
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return []
    items = raw.get("models") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict):
            slug = item.get("slug") or item.get("id") or item.get("model")
            if isinstance(slug, str) and slug.strip():
                out.append(slug.strip())
    return _dedupe(out, limit=120)


def discover_codex_custom_providers(codex_home: Path | None = None) -> dict[str, Any]:
    """Read custom [model_providers.*] metadata & referenced models from ~/.codex/config.toml (zero secrets)."""
    base = Path(codex_home) if codex_home is not None else _default_codex_home()
    cfg_path = base / "config.toml"
    providers: list[dict[str, Any]] = []
    models: list[str] = []
    if not cfg_path.is_file():
        return {"providers": providers, "models": models}
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        return {"providers": providers, "models": models}
    if not isinstance(data, dict):
        return {"providers": providers, "models": models}

    raw_providers = data.get("model_providers")
    known_custom_ids: dict[str, dict[str, Any]] = {}
    if isinstance(raw_providers, dict):
        for pid, entry in raw_providers.items():
            if not isinstance(pid, str) or not _PROVIDER_ID_RE.fullmatch(pid.strip()):
                continue
            clean_pid = pid.strip()
            if clean_pid.lower() in CODEX_POOL_PROVIDER_NAMES:
                continue
            if not isinstance(entry, dict):
                entry = {}
            info = {
                "id": clean_pid,
                "name": str(entry.get("name") or clean_pid).strip()[:80] or clean_pid,
                "base_url": sanitize_provider_base_url(entry.get("base_url")),
                "wire_api": str(entry.get("wire_api") or "").strip()[:40],
                "env_key": str(entry.get("env_key") or "").strip()[:64],
            }
            known_custom_ids[clean_pid.lower()] = info
            providers.append(info)

    top_prov = data.get("model_provider")
    top_model = data.get("model")
    if isinstance(top_prov, str) and top_prov.strip() and top_prov.strip().lower() not in CODEX_POOL_PROVIDER_NAMES:
        clean_tp = top_prov.strip()
        if isinstance(top_model, str) and top_model.strip():
            norm = normalize_custom_provider_model(f"{clean_tp}/{top_model.strip()}")
            if norm:
                models.append(norm)
        catalog_rel = data.get("model_catalog_json")
        if isinstance(catalog_rel, str) and catalog_rel.strip():
            cat_path = Path(catalog_rel.strip()).expanduser()
            if not cat_path.is_absolute():
                cat_path = base / cat_path
            for mid in _read_catalog_model_ids(cat_path):
                norm = normalize_custom_provider_model(f"{clean_tp}/{mid}")
                if norm:
                    models.append(norm)

    raw_profiles = data.get("profiles")
    if isinstance(raw_profiles, dict):
        for prof in raw_profiles.values():
            if not isinstance(prof, dict):
                continue
            p_prov = prof.get("model_provider")
            p_model = prof.get("model")
            if (
                isinstance(p_prov, str)
                and p_prov.strip()
                and p_prov.strip().lower() not in CODEX_POOL_PROVIDER_NAMES
                and isinstance(p_model, str)
                and p_model.strip()
            ):
                norm = normalize_custom_provider_model(f"{p_prov.strip()}/{p_model.strip()}")
                if norm:
                    models.append(norm)

    return {"providers": providers, "models": _dedupe(models)}


def codex_provider_env_key(provider_id: str, codex_home: Path | None = None) -> str | None:
    """Return configured env_key for a Codex [model_providers.<id>] entry, if any."""
    if not isinstance(provider_id, str) or not provider_id.strip():
        return None
    target = provider_id.strip().lower()
    for item in discover_codex_custom_providers(codex_home).get("providers") or []:
        if str(item.get("id") or "").lower() == target:
            env_key = str(item.get("env_key") or "").strip()
            return env_key or None
    return None


def codex_all_provider_env_keys(codex_home: Path | None = None) -> set[str]:
    """Return the uppercase set of all env_key names configured across custom [model_providers.*] entries."""
    keys: set[str] = set()
    for item in discover_codex_custom_providers(codex_home).get("providers") or []:
        env_key = str(item.get("env_key") or "").strip().upper()
        if env_key:
            keys.add(env_key)
    return keys


def parse_pi_list_models_output(output: str) -> list[str]:
    """Parse `pi --list-models` stdout into custom '<provider>/<model>' IDs (excluding openai-codex)."""
    models: list[str] = []
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lower = line.lower()
        if lower.startswith(("provider ", "no models available", "see:", "use /login")):
            continue
        # Handle either "provider/model" single token or tabular "provider   model   ..."
        first_token = line.split()[0]
        if "/" in first_token:
            norm = normalize_custom_provider_model(first_token)
            if norm:
                models.append(norm)
            continue
        match = _PI_LIST_ROW_RE.match(line)
        if not match:
            continue
        prov, mid = match.group(1), match.group(2)
        if prov.lower() in ("provider", "name", "model") or set(prov) <= {"-", "="}:
            continue
        norm = normalize_custom_provider_model(f"{prov}/{mid}")
        if norm:
            models.append(norm)
    return _dedupe(models)


def discover_pi_custom_providers(pi_agent_dir: Path | None = None) -> dict[str, Any]:
    """Read custom providers & models from native ~/.pi/agent (models.json, auth.json keys, settings.json)."""
    agent_dir = Path(pi_agent_dir) if pi_agent_dir is not None else default_user_pi_agent_dir()
    providers_by_id: dict[str, dict[str, Any]] = {}
    models: list[str] = []

    models_json = agent_dir / "models.json"
    if models_json.is_file():
        try:
            data = json.loads(models_json.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            data = None
        if isinstance(data, dict):
            raw_provs = data.get("providers") if isinstance(data.get("providers"), dict) else {}
            for pid, pcfg in raw_provs.items():
                if not isinstance(pid, str) or not _PROVIDER_ID_RE.fullmatch(pid.strip()):
                    continue
                clean_pid = pid.strip()
                if clean_pid.lower() in CODEX_POOL_PROVIDER_NAMES:
                    continue
                if not isinstance(pcfg, dict):
                    pcfg = {}
                providers_by_id[clean_pid.lower()] = {
                    "id": clean_pid,
                    "name": str(pcfg.get("name") or clean_pid).strip()[:80] or clean_pid,
                    "base_url": sanitize_provider_base_url(pcfg.get("baseUrl") or pcfg.get("base_url")),
                    "wire_api": str(pcfg.get("api") or "").strip()[:40],
                }
                raw_models = pcfg.get("models")
                if isinstance(raw_models, list):
                    for item in raw_models:
                        mid = item.get("id") if isinstance(item, dict) else (item if isinstance(item, str) else None)
                        if isinstance(mid, str) and mid.strip():
                            norm = normalize_custom_provider_model(f"{clean_pid}/{mid.strip()}")
                            if norm:
                                models.append(norm)

    auth_json = agent_dir / "auth.json"
    if auth_json.is_file():
        try:
            auth_data = json.loads(auth_json.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            auth_data = None
        if isinstance(auth_data, dict):
            for pid in auth_data.keys():
                if not isinstance(pid, str) or not _PROVIDER_ID_RE.fullmatch(pid.strip()):
                    continue
                clean_pid = pid.strip()
                if clean_pid.lower() in CODEX_POOL_PROVIDER_NAMES:
                    continue
                providers_by_id.setdefault(
                    clean_pid.lower(),
                    {"id": clean_pid, "name": clean_pid, "base_url": "", "wire_api": "auth"},
                )

    settings_json = agent_dir / "settings.json"
    if settings_json.is_file():
        try:
            sdata = json.loads(settings_json.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            sdata = None
        if isinstance(sdata, dict):
            def_prov = sdata.get("defaultProvider")
            def_model = sdata.get("defaultModel")
            if isinstance(def_prov, str) and def_prov.strip() and isinstance(def_model, str) and def_model.strip():
                norm = normalize_custom_provider_model(f"{def_prov.strip()}/{def_model.strip()}")
                if norm:
                    models.append(norm)

    return {"providers": list(providers_by_id.values()), "models": _dedupe(models)}
