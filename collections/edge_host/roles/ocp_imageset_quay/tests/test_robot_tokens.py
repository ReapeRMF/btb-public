"""Robot token plaintext is removed with its temporary directory."""
from pathlib import Path

TASKS = Path(__file__).resolve().parents[1] / "tasks" / "store-robot-tokens.yaml"


def test_temp_dir_is_removed_in_always():
    text = TASKS.read_text(encoding="utf-8")
    assert "mktemp" in text
    assert "/var/tmp/quay-robot-tokens.plain" not in text.split("Shred leftover", 1)[0]
    assert "state: absent" in text
    assert "mirror_pull" in text
    assert text.index("Shred the robot token plaintext") < text.index("Remove the robot token directory")
