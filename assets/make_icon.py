"""生成应用图标：assets/icon.svg（再用 scripts/build_mac.sh 转成 icon.icns）。"""
import math
from pathlib import Path

def star(cx, cy, r_out, r_in, n=5, rot=-90):
    pts = []
    for i in range(n * 2):
        r = r_out if i % 2 == 0 else r_in
        a = math.radians(rot + i * 180 / n)
        pts.append(f"{cx + r*math.cos(a):.1f},{cy + r*math.sin(a):.1f}")
    return "M" + " L".join(pts) + " Z"

def sparkle(cx, cy, r, op=1.0, color="#FFF4C8"):
    k = r * 0.22
    d = (f"M{cx},{cy-r} Q{cx+k},{cy-k} {cx+r},{cy} Q{cx+k},{cy+k} {cx},{cy+r} "
         f"Q{cx-k},{cy+k} {cx-r},{cy} Q{cx-k},{cy-k} {cx},{cy-r} Z")
    return f'<path d="{d}" fill="{color}" opacity="{op}"/>'

# 背景小星星
dots = [(205,250,4,.8),(300,190,3,.6),(420,230,2.5,.5),(250,420,3,.5),(820,520,3,.55),(760,640,2.5,.45),
        (180,560,2.5,.4),(610,200,2.5,.5),(860,380,2,.5),(380,330,2,.45)]
dots_svg = "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="#FFFFFF" opacity="{o}"/>' for x,y,r,o in dots)

# 星座连线（暗示 AI / 神经网络）
cons = [(190,330),(265,265),(350,300),(330,385)]
cons_lines = " ".join(f"M{a[0]},{a[1]} L{b[0]},{b[1]}" for a,b in zip(cons, cons[1:])) + f" M{cons[1][0]},{cons[1][1]} L{cons[3][0]},{cons[3][1]}"
cons_svg = (f'<path d="{cons_lines}" stroke="#CFE3FF" stroke-width="3" opacity=".45" fill="none" stroke-linecap="round"/>'
            + "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="#EAF3FF"/>' for (x,y),r in zip(cons,(7,9,7,6))))

# 从书页升起的魔法光带上的小闪光
trail = [(548,560,13,.95),(585,505,10,.9),(560,458,8,.8),(612,430,6,.7),(470,540,9,.85),(445,490,6,.7),(640,560,7,.7)]
trail_svg = "".join(sparkle(x,y,r,o) for x,y,r,o in trail)

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
<defs>
  <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#2A2F7A"/><stop offset=".55" stop-color="#5B48A8"/><stop offset="1" stop-color="#C77FB8"/>
  </linearGradient>
  <radialGradient id="glow" cx="512" cy="600" r="330" gradientUnits="userSpaceOnUse">
    <stop offset="0" stop-color="#FFE7A3" stop-opacity=".95"/><stop offset=".35" stop-color="#FFC979" stop-opacity=".45"/>
    <stop offset="1" stop-color="#FFC979" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="pageL" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="#FFF3D6"/><stop offset="1" stop-color="#FFFBEF"/>
  </linearGradient>
  <linearGradient id="pageR" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="#FFFBEF"/><stop offset="1" stop-color="#FFF0CF"/>
  </linearGradient>
  <linearGradient id="starG" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#FFF1A8"/><stop offset="1" stop-color="#FFC24A"/>
  </linearGradient>
  <linearGradient id="hill" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#4C3B93"/><stop offset="1" stop-color="#2F2668"/>
  </linearGradient>
  <mask id="moonMask"><rect width="1024" height="1024" fill="#fff"/><circle cx="790" cy="232" r="70" fill="#000"/><circle cx="790" cy="232" r="74" fill="#000" opacity=".9"/></mask>
  <clipPath id="squircle"><rect x="100" y="100" width="824" height="824" rx="185"/></clipPath>
  <filter id="soft" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="10"/></filter>
  <filter id="shadow" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="14" stdDeviation="14" flood-color="#1A1240" flood-opacity=".35"/></filter>
</defs>
<g filter="url(#shadow)">
<g clip-path="url(#squircle)">
  <rect x="100" y="100" width="824" height="824" fill="url(#sky)"/>
  {dots_svg}
  {cons_svg}
  <!-- 月亮 -->
  <circle cx="760" cy="255" r="80" fill="#FFE9A8" opacity=".4" filter="url(#soft)" mask="url(#moonMask)"/>
  <circle cx="760" cy="255" r="72" fill="#FFEFBC" mask="url(#moonMask)"/>
  {sparkle(860,300,14,.9)}{sparkle(690,170,10,.8)}
  <!-- 小山丘 -->
  <path d="M60,860 C260,730 420,760 540,800 C680,845 820,760 980,800 L980,980 L60,980 Z" fill="url(#hill)"/>
  <!-- 书的光晕 -->
  <circle cx="512" cy="600" r="330" fill="url(#glow)"/>
  <!-- 书 -->
  <path d="M512,640 C440,600 345,595 250,620 L250,792 C345,770 440,775 512,815 C584,775 679,770 774,792 L774,620 C679,595 584,600 512,640 Z" fill="#E86F6A"/>
  <path d="M512,628 C445,592 355,588 266,610 L266,772 C355,752 445,756 512,794 Z" fill="#F4E2BC"/>
  <path d="M512,628 C579,592 669,588 758,610 L758,772 C669,752 579,756 512,794 Z" fill="#F4E2BC"/>
  <path d="M512,614 C448,576 360,572 280,594 L280,758 C360,738 448,742 512,780 Z" fill="url(#pageL)"/>
  <path d="M512,614 C576,576 664,572 744,594 L744,758 C664,738 576,742 512,780 Z" fill="url(#pageR)"/>
  <path d="M512,614 L512,780" stroke="#E7CF9E" stroke-width="4"/>
  <g stroke="#E3CFA6" stroke-width="7" stroke-linecap="round" fill="none" opacity=".9">
    <path d="M318,640 C370,628 420,632 476,652"/><path d="M318,676 C370,664 420,668 476,688"/><path d="M318,712 C360,702 395,704 430,716"/>
    <path d="M548,652 C604,632 654,628 706,640"/><path d="M548,688 C604,668 654,664 706,676"/><path d="M594,716 C629,704 664,702 706,712"/>
  </g>
  <!-- 魔法光带 -->
  <path d="M512,612 C470,560 470,500 520,450 C560,410 560,370 530,330" stroke="#FFE7A3" stroke-width="26" fill="none" stroke-linecap="round" opacity=".35" filter="url(#soft)"/>
  {trail_svg}
  <!-- 星星小精灵 -->
  <circle cx="512" cy="330" r="120" fill="#FFE08A" opacity=".45" filter="url(#soft)"/>
  <path d="{star(512,338,112,56)}" fill="url(#starG)" stroke="url(#starG)" stroke-width="34" stroke-linejoin="round"/>
  <ellipse cx="482" cy="340" rx="11" ry="14" fill="#3B2A5E"/><ellipse cx="542" cy="340" rx="11" ry="14" fill="#3B2A5E"/>
  <circle cx="486" cy="335" r="4" fill="#fff"/><circle cx="546" cy="335" r="4" fill="#fff"/>
  <ellipse cx="460" cy="368" rx="15" ry="9" fill="#FF9A8A" opacity=".75"/><ellipse cx="564" cy="368" rx="15" ry="9" fill="#FF9A8A" opacity=".75"/>
  <path d="M497,370 Q512,384 527,370" stroke="#3B2A5E" stroke-width="7" fill="none" stroke-linecap="round"/>
  <!-- 高光 -->
  <rect x="100" y="100" width="824" height="824" rx="185" fill="none" stroke="#FFFFFF" stroke-opacity=".12" stroke-width="4"/>
</g>
</g>
</svg>'''
out = Path(__file__).with_name("icon.svg")
out.write_text(svg)
print(out)
