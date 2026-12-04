"""Build an R6 Playbook release: the app folder (PyInstaller), the installer (Inno Setup), the
source zip and latest.json, in dist/release/. --publish copies them to the team folder's
Releases (Google Drive), where the players' apps see the update (r6playbook.updates).

    python tools/build.py              # build only: test the installer before anyone gets it
    python tools/build.py --publish    # then hand it to the team
    python tools/build.py --overwolf   # the helper for the Overwolf app (desktop/): dist/helper/

--overwolf builds only the app folder, as the helper the desktop shell (desktop/, ow-electron)
starts headless: no installer, no release key, no update file (Overwolf delivers the app), and
no voice recognition (faster-whisper, CTranslate2 and the small.en model: ~550 MB), to stay
under Overwolf's 400 MB. Callouts are then off in the app (r6playbook.paths.VOICE).

latest.json is signed with the release key (tools/release_key.py), and holds the installer's
size and SHA-256: the app's updater only takes a release that checks out (r6playbook.updates).

Needs: the release key, the dev venv (pip install -e .[dev]), Inno Setup 6 (ISCC.exe), the models exported to
ONNX (r6playbook/models/hud.onnx, players.onnx), r6playbook/bin/r6-dissect.exe
(tools/build_dissect.py), Tesseract installed, and the faster-whisper small.en model in the
Hugging Face cache (any transcription run downloads it).

What goes in the installer: the app and Python, the ONNX models, voice transcription (the
small.en model, run on the CPU), Tesseract's English data (tesserocr reads in-process with its
own copy of the library) and r6-dissect. Not PyTorch or Ultralytics (training only), not
NVIDIA's CUDA libraries (736 MB; the CPU hears the same words), not OpenCV's own FFmpeg (PyAV
reads the videos). See prune().
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from r6playbook import __version__  # noqa: E402

NAME = "R6 Playbook"
EXE = "R6 Playbook"
BUILD, DIST = ROOT / "build", ROOT / "dist"
RELEASE = DIST / "release"
STAGE = BUILD / "stage"                       # extra files laid out as they go into the app
ICON = ROOT / "tools" / "assets" / "r6playbook.ico"
TESSERACT = Path(r"C:\Program Files\Tesseract-OCR")
WHISPER = "small.en"
ISCC = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"), Path(r"C:\Program Files\Inno Setup 6\ISCC.exe")]
PKG = ROOT / "r6playbook"

EXCLUDE = ["torch", "torchvision", "torchaudio", "ultralytics", "transformers", "onnx", "onnxslim", "matplotlib",
           "pandas", "scipy", "sympy", "IPython", "jupyter", "notebook", "tkinter", "polars", "tensorboard",
           "huggingface_hub.inference", "pytest"]
COLLECT_ALL = ["cryptography", "webview", "faster_whisper", "ctranslate2", "onnxruntime", "tesserocr", "segno", "av",
               "tokenizers"]
EXCLUDE += ["nvidia"]                                   # CUDA libraries: whisper runs on the CPU (r6playbook.audio)
PRUNE = ["cv2/opencv_videoio_ffmpeg*.dll",              # OpenCV's own FFmpeg: videos are read with PyAV
         "nvidia"]                                      # in case a hook still collects the CUDA libraries

THIRD_PARTY = """R6 Playbook {v} is free software under the GNU Affero General Public License,
version 3 (LICENSE.txt next to this file). It includes other people's work. Thank you to all of them.

- Python and its standard library (PSF licence)
- Ultralytics YOLO11: the HUD and player models were trained with it (AGPL-3.0). Whoever gets
  R6 Playbook can get its source code: it's next to each installer (r6playbook-{v}-source.zip).
- ONNX Runtime with DirectML (MIT), OpenCV (Apache-2.0), NumPy (BSD), PyAV and FFmpeg (BSD /
  LGPL-2.1), Pillow (MIT-CMU), pywebview (BSD), pystray (LGPL-3.0), psutil (BSD), segno (BSD),
  the Anthropic Python SDK (MIT)
- faster-whisper and CTranslate2 (MIT); OpenAI Whisper small.en, converted by Systran (MIT)
- Tesseract OCR (Apache-2.0) and tesserocr (MIT)
- GridStack (MIT), for the page layouts you arrange
- r6-dissect by redraskal, fork by ImAAhmad (MIT), with R6 Playbook's patch (tools/r6-dissect.patch)

Rainbow Six Siege is a trademark of Ubisoft. R6 Playbook isn't made or endorsed by Ubisoft.
"""


def log(msg):
    print(f"[build] {msg}", flush=True)


VOICE_MODULES = ["faster_whisper", "ctranslate2", "tokenizers", "hf_xet", "huggingface_hub"]


def check(overwolf: bool = False) -> list[str]:
    """What's missing before a build can start."""
    missing = []
    for p in (PKG / "models" / "hud.onnx", PKG / "models" / "players.onnx", PKG / "bin" / "r6-dissect.exe",
              TESSERACT / "tessdata" / "eng.traineddata"):
        if not p.exists():
            missing.append(str(p))
    if overwolf:
        return missing
    if not whisper_model():
        missing.append(f"the faster-whisper {WHISPER} model in the Hugging Face cache")
    if not iscc():
        missing.append("Inno Setup 6 (ISCC.exe)")
    if not release_key_ok():
        missing.append("the release signing key that matches the app (python tools/release_key.py)")
    return missing


def release_key_ok() -> bool:
    sys.path.insert(0, str(ROOT / "tools"))
    import release_key
    p = release_key.private_path()
    return p.exists() and release_key.PUBLIC.exists() and release_key.same_key(p.read_bytes(), release_key.PUBLIC.read_bytes())


def iscc() -> Path | None:
    return next((p for p in ISCC if p.exists()), None)


def whisper_model() -> Path | None:
    hub = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    snaps = sorted(glob.glob(str(hub / f"models--Systran--faster-whisper-{WHISPER}" / "snapshots" / "*")))
    return next((Path(s) for s in reversed(snaps) if (Path(s) / "model.bin").exists()), None)


def make_icon() -> None:
    """The brand mark (an orange rounded square with a dark centre) as a Windows icon."""
    if ICON.exists():
        return
    from PIL import Image, ImageDraw
    ICON.parent.mkdir(parents=True, exist_ok=True)
    big = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle((16, 16, 240, 240), radius=56, fill=(255, 181, 71, 255))
    d.rounded_rectangle((76, 76, 180, 180), radius=26, fill=(11, 13, 16, 255))
    big.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def stage(voice: bool = True) -> list[tuple[Path, str]]:
    """Files to add to the app: (source, folder inside the app's package dir)."""
    if STAGE.exists():
        shutil.rmtree(STAGE)
    tess = STAGE / "tesseract"
    (tess / "tessdata").mkdir(parents=True)
    shutil.copy2(TESSERACT / "tessdata" / "eng.traineddata", tess / "tessdata")
    if (TESSERACT / "tessdata" / "configs").exists():
        shutil.copytree(TESSERACT / "tessdata" / "configs", tess / "tessdata" / "configs")
    for lic in list(TESSERACT.glob("*LICENSE*")) + list(TESSERACT.glob("doc/*LICENSE*")):
        shutil.copy2(lic, tess / "LICENSE.txt")
    notices = THIRD_PARTY.format(v=__version__)
    if not voice:
        notices = notices.replace("- faster-whisper and CTranslate2 (MIT); OpenAI Whisper small.en, converted by Systran (MIT)\n", "")
    (STAGE / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8")
    shutil.copy2(ROOT / "LICENSE", STAGE / "LICENSE.txt")
    out = [(tess, "r6playbook/bin/tesseract")]
    if voice:
        wm = STAGE / f"whisper-{WHISPER}"
        wm.mkdir()
        for f in whisper_model().iterdir():          # the cache keeps links: copy what they point to
            shutil.copy2(f.resolve(), wm / f.name)
        out.append((wm, f"r6playbook/models/whisper-{WHISPER}"))
    return out


def pyinstaller(extra: list[tuple[Path, str]], overwolf: bool = False) -> Path:
    log("PyInstaller: building the " + ("Overwolf helper" if overwolf else "app folder") + " (a few minutes)")
    dist = DIST / "helper" if overwolf else DIST
    collect = [m for m in COLLECT_ALL if not (overwolf and m in VOICE_MODULES)]
    exclude = EXCLUDE + (VOICE_MODULES if overwolf else [])
    sep = os.pathsep
    datas = [(PKG / "layouts", "r6playbook/layouts"), (PKG / "templates", "r6playbook/templates"),
             (PKG / "maps", "r6playbook/maps"), (PKG / "data", "r6playbook/data"),
             (PKG / "app" / "page.html", "r6playbook/app"), (PKG / "app" / "phone.html", "r6playbook/app"),
             (PKG / "app" / "vendor", "r6playbook/app/vendor"),
             (PKG / "models" / "hud.onnx", "r6playbook/models"), (PKG / "models" / "players.onnx", "r6playbook/models"),
             (PKG / "bin" / "r6-dissect.exe", "r6playbook/bin"), (STAGE / "THIRD_PARTY_NOTICES.txt", "."),
             (STAGE / "LICENSE.txt", "."), *extra]
    args = [str(ROOT / "r6playbook" / "launcher.py"), "--name", EXE, "--onedir", "--windowed", "--noconfirm",
            "--clean", "--icon", str(ICON), "--distpath", str(dist),
            "--workpath", str(BUILD / ("pyinstaller-helper" if overwolf else "pyinstaller")),
            "--specpath", str(BUILD), "--collect-submodules", "r6playbook", "--hidden-import", "pystray._win32",
            "--paths", str(ROOT)]
    for src, dest in datas:
        args += ["--add-data", f"{src}{sep}{dest}"]
    for m in collect:
        args += ["--collect-all", m]
    for m in exclude:
        args += ["--exclude-module", m]
    subprocess.run([sys.executable, "-m", "PyInstaller", *args], check=True, cwd=ROOT)
    app = dist / EXE
    if not (app / f"{EXE}.exe").exists():
        raise SystemExit("PyInstaller didn't produce the app")
    prune(app)
    return app


def prune(app: Path) -> None:
    """Remove what PyInstaller collected but the app never loads (PRUNE, under _internal)."""
    root = app / "_internal"
    freed = 0
    for pat in PRUNE:
        for p in root.glob(pat):
            if p.is_dir():
                freed += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
                shutil.rmtree(p)
            else:
                freed += p.stat().st_size
                p.unlink()
    log(f"pruned {freed / 1e6:.0f} MB the app doesn't use")


ISS = r"""
#define AppName "{name}"
#define AppVersion "{version}"
#define AppExe "{exe}.exe"

[Setup]
AppId={{{{6A1E4C0B-9D3F-4C7E-8E41-5A1B2C3D4E5F}}
AppName={{#AppName}}
AppVersion={{#AppVersion}}
AppPublisher=RealYungBleach's squad (private beta)
DefaultDirName={{localappdata}}\Programs\{{#AppName}}
DefaultGroupName={{#AppName}}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir={out}
OutputBaseFilename=R6PlaybookSetup-{{#AppVersion}}
SetupIconFile={icon}
UninstallDisplayIcon={{app}}\{{#AppExe}}
Compression=lzma2/fast
SolidCompression=no
DiskSpanning=no
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Start R6 Playbook with Windows (in the tray, waiting for Siege)"

[Files]
Source: "{app_dir}\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; an update replaces the app's own files; your data (%LOCALAPPDATA%\R6 Playbook) isn't touched
Type: filesandordirs; Name: "{{app}}\_internal"

[Icons]
Name: "{{group}}\{{#AppName}}"; Filename: "{{app}}\{{#AppExe}}"
Name: "{{group}}\Uninstall {{#AppName}}"; Filename: "{{uninstallexe}}"
Name: "{{autodesktop}}\{{#AppName}}"; Filename: "{{app}}\{{#AppExe}}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "R6 Playbook"; ValueData: "QQ{{app}}\{{#AppExe}}QQ"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{{app}}\{{#AppExe}}"; Description: "Open R6 Playbook"; Flags: nowait postinstall skipifsilent
; the app's updater runs this installer with /SILENT /RELAUNCH=1: start the new version when done
Filename: "{{app}}\{{#AppExe}}"; Flags: nowait runasoriginaluser; Check: Relaunch

[Messages]
FinishedLabel=R6 Playbook is installed. Your matches, settings and recordings stay where they are when you update or uninstall.

[Code]
function Relaunch(): Boolean;
begin
  Result := WizardSilent() and (ExpandConstant('{{param:RELAUNCH|0}}') = '1');
end;
"""


def installer(app: Path) -> Path:
    log("Inno Setup: building the installer (this compresses ~2 GB: several minutes)")
    RELEASE.mkdir(parents=True, exist_ok=True)
    iss = BUILD / "r6playbook.iss"
    iss.write_text(ISS.format(name=NAME, version=__version__, exe=EXE, out=RELEASE, icon=ICON, app_dir=app)
                   .replace("QQ", '""'), encoding="utf-8")       # Inno's "" = a quote: the path stays quoted
    subprocess.run([str(iscc()), "/Q", str(iss)], check=True)
    out = RELEASE / f"R6PlaybookSetup-{__version__}.exe"
    if not out.exists():
        raise SystemExit("Inno Setup didn't produce the installer")
    return out


def source_zip() -> Path:
    """The source of this version (git archive of HEAD), with the third-party notices."""
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                           capture_output=True, text=True).stdout.strip()
    if dirty:
        log("note: uncommitted changes aren't in the source zip (it's the last commit)")
    out = RELEASE / f"r6playbook-{__version__}-source.zip"
    subprocess.run(["git", "archive", "--format=zip", f"--prefix=r6playbook-{__version__}/", "-o", str(out), "HEAD"],
                   cwd=ROOT, check=True)
    import zipfile
    with zipfile.ZipFile(out, "a") as z:
        z.write(STAGE / "THIRD_PARTY_NOTICES.txt", f"r6playbook-{__version__}/THIRD_PARTY_NOTICES.txt")
    return out


def latest(inst: Path, src: Path, notes: str) -> Path:
    """latest.json, signed: the updater checks the signature, then the installer's size and hash."""
    sys.path.insert(0, str(ROOT / "tools"))
    import release_key
    from r6playbook import updates
    meta = {"version": __version__, "installer": inst.name, "source": src.name, "notes": notes,
            "date": date.today().isoformat(), "size": inst.stat().st_size, "sha256": updates.sha256(inst)}
    meta["signature"] = updates.sign(meta, release_key.private_path().read_bytes())
    if not updates.verify(meta):
        raise SystemExit("the signature doesn't check out against the app's public key")
    p = RELEASE / "latest.json"
    p.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return p


def team_folder() -> Path | None:
    from r6playbook.app.service import SETTINGS
    try:
        f = json.loads(Path(SETTINGS).read_text(encoding="utf-8")).get("snapshot_folder")
    except (OSError, ValueError):
        return None
    return Path(f) if f else None


def publish() -> None:
    """Copy the built release into <team folder>/Releases: installer and source first, latest.json
    last (so no app sees a version whose installer hasn't arrived)."""
    folder = team_folder()
    if folder is None or not folder.exists():
        raise SystemExit("no team folder: set it in the app (Settings, Phone, snapshot folder)")
    files = {p.name: p for p in RELEASE.iterdir()}
    meta = json.loads(files["latest.json"].read_text(encoding="utf-8"))
    from r6playbook import updates
    if not updates.verify(meta) or updates.sha256(files[meta["installer"]]) != meta.get("sha256"):
        raise SystemExit("latest.json isn't signed, or the installer changed since the build: build again")
    dest = folder / "Releases"
    dest.mkdir(exist_ok=True)
    for name in (meta["installer"], meta["source"]):
        log(f"copying {name} to {dest}")
        shutil.copy2(files[name], dest / name)
    shutil.copy2(files["latest.json"], dest / "latest.json")
    log(f"published {meta['version']}: players' apps show the update once Drive has synced it")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--publish", action="store_true", help="copy the last build to the team folder's Releases")
    ap.add_argument("--notes", default="", help="one line for the update notice (what's new)")
    ap.add_argument("--skip-app", action="store_true", help="reuse dist/R6 Playbook (only remake the installer)")
    ap.add_argument("--overwolf", action="store_true",
                    help="only the helper for the Overwolf app, without voice recognition: dist/helper/")
    a = ap.parse_args()
    if a.publish:
        return publish()
    if a.overwolf:
        missing = check(overwolf=True)
        if missing:
            raise SystemExit("missing:\n  " + "\n  ".join(missing))
        make_icon()
        app = pyinstaller(stage(voice=False), overwolf=True)
        size = sum(f.stat().st_size for f in app.rglob("*") if f.is_file()) / 1e6
        log(f"done: {app} ({size:.0f} MB unpacked). Next: cd desktop && npm run build:qa")
        return
    missing = check()
    if missing:
        raise SystemExit("missing:\n  " + "\n  ".join(missing))
    make_icon()
    extra = stage()
    app = DIST / EXE if a.skip_app else pyinstaller(extra)
    inst = installer(app)
    src = source_zip()
    latest(inst, src, a.notes)
    size = inst.stat().st_size / 1e9
    log(f"done: {inst} ({size:.2f} GB), {src.name}, latest.json in {RELEASE}")
    log("test it, then: python tools/build.py --publish")


if __name__ == "__main__":
    main()
