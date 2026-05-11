"""One-off diagnostic: query data.go.kr BidPublicInfoService and dump results.

Run from project root with the venv:
    .\.venv\Scripts\python.exe scripts\diag_g2b.py             (default: xEMS keywords, 1 day)
    .\.venv\Scripts\python.exe scripts\diag_g2b.py EMS,BEMS 7  (custom keywords + 7 days)

Reports:
- Effective query window (KST)
- Per-endpoint per-keyword call count
- Each returned bid (공고번호 + 공고명 + 발주기관 + 입찰마감일시 + 분류)
- Total unique bids after dedup

Useful when the bot says "no results" — shows whether the API actually returned
nothing or whether our filtering / dedup is dropping records.
"""

import os
import sys

# Force UTF-8 stdout so Korean / smart quotes / en-dashes don't crash cp949 consoles.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

# Allow `from services import g2b` when run as a script from scripts/.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from services import g2b


def main() -> None:
    keywords = g2b.DEFAULT_KEYWORDS
    days_back = 1

    if len(sys.argv) >= 2 and sys.argv[1].strip():
        keywords = [k.strip() for k in sys.argv[1].split(",") if k.strip()]
    if len(sys.argv) >= 3:
        try:
            days_back = int(sys.argv[2])
        except ValueError:
            print(f"Invalid days_back: {sys.argv[2]!r} — using default 1")

    start, end = g2b._today_window(days_back)
    print(f"=== Query window (KST) ===")
    print(f"start: {start}")
    print(f"end:   {end}")
    print(f"keywords: {keywords}")
    print(f"days_back: {days_back}")
    print(f"endpoints: {list(g2b._ENDPOINTS.keys())}")
    print()

    try:
        results = g2b.search_bids(keywords=keywords, days_back=days_back)
    except Exception as e:
        print(f"search_bids failed: {type(e).__name__}: {e}")
        sys.exit(2)

    print(f"=== {len(results)} unique bids ===")
    for i, r in enumerate(results, 1):
        print(f"\n[{i}] {r['공고명']}")
        print(f"    공고번호: {r['공고번호']} | 분류: {r['분류']}")
        print(f"    발주: {r['발주기관']}")
        print(f"    공고일시: {r['공고일시']} | 마감: {r['입찰마감일시']}")
        print(f"    방식: {r['입찰방식']}")
        print(f"    URL:  {r['URL']}")


if __name__ == "__main__":
    main()
