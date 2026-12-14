<!--
Title: Conventional Commits, in English: `type(scope): summary`, the scope being the ticket when there is one (`fix(LOS-2540): a group send carries an explicit guard`)
  type: feat | fix | ci | docs | chore | refactor | test | perf | build | style | revert
  e.g. `fix(engine): keep the caret when a note is renamed`
The title becomes the commit on main (squash merge).
Every section below is required; write "None" rather than deleting one.
-->

## Description

<!-- What this changes and why, in two or three sentences. Link the ticket (e.g. LOS-1234). -->

## Changes

<!-- The changes a reviewer should know about, one line each. -->

-

## How to test

<!-- Steps a reviewer can follow to see the change work: commands, pages, data. -->

1.

## Verification

<!-- The repository's verification and its result. Paste its last line, e.g. `verify my-branch passed`. -->

- [ ] `scripts/lpdm/verify.sh <label>` (or the repository's documented check):
- [ ] Targeted checks while developing (`scripts/lpdm/check.sh`), if any:

## Not covered

<!-- What this PR does not do, known gaps, follow-ups. "None" if nothing. -->

## Rollback

<!-- How to undo it: revert, migration down, flag. "Revert the commit" if that is all. -->
