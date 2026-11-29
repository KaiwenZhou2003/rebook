#!/bin/sh
# 用 Chrome headless 把 SVG 渲染成 PNG，再生成 static/logo.png 和 assets/icon.ico
set -e
cd "$(dirname "$0")"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
shot() { "$CHROME" --headless=new --disable-gpu --hide-scrollbars --default-background-color=00000000 \
  --window-size=1024,1024 --screenshot="$PWD/$2" "file://$PWD/$1" 2>/dev/null; }
shot icon.svg icon.png
shot logo.svg logo_1024.png
sips -z 128 128 logo_1024.png --out ../static/logo.png >/dev/null
python3 - <<'PY'
import struct, subprocess, os
sizes = [16, 24, 32, 48, 64, 128, 256]
blobs = []
for s in sizes:
    out = f"ico_{s}.png"
    subprocess.run(["sips", "-z", str(s), str(s), "logo_1024.png", "--out", out], check=True, capture_output=True)
    blobs.append(open(out, "rb").read()); os.remove(out)
head = struct.pack("<HHH", 0, 1, len(sizes))
off = 6 + 16 * len(sizes); ents = b""
for s, b in zip(sizes, blobs):
    ents += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(b), off); off += len(b)
open("icon.ico", "wb").write(head + ents + b"".join(blobs))
PY
rm -f logo_1024.png
echo done
