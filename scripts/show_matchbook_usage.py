from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sportshft.exchanges.betfair.client import load_env_file
from sportshft.exchanges.matchbook.client import MatchbookClient, MatchbookConfig


def main() -> int:
    load_env_file(ROOT / ".env")
    config = MatchbookConfig.from_env(ROOT)
    client = MatchbookClient(config)
    usage = client.monthly_get_usage()
    if usage is None:
        print("Matchbook monthly GET usage tracking is disabled")
        return 0

    print(f"scope={usage.scope}")
    print(f"month={usage.month}")
    print(f"used={usage.used}")
    print(f"remaining={usage.remaining}")
    print(f"limit={usage.limit}")
    print(f"usedPct={usage.used_ratio * 100:.4f}%")
    print(f"storage={usage.storage_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
