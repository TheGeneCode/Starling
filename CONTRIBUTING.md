# Contributing to Starling

Thanks for considering a contribution.

## Development Setup

See [Developer Setup](README.md#developer-setup) in the README for cloning, installing dependencies, and running from source.

## Checks

CI runs these on every push; run them before opening a PR:

```
uv run pytest -q
uv run ruff check
uv run ruff format --check
uv run basedpyright
```

`ruff check` must report zero findings. `basedpyright` must report nothing beyond `.basedpyright/baseline.json`.

## Before Opening a PR

- Follow the coding standards in [`.claude/CLAUDE.md`](.claude/CLAUDE.md).
- Add or update tests for any behaviour change, and add a `CHANGELOG.md` entry under `## [Unreleased]` for anything a user would notice.
- Keep PRs to one feature or fix.
- **Never include a service-account key, a `.env`, or real usage-log lines** in a PR, an issue, or a screenshot.
- **Any change to a `STARLING_` variable must update `.env.example` and the README's Configuration Reference table together**, and any pricing claim must be checked against Google's live pricing page with the check date recorded.

## Reporting Bugs

Open a GitHub issue and choose **Bug report**. The form asks for your Starling version, OS,
install method, the command you ran, and the relevant `errors.log` lines. Replace your home
directory with `~` in anything you paste, and never paste your `.env`, your service-account key,
or `usage.log` (it records article filenames).

## Reporting Security Issues

Do not open a public issue for security vulnerabilities — see [SECURITY.md](SECURITY.md).

## Code of Conduct

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).
