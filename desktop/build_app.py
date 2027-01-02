#!/usr/bin/env python3
"""Build a self-contained macOS Sparrow.app and Sparrow.dmg bundle.

Embeds:
- Native SwiftUI + AppKit app (chat, monitor, settings, onboarding, menu bar)
- Compiled Sparrow Metal 4 inference engine (build/splash + *.metallib)
- Splash 1.9.3 Python server + install modules + local control panel backend
- Relocatable standalone Python 3.13 runtime (zero user setup required)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
DEFAULT_VERSION = "1.1.5"
BUNDLE_ID = "io.github.yantianlong.sparrow"
UPSTREAM_VERSION = "1.9.3-m1"


def run(cmd, env=None, cwd=None, quiet=False):
    if not quiet:
        preview = " ".join(str(c) for c in cmd)
        if len(preview) > 220:
            preview = preview[:220] + " ..."
        print("+", preview, flush=True)
    subprocess.run(cmd, env=env, cwd=cwd, check=True)


def locate_standalone_python(override: str | None) -> Path:
    candidates = []
    if override:
        candidates.append(Path(override))
    candidates += [
        Path("/opt/homebrew/opt/splash/libexec/python"),
        ROOT / "python",
        Path("/Applications/Sparrow.app/Contents/Resources/runtime/python"),
    ]
    for c in candidates:
        py = c / "bin" / "python3"
        if py.exists():
            return c.resolve()
    raise FileNotFoundError(
        "Standalone Python runtime not found. Pass --python-dir or install splash via Homebrew."
    )


def compile_app_icon(res_dir: Path, macos_min: str = "26.4") -> None:
    """Compile desktop/AppIcon.icon into native macOS 26/27 Assets.car + AppIcon.icns via actool."""
    env = os.environ.copy()
    xcode = Path("/Applications/Xcode.app/Contents/Developer")
    if xcode.exists() and not env.get("DEVELOPER_DIR"):
        env["DEVELOPER_DIR"] = str(xcode)
    icon_bundle = DESKTOP / "AppIcon.icon"
    assert icon_bundle.is_dir(), f"Missing {icon_bundle}"
    with tempfile.TemporaryDirectory(prefix="sparrow-actool-") as tmp:
        run(
            [
                "xcrun",
                "actool",
                str(icon_bundle),
                "--compile",
                str(res_dir),
                "--platform",
                "macosx",
                "--minimum-deployment-target",
                macos_min,
                "--app-icon",
                "AppIcon",
                "--output-partial-info-plist",
                str(Path(tmp) / "icon.plist"),
            ],
            env=env,
        )
    assert (res_dir / "Assets.car").is_file(), "actool did not produce Assets.car"
    assert (res_dir / "AppIcon.icns").is_file(), "actool did not produce AppIcon.icns"


def build_swift_binary(out_bin: Path) -> None:
    env = os.environ.copy()
    xcode = Path("/Applications/Xcode.app/Contents/Developer")
    if xcode.exists() and not env.get("DEVELOPER_DIR"):
        env["DEVELOPER_DIR"] = str(xcode)
    sources = sorted(
        p for p in DESKTOP.rglob("*.swift")
        if ".build" not in p.parts and "Tests" not in p.parts
    )
    assert sources, "No Swift sources found under desktop/"
    run(
        [
            "xcrun",
            "swiftc",
            "-O",
            "-swift-version",
            "5",
            "-parse-as-library",
            "-target",
            "arm64-apple-macosx26.4",
            "-framework",
            "AppKit",
            "-framework",
            "SwiftUI",
            "-framework",
            "UniformTypeIdentifiers",
            *[str(p) for p in sources],
            "-o",
            str(out_bin),
        ],
        env=env,
    )


def write_info_plist(plist_path: Path, version: str) -> None:
    short_version = version.split("-")[0]
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleDisplayName</key>
  <string>Sparrow</string>
  <key>CFBundleExecutable</key>
  <string>Sparrow</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIconName</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>{BUNDLE_ID}</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Sparrow</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>{short_version}</string>
  <key>CFBundleVersion</key>
  <string>{version}</string>
  <key>LSArchitecturePriority</key>
  <array><string>arm64</string></array>
  <key>LSMinimumSystemVersion</key>
  <string>26.4</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
  <key>NSPrincipalClass</key>
  <string>NSApplication</string>
</dict>
</plist>
"""
    plist_path.write_text(plist, encoding="utf-8")


def stage_runtime(runtime_dir: Path, python_src: Path, version: str, engine_src: Path = ROOT / "build") -> None:
    runtime_dir.mkdir(parents=True, exist_ok=True)
    (runtime_dir / "engine").mkdir(parents=True, exist_ok=True)
    (runtime_dir / "docs").mkdir(parents=True, exist_ok=True)

    # Core compiled engine
    for f in ("splash", "splash.metallib", "host-step.metallib"):
        src = engine_src / f
        if src.exists():
            shutil.copy2(src, runtime_dir / "engine" / f)
    assert (runtime_dir / "engine" / "splash").exists(), "Missing build/splash binary"

    # Python runtime modules & panel (never bundle local install/models symlinks or user state)
    for d in ("install", "server", "panel"):
        shutil.copytree(
            ROOT / d,
            runtime_dir / d,
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", ".DS_Store", "settings.json",
                "models", "agents", "profiles", "download-token",
            ),
        )
    for f in ("sparrow", "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES", "README.md", "README_CN.md"):
        if (ROOT / f).exists():
            shutil.copy2(ROOT / f, runtime_dir / f)
    if (ROOT / "docs" / "sparrow-optimizations.md").exists():
        shutil.copy2(ROOT / "docs" / "sparrow-optimizations.md", runtime_dir / "docs" / "sparrow-optimizations.md")

    (runtime_dir / "release.json").write_text(
        json.dumps({"version": version, "channel": "sparrow", "upstream": UPSTREAM_VERSION}, indent=2) + "\n",
        encoding="utf-8",
    )

    # Copy standalone relocatable Python runtime (preserving symlinks)
    shutil.copytree(python_src, runtime_dir / "python", symlinks=True)


DMG_README_FILENAME = "首次打开必看-README.txt"
DMG_README_TEXT = """================================================================
  Sparrow · 首次打开提示（必看） / First-Launch Guide
================================================================

【中文说明】
1. 请先将 Sparrow.app 拖入右侧的 Applications（应用程序）文件夹。
2. 首次打开如果遇到 macOS 报错：
   “已损坏，无法打开，你应该将它移到废纸篓。”

   这是因为开源免费构建未经过苹果付费公证，并非文件损坏！
   按下面步骤 5 秒即可解决：

   ① 打开 macOS 自带的「终端」（Terminal）；
   ② 输入以下命令：

        xattr -cr 

      ⚠️ 重要提醒：在 -cr 后面一定要加上一个空格！
   ③ 直接把「应用程序」里的 Sparrow.app 图标拖动到终端窗口里面；
   ④ 按下回车键（Enter），之后即可正常双击打开 Sparrow.app。

----------------------------------------------------------------

[English]
1. Drag Sparrow.app into the Applications folder first.
2. If macOS shows on first launch:
   "Sparrow is damaged and can't be opened. You should move it to the Trash."

   This happens because free community builds are ad-hoc signed
   (not Apple-notarized) — the app is NOT damaged. Fix it in 5 seconds:

   1) Open Terminal;
   2) Type:

        xattr -cr 

      IMPORTANT: Include a trailing space after -cr!
   3) Drag the Sparrow.app icon from Applications into the Terminal window;
   4) Press Return (Enter), then double-click Sparrow.app to launch normally.

================================================================
GitHub: https://github.com/YanTianlong-01/sparrow
"""


def generate_dmg_background(out_png: Path) -> None:
    """Generate a crisp 620x400 (@2x = 1240x800) Strata-style DMG background with drag arrow."""
    py_exe = locate_standalone_python(None) / "bin" / "python3"
    script = r"""
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

out = Path(sys.argv[1])
W, H = 1240, 800  # 620x400 pt @2x Retina
img = Image.new("RGBA", (W, H), (22, 26, 31, 255))
draw = ImageDraw.Draw(img)

# Subtle Strata dark-slate vertical gradient (clean contrast for macOS Finder labels & icons)
for y in range(H):
    t = y / H
    r = int(20 + t * 8)
    g = int(24 + t * 10)
    b = int(30 + t * 10)
    draw.line([(0, y), (W, y)], fill=(r, g, b, 255))

# Subtle emerald top accent bar
draw.rectangle([0, 0, W, 6], fill=(47, 194, 138, 255))

# Subtle drop-zone dashed card behind Sparrow.app -> Applications
draw.rounded_rectangle([120, 115, 1120, 495], radius=36, fill=(28, 33, 40, 220), outline=(48, 56, 66, 255), width=3)

# Crisp emerald drag arrow centered between Sparrow.app (x=340) and Applications (x=900) at y=315
ay = 315
shaft_x0, shaft_x1 = 520, 710
# Glow line
draw.line([(shaft_x0, ay), (shaft_x1 - 8, ay)], fill=(47, 194, 138, 90), width=22)
# Main arrow shaft
draw.line([(shaft_x0, ay), (shaft_x1 - 6, ay)], fill=(47, 194, 138, 255), width=10)
# Arrow head
head = [(shaft_x1 + 16, ay), (shaft_x1 - 30, ay - 34), (shaft_x1 - 30, ay + 34)]
draw.polygon(head, fill=(47, 194, 138, 255))

# Helper caption inside top of window
def load_font(sz):
    for p in (
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Songti.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/PingFang.ttc",
    ):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, sz)
            except Exception:
                pass
    return ImageFont.load_default()

f_title = load_font(30)
f_sub = load_font(22)
title = "Drag Sparrow.app to Applications"
sub = "将 Sparrow.app 拖入右侧 Applications 文件夹安装"
tb = draw.textbbox((0, 0), title, font=f_title)
sb = draw.textbbox((0, 0), sub, font=f_sub)
draw.text(((W - (tb[2] - tb[0])) // 2, 34), title, font=f_title, fill=(236, 238, 242, 255))
draw.text(((W - (sb[2] - sb[0])) // 2, 74), sub, font=f_sub, fill=(147, 153, 166, 255))

# Subtle pill around bottom README icon slot (center x=620, y=625)
draw.rounded_rectangle([390, 535, 850, 760], radius=26, fill=(26, 30, 36, 180), outline=(42, 48, 56, 255), width=2)

img.save(out, dpi=(144, 144))
"""
    run([str(py_exe), "-c", script, str(out_png)])


def _ensure_ds_store_python() -> Path:
    """Create a tiny build-local venv with pure-Python ds-store + mac-alias (zero Finder permissions needed)."""
    venv_dir = ROOT / "build" / "dmg-venv"
    py = venv_dir / "bin" / "python3"
    if py.exists():
        check = subprocess.run([str(py), "-c", "import ds_store, mac_alias"], capture_output=True)
        if check.returncode == 0:
            return py
    venv_dir.parent.mkdir(parents=True, exist_ok=True)
    run([sys.executable, "-m", "venv", str(venv_dir)])
    run([str(py), "-m", "pip", "install", "--quiet", "ds-store", "mac-alias"])
    return py


def write_dmg_ds_store(mount_point: Path, bg_rel: str, readme_name: str) -> None:
    """Write a native macOS Finder .DS_Store directly (window bounds, background picture, icon coordinates)."""
    py = _ensure_ds_store_python()
    writer = r"""
import sys
from pathlib import Path
from ds_store import DSStore
from mac_alias import Alias, Bookmark

mnt = Path(sys.argv[1])
bg_path = mnt / sys.argv[2]
readme_name = sys.argv[3]

alias = Alias.for_file(str(bg_path))
bookmark = Bookmark.for_file(str(bg_path))

ds_path = mnt / ".DS_Store"
with DSStore.open(str(ds_path), "w+") as d:
    d["."]["vstl"] = ("type", b"icnv")
    d["."]["bwsp"] = {
        "ContainerShowSidebar": False,
        "ShowPathbar": False,
        "ShowSidebar": False,
        "ShowStatusBar": False,
        "ShowTabView": False,
        "ShowToolbar": False,
        "WindowBounds": "{{220, 140}, {620, 400}}",
    }
    d["."]["icvp"] = {
        "viewOptionsVersion": 1,
        "backgroundType": 2,
        "backgroundColorRed": 0.086,
        "backgroundColorGreen": 0.102,
        "backgroundColorBlue": 0.122,
        "backgroundImageAlias": alias.to_bytes(),
        "backgroundImageBookmark": bookmark.to_bytes(),
        "gridOffsetX": 0.0,
        "gridOffsetY": 0.0,
        "gridSpacing": 100.0,
        "arrangeBy": "none",
        "showIconPreview": True,
        "showItemInfo": False,
        "labelOnBottom": True,
        "iconSize": 96.0,
        "textSize": 13.0,
        "scrollPositionX": 0.0,
        "scrollPositionY": 0.0,
    }
    # Left: Sparrow.app  -->  [green arrow on bg.png]  -->  Right: Applications
    d["Sparrow.app"]["Iloc"] = (170, 165)
    d["Applications"]["Iloc"] = (450, 165)
    d[readme_name]["Iloc"] = (310, 315)
print("WROTE NATIVE .DS_Store:", ds_path, ds_path.stat().st_size, "bytes")
"""
    run([str(py), "-c", writer, str(mount_point), bg_rel, readme_name])


def create_dmg(app_path: Path, dmg_path: Path) -> None:
    if dmg_path.exists():
        dmg_path.unlink()
    with tempfile.TemporaryDirectory(prefix="sparrow-dmg-") as tmp:
        tmp_path = Path(tmp)
        stage = tmp_path / "dmg-root"
        stage.mkdir()
        shutil.copytree(app_path, stage / "Sparrow.app", symlinks=True)
        os.symlink("/Applications", stage / "Applications")
        (stage / DMG_README_FILENAME).write_text(DMG_README_TEXT, encoding="utf-8")
        bg_dir = stage / ".background"
        bg_dir.mkdir()
        generate_dmg_background(bg_dir / "bg.png")

        rw_dmg = tmp_path / "Sparrow-rw.dmg"
        run(
            [
                "hdiutil",
                "create",
                "-volname",
                "Sparrow",
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                "UDRW",
                "-fs",
                "HFS+",
                str(rw_dmg),
            ]
        )

        # Mount writable DMG and write binary .DS_Store directly (deterministic, zero Finder permission popups)
        mount_out = subprocess.check_output(
            ["hdiutil", "attach", "-readwrite", "-noverify", "-noautoopen", str(rw_dmg)],
            text=True,
        )
        mount_point = None
        for line in mount_out.splitlines():
            if "/Volumes/" in line:
                mount_point = line[line.index("/Volumes/") :].strip()
                break
        if mount_point:
            try:
                write_dmg_ds_store(Path(mount_point), ".background/bg.png", DMG_README_FILENAME)
                subprocess.run(["sync"], check=False)
            finally:
                subprocess.run(["hdiutil", "detach", mount_point, "-force"], check=False)

        run(
            [
                "hdiutil",
                "convert",
                str(rw_dmg),
                "-format",
                "UDZO",
                "-imagekey",
                "zlib-level=9",
                "-ov",
                "-o",
                str(dmg_path),
            ]
        )


def write_sha256(file_path: Path) -> None:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sha_path = file_path.with_suffix(file_path.suffix + ".sha256")
    sha_path.write_text(f"{h.hexdigest()}  {file_path.name}\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build Sparrow.app and Sparrow.dmg")
    ap.add_argument("--version", default=DEFAULT_VERSION)
    ap.add_argument("--python-dir", default=None)
    ap.add_argument("--runtime-dir", default=None,
                    help="Reuse engine and Python from an existing installed runtime")
    ap.add_argument("--sign", default="-", help="codesign identity (default '-' ad-hoc)")
    ap.add_argument("--no-dmg", action="store_true")
    args = ap.parse_args()

    python_src = None if args.runtime_dir else locate_standalone_python(args.python_dir)
    dist = ROOT / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    app_dir = dist / "Sparrow.app"
    if app_dir.exists():
        shutil.rmtree(app_dir)

    contents = app_dir / "Contents"
    macos_dir = contents / "MacOS"
    res_dir = contents / "Resources"
    macos_dir.mkdir(parents=True)
    res_dir.mkdir(parents=True)

    print("1/5 Building native Swift binary...", flush=True)
    build_swift_binary(macos_dir / "Sparrow")

    print("2/5 Compiling native macOS AppIcon (Assets.car + AppIcon.icns)...", flush=True)
    compile_app_icon(res_dir)
    write_info_plist(contents / "Info.plist", args.version)

    if args.runtime_dir:
        runtime_src = Path(args.runtime_dir).expanduser().resolve()
        print(f"3/5 Reusing engine and Python from {runtime_src}...", flush=True)
        stage_runtime(res_dir / "runtime", runtime_src / "python", args.version, runtime_src / "engine")
    else:
        print(f"3/5 Staging self-contained runtime + Python from {python_src}...", flush=True)
        stage_runtime(res_dir / "runtime", python_src, args.version)

    print(f"4/5 Signing Sparrow.app (identity={args.sign})...", flush=True)
    run(["codesign", "--force", "--deep", "--sign", args.sign, str(app_dir)])

    if not args.no_dmg:
        dmg_path = dist / f"Sparrow-v{args.version}-macos-arm64.dmg"
        print(f"5/5 Packaging {dmg_path.name}...", flush=True)
        create_dmg(app_dir, dmg_path)
        write_sha256(dmg_path)
        print(f"DONE: {app_dir} ({dmg_path.stat().st_size / (1 << 20):.1f} MiB DMG)", flush=True)
    else:
        print(f"DONE: {app_dir}", flush=True)


if __name__ == "__main__":
    main()
