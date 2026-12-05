#!/usr/bin/env bash
# text-ai3dbuild 环境安装（幂等，POSIX / Git-Bash / MSYS）
# venv 位置：~/.workbuddy/tools/text-ai3dbuild/.venv
# 网络慢时：PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple bash setup.sh
# Windows 原生推荐直接用 setup.ps1（本脚本也可在 Git-Bash 下工作）
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS_DIR="$HOME/.workbuddy/tools/text-ai3dbuild"
VENV="$TOOLS_DIR/.venv"

# 平台分支：Windows venv 解释器在 Scripts/python.exe，POSIX 在 bin/python。
# 写死 bin/python 会在 win32 上 exists 判假 → 空转，这是审核被卡的根因之一。
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*) IS_WIN=1 ;;
  *) IS_WIN=0 ;;
esac
if [ "$IS_WIN" -eq 1 ]; then
  VPY_REL="Scripts/python.exe"
else
  VPY_REL="bin/python"
fi
VPY="$VENV/$VPY_REL"
echo "平台: $([ "$IS_WIN" -eq 1 ] && echo win32 || echo posix)，解释器: $VPY_REL"

echo "[1/4] 选择 Python"
# 找一个 3.10–3.13 的 python（OCP 预编译轮子覆盖到 3.13）
PYBIN=""
for cand in "$HOME/.workbuddy/binaries/python/versions/3.13.12/bin/python3" \
            "$HOME/.workbuddy/binaries/python/versions/3.12.11/bin/python3" \
            "$HOME/.workbuddy/binaries/python/versions/3.11.10/bin/python3" \
            python3.13 python3.12 python3.11 python3.10 python3 python; do
    if command -v "$cand" >/dev/null 2>&1 || [ -x "$cand" ]; then
        if "$cand" -c 'import sys; sys.exit(0 if (3,10)<=sys.version_info<(3,14) else 1)' 2>/dev/null; then
            PYBIN="$cand"; break
        fi
    fi
done
if [ -z "$PYBIN" ]; then
    echo "错误：未找到 3.10–3.13 的 python3，请先安装" >&2
    exit 1
fi
echo "  使用: $PYBIN ($("$PYBIN" --version 2>&1))"

echo "[2/4] 创建 venv"
if [ ! -x "$VPY" ]; then
    "$PYBIN" -m venv "$VENV"
fi
if [ ! -x "$VPY" ]; then
    echo "错误：venv 创建后仍找不到解释器 $VPY" >&2
    exit 1
fi

echo "[3/4] 安装依赖（首次约 400 MB，3–6 分钟）"
"$VPY" -m pip install --upgrade pip --quiet
# 核心依赖：建模 / 导出 / 图纸 / FEA 网格
"$VPY" -m pip install --quiet \
    "build123d==0.13.0" \
    "ezdxf>=1.3" \
    "matplotlib>=3.8" \
    "numpy>=1.26"
# FEA 网格（netgen，随 ngsolve 分发）；失败不阻塞——fea 子命令会结构化降级
"$VPY" -m pip install --quiet ngsolve || \
    echo "  警告：ngsolve/netgen 安装失败，fea 将不可用（不影响其余子命令）"

# FEA 求解器：POSIX 用包管理器；win32 优先 conda-forge（见 setup.ps1）
if ! command -v ccx >/dev/null 2>&1 && ! command -v ccx.exe >/dev/null 2>&1; then
    if command -v brew >/dev/null 2>&1; then
        echo "  提示：fea 需要 ccx，可运行 brew install calculix"
    elif command -v apt-get >/dev/null 2>&1; then
        echo "  提示：fea 需要 ccx，可运行 sudo apt install calculix-ccx"
    elif [ "$IS_WIN" -eq 1 ]; then
        echo "  提示：fea 需要 ccx.exe，Windows 推荐 conda install -c conda-forge calculix"
    fi
fi

echo "[4/4] 下载查看器资产（three.js，离线内嵌用）"
ASSETS="$SKILL_DIR/assets"
mkdir -p "$ASSETS"
_fetch() {  # url dest
    if [ ! -s "$2" ]; then
        curl -fsSL --retry 2 -o "$2" "$1" || echo "  警告：下载失败 $1"
    else
        echo "  已存在: $(basename "$2")"
    fi
}
_fetch "https://unpkg.com/three@0.160.0/build/three.module.min.js" "$ASSETS/three.module.min.js"
_fetch "https://unpkg.com/three@0.160.0/examples/jsm/loaders/GLTFLoader.js" "$ASSETS/GLTFLoader.module.js"

# 校验
if "$VPY" -c "import build123d, ezdxf, matplotlib, numpy" 2>/dev/null; then
    echo "OK: 环境就绪 → $VENV"
    "$VPY" -c "import build123d; print('  build123d', build123d.__version__)"
else
    echo "错误：环境安装未通过校验" >&2
    exit 1
fi
