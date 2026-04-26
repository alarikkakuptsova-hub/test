# Project Context

## Purpose
This file provides high-level project overview for AI agents. Helps agents understand WHAT we're building and WHY.

---

## Project Overview

**Name:** Archprodiz Bot — Order Automation for ООО «Архпродиз Решения»

**Description:** Telegram bot that automates client order processing for a metal structures company — from voice/text intake to КП PDF generation, YouGile task cards, and Google Sheets CRM updates.

Employees dictate or type an order; the bot extracts parameters via LLM, fills the matching Excel calculator, exports a КП PDF (with optional drawing), sends it to the client, creates a YouGile card, updates the CRM sheet, and schedules the next contact step.

---

## Target Audience

**Primary users:** Sales managers and staff of ООО «Архпродиз Решения» (multiple employees sharing one bot)

**Use case:** Eliminate manual КП preparation, YouGile card creation, and Google Sheets tracking — all triggered by a single voice or text message to the bot.

---

## Core Problem

Currently employees manually fill Excel calculators, export PDFs, create YouGile cards, and update CRM rows for every order — a repetitive multi-step process prone to delays and omissions. The morning digest requires manual review of the Google Sheet. We solve this by connecting the entire flow through a Telegram bot: one employee message triggers all downstream actions automatically.

---

## Key Features

- **Order intake & LLM extraction** — Employee sends voice, text, or drawing; bot transcribes (STT) and extracts product type + all parameters + client contact into structured JSON.
- **КП PDF generation** — Bot fills the matching Excel calculator via COM automation, optionally inserts a drawing, and exports the КП sheet as PDF, which is sent to the client.
- **CRM automation (Google Sheets)** — After КП, bot writes the date into "КП" column (white = done), then prompts for next contact date and writes it to "Счет+Договор" column (gray = planned).
- **YouGile task cards** — Bot creates a product card in the matching column of "База заданий" board and a follow-up task in "Задачи Менеджер" board.
- **Interactive morning digest** — Daily Telegram message with overdue, today's, and unplanned items; inline buttons let managers mark done (cell turns green) or reschedule (gray cell updated).

---

## Out of Scope

- Cloud LLM APIs — all inference is local (Ollama + Qwen2.5:7b)
- Web or desktop interface — Telegram only
- Phase 2 (Constructor planning via "План конструктора (копия)") — deferred after Phase 1
- Phase 3 (Financial Gantt via "ГАНТ 2026 (копия)") — deferred after Phase 2
- Email delivery — architecture allows it but not in Phase 1 scope
- Multi-company / multi-tenant support
