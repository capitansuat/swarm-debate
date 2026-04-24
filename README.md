# Swarm Debate Engine

> Multi-model debate engine where different LLMs argue from different perspectives, while a separate "validator" LLM fact-checks each round in real time.

When you ask one LLM a question, you get one answer. When you ask five LLMs the same question, you get five answers and no way to tell which is right. This project does something different: it makes the LLMs **debate each other**, and adds a sixth model whose only job is to fact-check what the others just said. The validator's findings are injected into the next round, so the debaters can correct course mid-conversation.

The architecture is borrowed from a pattern in Mixture-of-Experts research called the **shared expert** — one expert that always runs alongside the routed experts, regardless of input. Here the "shared expert" is a fact-checker that runs every round.

## Why

LLMs hallucinate, especially when asked about current events, specific numbers, or recent news. Adding more LLMs to the conversation does not fix this; it can make it worse, because they will confidently agree on wrong answers ([sycophancy](https://arxiv.org/abs/2308.03958)).

A dedicated validator with web search access, running every round, catches:

- Fabricated sources ("according to a Bloomberg report dated May 25" — when today is April 24)
- Wrong numbers ("the company has 50,000 employees" — actually 12,000)
- Future-dated claims masquerading as facts
- Logical contradictions between agents

Test results from a real debate run (a 4-persona × 3-round geopolitical forecasting question, April 2026): without the validator, 2 out of 12 agent claims contained fabricated sources or future-dated reports. With the validator running and its findings injected into the next round, 0 fabrications survived to the final synthesis.

## Quick start

```bash
git clone https://github.com/capitansuat/swarm-debate.git
cd swarm-debate
pip install -r requirements.txt

# Set up your config directory (defaults to ./swarm)
mkdir -p swarm/debates
cp src/config.yaml swarm/
cp src/personas.yaml swarm/

# Run a debate
python3 src/swarm_debate.py \
  --topic "Should we adopt Rust for the API rewrite?" \
  --agents analyst,strategist,devils_advocate,researcher \
  --rounds 3
```

Output goes to `swarm/debates/{timestamp}-{slug}.md` (and `.json` for programmatic use).

## How it works (5 minutes)

The engine runs a debate in **N rounds**. Each round has two phases:

1. **Speaking phase**: Each persona (Analyst, Strategist, Devil's Advocate, Researcher, etc.) generates a response to the topic. From round 2 onwards, they see what others said in the previous round.

2. **Validation phase**: A separate Validator persona reads everyone's responses, identifies factual claims (numbers, dates, sources, events), and verifies each one with web search. Output format:
   - `[OK]` — verified, source URL attached
   - `[WARN]` — suspect, reason given
   - `[FAIL]` — fabricated or wrong, correction provided

The validator's findings go into the next round's prompt with explicit instructions: "Do NOT use claims marked [FAIL]. Treat [WARN] claims with skepticism."

After the final round, the log file ends with a synthesis prompt designed to be consumed by another LLM (or a human) to produce the final answer. The synthesis prompt asks for: consensus points, divergence points, strongest arguments, confidence score, and recommended action.

## Personas

Six roles ship by default. Each is one YAML entry in `personas.yaml`:

| Persona | Suggested provider type | Role |
|---|---|---|
| Analyst | Local model (fast, cheap) | Data and metrics focus |
| Strategist | Long-context reasoning model | Long-term, systemic view |
| Devil's Advocate | Strong reasoning model | Steel-man counter-arguments |
| Researcher | Reasoning model with web search | Current data with source URLs |
| Contrarian | Open-weights / free tier | Outside-the-box angles |
| **Validator** | Reasoning model with web search | Fact-checks every round |

The shipped `personas.yaml` has working defaults you can run immediately, but **the model and provider for each persona are entirely your choice**. Edit `personas.yaml` to point at whatever you have access to: hosted APIs, local models, CLI tools, anything that fits the dispatcher pattern. Add new personas by following the same shape.

## Provider support

The dispatcher supports five provider categories out of the box. **Which provider you pick for each persona, and how you authenticate to it, is entirely your call.** The dispatcher provides graceful fallback patterns where they make sense:

| Provider | Path | Auth options |
|---|---|---|
| Ollama | HTTP (local) → subprocess fallback | none (localhost) |
| OpenAI | HTTP API → CLI subprocess fallback | env var, or OAuth-based CLI tool |
| Gemini | CLI subprocess (default) | OAuth-based CLI tool, or env var for REST |
| Perplexity | HTTP API → Gemini fallback | env var |
| OpenRouter | HTTP API + free model fallback chain | env var |

The "CLI fallback" pattern means: if you do not set an API key for OpenAI or Gemini, the dispatcher will try to use a local CLI tool (Codex CLI, Gemini CLI) that can authenticate via your browser-based account login. This is convenient if you already pay for a chat subscription and want to reuse that access instead of getting a separate API key — but it's optional. Setting an API key takes priority and works the same as any standard OpenAI-compatible client.

If you want to add a provider that isn't listed, copy one of the existing branches in `dispatch_agent()` and follow the same shape. Anything that speaks an OpenAI-compatible chat completions endpoint will work with `call_llm()` directly.

## Setup

### Required

- Python 3.9+ with `pyyaml`
- At least two LLM providers reachable from your machine (otherwise there is no debate to have)
- Whatever credentials those providers require (API keys via env vars, CLI tools via their own login flows, or local model servers)

### Common setups people use

You don't need all of these. Pick what you have access to and edit `personas.yaml` to match.

- **All API keys**: Set `OPENAI_API_KEY`, `GEMINI_API_KEY`, `PERPLEXITY_API_KEY`, `OPENROUTER_API_KEY` as needed. The HTTP path is used for everything.
- **Mostly CLI tools**: If you have OAuth-based CLI tools installed (e.g. Codex CLI for OpenAI, Gemini CLI for Google), the dispatcher will use them when the corresponding API key is not set. Useful if you already pay for a chat subscription and want to reuse it.
- **Mostly local**: Run [Ollama](https://ollama.ai) and pull a few models. Point most personas at `provider: ollama`. Add one cloud provider for the Researcher and Validator if you want web-search-grounded fact-checking.
- **Hybrid**: Local for cheap personas (Analyst), cloud for the heavy hitters (Validator, Researcher). This is what most setups end up looking like.

### Environment variables

Only set what you actually need:

```bash
# OpenAI-compatible providers — set whichever you use
export OPENAI_API_KEY="..."
export GEMINI_API_KEY="..."
export PERPLEXITY_API_KEY="..."
export OPENROUTER_API_KEY="..."

# Optional: where the engine looks for config and writes debates
export SWARM_HOME="$HOME/swarm"   # defaults to ./swarm
```

Anything you don't set is simply skipped. The dispatcher only complains when a persona's provider has no working path at all (no API key AND no CLI fallback available).

### Picking models

The shipped `personas.yaml` lists model names that work as a starting point but **you should change these to match what your account actually has access to**. Cloud model availability changes frequently and varies by region/tier. Run `--dry-run` after editing to see which providers the dispatcher considers reachable for each persona.

## Common commands

```bash
# List available personas
python3 src/swarm_debate.py --list-personas

# Dry-run: check that all configured providers are reachable
python3 src/swarm_debate.py \
  --topic "test" \
  --agents analyst,strategist,researcher \
  --dry-run

# Pass a context document
python3 src/swarm_debate.py \
  --topic "Should we ship feature X?" \
  --context ./product-brief.md \
  --rounds 3

# Replay a previous debate log
python3 src/swarm_debate.py --replay debates/2026-04-24-rust.md
```

## Debate output

Each debate produces two files:

- `debates/{timestamp}-{slug}.md` — human-readable log with all rounds, validator findings, and a synthesis prompt at the end
- `debates/{timestamp}-{slug}.json` — same data structured for programmatic consumption

The Markdown file ends with a section called **Synthesis Brief** that includes final positions, validator findings, and a synthesis request. Pipe it into a strong reasoning model (Claude, GPT-5, Gemini Pro) for the final decision.

## Architecture

### The shared expert pattern

The Validator persona is structurally separate from the debating agents. It does not appear in the debate transcript that other agents see in subsequent rounds; instead, only its **findings** (the [OK] / [WARN] / [FAIL] markers with sources) are injected.

This is the same pattern used in some Mixture-of-Experts language models, where one "shared" expert always runs alongside the K experts selected by the router for a given token. The shared expert handles general competence; the routed experts handle specialization. Here, the routed experts are the personas (each specialized in a viewpoint), and the shared expert is verification.

The architectural choice has three benefits:

1. **Single responsibility.** A persona that both argues and fact-checks does worse at both. Separating the roles improves output quality measurably.
2. **Asynchrony potential.** Because the validator does not depend on persona output ordering, future versions can run it in parallel with the next round's debate.
3. **Observability.** The validator's findings are explicitly labeled in the log, making it easy to audit which claims were caught and which slipped through.

### Provider fallback chains

The dispatcher (`dispatch_agent` in `swarm_debate.py`) implements graceful degradation:

```
OpenAI:     API key set → REST API
            else        → CLI tool fallback (if installed)

Gemini:     CLI tool by default
            REST API supported via env var (rate-limited free tier)
            Pro model fails → flash model fallback

Perplexity: API key set → REST API
            else        → Gemini fallback

OpenRouter: Primary model → free model fallback chain on 429

Ollama:     HTTP API → subprocess fallback on connection refused
```

The Gemini path defaults to the CLI subprocess rather than the REST API because the REST API's free tier is heavily rate-limited and the paid tier requires billing setup. If you have a paid Gemini API key configured properly, you can route through it by editing the `gemini` branch of `dispatch_agent()` to prefer the HTTP path.

### Performance numbers

Sample run: 4-persona × 3-round debate with validator, on a forecasting topic that required current web research. Per-persona round time ranges (your numbers will differ heavily based on model choice and reasoning effort settings):

| Persona | Provider category | Round time |
|---|---|---|
| Analyst | Local model (Ollama, ~4B params) | 55-60s |
| Strategist | Hosted reasoning model (no web search) | 35s |
| Devil's Advocate | Hosted reasoning model, high effort | 70-105s |
| Researcher | Hosted reasoning model + web search | 100-175s |
| Validator | Hosted reasoning model + web search | 310-350s |

Total run time: ~30 minutes for 3 rounds. The Validator dominates the wall clock because it processes all persona outputs and does web searches per claim.

If you need this faster, options include:

- Lower the reasoning effort on whichever provider you use for the Validator
- Run the validator only on the final round instead of every round (small code change)
- Use a faster model for the Researcher (some providers offer sub-10s grounded search at the cost of more fabrication risk)
- Run personas in parallel within each round (not currently implemented; would require care around the validator step)

### Hard limits and known issues

- **Validator timeouts**: With high reasoning effort and several personas to check, the validator can hit the 900s timeout. Increase `timeout_per_agent` in `config.yaml` if you see this consistently.
- **Token tracking returns 0** for CLI-based providers (Codex, Gemini, Ollama subprocess). Most CLIs do not expose token counts. Use the provider's own usage dashboard for cost tracking.
- **Sequential execution**: All persona calls in a round run sequentially, not in parallel. A round takes the sum of individual times. Parallel execution would require careful handling of validator dependencies.
- **No retries on transient errors**: If a provider returns a 5xx or network error mid-debate, that persona's output is skipped for that round. The debate continues with the remaining agents.

## Design notes

A few decisions that look small but matter.

**Why separate the validator from the personas?** The simplest version of this engine had one persona ("Researcher") whose system prompt asked it to both contribute arguments and verify other agents' claims. Output quality on both axes dropped: arguments became hedged, validations became cursory. Splitting the role into two personas with disjoint prompts (one debates, one only verifies) measurably improved both.

**Why does the validator's output get filtered out of the next round's transcript?** Because if other agents see the validator's full text, they will quote it and treat the validator as a peer instead of a referee. Only the structured findings (the [OK]/[WARN]/[FAIL] lines) are injected, with explicit instructions on how to use them.

**Why CLI subprocesses are supported alongside REST APIs?** Some providers ship official CLI tools that authenticate against the same paid subscription you might already use for chat (e.g. Codex CLI, Gemini CLI). For high-reasoning workloads, this can be cheaper than per-token API billing while exposing the same models. The dispatcher supports both paths so you can pick whatever billing model suits you. The trade-offs of the CLI path: subprocess overhead (a few hundred ms), no token counts in the response, and tighter coupling to the host machine.

**Why does the default round count default to 3 instead of 5?** Most debates converge by round 3. Rounds 4-5 mostly produce restatements. If you need more depth, raise it explicitly.

## Roadmap

These are not yet implemented. They are listed in the order I would add them.

1. **Loop index conditioning** — make personas behave differently in round 1 (exploration), round 2 (contradiction-seeking), round 3 (decision). Inspired by the loop index embedding pattern in recurrent transformer research.
2. **Adaptive halting** — detect convergence (cosine similarity between rounds, or "no new claims" signal from validator) and stop early.
3. **Async validator** — run validation in parallel with the next round, instead of blocking.
4. **Multi-validator cross-check** — two validators using different models, flag when they disagree.
5. **Persona reliability metrics** — accumulate `[FAIL]` counts per persona per debate to surface which models hallucinate most often in your specific domain.

## Acknowledgements

The shared-expert validator pattern was inspired by reading the [OpenMythos](https://github.com/kyegomez/OpenMythos) repository, a community reconstruction of a hypothetical Mixture-of-Experts language model. OpenMythos is itself speculative reverse-engineering and not an official project; the *architectural* idea (one expert always running alongside routed experts) is the part this project borrows. None of OpenMythos's specific code or claims are inherited here.

Related research worth reading:
- [Switch Transformers](https://arxiv.org/abs/2101.03961) — the original MoE-with-routing paper
- [DeepSeekMoE](https://arxiv.org/abs/2401.06066) — introduces the shared expert concept formally
- [Universal Transformers](https://arxiv.org/abs/1807.03819) — recurrent transformer pattern (relevant for the planned loop index work)

## License

MIT — see [LICENSE](LICENSE).

## Contributing

Issues and PRs welcome. Before opening a PR, please run a debate on a topic of your choice and attach the resulting log so I can see how the change affects output quality. Sample topics in `examples/`.
