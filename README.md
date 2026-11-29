<p align="center"><img src="assets/icon.png" width="160" alt="智读伴侣"></p>

<h1 align="center">智读伴侣（rebook）</h1>

<p align="center">一个在你自己电脑上运行的 AI 读书伴侣：帮你找到值得读的经典，按层读懂一本书，读原文时随时问 AI。</p>

## 界面一览

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/discover.jpg" alt="发现好书"><p align="center"><b>发现好书</b>：说出兴趣或困惑，AI 帮你挑经典</p></td>
    <td width="50%"><img src="docs/screenshots/domains.jpg" alt="领域书单"><p align="center"><b>领域书单</b>：13 个领域，每个领域的公认经典</p></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/domain-detail.jpg" alt="领域详情"><p align="center"><b>书单详情</b>：按难度分组，豆瓣评分和短评实时核对</p></td>
    <td width="50%"><img src="docs/screenshots/book.jpg" alt="书籍页"><p align="center"><b>书籍页</b>：导入 EPUB 后基于原文生成分层解读</p></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/reader.jpg" alt="阅读器"><p align="center"><b>读原文</b>：双页排版的电子书阅读器</p></td>
    <td width="50%"><img src="docs/screenshots/ask-ai.jpg" alt="问 AI"><p align="center"><b>问 AI</b>：选中一段原文直接提问，回答标出处</p></td>
  </tr>
</table>

## 下载安装

到 [Releases](https://github.com/KaiwenZhou2003/rebook/releases/latest) 下载最新版本：

| 系统 | 下载哪个文件 |
|---|---|
| Mac（Apple 芯片） | `rebook-版本号-arm64.dmg` |
| Windows 10 / 11（64 位） | `rebook-版本号-windows-x64-setup.exe` |

### Mac

1. 下载 dmg。
2. 双击打开 dmg，把「智读伴侣」拖进「应用程序」文件夹。
3. **第一次打开**：因为这个应用没有经过苹果付费签名，系统会提示"无法验证开发者"或"已损坏"。按下面任一方法处理一次，以后就能正常双击打开：
   - 打开「系统设置 → 隐私与安全性」，拉到最下面，在提到「智读伴侣」的地方点「仍要打开」；
   - 或者在「终端」里运行：
     ```bash
     xattr -dr com.apple.quarantine /Applications/rebook.app
     ```
4. 打开后点右上角的「配置模型」，粘贴**你自己的**大模型 API Key（见下文），就可以开始用了。

> 系统要求：macOS 11 及以上，Apple 芯片（M1 / M2 / M3 / M4 …）。暂不支持 Intel 芯片的 Mac，可以按下文「从源码运行」使用。

### Windows

1. 下载 `rebook-版本号-windows-x64-setup.exe`，双击安装。默认装在当前用户目录下，不需要管理员权限。
2. **第一次运行**：因为安装程序没有付费的代码签名，Windows 可能弹出蓝色的「Windows 已保护你的电脑」。点「更多信息」→「仍要运行」即可，只需要一次。
3. 安装完成后从开始菜单或桌面打开「智读伴侣」，点右上角的「配置模型」，粘贴**你自己的**大模型 API Key。

> 系统要求：Windows 10 / 11（64 位）。界面用的是系统自带的 Edge WebView2，Windows 11 和更新过的 Windows 10 都已经有了；如果打开后窗口空白，到微软官网搜索「WebView2 Runtime」安装即可。

## 准备 API Key

应用本身免费，调用大模型的费用由你自己的 API Key 承担。支持：智谱 GLM、DeepSeek、通义千问、Kimi、豆包、文心、MiniMax、硅基流动、OpenAI、Gemini、OpenRouter。

粘贴 Key 后程序会按格式自动识别是哪家的（认不准时会让你点选），再向这家验证 Key 并列出你能用的模型。国内几家注册后几分钟就能拿到 Key；国外几家会走系统代理。

## 你的数据都在你自己的电脑上

- 书架、解读、笔记、阅读进度、对话记录和 API Key 都只保存在本机：
  - Mac：`~/Library/Application Support/rebook/`（在访达里按 ⇧⌘G 粘贴这个路径就能打开）
  - Windows：`%APPDATA%\rebook\`（粘贴到文件资源管理器的地址栏就能打开）
- API Key 只会发给你选的那家大模型厂商，不会发到其他任何地方。
- 卸载：Mac 把「智读伴侣」拖进废纸篓；Windows 在「设置 → 应用」里卸载。想连数据一起删，再删掉上面这个文件夹。

## 能做什么

1. **发现好书**：随便输入一个主题、困惑或关键词，AI 先揣摩你的真实意图，再挑出这个领域公认的经典，评分和封面从豆瓣实时核对。结果按「入门经典 / 核心经典 / 进阶深读 / 跨界视角」分组，每本书一张卡片，附一条最重要的推荐理由。「跨界视角」专门用来帮你跳出原来的圈子。
2. **领域书单**：经济学、金融、商业、心理、哲学、历史、社会、数学与物理、生命科学、计算机、人工智能、前沿科技、超级个体共 13 个领域，每个领域挑出公认最经典、推荐最多的书（约 12 本，可以「再推荐 6 本」继续补充），按子方向筛选。用来补全知识地图、跳出信息茧房。
3. **书架**：分「想读 / 在读 / 读完」三种状态，只放书，干净清爽。
   - **导入微信读书**：点书架上的「📗 微信读书」，按提示粘贴你在微信读书里生成的 API Key，就能把微信读书的书架、阅读进度、累计阅读时长、划线和想法一起导进来。之后随时可以再点一次「同步」更新；这个 Key 同样只存在你的电脑上，随时可以断开。
4. **分层解读**：任何一张书卡片点「看概览」都能进入，只是看看不会放上书架。不用读原文，按层领会一本书，在任何一层都可以停下：

| 层 | 内容 | 用时 |
|---|---|---|
| 1 一分钟 | 一句话核心、核心问题与答案、记忆画面 | 1 分钟 |
| 2 逻辑主线 | 作者的推理链：起点 → 关键发现 → 推论 → 结论，每一步都讲清"为什么" | 3 分钟 |
| 3 核心观点 | 每个观点配有：作者怎么想到的、书中的故事、记忆钩子、反直觉之处、怎么用 | 10 分钟 |
| 4 结构脉络 | 每一部分在全书论证中的作用 | 3 分钟 |
| 5 思想地图 | 一张图装下整本书 | 总览 |
| 6 延伸 | 金句、作者与时代、局限与争议、接着读什么 | 按需 |
| 7 我的笔记 | 用自己的话写下来（自动保存） | — |

解读有两种生成方式：
- **没导入原文**：基于 AI 对这本书的了解生成，经典书效果很好；
- **导入了 EPUB**：基于原文生成，案例和引文都来自书本身，更准确，冷门书建议用这种方式。

**读原文**：导入了 EPUB 的书，书籍页有「📖 读原文」按钮，打开是分页的电子书阅读器：
- 宽屏自动双页（像摊开的书），窄屏单页；有全书页码、本章页码和百分比，底部进度条可以拖到任意位置；
- 翻页：← → 键、空格、点页面左右两侧、滚轮或触控板、触屏左右滑；T 打开目录；
- Aa 里调字号、行距、单双页和背景（纸张 / 白色 / 护眼 / 夜间），设置记在浏览器里；
- 自动记录读到哪里、累计读了多久、读了几天，下次打开从上次的位置接着读，书架上也会显示进度；
- 解读里的逻辑主线、核心观点、书中故事、章节和金句后面都有「原文 ›」链接，点了直接翻到原文那一页并高亮（金句精确到那一句）。从链接跳过去看一眼不会改掉「上次读到的地方」，顶部有按钮可以跳回去；
- 在原文里选中一段，点「💬 问 AI」可以直接问这段；AI 回答引用的原文片段也能「在原文中打开」。

**问这本书**：对解读有疑问时，在页面上选中一段文字，点浮出来的「💬 问 AI」，或者点右下角的「💬 问这本书」，右侧会打开对话框（不挡住正文）。导入了原文时，会先在本地检索原文里最相关的几段（不花 token），再让模型据此回答：引用原话、标出处〔片段 N〕，点出处能看到原文段落，并指出解读和原文有出入的地方。用的是你在「模型设置」里选的模型，一次问答约 5 千 tokens、十几秒；对话记录按书保存。

书架上已经放了一本示例书《思考，快与慢》，不用 Key 也能看分层解读的样子。

## 数据从哪来

- **推荐书单、解读内容**：你在「模型设置」里选的大模型生成（国内厂商直连，国外厂商走系统代理）。
- **豆瓣评分、评价人数、封面、豆瓣链接**：每次都从豆瓣实时查询，不用模型给的数字（模型会编评分）。豆瓣偶尔会对频繁请求返回验证页，这时评分或封面会暂时空着，程序不会去绕过它的验证，封面会显示成文字封面。
- **找书耗时**：实测约 1~2 分钟；**一个领域的书单**：实测约 3~5 分钟（只生成一次，之后直接读取）；**生成一本书的解读**：实测约 5 分钟。

## 从源码运行（需要 Python 3.10+）

macOS / Linux：

```bash
git clone https://github.com/KaiwenZhou2003/rebook.git
cd rebook
./run.sh
```

Windows（PowerShell）：

```powershell
git clone https://github.com/KaiwenZhou2003/rebook.git
cd rebook
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app.main:app --port 8790
```

然后用浏览器打开 http://localhost:8790 。从源码运行时，数据在项目下的 `data/`，配置在项目根目录的 `.env`（也可以照着 `.env.example` 手动填写）。删掉示例书后想放回去：

```bash
.venv/bin/python -m scripts.seed_demo
```

## 打包和发布

推一个版本标签，GitHub Actions 会在云端分别打出 Mac 的 dmg 和 Windows 的安装程序，各自试运行一次，再自动上传到 Releases（见 `.github/workflows/release.yml`）：

```bash
git tag v1.2.0
git push origin v1.2.0
```

也可以在本机打包：Mac 运行 `scripts/build_mac.sh 1.2.0`；Windows 先安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php)，再在 PowerShell 里运行 `scripts\build_windows.ps1 1.2.0`。安装包都生成在 `dist/` 下。图标的源文件是 `assets/make_icon.py`，改完后运行 `sh assets/render_icons.sh` 重新生成 PNG 和 ICO。

## 目录

```
app/main.py    接口：荐书、书架、解读
app/llm.py     所有大模型调用和提示词（想调整解读风格就改这里）、token 用量记录
app/providers.py 支持的厂商、API Key 格式识别
app/domains.py 领域书单有哪些领域、每个领域覆盖哪些方向（想加领域就改这里）
app/epub.py    EPUB 解析
app/book.py    原文的章节/段落结构（阅读器、检索、原文链接共用）
app/retrieval.py 问这本书时，在原文里检索相关段落（本地 BM25）；给解读内容定位原文位置
app/douban.py  从豆瓣查真实评分、封面和链接
app/weread.py  导入微信读书（官方 Agent API）
app/covers.py  豆瓣没收录的书，从 Open Library 找封面
static/        前端页面
launcher.py    桌面应用入口（原生窗口 + 后台本地服务）
app/paths.py   数据和配置放在哪里
rebook.spec    PyInstaller 打包配置（Mac / Windows 共用）
scripts/build_mac.sh      打包 Mac 应用
scripts/build_windows.ps1 打包 Windows 安装程序
installer/     Windows 安装程序配置（Inno Setup）
assets/        应用图标
docs/screenshots/ README 里的界面截图
data/          从源码运行时的本地数据（SQLite 数据库和导入的原文）
```
