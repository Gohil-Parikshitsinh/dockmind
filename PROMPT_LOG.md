### Phase 1 Master — Guardrail triggered: missing source files — 2026-12-28
**What happened:** The Phase 1 master agent found the repo empty and stopped,
offering to draft the spec files itself or infer requirements without the PDF.
**Why it stopped:** My prompt's guardrail: "If the PDF or a source-of-truth
file is missing, stop and ask the user for that exact file."
**My decision:** Rejected the "draft from scratch" options, because they would
replace the already-reviewed SPEC/ARCHITECTURE/SCHEMA with unchecked versions
and risk hallucinated requirements. Pushed the existing files and PDF, then
told the agent to pull and continue.
**Lesson:** Commit and push source-of-truth files before starting a cloud
agent session. Cloud sessions clone from GitHub, not from my local machine.