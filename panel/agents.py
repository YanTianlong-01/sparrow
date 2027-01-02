"""One-click Agent Harness configuration & live API wire tests for Sparrow.

Supports DeepSeek Harness (dsh 0.2+ Cordis patch layers), Claude Code,
Codex CLI, and OpenCode. Uses only the Python standard library (optionally
leveraging PyYAML if installed for lossless YAML merging).

CLI usage:
    python3 panel/agents.py setup dsh [--port 8000] [--model ID] [--api-key KEY] [--dry-run]
    python3 panel/agents.py setup <claude|codex|opencode> [--port 8000] [--model ID] [--api-key KEY]
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def _yaml_quote(value: str) -> str:
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def build_dsh_entries(base_url: str, model_id: str, context_tokens: int) -> list:
    """Return the two Cordis patch entries required by DeepSeek Harness (dsh 0.2+)."""
    max_out = min(8192, max(1024, context_tokens // 4))
    return [
        {
            "id": "llm-pi-ai",
            "config": {
                "providers": {
                    "sparrow": {
                        "displayName": "Sparrow Local",
                        "apiKeyEnv": "SPARROW_API_KEY",
                        "api": "openai-completions",
                        "baseURL": base_url,
                        "defaultContextWindow": int(context_tokens),
                        "defaultMaxTokens": int(max_out),
                        "compat": {"supportsReasoningEffort": True},
                        "models": [
                            {
                                "id": model_id,
                                "name": f"{model_id} (Sparrow)",
                                "contextWindow": int(context_tokens),
                                "maxTokens": int(max_out),
                                "reasoningEfforts": {
                                    "off": "none",
                                    "low": "low",
                                    "medium": "medium",
                                    "high": "high",
                                },
                            }
                        ],
                    }
                }
            },
        },
        {
            "id": "agent-default-model",
            "config": {
                "provider": "sparrow",
                "model": model_id,
            },
        },
    ]


def render_dsh_yaml(base_url: str, model_id: str, context_tokens: int) -> str:
    max_out = min(8192, max(1024, context_tokens // 4))
    q_url = _yaml_quote(base_url)
    q_mid = _yaml_quote(model_id)
    q_name = _yaml_quote(f"{model_id} (Sparrow)")
    return (
        f"- id: llm-pi-ai\n"
        f"  config:\n"
        f"    providers:\n"
        f"      sparrow:\n"
        f"        displayName: \"Sparrow Local\"\n"
        f"        apiKeyEnv: SPARROW_API_KEY\n"
        f"        api: openai-completions\n"
        f"        baseURL: {q_url}\n"
        f"        defaultContextWindow: {int(context_tokens)}\n"
        f"        defaultMaxTokens: {int(max_out)}\n"
        f"        compat:\n"
        f"          supportsReasoningEffort: true\n"
        f"        models:\n"
        f"          - id: {q_mid}\n"
        f"            name: {q_name}\n"
        f"            contextWindow: {int(context_tokens)}\n"
        f"            maxTokens: {int(max_out)}\n"
        f"            reasoningEfforts:\n"
        f"              off: none\n"
        f"              low: low\n"
        f"              medium: medium\n"
        f"              high: high\n"
        f"- id: agent-default-model\n"
        f"  config:\n"
        f"    provider: sparrow\n"
        f"    model: {q_mid}\n"
    )


def _merge_dsh_yaml(existing_text: str, base_url: str, model_id: str, context_tokens: int) -> str:
    """Merge Sparrow's llm-pi-ai & agent-default-model entries into an existing cordis.patch.yml."""
    fresh = render_dsh_yaml(base_url, model_id, context_tokens)
    if not existing_text.strip():
        return fresh
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(existing_text)
        if isinstance(loaded, list):
            new_entries = build_dsh_entries(base_url, model_id, context_tokens)
            by_id = {e["id"]: e for e in new_entries}
            merged = []
            seen = set()
            for item in loaded:
                if isinstance(item, dict) and item.get("id") == "llm-pi-ai":
                    cfg = dict(item.get("config") or {})
                    provs = dict(cfg.get("providers") or {})
                    provs["sparrow"] = by_id["llm-pi-ai"]["config"]["providers"]["sparrow"]
                    cfg["providers"] = provs
                    merged.append({**item, "config": cfg})
                    seen.add("llm-pi-ai")
                elif isinstance(item, dict) and item.get("id") == "agent-default-model":
                    cfg = {**dict(item.get("config") or {}), **by_id["agent-default-model"]["config"]}
                    merged.append({**item, "config": cfg})
                    seen.add("agent-default-model")
                else:
                    merged.append(item)
            for eid in ("llm-pi-ai", "agent-default-model"):
                if eid not in seen:
                    merged.append(by_id[eid])
            return yaml.safe_dump(merged, sort_keys=False, allow_unicode=True)
    except Exception:
        pass
    # Pure-stdlib fallback: preserve non-overlapping top-level list items when possible.
    if "id: llm-pi-ai" not in existing_text and "id: agent-default-model" not in existing_text:
        return existing_text.rstrip() + "\n" + fresh
    return fresh


def _update_credentials_yaml(cred_path: Path, api_key: str) -> str:
    key_val = api_key or "not-needed"
    existing = cred_path.read_text(encoding="utf-8") if cred_path.exists() else ""
    line = f"SPARROW_API_KEY: {_yaml_quote(key_val)}"
    if re.search(r"^SPARROW_API_KEY\s*:", existing, re.M):
        updated = re.sub(r"^SPARROW_API_KEY\s*:.*$", line, existing, count=1, flags=re.M)
    else:
        updated = (existing.rstrip() + "\n" if existing.strip() else "") + line + "\n"
    return updated


def _dsh_patch_targets(home: Path) -> list[Path]:
    """Return global cordis.patch.yml plus any existing profile patch files (desktop, web, etc.)."""
    targets = [home / "cordis.patch.yml"]
    profiles_dir = home / "profiles"
    if profiles_dir.is_dir():
        for prof in sorted(profiles_dir.iterdir()):
            if not prof.is_dir() or prof.name == "node_modules":
                continue
            if (prof / "cordis.patch.yml").exists() or (prof / "cordis.yml").exists():
                targets.append(prof / "cordis.patch.yml")
    return targets


def apply_dsh_setup(
    base_url: str,
    model_id: str,
    context_tokens: int,
    api_key: str = "",
    dsh_home: str | Path | None = None,
    dry_run: bool = False,
) -> dict:
    home = Path(dsh_home or os.environ.get("DSH_HOME") or "~/.dsh").expanduser()
    targets = _dsh_patch_targets(home)
    patch_path = targets[0]
    cred_path = home / ".credentials.yaml"
    cred_text = _update_credentials_yaml(cred_path, api_key)

    backups: list[str] = []
    written_paths: list[str] = []
    primary_merged = ""
    ts = time.strftime("%Y%m%d-%H%M%S")

    for idx, target in enumerate(targets):
        existing = target.read_text(encoding="utf-8") if target.exists() else ""
        merged = _merge_dsh_yaml(existing, base_url, model_id, context_tokens)
        if idx == 0:
            primary_merged = merged
        written_paths.append(str(target))
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                bak = target.parent / f"cordis.patch.yml.bak-{ts}"
                bak.write_text(existing, encoding="utf-8")
                backups.append(str(bak))
            tmp_patch = target.parent / ".cordis.patch.yml.tmp"
            tmp_patch.write_text(merged, encoding="utf-8")
            os.replace(tmp_patch, target)

    if not dry_run:
        home.mkdir(parents=True, exist_ok=True)
        tmp_cred = home / "..credentials.yaml.tmp"
        tmp_cred.write_text(cred_text, encoding="utf-8")
        os.chmod(tmp_cred, 0o600)
        os.replace(tmp_cred, cred_path)
        os.chmod(cred_path, 0o600)

    extra_profiles = [t.parent.name for t in targets[1:]]
    extra_note = f" + profiles/{', '.join(extra_profiles)}" if extra_profiles else ""
    backup_path = backups[0] if backups else ""
    return {
        "ok": True,
        "agent": "dsh",
        "dry_run": dry_run,
        "path": str(patch_path),
        "paths": written_paths,
        "cred_path": str(cred_path),
        "backup": backup_path,
        "backups": backups,
        "preview": primary_merged,
        "message": (
            f"Dry run: would write {patch_path}{extra_note}"
            if dry_run
            else f"Wrote {patch_path}{extra_note}" + (f" (backup: {Path(backup_path).name})" if backup_path else "")
        ),
    }


def agent_snippets(port: int, model_id: str, context_tokens: int, api_key: str = "") -> dict:
    base = f"http://127.0.0.1:{port}"
    oai = f"{base}/v1"
    token = api_key or "sparrow-local"
    return {
        "dsh": {
            "name": "DeepSeek Harness (dsh 0.2+)",
            "install": "npm install -g @deepseek-ai/dsh   # requires Node 22.15+",
            "config_path": "~/.dsh/cordis.patch.yml",
            "config": render_dsh_yaml(oai, model_id, context_tokens),
            "run": "dsh web\n# or headless:\ndsh --profile headless \"summarize this workspace\"",
        },
        "claude": {
            "name": "Claude Code",
            "run": (
                f"ANTHROPIC_BASE_URL={base} \\\n"
                f"ANTHROPIC_AUTH_TOKEN={token} \\\n"
                f"ANTHROPIC_MODEL='{model_id}' \\\n"
                f"ANTHROPIC_DEFAULT_OPUS_MODEL='{model_id}' \\\n"
                f"ANTHROPIC_DEFAULT_SONNET_MODEL='{model_id}' \\\n"
                f"ANTHROPIC_DEFAULT_HAIKU_MODEL='{model_id}' \\\n"
                f"ANTHROPIC_SMALL_FAST_MODEL='{model_id}' \\\n"
                f"CLAUDE_CODE_MAX_CONTEXT_TOKENS={int(context_tokens)} \\\n"
                + (
                    f"CLAUDE_CODE_AUTO_COMPACT_WINDOW={int(context_tokens)} \\\n"
                    if int(context_tokens) >= 100_000
                    else ""
                )
                + "CLAUDE_CODE_AUTO_MODE_SERVER=0 \\\n"
                f"claude --disallowedTools WebSearch --model '{model_id}'"
            ),
            "cli": f"./sparrow claude --port {port}",
        },
        "codex": {
            "name": "Codex CLI",
            "run": (
                f"OPENAI_API_KEY={token} \\\n"
                "codex -c 'web_search=\"disabled\"' \\\n"
                "  -c 'model_provider=\"sparrow\"' \\\n"
                f"  -c 'model_providers.sparrow={{name=\"Sparrow\",base_url=\"{oai}\",env_key=\"OPENAI_API_KEY\",wire_api=\"responses\"}}' \\\n"
                f"  -c 'model_context_window={int(context_tokens)}' \\\n"
                f"  -c 'model_auto_compact_token_limit={int(context_tokens) * 9 // 10}' \\\n"
                f"  -m '{model_id}'"
            ),
            "cli": f"./sparrow codex --port {port}",
        },
        "opencode": {
            "name": "OpenCode",
            "config_path": "opencode.json",
            "config": json.dumps(
                {
                    "$schema": "https://opencode.ai/config.json",
                    "provider": {
                        "sparrow": {
                            "npm": "@ai-sdk/openai-compatible",
                            "name": "Sparrow Local",
                            "options": {"baseURL": oai, "apiKey": token},
                            "models": {
                                model_id: {
                                    "name": model_id,
                                    "limit": {
                                        "context": int(context_tokens),
                                        "output": min(8192, max(1024, context_tokens // 4)),
                                    },
                                }
                            },
                        }
                    },
                    "model": f"sparrow/{model_id}",
                },
                indent=2,
            ),
            "cli": f"./sparrow opencode --port {port}",
        },
    }


def _http_json(url: str, body: dict | None = None, headers: dict | None = None, timeout: int = 45):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    h = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=h)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8")), round((time.monotonic() - t0) * 1000)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"error": raw[:300]}
        return e.code, payload, round((time.monotonic() - t0) * 1000)
    except Exception as e:
        return 0, {"error": str(e)}, round((time.monotonic() - t0) * 1000)


def run_agent_wire_test(port: int, model_id: str, api_key: str = "", timeout: int = 45) -> dict:
    base = f"http://127.0.0.1:{port}"
    oai_h = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    ant_h = {"anthropic-version": "2023-06-01", **({"x-api-key": api_key} if api_key else {})}
    checks = []

    # 1. /v1/models discovery
    code, data, ms = _http_json(f"{base}/v1/models", headers=oai_h, timeout=10)
    ids = [m.get("id") for m in (data.get("data") or [])] if isinstance(data, dict) else []
    ok_models = code == 200 and bool(ids)
    active_model = ids[0] if ids else model_id
    checks.append({
        "name": "GET /v1/models",
        "ok": ok_models,
        "ms": ms,
        "detail": f"model={active_model}" if ok_models else f"HTTP {code}: {data}",
    })
    if not ok_models:
        return {"ok": False, "checks": checks, "message": "Engine unreachable or auth failed on /v1/models."}

    # 2. OpenAI /v1/chat/completions + Tool Calling
    tool_body = {
        "model": active_model,
        "messages": [{"role": "user", "content": "Call get_weather for Tokyo."}],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Get weather for a city.",
                    "parameters": {
                        "type": "object",
                        "properties": {"city": {"type": "string"}},
                        "required": ["city"],
                    },
                },
            }
        ],
        "tool_choice": "auto",
        "max_tokens": 64,
        "temperature": 0,
        "reasoning_effort": "none",
    }
    code, data, ms = _http_json(f"{base}/v1/chat/completions", tool_body, headers=oai_h, timeout=timeout)
    tcalls = ((data.get("choices") or [{}])[0].get("message") or {}).get("tool_calls") if isinstance(data, dict) else None
    ok_tool = code == 200 and bool(tcalls) and tcalls[0].get("function", {}).get("name") == "get_weather"
    checks.append({
        "name": "OpenAI Chat + Tools",
        "ok": ok_tool,
        "ms": ms,
        "detail": f"tool_call={tcalls[0]['function']['name']}({tcalls[0]['function'].get('arguments', '')})"
        if ok_tool
        else f"HTTP {code}: no valid tool_calls",
    })

    # 3. Anthropic /v1/messages (Claude Code wire)
    ant_body = {
        "model": active_model,
        "max_tokens": 16,
        "messages": [{"role": "user", "content": "Reply with OK only."}],
    }
    code, data, ms = _http_json(f"{base}/v1/messages", ant_body, headers=ant_h, timeout=timeout)
    ok_ant = code == 200 and isinstance(data, dict) and bool(data.get("content"))
    checks.append({
        "name": "Anthropic /v1/messages",
        "ok": ok_ant,
        "ms": ms,
        "detail": f"model={data.get('model')}" if ok_ant else f"HTTP {code}: {data}",
    })

    all_ok = all(c["ok"] for c in checks)
    return {
        "ok": all_ok,
        "checks": checks,
        "message": "All Agent API checks passed." if all_ok else "Some Agent API checks failed.",
    }


def _discover_running_model(port: int, api_key: str) -> tuple[str | None, int | None]:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    code, data, _ = _http_json(f"http://127.0.0.1:{port}/v1/models", headers=headers, timeout=3)
    if code == 200 and isinstance(data, dict) and data.get("data"):
        first = data["data"][0]
        return first.get("id"), first.get("max_model_len") or first.get("context_length")
    return None, None


def main(argv=None):
    p = argparse.ArgumentParser(prog="sparrow setup", description="Configure Agent Harnesses for Sparrow")
    p.add_argument("agent", choices=["dsh", "deepseek-harness", "claude", "codex", "opencode"])
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--model", default="")
    p.add_argument("--context", type=int, default=98304)
    p.add_argument("--api-key", default="")
    p.add_argument("--dry-run", action="store_true", help="Preview changes without writing files (dsh)")
    args = p.parse_args(argv)

    discovered_model, discovered_ctx = _discover_running_model(args.port, args.api_key)
    model_id = args.model or discovered_model or "unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_XS"
    ctx = discovered_ctx or args.context
    agent = "dsh" if args.agent == "deepseek-harness" else args.agent

    if agent == "dsh":
        res = apply_dsh_setup(
            f"http://127.0.0.1:{args.port}/v1",
            model_id,
            ctx,
            api_key=args.api_key,
            dry_run=args.dry_run,
        )
        print(res["message"])
        print(f"Credentials: {res['cred_path']} (SPARROW_API_KEY)")
        print("\n--- ~/.dsh/cordis.patch.yml ---")
        print(res["preview"])
        if not args.dry_run:
            print("Run DeepSeek Harness with:\n  dsh web\n  # or: dsh --profile headless \"summarize this workspace\"")
    else:
        snip = agent_snippets(args.port, model_id, ctx, args.api_key)[agent]
        print(f"=== {snip['name']} ===")
        if snip.get("cli"):
            print(f"Built-in launcher:\n  {snip['cli']}\n")
        if snip.get("run"):
            print(f"Direct command:\n{snip['run']}\n")
        if snip.get("config"):
            print(f"Config ({snip.get('config_path', '')}):\n{snip['config']}")


if __name__ == "__main__":
    main()
