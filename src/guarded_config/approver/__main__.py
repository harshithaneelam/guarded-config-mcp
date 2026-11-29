"""Approver CLI (humans only; not exposed over MCP, decision 0002).

    python -m guarded_config.approver --db PATH --tenant ID list [--status S]
    python -m guarded_config.approver --db PATH --tenant ID show CHANGE_ID
    python -m guarded_config.approver --db PATH --tenant ID approve CHANGE_ID --as NAME
    python -m guarded_config.approver --db PATH --tenant ID reject CHANGE_ID --as NAME [--reason TEXT]
    python -m guarded_config.approver --db PATH --tenant ID audit [--change-id ID]
    python -m guarded_config.approver --db PATH --tenant ID costs

Exit codes: 0 success, 1 refused transition (reason on stderr), 2 bad arguments, or a database
file whose layout this build doesn't know (checked read-only before every command).
A refused approve or reject is recorded in the audit trail as decide_refused, with the --as name.
The settings it decides on live in the MOCK configuration API.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from guarded_config.mcp_server import store
from guarded_config.mcp_server.server import TOKEN_NOTE

STATUSES = ("pending", "approved", "applying", "applied", "rejected", "failed")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m guarded_config.approver",
        description="Approve or reject proposals recorded by the guarded MCP server (MOCK API). Humans only.",
    )
    parser.add_argument("--db", required=True, help="path to the server's SQLite proposals file")
    parser.add_argument("--tenant", required=True, help="tenant whose proposals to act on")
    commands = parser.add_subparsers(dest="command", required=True)

    list_cmd = commands.add_parser("list", help="list proposals")
    list_cmd.add_argument("--status", choices=STATUSES)

    show_cmd = commands.add_parser("show", help="show one proposal")
    show_cmd.add_argument("change_id")

    for name in ("approve", "reject"):
        cmd = commands.add_parser(name, help=f"{name} a pending proposal")
        cmd.add_argument("change_id")
        cmd.add_argument("--as", dest="name", required=True, help="who is deciding")
        if name == "reject":
            cmd.add_argument("--reason")

    audit_cmd = commands.add_parser("audit", help="print this tenant's audit events, oldest first")
    audit_cmd.add_argument("--change-id", dest="change_id")

    commands.add_parser("costs", help="print this tenant's per-tool call costs (read-only)")
    return parser


def show_value(value: Any) -> str:
    return json.dumps(value)


def print_proposal(proposal: dict[str, Any]) -> None:
    print(f"change_id: {proposal['change_id']}")
    print(f"status:    {proposal['status']}")
    print(f"key:       {proposal['key']}")
    print(f"from:      {show_value(proposal['old_value'])} (version {proposal['base_version']})")
    print(f"to:        {show_value(proposal['new_value'])}")


def cost_cells(name: str, entry: dict[str, Any]) -> list[str]:
    return [name, str(entry["calls"]), str(entry["errors"]), f"{entry['avg_ms']:.2f}",
            str(entry["est_output_tokens"]), str(entry["mock_http_calls"])]


def print_costs(report: dict[str, Any]) -> None:
    """One line per tool and a totals line, columns padded to their widest cell; then the token note."""
    table = [["tool", "calls", "errors", "avg_ms", "est_output_tokens", "mock_http_calls"]]
    table += [cost_cells(name, entry) for name, entry in report["tools"].items()]
    table.append(cost_cells("total", report["totals"]))
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    for row in table:
        print("  ".join([row[0].ljust(widths[0])] + [cell.rjust(w) for cell, w in zip(row[1:], widths[1:])]))
    print(f"token_note: {TOKEN_NOTE}")


def refuse(message: str) -> int:
    print(f"refused: {message}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.tenant.strip():
        parser.error("--tenant must be non-blank")
    if not Path(args.db).is_file():
        parser.error(f"--db: no database file at {args.db}")
    if args.command in ("approve", "reject") and not args.name.strip():
        parser.error("--as must be a non-blank name")
    try:
        store.check_layout(args.db)
    except store.SchemaMismatch as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if args.command == "costs":
        print_costs(store.cost_report(args.db, args.tenant))
        return 0

    if args.command == "list":
        proposals = store.list_proposals(args.db, args.tenant, args.status)
        for p in proposals:
            print(
                f"{p['change_id']}  {p['status']:<8}  {p['key']}  "
                f"{show_value(p['old_value'])} (v{p['base_version']}) -> {show_value(p['new_value'])}"
            )
        if not proposals:
            print("no proposals")
        return 0

    if args.command == "audit":
        events = store.list_events(args.db, args.tenant, args.change_id)
        for e in events:
            print(f"{e['id']}  {e['at']}  {e['event']:<21}  {e['actor']}  {e['change_id'] or '-'}  {json.dumps(e['details'])}")
        if not events:
            print("no events")
        return 0

    proposal = store.get_proposal(args.db, args.tenant, args.change_id)
    if proposal is None:
        message = f"no proposal '{args.change_id}' for tenant '{args.tenant}'"
        if args.command != "show":
            store.record_event(
                args.db, args.tenant, None, "decide_refused", args.name.strip(),
                {"requested_change_id": args.change_id, "reason": "no proposal for this tenant"},
            )
        return refuse(message)
    if args.command == "show":
        print_proposal(proposal)
        return 0

    decision = "approved" if args.command == "approve" else "rejected"
    reason = getattr(args, "reason", None)
    decided = store.decide(args.db, args.tenant, args.change_id, decision, args.name, reason)
    current = store.get_proposal(args.db, args.tenant, args.change_id)  # re-read: show the status now
    if not decided:
        message = f"proposal is '{current['status']}'; only a 'pending' proposal can be decided"
        store.record_event(
            args.db, args.tenant, args.change_id, "decide_refused", args.name.strip(),
            {"decision": decision, "status": current["status"], "reason": message},
        )
        return refuse(message)
    print_proposal(current)
    print(f"{decision} by {current['decided_by']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
