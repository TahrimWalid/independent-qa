import json

from conftest import run_script

ESC = "\x1b"


def test_contrast_flags_grey_on_grey_and_passes_good_text(tmp_path):
    bad = tmp_path / "bad.ansi"
    bad.write_text(f"{ESC}[38;2;128;128;128m{ESC}[48;2;120;120;120mhard to read{ESC}[0m\nfine text\n")
    p = run_script("ansi_render.py", "contrast", bad, "--json")
    assert p.returncode == 1
    runs = json.loads(p.stdout)["low_contrast_runs"]
    assert len(runs) == 1 and runs[0]["text"] == "hard to read" and runs[0]["row"] == 1
    assert runs[0]["severity"].startswith("severe")
    good = tmp_path / "good.ansi"
    good.write_text(f"{ESC}[97;40mwhite on black{ESC}[0m\n")
    assert run_script("ansi_render.py", "contrast", good).returncode == 0


def test_region_limits_the_check(tmp_path):
    f = tmp_path / "s.ansi"
    f.write_text(f"{ESC}[38;5;240;48;5;239mdimmed backdrop{ESC}[0m\n{ESC}[97;44mdialog{ESC}[0m\n")
    assert run_script("ansi_render.py", "contrast", f).returncode == 1
    assert run_script("ansi_render.py", "contrast", f, "--region", "2-2").returncode == 0


def test_wide_characters_stay_in_one_run(tmp_path):
    f = tmp_path / "w.ansi"
    f.write_text(f"{ESC}[38;2;100;100;100;48;2;90;90;90m李雷 abc{ESC}[0m\n")
    p = run_script("ansi_render.py", "contrast", f, "--json")
    runs = json.loads(p.stdout)["low_contrast_runs"]
    assert [r["text"] for r in runs] == ["李雷 abc"]


def test_svg_is_written(tmp_path):
    f = tmp_path / "s.ansi"
    f.write_text(f"{ESC}[1;31mError{ESC}[0m <tag> & more\n")
    out = tmp_path / "s.svg"
    p = run_script("ansi_render.py", "svg", f, "--out", out)
    assert p.returncode == 0, p.stderr
    svg = out.read_text()
    assert svg.startswith("<svg") and "&lt;" in svg and 'fill="#cd0000"' in svg
