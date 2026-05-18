# Project: Archprodiz Bot

> **Telegram bot that automates order processing for ООО «Архпродиз Решения» — from voice/text intake to КП PDF, YouGile cards, and Google Sheets CRM updates.**

---

## How This Project Works

**Context:** All project knowledge is in `.claude/skills/project-knowledge/` skill with guides for architecture, patterns, and deployment (+ optional UX guidelines and domain-specific files).

**Default branch:** `dev`

**Library Documentation:** Always use context7 when you need code generation, setup or configuration steps, or library/API documentation. This means you should automatically use the Context7 MCP tools to resolve library id and get library docs without user having to explicitly ask.

---

## Process Ownership

Do not perform work that is owned by a specialized agent, orchestrator, or skill.

Before acting:

1. Identify whether the task has an assigned process owner.
2. If an owner exists, run or invoke that owner first.
3. Do not replace the owner with manual work, even when the manual path looks faster.
4. If the owner returns `blockers`, `incomplete`, or `needs_rework`, stop and show the blockers to the user.
5. Do not continue code edits until the owner returns `accepted`, unless the user explicitly approves a documented manual bypass.
6. Technical tests are not business acceptance. Do not substitute tests for interviews, reviews, or acceptance decisions.
7. User-set process bans outrank initiative. Do not look for alternate paths around them.

For new products:

- First read this file and `work/decisions.md`.
- First implementation action is always `python scripts/product_orchestrator.py --interview "<product name>"`.
- Map the user's answers to the interview questions.
- If answers are incomplete, status is `BLOCKED: interview incomplete`.
- Do not edit `bot/products/registry.py`, `bot/services/llm.py`, intake rules, tests, specs, or product documentation before product-orchestrator acceptance.
- If product orchestrator technically reports ready but the interview is incomplete, the product is not accepted.

Read `CLAUDE.md` at the start of every new repo task, before risky process-sensitive work, after context shifts, and whenever the user says process rules were violated. Read `work/decisions.md` before product, intake, orchestrator, QA, or process-rule work.

---

## Backlog

Improvements, UX issues, and non-critical bugs discovered during live testing go into `work/backlog.md`.
Review the backlog at the start of each new phase and decide what to pull in.

---

## Quality Gates

**After every feature implementation, run `/done` — no exceptions.**

`/done` runs `documentation-reviewer` + `completeness-validator`, updates project knowledge files, and archives the feature. Declaring a feature complete without `/done` is not allowed.
