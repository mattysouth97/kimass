"""Bootstrap KMS database schema via Notion API.

Adds any missing properties (Source, Participants, Date, Original Link,
AI Summary, Tags) to the configured KIMBISEO_KMS_DB_ID database's first
data_source. Idempotent: existing properties are not touched.

The Name (title) property cannot be added via API — Notion always auto-creates
it with the default name "Name". If your KMS database's title column has a
different name, rename it to "Name" in the Notion UI before running this
script (or update the integration code to accept the alternate name).

Run from project root, with --confirm to actually write:
    .\\.venv\\Scripts\\python.exe scripts\\bootstrap_kms_schema.py --confirm
"""
import os
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402
load_dotenv()

from notion_client import Client  # noqa: E402


# Property definitions per the May-16b KMS revision spec section 2.1.
# Each value is a Notion property-creation payload.
REQUIRED_NEW = {
    "Source":        {"select": {}},
    "Participants":  {"multi_select": {}},
    "Date":          {"date": {}},
    "Original Link": {"url": {}},
    "AI Summary":    {"rich_text": {}},
    "Tags":          {"multi_select": {}},
}


def main():
    if "--confirm" not in sys.argv:
        print(__doc__)
        print("REFUSING — pass --confirm to actually write schema changes.")
        sys.exit(2)

    db_id = os.environ.get("KIMBISEO_KMS_DB_ID")
    if not db_id:
        print("ABORT: KIMBISEO_KMS_DB_ID not set")
        sys.exit(3)

    client = Client(auth=os.environ["NOTION_API_KEY"])
    db = client.databases.retrieve(database_id=db_id)
    data_sources = db.get("data_sources", []) or []
    if not data_sources:
        print("ABORT: database has no data_sources — cannot bootstrap")
        sys.exit(4)

    ds_id = data_sources[0]["id"]
    ds_name = data_sources[0].get("name", "(unnamed)")
    print(f"Targeting data_source [0] {ds_name!r}  id={ds_id}")

    ds = client.data_sources.retrieve(data_source_id=ds_id)
    existing_props = set(ds.get("properties", {}).keys())
    print(f"\nExisting properties on data_source: {sorted(existing_props) or '(none)'}")

    to_add = {name: defn for name, defn in REQUIRED_NEW.items() if name not in existing_props}
    if not to_add:
        print("Nothing to add — all required non-title properties already present.")
        sys.exit(0)

    print(f"\nWill add {len(to_add)} properties:")
    for name in to_add:
        print(f"  + {name}  type={list(to_add[name].keys())[0]}")

    response = client.data_sources.update(
        data_source_id=ds_id,
        properties=to_add,
    )

    print("\nUpdate request returned.")
    new_props = set(response.get("properties", {}).keys())
    added = new_props - existing_props
    print(f"Properties now on data_source: {sorted(new_props)}")
    print(f"Added: {sorted(added)}")

    not_added = set(to_add.keys()) - added
    if not_added:
        print(f"\nWARNING: requested but not added: {sorted(not_added)}")
        sys.exit(5)
    print("\nSchema bootstrap complete.")


if __name__ == "__main__":
    main()
