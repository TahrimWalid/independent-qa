# Ship test: test what users will actually install

Contents: why · steps · per ecosystem · what counts as a finding

## Why

Everything else in a QA run usually exercises the developer's checkout. Users get something else: a wheel, an npm package, an app bundle, a container image. Missing data files, wrong entry points, dev-only dependencies and broken first runs only show up in the installed copy.

## Steps

1. **Build it the way the release does.** Use the project's release workflow or build command, from a clean checkout of the commit under test. Record the command and the artifact name in the report.
2. **Check the contents before installing.** Python wheels and sdists, and npm tarballs:
   ```bash
   python3 <skill_dir>/scripts/package_check.py python dist/<name>.whl --src src/<package>
   python3 <skill_dir>/scripts/package_check.py npm <name>.tgz --src .
   ```
   Every file it reports missing is a finding. It only detects absence, so the next step still matters.
3. **Install into a clean, isolated place.** Use a fresh virtualenv or pipx, with `HOME` and the app's home variable inside the run's sandbox. Nothing may be shared with the developer's environment or the repo. Never install system-wide (`safety.md` §12).
4. **Run the installed copy, not the repo.** Check:
   - the version
   - `--help`
   - the first run from an empty home
   - the core journey from the persona pass

   Confirm with a path check that the code running is the installed one, not the source tree.
5. **Uninstall** and check that it leaves nothing behind outside the app's documented data folder.

## Per ecosystem

| Ecosystem | Build | Contents | Clean install |
|---|---|---|---|
| Python | `python -m build` (or the project's release command) | `package_check.py python` | `python -m venv <sandbox>/venv && <sandbox>/venv/bin/pip install dist/*.whl`, or `PIPX_HOME=<sandbox>/pipx PIPX_BIN_DIR=<sandbox>/bin pipx install dist/*.whl` |
| npm | `npm pack` | `package_check.py npm` | `npm install --prefix <sandbox> ./<name>.tgz` |
| Rust | `cargo package` | `cargo package --list` vs the files the crate reads at runtime | `cargo install --path . --root <sandbox>` |
| Container | the project's `docker build` | `docker run --rm <image> ls` on the expected paths; image size | Run the image with no host mounts other than a scratch volume |
| Mobile / desktop app | the release build (not debug) | Inspect the bundle (.apk/.ipa/.app/.msi) for assets and permissions | Fresh install on a clean simulator or VM, then the first-run flow |

## What counts as a finding

- A file present in the source but missing from the package (high if the app needs it at runtime: rule packs, templates, migrations, translations).
- Entry points or commands that don't exist or don't run after installing.
- A first run that only works from the repo, for example because it reads `./data` relative to the checkout.
- A version that doesn't match the tag or changelog.
- Missing licence files for bundled third-party data.
- An unexpectedly large package (bundled test data, caches, `.git`, secrets).
- Leftovers after uninstalling.

Use `kind: functional` (or `content` for metadata and licences) with `where: "package: <artifact>"`.
