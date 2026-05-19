"""Print the actual schema of the configured KIMBISEO_KMS_DB_ID database.

Walks the Notion 2024+ data_sources layer: a database is a shell containing
one or more data_sources, and properties live on the data_source not on the
database. This script prints what each layer exposes and checks against the
seven required KMS columns per the May-16b KMS revision spec section 2.1.

Run from project root:
    .\\.venv\\Scripts\\python.exe scripts\\inspect_kms_schema.py
"""
import os
import sys

# Korean Windows consoles default to cp949 which can't encode em-dash, emoji,
# or some CJK extensions. Force UTF-8 (mirrors app.py:20-22).
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402
load_dotenv()

from notion_client import Client  # noqa: E402


REQUIRED = {
    "Name":          "title",
    "Source":        "select",
    "Original Link": "url",
    "Participants":  "multi_select",
    "Date":          "date",
    "AI Summary":    "rich_text",
    "Tags":          "multi_select",
}


def _print_properties(props: dict, label: str) -> None:
    print(f"\n{label} ({len(props)} properties):")
    if not props:
        print("  (none)")
        return
    for name, prop in props.items():
        ptype = prop.get("type", "?")
        print(f"  - {name!r:32}  type={ptype}")


def _gap_analysis(props: dict) -> tuple[list, list]:
    print("\nSchema gap analysis (REQUIRED vs PRESENT):")
    print(f"  {'Property':20} | {'Required type':15} | {'Present?':12} | Actual type")
    print(f"  {'-'*20} | {'-'*15} | {'-'*12} | {'-'*15}")
    missing: list = []
    type_mismatch: list = []
    for name, req_type in REQUIRED.items():
        if name in props:
            actual = props[name].get("type", "")
            if actual == req_type:
                print(f"  {name:20} | {req_type:15} | {'yes':12} | {actual}")
            else:
                type_mismatch.append((name, req_type, actual))
                print(f"  {name:20} | {req_type:15} | {'TYPE MISMATCH':12} | {actual}")
        else:
            missing.append(name)
            print(f"  {name:20} | {req_type:15} | {'MISSING':12} | -")
    return missing, type_mismatch


def main():
    db_id = os.environ.get("KIMBISEO_KMS_DB_ID")
    if not db_id:
        print("ABORT: KIMBISEO_KMS_DB_ID not set")
        sys.exit(2)

    client = Client(auth=os.environ["NOTION_API_KEY"])
    try:
        db = client.databases.retrieve(database_id=db_id)
    except Exception as e:
        print(f"FAILED to retrieve database: {e}")
        sys.exit(3)

    title = "".join(t.get("plain_text", "") for t in db.get("title", []))
    print(f"Database: {title}")
    print(f"ID:       {db_id}")

    db_props = db.get("properties", {})
    _print_properties(db_props, "Database-level properties")

    data_sources = db.get("data_sources", []) or []
    print(f"\nData sources attached to database: {len(data_sources)}")

    final_props_for_analysis = db_props
    for i, ds_ref in enumerate(data_sources):
        ds_id = ds_ref.get("id")
        ds_name = ds_ref.get("name", "(unnamed)")
        print(f"\n  [{i}] {ds_name!r}  id={ds_id}")
        try:
            ds = client.data_sources.retrieve(data_source_id=ds_id)
        except Exception as e:
            print(f"      FAILED to retrieve data_source: {e}")
            continue
        ds_props = ds.get("properties", {})
        _print_properties(ds_props, f"     Data-source [{i}] properties")
        if i == 0:
            final_props_for_analysis = ds_props

    if not data_sources and not db_props:
        print("\nNeither the database nor any data_source has properties.")

    missing, type_mismatch = _gap_analysis(final_props_for_analysis)

    print()
    if not missing and not type_mismatch:
        print("All required properties present with correct types.")
        sys.exit(0)

    if missing:
        print(f"Missing properties ({len(missing)}): {missing}")
    if type_mismatch:
        print(f"Type mismatches ({len(type_mismatch)}): {type_mismatch}")
    print()
    print("Fix: run scripts/bootstrap_kms_schema.py to add the missing properties.")
    sys.exit(1)


if __name__ == "__main__":
    main()
