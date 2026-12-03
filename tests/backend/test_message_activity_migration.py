"""Static checks for the messages.activity migration (PDF圖文精讀 step summaries)."""

from pathlib import Path

MIGRATIONS = Path("supabase/migrations")
MIGRATION = MIGRATIONS / "20261203000000_message_activity.sql"


def _statements() -> str:
    sql = MIGRATION.read_text(encoding="utf-8")
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--")).lower()


def test_migration_exists_and_sorts_after_earlier_migrations() -> None:
    assert MIGRATION.exists()
    names = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    earlier = [name for name in names if name < MIGRATION.name]
    assert "20261126010000_project_description.sql" in earlier


def test_migration_adds_a_nullable_jsonb_column_idempotently() -> None:
    sql = _statements()
    assert "add column if not exists activity jsonb;" in sql
    assert "not null" not in sql.replace("activity is null", "")
    assert "default" not in sql


def test_migration_bounds_activity_to_an_array_of_at_most_24_entries() -> None:
    sql = _statements()
    assert "drop constraint if exists messages_activity_is_bounded_array" in sql
    assert "add constraint messages_activity_is_bounded_array" in sql
    assert "jsonb_typeof(activity) = 'array'" in sql
    assert "jsonb_array_length(activity) <= 24" in sql
    assert sql.index("drop constraint") < sql.index("add constraint")
