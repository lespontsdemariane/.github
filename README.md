# .github

Default files for every repository of the organization that does not have its own:

- `.github/pull_request_template.md`: the pull request template (Conventional Commits title; Description, Changes, How to test, Verification, Not covered, Rollback).
- `.github/workflows/pr-check.yml`: a reusable workflow that checks a PR's title and its required sections. Call it pinned by SHA (see the comment at the top of the file).

This repository is public, as GitHub requires for default files. It must never hold code, secrets, client names or internal data. Write access: organization owners only.
