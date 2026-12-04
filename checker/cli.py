"""Command-line input/output, kept separate from the checking rules."""

import argparse
import json
import sys
from pathlib import Path

from .core import check


def parser():
    root = argparse.ArgumentParser(description="Check an answer against a reference policy.")
    commands = root.add_subparsers(dest="command", required=True)
    command = commands.add_parser("check", help="return an explained verdict per claim")
    command.add_argument("--reference", required=True, type=Path, help="UTF-8 reference file")
    answer = command.add_mutually_exclusive_group(required=True)
    answer.add_argument("--answer", type=Path, help="UTF-8 answer file")
    answer.add_argument("--answer-text", help="literal answer text")
    command.add_argument("--format", choices=("text", "json"), default="text")
    return root


def render_text(results):
    blocks = []
    for index, result in enumerate(results):
        comparison = "closest comparison" if result["verdict"] == "UNSUPPORTED" else "anchor"
        reference = "no overlapping reference sentence"
        if result["ref_index"] is not None:
            reference = (f'{comparison} s{result["ref_index"]} '
                         f'(coverage {result["coverage"]:.3f}): {result["reference_sentence"]}')
        else:
            reference += f' (coverage {result["coverage"]:.3f})'
        unmatched = ", ".join(result["unmatched_tokens"]) or "(none)"
        blocks.append("\n".join([
            f'[{index}] {result["verdict"]}: {result["claim"]}',
            "  " + reference,
            "  why: " + "; ".join(result["reasons"]),
            "  unmatched tokens: " + unmatched,
        ]))
    return "\n\n".join(blocks)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        reference = args.reference.read_text(encoding="utf-8")
        answer = args.answer.read_text(encoding="utf-8") if args.answer is not None else args.answer_text
        results = check(reference, answer)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"checker: {error}", file=sys.stderr)
        return 2
    print(json.dumps(results, indent=2, ensure_ascii=False)
          if args.format == "json" else render_text(results))
    return 0 if all(result["verdict"] == "SUPPORTED" for result in results) else 1
