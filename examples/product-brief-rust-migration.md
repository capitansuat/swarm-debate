# Example: Product decision brief

We are deciding whether to migrate our public REST API from Node.js (Express) to Rust (Axum).

## Current state

- ~50,000 requests/min peak load
- p99 latency: 180ms
- Engineering team: 8 backend engineers, 1 with prior Rust experience
- Codebase: 65,000 lines of TypeScript across 23 services

## Context

- Customer complaints about latency increased 40% over the last quarter
- AWS bill is $42k/month for the API tier alone
- We have a hiring freeze in effect for the next 12 months
- Two competitors recently announced sub-50ms p99 commitments
