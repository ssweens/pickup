"""Build the local, relocatable macOS application. Never install or open it."""
import ast
import base64
import io
import os
import plistlib
import shutil
import subprocess
import tempfile
import zipfile
from importlib.metadata import distribution
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
DESIGN = ROOT / 'design'
VERSION = '1.8.0'
DIST = ROOT / 'dist' / VERSION
APP_ID = 'local.pickup.sessions'


def sign(path):
    subprocess.run(['codesign', '--force', '--sign', '-', '--timestamp=none', path], check=True)


def bundle_python(resources):
    # Use the relocatable distribution, not the builder's pyenv or Homebrew interpreter.
    executable = Path(subprocess.check_output(
        ['uv', 'python', 'find', '--offline', '--managed-python', '3.12'], text=True).strip()).resolve()
    prefix = executable.parents[1]
    runtime = resources / 'Python'
    binary = runtime / 'bin/python3'
    library = runtime / 'lib/libpython3.12.dylib'
    for target in (binary, library):
        target.parent.mkdir(parents=True)
    shutil.copy(executable, binary)
    shutil.copy(prefix / 'lib' / library.name, library)
    subprocess.run(['install_name_tool', '-id', '@rpath/' + library.name, library], check=True)
    sign(library)
    sign(binary)

    stdlib = prefix / 'lib/python3.12'
    # CPython locates its exec_prefix by finding this directory alongside the zip.
    extensions = runtime / 'lib/python3.12/lib-dynload'
    extensions.mkdir(parents=True)
    for module in (stdlib / 'lib-dynload').glob('*.so'):
        sign(shutil.copy(module, extensions))
    licenses = resources / 'Licenses'
    licenses.mkdir()
    shutil.copyfile(stdlib / 'LICENSE.txt', licenses / 'Python.txt')
    with zipfile.ZipFile(runtime / 'lib/python312.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(stdlib.rglob('*.py')):
            rel = path.relative_to(stdlib)
            if rel.parts[0] in {'site-packages', 'ensurepip', 'idlelib', 'tkinter', 'turtledemo', 'test'}:
                continue
            if path.name.startswith('_sysconfigdata_'):
                # Keep ABI settings, not the builder's home, compiler flags or SDK paths.
                config = ast.literal_eval(path.read_text().partition('build_time_vars =')[2].strip())
                portable = {k: v for k, v in config.items() if '/' not in str(v)}
                archive.writestr(rel.as_posix(), f'build_time_vars = {portable!r}\n')
            else:
                archive.write(path, rel.as_posix())
        for package, module in [('markdown-it-py', 'markdown_it'), ('mdurl', 'mdurl')]:
            dist = distribution(package)
            for entry in dist.files:
                if entry.parts[0] == module and entry.suffix == '.py':
                    archive.write(dist.locate_file(entry), entry.as_posix())
                elif entry.name.startswith('LICENSE'):
                    shutil.copyfile(dist.locate_file(entry), licenses / f'{package}-{entry.name}')
    # Fail the build rather than shipping a helper that silently imports from the build machine.
    subprocess.run([binary, '-I', '-S', '-B', '-c',
                    ('import sys, sysconfig, pathlib, markdown_it, hashlib, subprocess, datetime, unicodedata; '
                     'assert sys.exec_prefix == sys.prefix == sysconfig.get_config_var("prefix"); '
                     'assert sysconfig.get_config_var("SOABI") == sys.implementation.cache_tag + "-darwin"; '
                     'assert pathlib.Path(sys.prefix).resolve() == pathlib.Path(sys.executable).resolve().parents[1]; '
                     'assert markdown_it.MarkdownIt().render("Pickup").strip() == "<p>Pickup</p>"')], check=True)


def bundle(app):
    contents = app / 'Contents'
    resources = contents / 'Resources'
    binaries = contents / 'MacOS'
    resources.mkdir(parents=True)
    binaries.mkdir()

    # Only the shipped interface. The original design studies never enter the bundle.
    html = (DESIGN / 'index.html').read_text()
    for extension in ('css', 'js'):
        assets = [DESIGN / f'{name}.{extension}' for name in ('sessions', 'switcher')]
        html = html.replace(f'@@{extension}@@', '\n'.join(path.read_text() for path in assets))
    with Image.open(DESIGN / 'Pickup.png') as icon:
        icon.save(resources / 'Pickup.icns', format='ICNS')
        truck = io.BytesIO()
        icon.crop(icon.getbbox()).resize((120, 120), Image.Resampling.LANCZOS).save(truck, format='PNG')
    (resources / 'Pickup.html').write_text(html.replace('@@truck@@', base64.b64encode(truck.getvalue()).decode()))
    for script in [DESIGN / 'recent.py', DESIGN / 'pickup_mcp.py', DESIGN / 'model.mjs',
                   ROOT / 'scripts/session_recover.py',
                   ROOT / 'scripts/summarize.py', ROOT / 'scripts/redact.py']:
        shutil.copyfile(script, resources / script.name)
    bundle_python(resources)
    (contents / 'Info.plist').write_bytes(plistlib.dumps({
        'CFBundleExecutable': 'Pickup', 'CFBundleName': 'Pickup', 'CFBundlePackageType': 'APPL',
        'CFBundleIdentifier': APP_ID, 'CFBundleIconFile': 'Pickup.icns', 'CFBundleDisplayName': 'Pickup',
        'CFBundleShortVersionString': VERSION, 'CFBundleVersion': '16', 'NSHighResolutionCapable': True,
        'LSApplicationCategoryType': 'public.app-category.developer-tools', 'LSMinimumSystemVersion': '14.0',
    }))
    subprocess.run(['swiftc', '-parse-as-library', '-O', '-target', f'{os.uname().machine}-apple-macosx14.0',
                    DESIGN / 'Pickup.swift', DESIGN / 'History.swift',
                    '-o', binaries / 'Pickup'], check=True)
    sign(app)
    subprocess.run(['codesign', '--verify', '--deep', '--strict', app], check=True)


def build():
    DIST.mkdir(parents=True, exist_ok=True)
    target = DIST / 'Pickup.app'
    with tempfile.TemporaryDirectory(dir=DIST) as stage:
        app = Path(stage) / target.name
        bundle(app)
        if target.exists():
            info = plistlib.loads((target / 'Contents/Info.plist').read_bytes())
            if target.is_symlink() or info.get('CFBundleIdentifier') != APP_ID:
                raise FileExistsError(target)
            target.rename(Path(stage) / 'previous.app')
        app.rename(target)
    print(target)


if __name__ == '__main__':
    build()
