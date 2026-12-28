# dockmind — Drone Security Analyst Agent

A prototype agent that watches a fixed property through a docked drone: it ingests simulated
telemetry and video-frame descriptions, recognises objects and activity with context, raises
security/safety alerts from explainable rules, and indexes every frame so it can be queried by
time, zone or object. Built for the FlytBase Agentic AI Engineer hiring assignment. See
`SPEC.md`, `ARCHITECTURE.md` and `SCHEMA.md` for the full design.

## Running the tests

```bash
pip install -r requirements.txt
pytest -q
```
