# Example topics

These topics work well as a smoke test for the engine. Each one should produce a useful debate in 3 rounds.

## Decision-making
- "Should we adopt Rust for our API rewrite, given a 40% latency complaint increase?"
- "Should our 8-person engineering team stop pair programming?"
- "Is a 4-day work week a good fit for a 30-person SaaS company?"

## Forecasting
- "Will the EU AI Act materially affect open-source LLM development by 2027?"
- "Will Rust overtake Go in cloud-native infrastructure within 5 years?"

## Investigation
- "What is the current consensus on the security implications of model context protocol (MCP)?"
- "How effective have GDPR enforcement actions been against US tech companies as of 2026?"

## Tips for good topics

- **Specific is better than general.** "Should we use TypeScript?" is too vague. "Should we migrate our 65kLOC TypeScript backend to Rust?" gives the agents concrete material.
- **Disagreement-amenable is better than factual.** "What is the capital of France?" produces no debate. "Is remote work better for productivity?" produces a real one.
- **Forecasting topics need a date.** "Will X happen?" is open-ended. "Will X happen by end of 2027?" lets the validator catch impossible-yet claims.
- **Pair with a context document** when the topic depends on internal facts. Use `--context ./brief.md`.
