"""Command-line interface for the NPIData.net Python SDK."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Optional, Sequence

from .client import DEFAULT_BASE_URL, DEFAULT_TIMEOUT, NpiDataClient, NpiDataError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="npidata",
        description=(
            "Query CMS NPPES v2.1, Medicare PECOS eligibility, and HHS OIG LEIE "
            "exclusion status via https://npidata.net/api-docs/."
        ),
    )
    parser.add_argument(
        "npis",
        nargs="+",
        metavar="NPI",
        help="One or more 10-digit NPI numbers to verify.",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"API base URL (default: {DEFAULT_BASE_URL}).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT}).",
    )
    parser.add_argument(
        "--oig-only",
        action="store_true",
        help="Output only the OIG LEIE exclusion check result as JSON.",
    )
    parser.add_argument(
        "--pecos-only",
        action="store_true",
        help="Output only the CMS PECOS Order & Referring eligibility JSON (or null).",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact single-line JSON output.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    indent = None if args.compact else 2

    try:
        client = NpiDataClient(base_url=args.base_url, timeout=args.timeout)
        if len(args.npis) == 1 and not args.oig_only and not args.pecos_only:
            payload = client.get_provider(args.npis[0])
            print(json.dumps(payload, indent=indent))
            return 0

        if len(args.npis) == 1 and args.oig_only:
            npi = args.npis[0]
            excluded = client.is_oig_excluded(npi)
            print(json.dumps({"npi": npi.strip(), "oig_excluded": excluded}, indent=indent))
            return 0

        if len(args.npis) == 1 and args.pecos_only:
            npi = args.npis[0]
            pecos = client.get_pecos_eligibility(npi)
            print(json.dumps({"npi": npi.strip(), "pecos_eligibility": pecos}, indent=indent))
            return 0

        results = client.batch_lookup(args.npis)
        print(json.dumps(results, indent=indent))
        return 0 if all(item["ok"] for item in results) else 1
    except (ValueError, NpiDataError) as exc:
        print(json.dumps({"error": str(exc), "error_type": type(exc).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
