"""Recreate the last running release from the unmerged working tree in a local scratch directory."""
from pathlib import Path
import secrets
import shutil

root = Path(__file__).resolve().parents[1]
lab = root / ".lab"
if lab.exists():
    raise SystemExit("已有现场。先运行 bash incident.sh down，或从新的干净副本开始。")
lab.mkdir(mode=0o700)
(lab / "project").write_text("b5case" + secrets.token_hex(5))
for name in ("app", "deploy", "scripts", "incident"):
    shutil.copytree(root / name, lab / name)
for name in ("compose.yaml", ".env.example"):
    shutil.copy2(root / name, lab / name)
assets = lab / "app/assets"
for file in (assets / "migrations").glob("0005_*.py"):
    file.unlink()
for name in ("models.py", "views.py"):
    file = assets / name
    file.write_text("".join(line for line in file.read_text().splitlines(keepends=True)
                            if not any(x in line for x in ("serial_number", "remark"))))

