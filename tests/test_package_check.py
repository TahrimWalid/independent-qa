import io
import json
import tarfile
import zipfile

from conftest import run_script


def make_tgz(path, files):
    with tarfile.open(path, "w:gz") as t:
        for name, data in files.items():
            info = tarfile.TarInfo("package/" + name)
            raw = data.encode()
            info.size = len(raw)
            t.addfile(info, io.BytesIO(raw))


def test_npm_entry_targets_and_dot_paths(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({
        "name": "demo", "version": "1.2.3", "main": "./lib/index.js", "bin": {"demo": "./.bin/demo.js"},
        "exports": {".": {"import": "./lib/index.mjs"}}, "files": ["lib", ".bin"]}))
    make_tgz(tmp_path / "ok.tgz", {"lib/index.js": "x", "lib/index.mjs": "x", ".bin/demo.js": "x", "package.json": "{}"})
    p = run_script("package_check.py", "npm", tmp_path / "ok.tgz", "--src", tmp_path, "--json")
    assert p.returncode == 0, p.stdout
    assert json.loads(p.stdout)["missing_entry_targets"] == []
    make_tgz(tmp_path / "bad.tgz", {"lib/index.js": "x", "package.json": "{}"})
    p = run_script("package_check.py", "npm", tmp_path / "bad.tgz", "--src", tmp_path, "--json")
    assert p.returncode == 1
    assert json.loads(p.stdout)["missing_entry_targets"] == ["./.bin/demo.js", "./lib/index.mjs"]


def test_npm_without_package_json_is_a_clear_error(tmp_path):
    make_tgz(tmp_path / "a.tgz", {"index.js": "x"})
    (tmp_path / "empty").mkdir()
    p = run_script("package_check.py", "npm", tmp_path / "a.tgz", "--src", tmp_path / "empty")
    assert p.returncode != 0
    assert "no package.json" in p.stderr
    assert "Traceback" not in p.stderr


def test_python_wheel_missing_data_file(tmp_path):
    src = tmp_path / "src" / "mypkg"
    (src / "templates").mkdir(parents=True)
    (src / "__init__.py").write_text("")
    (src / "templates" / "a.html").write_text("a")
    (src / "rules.yaml").write_text("r")
    whl = tmp_path / "mypkg-1.0-py3-none-any.whl"
    with zipfile.ZipFile(whl, "w") as z:
        z.writestr("mypkg/__init__.py", "")
        z.writestr("mypkg/templates/a.html", "a")
        z.writestr("mypkg-1.0.dist-info/METADATA", "Name: mypkg\nVersion: 1.0\n")
        z.writestr("mypkg-1.0.dist-info/entry_points.txt", "[console_scripts]\nmypkg = mypkg:main\n")
    p = run_script("package_check.py", "python", whl, "--src", src, "--json")
    assert p.returncode == 1
    out = json.loads(p.stdout)
    assert out["missing_from_package"] == ["rules.yaml"]
    assert out["version"] == "1.0"
    assert out["console_scripts"] == ["mypkg = mypkg:main"]
