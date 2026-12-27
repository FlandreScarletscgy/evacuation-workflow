from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_entry_module():
    path = Path(__file__).resolve().parents[1] / "tools" / "check_windows_package.py"
    spec = importlib.util.spec_from_file_location("check_windows_package_under_test", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_check_windows_package_entrypoint_delegates_to_checker(tmp_path: Path, capsys) -> None:
    module = _load_entry_module()

    class Result:
        ok = True

    calls = []
    module.check_windows_package_root = lambda root: calls.append(Path(root)) or Result()
    module.format_package_check_result = lambda _result: "ok"

    assert module.main([str(tmp_path)]) == 0
    assert calls == [tmp_path]
    assert "ok" in capsys.readouterr().out
