"""Command line for a PondSentinel installation. See `pondsentinel --help`."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .service import LANGUAGES, SPECIES, Service, ServiceError, load_demo, pond_now
from .store import Store
from .water import WaterReading

DEFAULT_DB = os.path.join("data", "pondsentinel.db")
DEMO_DB = os.path.join("data", "demo.db")
DEFAULT_PORT = 8737


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pondsentinel",
        description="Listen to a fish pond, learn its normal, and say when it changes. "
                    "It screens; it does not diagnose.",
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    def command(name: str, text: str, db: str = DEFAULT_DB) -> argparse.ArgumentParser:
        c = sub.add_parser(name, help=text, description=text)
        c.add_argument("--db", default=os.environ.get("PONDSENTINEL_DB", db)
                       if db == DEFAULT_DB else db,
                       help="database file (default: %(default)s)")
        return c

    command("init", "Create an empty database.")

    c = command("add-pond", "Register a pond.")
    c.add_argument("pond", help="short name, e.g. OY-01")
    c.add_argument("--species", choices=SPECIES, default="catfish")
    c.add_argument("--language", choices=tuple(LANGUAGES), default="en")
    c.add_argument("--phone", help="farmer's phone, e.g. 08031234567")
    c.add_argument("--start", help="first day of monitoring, YYYY-MM-DD (default: today)")
    c.add_argument("--simulated", action="store_true",
                   help="mark as a test pond; everything shown for it is labelled simulated")

    c = command("ingest", "Score one WAV recording and its water readings.")
    c.add_argument("pond")
    c.add_argument("wav", help="uncompressed 16-bit WAV file")
    c.add_argument("--time", help="when it was recorded, YYYY-MM-DDTHH:MM, pond time (default: now)")
    c.add_argument("--do", type=float, help="dissolved oxygen, mg/L; leave out if not measured")
    c.add_argument("--temp", type=float, help="water temperature, C")
    c.add_argument("--ph", type=float)
    c.add_argument("--tan", type=float, help="total ammonia nitrogen, mg/L")

    c = command("reply", "Record a farmer's SMS reply.")
    who = c.add_mutually_exclusive_group(required=True)
    who.add_argument("--pond")
    who.add_argument("--phone")
    c.add_argument("text", help='the reply exactly as received, e.g. "1"')

    command("status", "Show the current state of every pond.")

    c = command("demo", "Build a separate demo database from the simulated 21-day season.", DEMO_DB)
    c.add_argument("--serve", action="store_true", help="open the dashboard on it afterwards")
    c.add_argument("--port", type=int, default=DEFAULT_PORT)

    c = command("serve", "Run the dashboard on this computer only.")
    c.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p


def _existing(path: str) -> Store:
    if not os.path.exists(path):
        raise ServiceError(f"No database at {path}. Run `pondsentinel init` first.")
    return Store(path)


def _print_ingest(service: Service, pond_id: str, result) -> None:
    obs = service.store.latest_observation(pond_id)
    state = service.pond_status(pond_id)["label"] if result.level == "green" else obs["label"]
    print(f"{pond_id} {obs['recorded_at']}: {state}")
    if result.learning:
        print("  Still learning what is normal for this pond at this time of day.")
    else:
        print(f"  Deviation {result.score:.2f} robust sigma from this pond's own normal.")
    print(f"  {obs['action']}")
    for w in result.warnings:
        print(f"  Warning: {w}")
    if result.notified:
        m = service.store.one("SELECT * FROM messages WHERE pond_id = ? ORDER BY id DESC LIMIT 1",
                              pond_id)
        print(f"  SMS ({m['status'].replace('_', ' ')}, {m['language']}): {m['body']}")


def _demo(args) -> int:
    if os.path.exists(args.db):
        with Store(args.db) as store:
            ponds = store.ponds()
            done = store.one("SELECT COUNT(*) AS n FROM observations")["n"]
        if any(not p["simulated"] for p in ponds):
            raise ServiceError(f"{args.db} holds real ponds. Choose another file with --db.")
        if done < 84:
            raise ServiceError(f"{args.db} is an incomplete demo. Delete it and run this again.")
        print(f"Using the existing demo in {args.db}. Delete that file to rebuild it.")
    else:
        print("SIMULATED DATA. No pond has been recorded. This shows the software, not the method.")
        with Store(args.db) as store:
            def progress(day: int, total: int) -> None:
                print(f"\r  simulated day {day} of {total}", end="", flush=True)
            load_demo(Service(store), progress=progress)
            n = store.one("SELECT COUNT(*) AS n FROM messages")["n"]
        print(f"\n  wrote {args.db}; {n} SMS would have been sent")
    if args.serve:
        return _serve(args.db, args.port)
    print(f"See it with: pondsentinel serve --db {args.db}")
    return 0


def _serve(db: str, port: int) -> int:
    from .server import make_server
    try:
        server = make_server(db, port)
    except OSError as e:
        raise ServiceError(f"Cannot use port {port}: {e.strerror}. Try --port.") from None
    print(f"Dashboard: http://127.0.0.1:{server.server_port}/   (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0


def run(args) -> int:
    if args.command == "init":
        existed = os.path.exists(args.db)
        Store(args.db).close()
        print(f"{args.db} {'already exists' if existed else 'created'}")
        return 0
    if args.command == "demo":
        return _demo(args)
    if args.command == "serve":
        _existing(args.db).close()
        return _serve(args.db, args.port)

    with _existing(args.db) as store:
        service = Service(store)
        if args.command == "add-pond":
            pond = service.add_pond(args.pond, args.species, args.language, args.phone,
                                    args.start, args.simulated)
            print(f"Added {pond['id']}. It learns for {pond['learn_days']} days "
                  f"from {pond['start_date']} before it can raise a disease alert.")
        elif args.command == "ingest":
            water = WaterReading(do_mg_l=args.do, temp_c=args.temp, ph=args.ph, tan_mg_l=args.tan)
            result = service.ingest(args.pond, args.wav, args.time or pond_now(), water)
            _print_ingest(service, args.pond, result)
        elif args.command == "reply":
            r = service.record_reply(args.text, pond_id=args.pond, phone=args.phone)
            if r.alert_id is None:
                print(f"{r.pond_id}: saved, but there is no alert for it to answer.")
            elif r.answer is None:
                print(f"{r.pond_id}: saved word for word. Not a plain 1 or 2, so a person should read it.")
            else:
                print(f"{r.pond_id}: recorded '{r.answer}' for alert {r.alert_id}.")
        elif args.command == "status":
            ponds = store.ponds()
            if not ponds:
                print("No ponds yet. Add one with `pondsentinel add-pond OY-01`.")
            for pond in ponds:
                s = service.pond_status(pond["id"])
                when = s["latest"]["recorded_at"] if s["latest"] else "-"
                tag = "  [SIMULATED]" if pond["simulated"] else ""
                print(f"{pond['id']:<20} {s['label']:<36} {when}{tag}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return run(args)
    except ServiceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
