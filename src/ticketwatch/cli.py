from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter

from . import __version__
from .config import load_config, load_dotenv
from .http import make_client
from .models import Watch
from .notifiers import Message, build_notifier
from .providers import PROVIDERS, get_provider
from .runner import run_loop, run_once
from .state import State


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)


def cmd_find(a: argparse.Namespace) -> int:
    """List the theatres currently showing a movie, so you know the exact names to put in the config."""
    watch = Watch(name="find", movie=a.movie, city=a.city, providers=a.provider or list(PROVIDERS))
    rc = 1
    with make_client() as client:
        for p in watch.providers:
            try:
                res = get_provider(p).fetch(client, watch)
            except Exception as e:
                print(f"[{p}] error: {e}")
                continue
            if not res.shows:
                print(f"[{p}] {res.note or 'no shows'}")
                continue
            rc = 0
            per = Counter(s.theatre for s in res.shows)
            dates = sorted({s.date for s in res.shows})
            print(f"[{p}] {len(res.shows)} shows in {len(per)} theatres, dates {dates[0]} .. {dates[-1]}")
            for theatre, n in sorted(per.items()):
                print(f"   {theatre}  ({n} shows)")
    return rc


def cmd_once(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    notifiers = [] if a.dry_run else [build_notifier(n) for n in cfg.notifiers]
    run_once(cfg, notifiers, State(a.state or cfg.settings.state_file), dry_run=a.dry_run, baseline=a.baseline)
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    run_loop(cfg, a.state or cfg.settings.state_file)
    return 0


def cmd_test_notify(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    for spec in cfg.notifiers:
        n = build_notifier(spec)
        n.send(Message("ticketwatch test", ["If you can read this, notifications work."]))
        print(f"sent test via {n.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(prog="ticketwatch", description=__doc__ or "Movie ticket availability notifier")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("find", help="list theatres showing a movie in a city")
    f.add_argument("--movie", required=True)
    f.add_argument("--city", required=True)
    f.add_argument("--provider", action="append", choices=list(PROVIDERS))
    f.set_defaults(fn=cmd_find)

    for name, fn, help_ in (("once", cmd_once, "check once and exit (use with cron / GitHub Actions)"),
                            ("run", cmd_run, "check forever on an interval"),
                            ("test-notify", cmd_test_notify, "send a test message to every notifier")):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("-c", "--config", default="config.yaml")
        sp.add_argument("--state", help="state file (default: from config)")
        if name == "once":
            sp.add_argument("--dry-run", action="store_true", help="print alerts instead of sending")
            sp.add_argument("--baseline", action="store_true",
                            help="record shows already on sale without alerting; only NEW shows alert later")
        sp.set_defaults(fn=fn)

    a = ap.parse_args(argv)
    _setup_logging(a.verbose)
    try:
        return a.fn(a)
    except (ValueError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
