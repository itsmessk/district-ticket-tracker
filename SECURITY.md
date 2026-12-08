# Security

ticketwatch handles a Telegram bot token (and optionally a Discord webhook or ntfy topic). These are secrets.

- Keep them in `.env` or your host's environment variables, never in `config.yaml` or git. `.env`, `config.yaml`,
  `state.json` and `runtime.json` are git-ignored.
- Error messages and logs never include these values.
- The Telegram command bot only obeys the chat id you configured.
- If a token leaks, revoke it with @BotFather (`/revoke`) and update your environment.

**Reporting a vulnerability:** please use GitHub's "Report a vulnerability" (Security tab) instead of a public issue.
