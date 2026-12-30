"""Native Mac window calls this worker with a fixed action and a fixed host ID."""
import json
from pathlib import Path
import sys
import tempfile

from desktop.manager import Manager, Problem


def main():
    host, action, *trial = sys.argv[1:]
    home = Path.home()
    if trial:
        parent = Path(tempfile.gettempdir()).resolve()
        home = Path(trial[0]).resolve()
        if home.parent != parent or not home.name.startswith("orchledger-trial-") or not home.is_dir():
            raise ValueError("Invalid trial")
    try:
        archive = Path(sys._MEIPASS) / "payload.zip"
        value = Manager(home, host, archive, sandbox=bool(trial)).apply(action)
        return dict(ok=True, en=value, zh=value)
    except Problem as err:
        return dict(ok=False, en=err.en, zh=err.zh)
    except Exception as err:
        kind = type(err).__name__
        return dict(ok=False, en=f"Check permissions, files and client version ({kind}).",
                    zh=f"未完成。请检查写入权限、文件完整性和客户端版本（{kind}）。")


if __name__ == "__main__":
    print(json.dumps(main()))
