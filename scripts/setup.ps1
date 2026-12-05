# text-ai3dbuild 环境安装（Windows / PowerShell，幂等）
# venv 位置：$HOME\.workbuddy\tools\text-ai3dbuild\.venv
# 网络慢时：先设 $env:PIP_INDEX_URL = "https://mirrors.aliyun.com/pypi/simple"
param(
    [string]$PythonVersion = "3.13"
)

$ErrorActionPreference = "Stop"
$SKILL_DIR = Split-Path -Parent $PSScriptRoot
$TOOLS_DIR = Join-Path $HOME ".workbuddy\tools\text-ai3dbuild"
$VENV = Join-Path $TOOLS_DIR ".venv"
# Windows venv 的解释器在 Scripts\python.exe，不在 bin/python
$VENV_PY = Join-Path $VENV "Scripts\python.exe"
$ASSETS = Join-Path $SKILL_DIR "assets"

Write-Host "[1/4] 选择 Python"
$PYBIN = $null
$cands = @("python3.13", "python3.12", "python3.11", "python3.10", "python3", "python")
foreach ($cand in $cands) {
    try {
        $cmd = Get-Command $cand -ErrorAction Stop
        $ver = & $cmd.Source -c "import sys; sys.exit(0 if (3,10)<=sys.version_info<(3,14) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $PYBIN = $cmd.Source; break }
    } catch { continue }
}
if (-not $PYBIN) {
    Write-Error "未找到 3.10-3.13 的 Python，请先安装（https://www.python.org/downloads/）"
    exit 1
}
Write-Host "  使用: $PYBIN ($(& $PYBIN --version 2>&1))"

Write-Host "[2/4] 创建 venv"
if (-not (Test-Path $VENV_PY)) {
    & $PYBIN -m venv $VENV
    if (-not (Test-Path $VENV_PY)) { Write-Error "venv 创建失败"; exit 1 }
}

Write-Host "[3/4] 安装依赖（首次约 400 MB，3-6 分钟）"
& $VENV_PY -m pip install --upgrade pip --quiet
& $VENV_PY -m pip install --quiet "build123d==0.13.0" "ezdxf>=1.3" "matplotlib>=3.8" "numpy>=1.26"
try {
    & $VENV_PY -m pip install --quiet ngsolve
} catch {
    Write-Warning "ngsolve/netgen 安装失败，fea 将不可用（不影响其余子命令）"
}

# FEA 求解器：优先 conda-forge（Windows 预编译包最稳），失败只告警不阻塞
$ccx = Get-Command ccx.exe -ErrorAction SilentlyContinue
if (-not $ccx) {
    $conda = Get-Command conda -ErrorAction SilentlyContinue
    if ($conda) {
        Write-Host "[3b/4] 安装 CalculiX 求解器（conda-forge）"
        try { & $conda install -y -c conda-forge calculix } catch {
            Write-Warning "conda 安装 calculix 失败；fea 需要 ccx.exe，请用 conda install -c conda-forge calculix 手动补装"
        }
    } else {
        Write-Warning "未找到 ccx.exe 与 conda：fea 子命令不可用。安装 conda 后执行 conda install -c conda-forge calculix，并把 ccx.exe 所在目录加入 PATH"
    }
}

Write-Host "[4/4] 下载查看器资产（three.js，离线内嵌用）"
New-Item -ItemType Directory -Force -Path $ASSETS | Out-Null
function Fetch([string]$url, [string]$dest) {
    if ((Test-Path $dest) -and ((Get-Item $dest).Length -gt 0)) { Write-Host "  已存在: $(Split-Path -Leaf $dest)"; return }
    try {
        Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing -RetryAttempts 2
    } catch { Write-Warning "下载失败 $url" }
}
Fetch "https://unpkg.com/three@0.160.0/build/three.module.min.js" (Join-Path $ASSETS "three.module.min.js")
Fetch "https://unpkg.com/three@0.160.0/examples/jsm/loaders/GLTFLoader.js" (Join-Path $ASSETS "GLTFLoader.module.js")

& $VENV_PY -c "import build123d, ezdxf, matplotlib, numpy" 2>$null
if ($LASTEXITCODE -ne 0) { Write-Error "环境安装未通过校验"; exit 1 }
Write-Host "OK: 环境就绪 → $VENV"
& $VENV_PY -c "import build123d; print('  build123d', build123d.__version__)"
