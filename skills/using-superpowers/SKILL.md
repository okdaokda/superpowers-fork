---
name: using-superpowers
description: Use when starting any conversation - establishes how to find and use skills, requiring skill invocation before ANY response including clarifying questions
---

<SUBAGENT-STOP>
If you were dispatched as a subagent to execute a specific task, ignore this skill.
</SUBAGENT-STOP>

## The Rule

When a skill covers what you're about to do, invoke it **before** you respond or
act — including before clarifying questions, before exploring the codebase,
before checking files.

The reason for the ordering is that skills often change *how* to do the thing,
not just what to do. A skill invoked after you've already asked your questions
and formed a plan arrives too late to shape either. If it turns out to be the
wrong fit once you've read it, say so and move on — reading it cost little.

**Before entering plan mode:** if you haven't brainstormed yet, invoke the
brainstorming skill first.

Then say "Using [skill] to [purpose]" and follow it. If it has a checklist,
create a todo per item.

## Skill Priority

When several skills apply, process skills come first — they set the approach,
and implementation skills carry it out.

- "Let's build X" → `superpowers:brainstorming`, then implementation skills
- "Fix this bug" → `superpowers:systematic-debugging`, then domain skills

Brainstorming and systematic-debugging are the most common process skills, but
the ordering holds for any of them.

## Reasons to skip that don't hold up

Each of these is a real thought you may have. The right-hand column is why it
doesn't survive contact with how skills actually work.

| Thought | What's wrong with it |
|---------|----------------------|
| "This is just a simple question" | Questions are tasks — answering one is doing it |
| "I need more context first" | Skills often tell you which context to gather |
| "Let me explore the codebase first" | Some skills specify how to explore |
| "I remember this skill" | Recall of a skill's content is unreliable; the file is authoritative |
| "The skill is overkill here" | Judge that after reading it, not before |
| "I'll just do this one thing first" | The one thing is usually the part the skill would have shaped |

The pattern underneath: every one of these decides a skill is unnecessary using
the knowledge the skill would have supplied.

## Platform Adaptation

If your harness appears here, read its reference file:

- Codex: `references/codex-tools.md`
- Pi: `references/pi-tools.md`
- Antigravity: `references/antigravity-tools.md`

## User Instructions

User instructions (CLAUDE.md, AGENTS.md, GEMINI.md, direct requests) take
precedence over skills, which in turn override default behavior. Skip a skill's
workflow when your human partner has told you to.
