---
name: test-driven-development
description: Use when implementing any feature or bugfix, before writing implementation code
---

# Test-Driven Development (TDD)

## Overview

Write the test first. Watch it fail. Write minimal code to pass.

**Core principle:** if you didn't watch the test fail, you don't know it tests
anything.

That's the whole argument, and it's narrower than it sounds. A test that has
never failed has never demonstrated it can detect the bug it's named after. It
might be asserting something that was already true. It might be asserting on a
mock. You cannot tell by reading it — the failing run is the only evidence, and
it's available exactly once, before the code exists.

## When to Use

New features, bug fixes, refactoring, behavior changes.

Throwaway prototypes, generated code, and configuration are the usual
exceptions — worth a word with your human partner rather than a silent call.

## Test first, or start over

Code written before its test doesn't get retrofitted with one. Delete it and
implement fresh from the test.

This is the rule people most want an exception to, so here's why it holds:
keeping the code as "reference" while you write the test means the test is
written to match what the code does. That's the failure mode TDD exists to
prevent, and it survives every good intention about staying objective. You'd be
writing a description of the implementation and calling it a specification.

Deleting an hour's work feels expensive, but the hour is spent either way — the
choice is between rewriting it with tests you trust and keeping it with tests
that only describe it.

## Red-Green-Refactor

```dot
digraph tdd_cycle {
    rankdir=LR;
    red [label="RED\nWrite failing test", shape=box, style=filled, fillcolor="#ffcccc"];
    verify_red [label="Verify fails\ncorrectly", shape=diamond];
    green [label="GREEN\nMinimal code", shape=box, style=filled, fillcolor="#ccffcc"];
    verify_green [label="Verify passes\nAll green", shape=diamond];
    refactor [label="REFACTOR\nClean up", shape=box, style=filled, fillcolor="#ccccff"];
    next [label="Next", shape=ellipse];

    red -> verify_red;
    verify_red -> green [label="yes"];
    verify_red -> red [label="wrong\nfailure"];
    green -> verify_green;
    verify_green -> refactor [label="yes"];
    verify_green -> green [label="no"];
    refactor -> verify_green [label="stay\ngreen"];
    verify_green -> next;
    next -> red;
}
```

### RED - Write Failing Test

Write one minimal test showing what should happen.

<Good>
```typescript
test('retries failed operations 3 times', async () => {
  let attempts = 0;
  const operation = () => {
    attempts++;
    if (attempts < 3) throw new Error('fail');
    return 'success';
  };

  const result = await retryOperation(operation);

  expect(result).toBe('success');
  expect(attempts).toBe(3);
});
```
Clear name, tests real behavior, one thing
</Good>

<Bad>
```typescript
test('retry works', async () => {
  const mock = jest.fn()
    .mockRejectedValueOnce(new Error())
    .mockRejectedValueOnce(new Error())
    .mockResolvedValueOnce('success');
  await retryOperation(mock);
  expect(mock).toHaveBeenCalledTimes(3);
});
```
Vague name, tests mock not code
</Bad>

**Requirements:**
- One behavior
- Clear name
- Real code (no mocks unless unavoidable)

### Verify RED - Watch It Fail

This is the step that makes the rest of it TDD. Everything else is writing tests
in a particular order; this is where the test proves it can detect the absence
of the feature.

```bash
npm test path/to/test.test.ts
```

Confirm:
- Test fails (not errors)
- Failure message is expected
- Fails because feature missing (not typos)

**Test passes?** You're testing existing behavior. Fix test.

**Test errors?** Fix error, re-run until it fails correctly.

### GREEN - Minimal Code

Write simplest code to pass the test.

<Good>
```typescript
async function retryOperation<T>(fn: () => Promise<T>): Promise<T> {
  for (let i = 0; i < 3; i++) {
    try {
      return await fn();
    } catch (e) {
      if (i === 2) throw e;
    }
  }
  throw new Error('unreachable');
}
```
Just enough to pass
</Good>

<Bad>
```typescript
async function retryOperation<T>(
  fn: () => Promise<T>,
  options?: {
    maxRetries?: number;
    backoff?: 'linear' | 'exponential';
    onRetry?: (attempt: number) => void;
  }
): Promise<T> {
  // YAGNI
}
```
Over-engineered
</Bad>

Don't add features, refactor other code, or "improve" beyond the test.

### Verify GREEN - Watch It Pass

```bash
npm test path/to/test.test.ts
```

Confirm:
- Test passes
- Other tests still pass
- Output pristine (no errors, warnings)

**Test fails?** Fix code, not test.

**Other tests fail?** Fix now.

### REFACTOR - Clean Up

After green only:
- Remove duplication
- Improve names
- Extract helpers

Keep tests green. Don't add behavior.

### Repeat

Next failing test for next feature.

## Good Tests

| Quality | Good | Bad |
|---------|------|-----|
| **Minimal** | One thing. "and" in name? Split it. | `test('validates email and domain and whitespace')` |
| **Clear** | Name describes behavior | `test('test1')` |
| **Shows intent** | Demonstrates desired API | Obscures what code should do |

When writing or changing any test, read [writing-good-tests.md](writing-good-tests.md) for the rules that keep tests honest:
- Name the production change that would make the test fail — before writing it
- Assert on real behavior, never on mock behavior
- Keep test-only code in test utilities, out of production classes
- Understand a dependency's side effects before mocking it

## The arguments against, and what's wrong with them

**"I'll write the tests after."** Tests written after the code pass on the first
run, and a test that has only ever passed hasn't shown it can fail. It may be
testing the implementation rather than the behavior, or asserting something that
was true before you started. Writing it first is what forces the one run that
distinguishes those cases.

**"Tests after achieve the same thing — it's the spirit, not the ritual."**
They answer a different question. Tests written after ask *what does this do*;
tests written first ask *what should this do*. The second question surfaces
cases you hadn't thought of, which is most of the value; the first can only
confirm the cases you already handled.

**"I already tested it manually."** Manual testing leaves no record of what was
covered and can't be re-run when the code changes. "It worked when I tried it"
is a claim about one moment.

**"TDD will slow me down."** It moves the debugging earlier, where bugs are
cheap and localized. The time it appears to save is borrowed from a later
session where you'll be diagnosing the same bug without a reproduction.

**"This test is hard to write."** Usually true information about the design
rather than the test — code that's hard to test is generally hard to use. Worth
pausing on rather than pushing through.

## Signs you've stopped doing TDD

- The test passed the first time you ran it
- You can't say why the test failed, only that it did
- The code came first and the test is being fitted to it
- The original code is still around "for reference" while you write tests

The first two are quiet, which is what makes them worth watching for: nothing
goes wrong at the time, and you end up with a suite that reports success
regardless of whether the code works.

## Example: Bug Fix

**Bug:** Empty email accepted

**RED**
```typescript
test('rejects empty email', async () => {
  const result = await submitForm({ email: '' });
  expect(result.error).toBe('Email required');
});
```

**Verify RED**
```bash
$ npm test
FAIL: expected 'Email required', got undefined
```

**GREEN**
```typescript
function submitForm(data: FormData) {
  if (!data.email?.trim()) {
    return { error: 'Email required' };
  }
  // ...
}
```

**Verify GREEN**
```bash
$ npm test
PASS
```

**REFACTOR**
Extract validation for multiple fields if needed.

## What "done" looks like

Every new behavior has a test that was seen to fail for the right reason and now
passes, the suite is green, and the output is clean — no stray warnings or
errors alongside the passes.

The one worth re-reading is *failed for the right reason*: a test that failed on
a typo and then passed once the typo was fixed never tested the feature at all,
and it will keep passing after the feature breaks.

## When Stuck

| Problem | Solution |
|---------|----------|
| Don't know how to test | Write wished-for API. Write assertion first. Ask your human partner. |
| Test too complicated | Design too complicated. Simplify interface. |
| Must mock everything | Code too coupled. Use dependency injection. |
| Test setup huge | Extract helpers. Still complex? Simplify design. |

## Debugging Integration

Bug found? Write a failing test that reproduces it, then follow the cycle. The
test does double duty: it proves the fix works, and it's the thing that catches
the bug if it comes back — which bugs with an unclear root cause tend to do.

A fix without a reproducing test can't distinguish "fixed" from "no longer
reproducing right now."
