#!/usr/bin/env python3
"""
Swarm Debate Engine — Multi-model debate engine with shared expert validator.

5 LLM personas debate a topic across N rounds. A 6th persona (Validator) acts
as a shared expert that fact-checks every round's output, with verification
findings injected into the next round's context.

Architecture inspired by the "shared expert" pattern from Mixture-of-Experts
models (see OpenMythos community reconstruction project).

Usage:
  python3 swarm_debate.py --topic "Should we adopt Rust for the API rewrite?"
  python3 swarm_debate.py --topic "..." --agents analyst,strategist,researcher
  python3 swarm_debate.py --topic "..." --context ./brief.md --rounds 3
  python3 swarm_debate.py --list-personas
  python3 swarm_debate.py --replay debates/2026-04-15-rust.md
"""
import argparse, json, os, sys, time, urllib.request, urllib.error
from datetime import datetime
from pathlib import Path

import yaml

# ── Paths (override with SWARM_HOME env var) ───────────────
SWARM_HOME = Path(os.environ.get("SWARM_HOME", "./swarm")).expanduser().resolve()
CONFIG_PATH = SWARM_HOME / "config.yaml"
PERSONAS_PATH = SWARM_HOME / "personas.yaml"
DEBATES_DIR = SWARM_HOME / "debates"

# ── Config & Persona Loading ───────────────────────────────
def load_config():
    if not CONFIG_PATH.exists():
        print(f"Config not found: {CONFIG_PATH}"); sys.exit(1)
    return yaml.safe_load(CONFIG_PATH.read_text())

def load_personas():
    if not PERSONAS_PATH.exists():
        print(f"Personas not found: {PERSONAS_PATH}"); sys.exit(1)
    return yaml.safe_load(PERSONAS_PATH.read_text())

def resolve_provider(provider_name, config):
    """Resolve provider config, pulling API key from env."""
    providers = config.get("providers", {})
    p = providers.get(provider_name, {})
    key_env = p.get("api_key_env", "")
    api_key = p.get("api_key", os.environ.get(key_env, ""))
    return {
        "base_url": p.get("base_url", ""),
        "api_key": api_key,
        "default_model": p.get("default_model", ""),
    }

# ── Generic OpenAI-compatible API call ─────────────────────
def call_llm(base_url, api_key, model, system_prompt, user_prompt, timeout=90):
    """Send request to one LLM. All providers are OpenAI-compatible."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": 4096,
        "temperature": 0.8,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    if "openrouter" in base_url:
        headers["HTTP-Referer"] = "https://github.com/capitansuat/swarm-debate"
        headers["X-Title"] = "Swarm Debate Engine"

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            result = json.loads(resp.read())
            content = result.get("choices", [{}])[0].get("message", {}).get("content")
            if not content:
                return {"content": "", "tokens_in": 0, "tokens_out": 0,
                        "error": "Empty response (model thinking budget exceeded?)"}
            usage = result.get("usage", {})
            return {
                "content": content,
                "tokens_in": usage.get("prompt_tokens", 0),
                "tokens_out": usage.get("completion_tokens", 0),
                "error": None,
            }
    except (urllib.error.URLError, urllib.error.HTTPError) as e:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": str(e)[:200]}
    except Exception as e:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": str(e)[:200]}

def call_ollama_subprocess(model, system_prompt, user_prompt, timeout=120):
    """Ollama via subprocess (when API not available)."""
    import subprocess, re
    full_prompt = f"[SYSTEM]\n{system_prompt}\n\n[USER]\n{user_prompt}"
    try:
        r = subprocess.run(
            ["ollama", "run", model], input=full_prompt,
            capture_output=True, text=True, timeout=timeout
        )
        out = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', r.stdout).strip()
        if r.returncode == 0 and out:
            return {"content": out, "tokens_in": 0, "tokens_out": 0, "error": None}
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": r.stderr[:200]}
    except subprocess.TimeoutExpired:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": "Ollama timeout"}
    except FileNotFoundError:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": "Ollama CLI not found"}

def call_codex_cli(system_prompt, user_prompt, model="gpt-5.4", timeout=120):
    """OpenAI via Codex CLI (OAuth login, no API key needed)."""
    import subprocess
    full_prompt = f"{system_prompt}\n\n---\n{user_prompt}"
    try:
        r = subprocess.run(
            ["codex", "exec", "--skip-git-repo-check", "-"],
            input=full_prompt, capture_output=True, text=True,
            timeout=timeout, cwd="/tmp"
        )
        if r.returncode != 0:
            return {"content": "", "tokens_in": 0, "tokens_out": 0,
                    "error": f"Codex: {r.stderr[:200]}"}
        out = r.stdout.strip()
        # Parse Codex output format: extract content between markers
        lines = out.split("\n")
        capture, result = False, []
        for l in lines:
            if l.strip() == "codex": capture = True; continue
            if "tokens used" in l: capture = False; continue
            if capture: result.append(l)
        content = "\n".join(result).strip() or out
        return {"content": content, "tokens_in": 0, "tokens_out": 0, "error": None}
    except subprocess.TimeoutExpired:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": "Codex timeout"}
    except FileNotFoundError:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": "Codex CLI not found"}

def call_gemini_cli(system_prompt, user_prompt, model="gemini-2.5-pro", timeout=600):
    """Gemini via CLI (OAuth login, ~/.npm-global/bin/gemini). Same pattern as Codex."""
    import subprocess
    full_prompt = f"{system_prompt}\n\n---\n{user_prompt}"
    gemini_bin = os.path.expanduser("~/.npm-global/bin/gemini")
    try:
        r = subprocess.run(
            [gemini_bin, "-m", model, "-p", full_prompt],
            capture_output=True, text=True,
            timeout=timeout, cwd="/tmp"
        )
        if r.returncode != 0:
            return {"content": "", "tokens_in": 0, "tokens_out": 0,
                    "error": f"Gemini: {r.stderr[:200]}"}
        out = r.stdout.strip()
        # Gemini CLI output is plain text; filter warning lines
        lines = [l for l in out.split("\n")
                 if not l.startswith("[WARN]") and not l.startswith("Loaded")]
        content = "\n".join(lines).strip() or out
        return {"content": content, "tokens_in": 0, "tokens_out": 0, "error": None}
    except subprocess.TimeoutExpired:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": "Gemini CLI timeout"}
    except FileNotFoundError:
        return {"content": "", "tokens_in": 0, "tokens_out": 0, "error": "Gemini CLI not found"}

# OpenRouter free model fallback chain (used when primary 429s)
OPENROUTER_FALLBACK = [
    "meta-llama/llama-3.3-70b-instruct:free",
    "nvidia/nemotron-3-super-120b-a12b:free",
]

def dispatch_agent(agent, system_prompt, user_prompt, config, timeout=90):
    """Dispatch a single request to one agent, picking the right path per provider.
    Includes fallback chains for graceful degradation."""
    provider_name = agent["provider"]
    model = agent.get("model", "")
    prov = resolve_provider(provider_name, config)
    if not model:
        model = prov["default_model"]

    # ── Ollama: API → subprocess fallback
    if provider_name == "ollama":
        result = call_llm(prov["base_url"], prov["api_key"], model,
                          system_prompt, user_prompt, timeout)
        if result["error"] and "Connection refused" in result["error"]:
            return call_ollama_subprocess(model, system_prompt, user_prompt, timeout)
        return result

    # ── OpenAI: API key if set, else Codex CLI (OAuth login)
    if provider_name == "openai":
        if prov["api_key"]:
            return call_llm(prov["base_url"], prov["api_key"], model,
                            system_prompt, user_prompt, timeout)
        return call_codex_cli(system_prompt, user_prompt, model, timeout)

    # ── Perplexity: API key if set, else Gemini CLI fallback
    if provider_name == "perplexity":
        if prov["api_key"]:
            result = call_llm(prov["base_url"], prov["api_key"], model,
                              system_prompt, user_prompt, timeout)
            if not result["error"]:
                return result
            print(f"\n    Perplexity error, falling back to Gemini CLI...",
                  end=" ", flush=True)
        gem = resolve_provider("gemini", config)
        return call_gemini_cli(system_prompt, user_prompt,
                               gem["default_model"] or "gemini-2.5-pro", timeout)

    # ── OpenRouter: free model fallback chain on rate limits
    if provider_name == "openrouter":
        if not prov["api_key"]:
            return {"content": "", "tokens_in": 0, "tokens_out": 0,
                    "error": "OpenRouter API key not set"}
        chain = [model] + [m for m in OPENROUTER_FALLBACK if m != model]
        for fallback_model in chain:
            result = call_llm(prov["base_url"], prov["api_key"], fallback_model,
                              system_prompt, user_prompt, timeout)
            if not result["error"]:
                return result
            if "429" in str(result["error"]):
                print(f"\n    {fallback_model} rate limited, trying next...",
                      end=" ", flush=True)
                continue
            return result
        return {"content": "", "tokens_in": 0, "tokens_out": 0,
                "error": "OpenRouter: all models rate limited"}

    # ── Gemini: CLI only (OAuth login). REST/API key path removed.
    if provider_name == "gemini":
        result = call_gemini_cli(system_prompt, user_prompt, model, timeout)
        if not result["error"]:
            return result
        # Pro failed → flash fallback
        if "pro" in model:
            fallback = model.replace("pro", "flash")
            print(f"\n    {model} error, {fallback} fallback...", end=" ", flush=True)
            return call_gemini_cli(system_prompt, user_prompt, fallback, timeout)
        return result

    # ── Other providers: direct API call
    if not prov["api_key"]:
        return {"content": "", "tokens_in": 0, "tokens_out": 0,
                "error": f"{provider_name} API key not set"}
    return call_llm(prov["base_url"], prov["api_key"], model,
                     system_prompt, user_prompt, timeout)

# ── Debate Engine ──────────────────────────────────────────
def build_round_prompt(topic, context, round_num, prev_responses):
    """Build user prompt for each round, including summary of previous round."""
    validator_notes = (prev_responses.get("__validator_flag__") or "").strip()

    prompt = f"## Debate Topic\n{topic}\n"
    if context:
        prompt += f"\n## Context\n{context[:3000]}\n"

    if round_num == 1:
        prompt += "\n## Task\nState your position on this topic."
        prompt += "\nGive a clear thesis with reasons listed."
        prompt += "\nMaximum 300 words."
    else:
        prompt += f"\n## Round {round_num} — What was said in the previous round\n"
        for name, resp in prev_responses.items():
            if name == "__validator_flag__":
                continue
            trimmed = resp[:600] + ("..." if len(resp) > 600 else "")
            prompt += f"\n### {name}:\n{trimmed}\n"
        prompt += "\n## Task\nEvaluate the other participants' arguments."
        prompt += "\nUpdate or defend your position. State if you changed your mind and why."
        prompt += "\nMaximum 300 words."
        if validator_notes:
            prompt += "\n## Verification findings from previous round\n"
            prompt += f"{validator_notes}\n"
            prompt += (
                "\nTake these into account. Do NOT use claims marked [FAIL]. "
                "Treat [WARN] claims with skepticism."
            )
    return prompt

def run_debate(topic, agents_list, config, personas, context=None, max_rounds=None):
    """Main debate loop."""
    defaults = config.get("defaults", {})
    max_rounds = max_rounds or defaults.get("max_rounds", 3)
    timeout = defaults.get("timeout_per_agent", 600)

    # Prepare validator agent (separated from main agents)
    validator_agent = None
    validator_persona = personas.get("validator")
    if validator_persona:
        validator_agent = {
            "id": "validator",
            "name": validator_persona["name"],
            "role": validator_persona["role"],
            "system": validator_persona["system"].strip(),
            "provider": validator_persona.get("default_provider", "openai"),
            "model": validator_persona.get("default_model", ""),
        }
    else:
        print("  Validator persona not found, verification step will be skipped")

    agents = []
    for name in agents_list:
        if name == "validator":
            continue
        persona = personas.get(name)
        if not persona:
            print(f"  Persona not found: {name}, skipping"); continue
        agents.append({
            "id": name,
            "name": persona["name"],
            "role": persona["role"],
            "system": persona["system"].strip(),
            "provider": persona.get("default_provider", "ollama"),
            "model": persona.get("default_model", ""),
        })
    if len(agents) < 2:
        print("At least 2 agents required"); sys.exit(1)

    # Session setup
    session_id = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    slug = "".join(c if c.isalnum() or c == "-" else "-" for c in topic[:40].lower()).strip("-")
    log_path = DEBATES_DIR / f"{session_id}-{slug}.md"

    print(f"\nSwarm Debate Engine")
    print(f"   Topic: {topic}")
    print(f"   Agents: {', '.join(a['name'] for a in agents)}")
    print(f"   Rounds: {max_rounds}")
    print(f"   Log: {log_path.name}\n")

    log_lines = [
        f"---\ntype: swarm-debate\ntopic: \"{topic}\"\n"
        f"agents: [{', '.join(a['id'] for a in agents)}]\n"
        f"rounds: {max_rounds}\ndate: {datetime.now().isoformat()}\n"
        f"status: running\n---\n",
        f"# Swarm Debate: {topic}\n",
    ]
    if context:
        log_lines.append(f"> **Context:** {context[:200]}...\n")

    all_rounds = []
    prev_responses = {}

    for rnd in range(1, max_rounds + 1):
        print(f"-- Round {rnd}/{max_rounds} {'-'*40}")
        round_data = {"round": rnd, "responses": []}
        log_lines.append(f"\n## Round {rnd}\n")
        user_prompt = build_round_prompt(topic, context, rnd, prev_responses)
        current_responses = {}

        # Each persona speaks in turn
        for agent in agents:
            t0 = time.time()
            print(f"  {agent['name']} ({agent['provider']}:{agent['model'] or '?'})...",
                  end=" ", flush=True)
            result = dispatch_agent(agent, agent["system"], user_prompt, config, timeout)
            dur = round(time.time() - t0, 1)

            if result["error"]:
                print(f"FAIL {result['error']}")
                current_responses[agent["name"]] = f"[ERROR: {result['error']}]"
                log_lines.append(f"### {agent['name']} ({agent['provider']})\n"
                                 f"Error: {result['error']}\n")
            else:
                tok = result["tokens_in"] + result["tokens_out"]
                print(f"OK {dur}s ~{tok} token")
                current_responses[agent["name"]] = result["content"]
                log_lines.append(
                    f"### {agent['name']} ({agent['provider']}/{agent.get('model','')})\n"
                    f"*{dur}s | ~{tok} token*\n\n{result['content']}\n"
                )
            round_data["responses"].append({
                "agent": agent["name"],
                "provider": agent["provider"],
                "content": result["content"],
                "error": result["error"],
                "duration_s": dur,
            })

        # Validator step (shared expert): runs after all personas, fact-checks the round
        validator_output = ""
        if validator_agent:
            validator_prompt = "What was said in this round:\n\n"
            validator_prompt += "\n\n".join(
                f"### {name}\n{resp}" for name, resp in current_responses.items()
            )
            validator_prompt += "\n\nVerify."

            t0 = time.time()
            print(f"  {validator_agent['name']} "
                  f"({validator_agent['provider']}:{validator_agent['model'] or '?'})...",
                  end=" ", flush=True)
            validator_result = dispatch_agent(
                validator_agent, validator_agent["system"], validator_prompt, config, timeout
            )
            validator_dur = round(time.time() - t0, 1)

            log_lines.append(f"### Validator (Round {rnd})\n")
            if validator_result["error"]:
                print(f"FAIL {validator_result['error']}")
                log_lines.append(f"Error: {validator_result['error']}\n")
            else:
                validator_tok = validator_result["tokens_in"] + validator_result["tokens_out"]
                validator_output = validator_result["content"]
                print(f"OK {validator_dur}s ~{validator_tok} token")
                log_lines.append(f"{validator_output}\n")
            round_data["validator"] = {
                "agent": validator_agent["name"],
                "provider": validator_agent["provider"],
                "content": validator_output,
                "error": validator_result["error"],
                "duration_s": validator_dur,
            }
            current_responses["__validator_flag__"] = validator_output

        prev_responses = current_responses
        all_rounds.append(round_data)
        # Persist log after each round (crash-safe)
        log_path.write_text("\n".join(log_lines), encoding="utf-8")

    # ── Final synthesis section (for downstream LLM to consume) ──
    log_lines.append("\n---\n")
    log_lines.append("## Synthesis Brief\n")
    log_lines.append("### Final Round Positions\n")
    for name, resp in prev_responses.items():
        if name == "__validator_flag__":
            continue
        log_lines.append(f"**{name}:** {resp[:500]}\n")

    validator_summary = (prev_responses.get("__validator_flag__") or "").strip()
    if validator_summary:
        log_lines.append("\n### Final Round Verification Findings\n")
        log_lines.append(f"{validator_summary}\n")

    log_lines.append("\n### Synthesis Request\n")
    log_lines.append(
        "> Analyze this debate. Extract:\n"
        "> 1. **Consensus points** — what all agents agreed on\n"
        "> 2. **Divergence points** — unresolved disagreements\n"
        "> 3. **Strongest arguments** — from each side\n"
        "> 4. **Confidence score** — low/medium/high with rationale\n"
        "> 5. **Recommended action** — data-driven\n"
    )

    log_lines[0] = log_lines[0].replace("status: running", "status: completed")
    log_path.write_text("\n".join(log_lines), encoding="utf-8")

    total_tokens = sum(
        r.get("tokens_in",0) + r.get("tokens_out",0)
        for rd in all_rounds for r in rd.get("responses",[])
        if not r.get("error")
    )
    print(f"\n{'='*50}")
    print(f"Debate complete!")
    print(f"   Rounds: {max_rounds}")
    print(f"   Total tokens: ~{total_tokens:,}")
    print(f"   Log: {log_path}")
    print(f"{'='*50}\n")

    # JSON log for programmatic access
    json_path = log_path.with_suffix(".json")
    json_data = {
        "id": session_id, "topic": topic,
        "agents": [{"id": a["id"], "name": a["name"], "provider": a["provider"],
                     "model": a.get("model","")} for a in agents],
        "rounds": all_rounds,
        "total_tokens": total_tokens,
        "started_at": session_id,
        "finished_at": datetime.now().isoformat(),
    }
    json_path.write_text(json.dumps(json_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(log_path)

# ── CLI Entry Point ────────────────────────────────────────
def main():
    p = argparse.ArgumentParser(
        description="Swarm Debate Engine — Multi-model debate with shared expert validator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python3 swarm_debate.py --topic "Should we adopt Rust for the API rewrite?"
  python3 swarm_debate.py --topic "..." --agents analyst,strategist,researcher --rounds 3
  python3 swarm_debate.py --topic "..." --context ./brief.md
  python3 swarm_debate.py --list-personas
  python3 swarm_debate.py --replay debates/2026-04-15-rust.md

Set SWARM_HOME env var to point at your config directory (default: ./swarm)"""
    )
    p.add_argument("--topic", "-t", help="Debate topic")
    p.add_argument("--agents", "-a", default="analyst,strategist,devils_advocate,researcher",
                   help="Comma-separated persona IDs (default: 4-agent team)")
    p.add_argument("--context", "-c", help="Context file (path to markdown/text)")
    p.add_argument("--rounds", "-r", type=int, help="Maximum number of rounds")
    p.add_argument("--list-personas", action="store_true", help="List available personas")
    p.add_argument("--replay", help="Show a previous debate log")
    p.add_argument("--dry-run", action="store_true", help="Show plan, do not execute")
    args = p.parse_args()

    config = load_config()
    personas = load_personas()

    if args.list_personas:
        print(f"\n{'Persona':<18} {'Name':<20} {'Provider':<12} {'Model':<30} Role")
        print("-" * 95)
        items = []
        if "validator" in personas:
            items.append(("validator", personas["validator"]))
        items.extend((pid, pdata) for pid, pdata in personas.items() if pid != "validator")
        for pid, p in items:
            print(f"{pid:<18} {p['name']:<20} {p.get('default_provider','?'):<12} "
                  f"{p.get('default_model','?'):<30} {p['role']}")
        return

    if args.replay:
        rp = DEBATES_DIR / args.replay if not Path(args.replay).is_absolute() else Path(args.replay)
        if rp.exists():
            print(rp.read_text(encoding="utf-8"))
        else:
            print(f"Log not found: {rp}")
        return

    if not args.topic:
        p.print_help(); return

    context = None
    if args.context:
        ctx_path = Path(args.context).expanduser()
        if ctx_path.exists():
            context = ctx_path.read_text(encoding="utf-8")[:4000]
            print(f"  Context loaded: {ctx_path.name} ({len(context)} chars)")
        else:
            print(f"  Context file not found: {ctx_path}")

    agents_list = [a.strip() for a in args.agents.split(",")]

    if args.dry_run:
        print(f"\nDRY RUN")
        print(f"   Topic: {args.topic}")
        print(f"   Agents: {agents_list}")
        print(f"   Rounds: {args.rounds or config['defaults']['max_rounds']}")
        gemini_bin = os.path.expanduser("~/.npm-global/bin/gemini")
        for name in agents_list:
            persona = personas.get(name)
            if persona:
                pname = persona.get("default_provider", "ollama")
                prov = resolve_provider(pname, config)
                if pname == "gemini":
                    status = "OK Gemini CLI" if os.path.exists(gemini_bin) else "MISSING CLI"
                elif prov["api_key"]:
                    status = "OK API key"
                elif pname == "openai":
                    import shutil
                    status = "OK Codex CLI" if shutil.which("codex") else "MISSING KEY+CLI"
                elif pname == "perplexity":
                    status = "Gemini CLI fallback" if os.path.exists(gemini_bin) else "MISSING KEY"
                else:
                    status = "MISSING KEY"
                print(f"   -> {persona['name']} ({pname}) {status}")
            else:
                print(f"   -> Persona missing: {name}")
        return

    DEBATES_DIR.mkdir(parents=True, exist_ok=True)
    log_path = run_debate(
        topic=args.topic,
        agents_list=agents_list,
        config=config,
        personas=personas,
        context=context,
        max_rounds=args.rounds,
    )
    print(f"Synthesis hint: have an LLM read this log and synthesize -> {log_path}")

if __name__ == "__main__":
    main()
