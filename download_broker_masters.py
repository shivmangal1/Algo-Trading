"""Download the canonical Kotak instrument-master CSV file."""

from __future__ import annotations

import argparse

from dotenv import load_dotenv

from broker.instrument_master import refresh_master


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "brokers",
        nargs="*",
        choices=("kotak",),
        default=("kotak",),
        help="brokers to refresh (default: kotak)",
    )
    args = parser.parse_args()
    failed = False
    for broker in args.brokers:
        try:
            path = refresh_master(broker)
            print(f"{broker}: {path}")
        except Exception as exc:
            failed = True
            print(f"{broker}: ERROR: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
