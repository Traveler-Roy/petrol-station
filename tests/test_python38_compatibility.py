import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _python38_syntax_error(path, source):
    try:
        tree = ast.parse(source, filename=str(path), feature_version=(3, 8))
        compile(tree, str(path), "exec")
    except SyntaxError as error:
        relative_path = path.relative_to(ROOT)
        return f"{relative_path}:{error.lineno}:{error.offset}:{error.msg}"
    return None


def test_syntax_helper_rejects_top_level_return():
    source = "return 1\n"

    assert ast.parse(source, feature_version=(3, 8))
    error = _python38_syntax_error(ROOT / "top_level_return.py", source)

    assert error == "top_level_return.py:1:1:'return' outside function"


def _root_python_paths():
    return [
        ROOT / "desktop_launcher.py",
        ROOT / "run_server.py",
        ROOT / "build_exe.py",
        ROOT / "build_win7_x86.py",
    ]


def _src_python_paths():
    return sorted((ROOT / "src").rglob("*.py"))


def _python38_paths():
    return _root_python_paths() + _src_python_paths()


def test_python38_compatibility_paths_are_complete():
    paths = _python38_paths()
    root_paths = _root_python_paths()
    src_paths = _src_python_paths()

    for path in root_paths:
        assert path.is_file()
    assert src_paths
    assert len(paths) == len(set(paths))
    assert ROOT / "src" / "petrol_station_app" / "app.py" in src_paths


def test_sources_parse_with_python38_grammar():
    failures = []

    for path in _python38_paths():
        source = path.read_text(encoding="utf-8")
        error = _python38_syntax_error(path, source)
        if error is not None:
            failures.append(error)

    assert failures == []
