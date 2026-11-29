# 打包 Windows 版：生成 dist\rebook-<版本>-windows-x64-setup.exe
# 需要：Python 3.10+（64 位）、Inno Setup 6（choco install innosetup 或到 jrsoftware.org 下载）
# 用法（PowerShell）：scripts\build_windows.ps1 1.0.0
param([string]$Version = "1.0.0")
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")

function Check($what) { if ($LASTEXITCODE -ne 0) { Write-Error "$what 失败"; exit 1 } }

if (-not (Test-Path .venv)) { python -m venv .venv; Check "创建虚拟环境" }
$py = Resolve-Path ".venv\Scripts\python.exe"
& $py -c "import webview, PyInstaller, fastapi" *> $null
if ($LASTEXITCODE -ne 0) {
  & $py -m pip install -q -r requirements.txt -r requirements-build.txt; Check "安装依赖"
}

# 在临时目录里打包
$work = Join-Path $env:TEMP "rebook-build"
if (Test-Path $work) { Remove-Item -Recurse -Force $work }
New-Item -ItemType Directory -Force $work, dist | Out-Null
$env:REBOOK_WORK = $work
$env:REBOOK_VERSION = $Version

# 1. 打包成 rebook\rebook.exe
& $py -m PyInstaller --noconfirm --clean --log-level WARN --distpath "$work\dist" --workpath "$work\pyi" rebook.spec
Check "PyInstaller 打包"

# 2. 安装程序的简体中文界面（Inno Setup 官方仓库里的社区翻译；下载失败就用英文界面）
if (-not (Test-Path installer\ChineseSimplified.isl)) {
  try {
    Invoke-WebRequest -UseBasicParsing -TimeoutSec 30 -OutFile installer\ChineseSimplified.isl `
      https://raw.githubusercontent.com/jrsoftware/issrc/main/Files/Languages/Unofficial/ChineseSimplified.isl
  } catch { Write-Warning "没下载到中文语言文件，安装程序将使用英文界面" }
}

# 3. 做成安装程序
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { Write-Error "没找到 Inno Setup 6，请先安装：choco install innosetup"; exit 1 }
& $iscc /Qp "/DMyAppVersion=$Version" "/DSourceDir=$work\dist\rebook" "/DOutputDir=$((Resolve-Path dist).Path)" installer\rebook.iss
Check "生成安装程序"
Write-Host "完成：dist\rebook-$Version-windows-x64-setup.exe"
