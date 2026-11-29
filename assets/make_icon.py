"""生成应用图标：白底、黑色线条的极简风格（翻开的书页 + AI 星芒）。

产物：
  assets/icon.svg    macOS 风格圆角方块（带留白和阴影），build_mac.sh 转成 icon.icns
  assets/logo.svg    满幅圆角方块（无阴影），用于网页 favicon / 顶栏 logo、Windows 图标
运行：python3 assets/make_icon.py && sh assets/render_icons.sh
"""
from pathlib import Path

HERE = Path(__file__).parent
INK = "#111111"


def spark(cx, cy, r, k=0.18):
    c = r * k
    d = (f"M{cx},{cy-r} C{cx+c},{cy-c} {cx+c},{cy-c} {cx+r},{cy} "
         f"C{cx+c},{cy+c} {cx+c},{cy+c} {cx},{cy+r} "
         f"C{cx-c},{cy+c} {cx-c},{cy+c} {cx-r},{cy} "
         f"C{cx-c},{cy-c} {cx-c},{cy-c} {cx},{cy-r} Z")
    return f'<path d="{d}" fill="{INK}" stroke="none"/>'


def mark():
    """1024 坐标系里的图形：三层翻动的书页 + 上方星芒。"""
    arcs = ""
    for dy in (0, 52, 104):
        y = 610 + dy
        arcs += (f'<path d="M262,{y-80} C360,{y-125} 450,{y-70} 512,{y}"/>'
                 f'<path d="M762,{y-80} C664,{y-125} 574,{y-70} 512,{y}"/>')
    return (f'<g fill="none" stroke="{INK}" stroke-width="28" stroke-linecap="round" stroke-linejoin="round">'
            f'{arcs}</g>{spark(512, 380, 92)}')


def app_icon():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
<defs><filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="10" stdDeviation="14" flood-color="#000" flood-opacity=".18"/></filter></defs>
<rect x="100" y="100" width="824" height="824" rx="185" fill="#fff" filter="url(#sh)"/>
<g transform="translate(512 522) scale(1.06) translate(-512 -522)">{mark()}</g>
</svg>'''


def logo():
    # 满幅：把 100..924 的方块放大到 0..1024
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="100 100 824 824">
<rect x="104" y="104" width="816" height="816" rx="185" fill="#fff" stroke="#e2e2e2" stroke-width="8"/>
<g transform="translate(512 522) scale(1.12) translate(-512 -522)">{mark()}</g>
</svg>'''


(HERE / "icon.svg").write_text(app_icon())
(HERE / "logo.svg").write_text(logo())
print("ok")
