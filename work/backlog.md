# Backlog

Improvements discovered during live testing or operation that don't belong to an active phase.
Reviewed at the start of each new phase — items are either pulled into the phase plan or stay here.

---

## UX

- **Cancel/retry button for stuck requests** — included in runtime UX phase on
  2026-05-14. Processing messages now expose a cancel button, and runtime
  checks stop the remaining external chain if the request was cancelled during
  a long operation.
