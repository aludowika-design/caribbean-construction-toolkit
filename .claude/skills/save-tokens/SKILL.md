---
name: save-tokens
description: Show current context and plan usage and suggest how to save tokens now (/clear, /compact, fewer files, subagents). Use when the user asks about tokens, usage, cost, context size or "save tokens".
disable-model-invocation: true
model: haiku
---
# /save-tokens
1. Tell the user to run `/context` (what fills the window) and `/usage` (plan limits) — these are built-in and cost nothing.
2. Advice by context use: < 50 % keep going; 50–80 % run `/compact <what to keep>`; > 80 % or a new topic → `/clear`
   (write a 5-line handover to the project's docs/session-log.md first).
3. Name the biggest avoidable costs you see in this session (large file reads → `ca peek`; long tool outputs →
   scripts that summarise; many screenshots → low-res previews; heavy reading → a subagent).
Reply in ≤ 8 lines.
