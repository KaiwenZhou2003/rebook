#!/bin/bash
# 打包 Mac 应用（Apple 芯片）：生成 dist/rebook-<版本>-arm64.dmg
# 用法：scripts/build_mac.sh [版本号]
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="${1:-1.0.0}"
NAME="智读伴侣"

# 建议用独立的 Python（例如 uv 安装的），不要用 conda：conda 的库里会带上本机的用户目录路径。
#   uv venv --python-preference only-managed -p 3.12 .venv
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c "import webview, PyInstaller, fastapi" 2>/dev/null; then
  .venv/bin/python -m pip install -q -r requirements.txt -r requirements-build.txt
fi

# 在临时目录里打包：桌面、文稿开了 iCloud 同步时会给文件加上 Finder 信息，导致签名失败
WORK="${TMPDIR:-/tmp}"; WORK="${WORK%/}/rebook-build"
rm -rf "$WORK" && mkdir -p "$WORK" dist
export REBOOK_WORK="$WORK"

# 1. 图标：assets/icon.png（1024×1024）→ icon.icns
mkdir -p "$WORK/icon.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s assets/icon.png --out "$WORK/icon.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) assets/icon.png --out "$WORK/icon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$WORK/icon.iconset" -o "$WORK/icon.icns"

# 2. 打包成 .app
REBOOK_VERSION="$VERSION" MACOSX_DEPLOYMENT_TARGET=11.0 \
  .venv/bin/pyinstaller --noconfirm --clean --log-level WARN \
  --distpath "$WORK/dist" --workpath "$WORK/pyi" rebook.spec

# 3. 访达里显示中文名「智读伴侣」（文件名仍是 rebook.app，Spotlight 搜两个名字都能找到）
APP="$WORK/dist/rebook.app"
for lang in zh-Hans zh_CN en Base; do
  mkdir -p "$APP/Contents/Resources/$lang.lproj"
  printf '"CFBundleDisplayName" = "%s";\n"CFBundleName" = "%s";\n' "$NAME" "$NAME" \
    > "$APP/Contents/Resources/$lang.lproj/InfoPlist.strings"
done
xattr -cr "$APP"
codesign --force --deep --sign - "$APP"

# 4. 做成 .dmg（打开后把应用拖进「应用程序」即可）
DMG="dist/rebook-${VERSION}-arm64.dmg"
STAGE="$WORK/dmg"
rm -f "$DMG" && mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "$NAME" -srcfolder "$STAGE" -ov -format UDZO "$WORK/out.dmg" >/dev/null
cp "$WORK/out.dmg" "$DMG"
echo "完成：$APP"
echo "完成：$DMG ($(du -h "$DMG" | cut -f1))"
