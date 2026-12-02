#!/usr/bin/env bash
# text-ai3dbuild 环境安装（幂等）
# venv 位置：~/.workbuddy/tools/text-ai3dbuild/.venv
# 网络慢时：PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple bash setup.sh
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS_DIR="$HOME/.workbuddy/tools/text-ai3dbuild"
VENV="$TOOLS_DIR/.venv"
PY="3.13"

echo "[1/4] 选择 Python"
# 找一个 3.10–3.13 的 python（OCP 预编译轮子覆盖到 3.13）
PYBIN=""
for cand in "$HOME/.workbuddy/binaries/python/versions/$PY.12/bin/python3" \
            "$HOME/.workbuddy/binaries/python/versions/$PY.11/bin/python3" \
            "$HOME/.workbuddy/binaries/python/versions/$PY.10/bin/python3" \
            python3.13 python3.12 python3.11 python3.10 python3; do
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
if [ ! -x "$VENV/bin/python" ]; then
    "$PYBIN" -m venv "$VENV"
fi

echo "[3/4] 安装依赖（首次约 400 MB，3–6 分钟）"
"$VENV/bin/python" -m pip install --upgrade pip --quiet
# 核心依赖：建模 / 导出 / 图纸 / FEA 网格
"$VENV/bin/python" -m pip install --quiet \
    "build123d==0.13.0" \
    "ezdxf>=1.3" \
    "matplotlib>=3.8" \
    "numpy>=1.26"
# FEA 网格（netgen，随 ngsolve 分发）；失败不阻塞——fea 子命令会结构化降级
"$VENV/bin/python" -m pip install --quiet ngsolve || \
    echo "  警告：ngsolve/netgen 安装失败，fea 将不可用（不影响其余子命令）"

echo "[4/4] 下载查看器资产（three.js，离线内嵌用）"
ASSETS="$SKILL_DIR/scripts/assets"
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
if "$VENV/bin/python" -c "import build123d, ezdxf, matplotlib, numpy" 2>/dev/null; then
    echo "OK: 环境就绪 → $VENV"
    "$VENV/bin/python" -c "import build123d; print('  build123d', build123d.__version__)"
else
    echo "错误：环境安装未通过校验" >&2
    exit 1
fi
