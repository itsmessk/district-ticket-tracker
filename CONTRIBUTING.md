# Contributing

- Run `pytest` before opening a PR; add a test for every parser change (use a tiny hand-made fixture, never a full page dump).
- New site = new file in `providers/` plus a registry entry. New alert channel = new file in `notifiers/`.
- Do not add code that spoofs browser fingerprints, rotates proxies, or otherwise evades a site's bot protection.
- Never commit tokens, `.env`, `config.yaml` or `state.json`.
- Keep alerts short enough to read on a phone; the formatting lives in `formatting.py`.
- Be a polite client: honest User-Agent, no hammering. The default check interval is 3 minutes.
- Be kind. Issues and PRs are welcome from everyone.
