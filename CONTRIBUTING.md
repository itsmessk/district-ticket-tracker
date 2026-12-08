# Contributing

Contributions are welcome: new cities' quirks, new sites, new notifiers, bug fixes, docs.

## Workflow
1. Fork, create a branch, make your change.
2. `pip install -e ".[dev]" && pytest`
3. Open a pull request; fill in the template. The maintainer reviews every PR.

## Good first contributions
- A new notifier in `notifiers/` (Slack, Matrix, email...)
- A new provider in `providers/` for a site with a public or friendly page
- Better alert formatting for other chat apps
- Docs and translations

## Rules
- Add a test for every parser change (tiny hand-made fixture, never a full page dump).
- Do not add code that spoofs browser fingerprints, rotates proxies, logs in on someone's behalf, or otherwise evades a site's bot protection.
- Never commit tokens, `.env`, `config.yaml`, `state.json` or `runtime.json`.
- Keep alerts short enough to read on a phone; formatting lives in `formatting.py`.
- Be a polite client: honest User-Agent, no hammering (default interval is 3 minutes).
- See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
