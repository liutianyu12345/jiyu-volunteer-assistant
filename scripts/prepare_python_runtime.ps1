# 准备可再分发的嵌入式 Python 运行时（安装包 extraResources 用）。
# 用法: powershell -File scripts/prepare_python_runtime.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$res = Join-Path $root "build-res"
$py = Join-Path $res "python"
New-Item -ItemType Directory -Force -Path $res | Out-Null

if (-not (Test-Path (Join-Path $py "python.exe"))) {
  $zip = Join-Path $res "python-embed.zip"
  if (-not (Test-Path $zip)) {
    Write-Output "downloading embeddable python..."
    Invoke-WebRequest -Uri "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip" -OutFile $zip -UseBasicParsing
  }
  Expand-Archive -LiteralPath $zip -DestinationPath $py -Force
  # 启用 site-packages：重写 ._pth；`..` 指向 resources 根（backend 包所在层）
  Set-Content -LiteralPath (Join-Path $py "python311._pth") -Value "python311.zip`n.`nLib\site-packages`nimport site`n..`n" -Encoding ASCII
  Write-Output "embedded python extracted"
}

$site = Join-Path $py "Lib\site-packages"
if (-not (Test-Path (Join-Path $site "fastapi"))) {
  Write-Output "installing backend requirements into embedded runtime..."
  & (Join-Path $root ".venv\Scripts\python.exe") -m pip install --target $site -r (Join-Path $root "backend\requirements.txt") --no-warn-script-location --disable-pip-version-check
  if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
  # 锁定 playwright 与 .venv 同版本，保证内置 Chromium revision 匹配
  & (Join-Path $root ".venv\Scripts\python.exe") -m pip install --target $site --upgrade "playwright==1.64.1" --no-warn-script-location --disable-pip-version-check
  if ($LASTEXITCODE -ne 0) { throw "playwright pin failed" }
  # pip --target 不执行 pywin32 安装后脚本：手动运行，修复 .pth 引导与 dll 布局
  & (Join-Path $py "python.exe") (Join-Path $site "win32\scripts\pywin32_postinstall.py") -install -silent
  if ($LASTEXITCODE -ne 0) { throw "pywin32 postinstall failed" }
}

Write-Output "verifying imports..."
& (Join-Path $py "python.exe") -c "import fastapi, uvicorn, dotenv, langgraph, mcp, playwright, PIL, rapidocr_onnxruntime, keyring, openpyxl, reportlab, pydantic; print('runtime imports OK')"
if ($LASTEXITCODE -ne 0) { throw "runtime import check failed" }

$pw = Join-Path $res "ms-playwright"
if (-not (Test-Path (Join-Path $pw "chromium-1248"))) {
  New-Item -ItemType Directory -Force -Path $pw | Out-Null
  Copy-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA "ms-playwright\chromium-1248") (Join-Path $pw "chromium-1248")
  Write-Output "chromium copied"
}
Write-Output "prepare done"
