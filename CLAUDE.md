# Project: Archprodiz Bot

> **Telegram bot that automates order processing for ООО «Архпродиз Решения» — from voice/text intake to КП PDF, YouGile cards, and Google Sheets CRM updates.**

---

## How This Project Works

**Context:** All project knowledge is in `.claude/skills/project-knowledge/` skill with guides for architecture, patterns, and deployment (+ optional UX guidelines and domain-specific files).

**Default branch:** `dev`

**Library Documentation:** Always use context7 when you need code generation, setup or configuration steps, or library/API documentation. This means you should automatically use the Context7 MCP tools to resolve library id and get library docs without user having to explicitly ask.

---

## Backlog

Improvements, UX issues, and non-critical bugs discovered during live testing go into `work/backlog.md`.
Review the backlog at the start of each new phase and decide what to pull in.

---

## Quality Gates

**After every feature implementation, run `/done` — no exceptions.**

`/done` runs `documentation-reviewer` + `completeness-validator`, updates project knowledge files, and archives the feature. Declaring a feature complete without `/done` is not allowed.
