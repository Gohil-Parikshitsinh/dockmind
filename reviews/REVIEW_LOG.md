# REVIEW_LOG.md — Team Lead review history

One line per review: `date time | TASK-ID | SDE | verdict | commit | note`

2026-12-28 | P3-1 | sde-core | APPROVED | f7539e0 | telemetry fusion: nearest-match (10s gap), zone fallback, confidence factors — 14 new tests, 80 passed total
2026-12-28 | P4-1 | sde-agent | APPROVED | 799c862 | LLM provider chain (Gemini->Groq->OpenRouter) + JSON cache + fallback, never raises — 12 new tests, 92 passed total; TL fixed stale .gitignore cache path
2026-12-28 | P3-2 | sde-core | APPROVED | 5256c60 | entity memory: signature + secondary-similarity vehicle re-ID, person zone-link, time-based dwell/visit/exit, site.yaml status — 14 new tests, 106 passed total
2026-12-28 | P3-4 | sde-core | APPROVED | 08041bb | activity logger: LogLine on new-entity/new-visit boundary, keyed off visit_count (not raw enter events, which memory.py also emits on same-visit zone re-entry) — 7 new tests incl. exact F150 12:00 string, 113 passed total
