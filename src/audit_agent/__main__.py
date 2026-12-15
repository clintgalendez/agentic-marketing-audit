"""Run an audit from the terminal.

Usage: audit "Business name, City" https://example.com
"""

import sys

from audit_agent.graph import build_graph


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    business_name, website_url = sys.argv[1:]
    inputs = {"business_name": business_name, "website_url": website_url}
    for step in build_graph().stream(inputs, stream_mode="updates"):
        for node, update in step.items():
            print(f"✓ {node} finished", file=sys.stderr)
            if "report" in update:
                print(update["report"].to_markdown(business_name))


if __name__ == "__main__":
    main()
