# Mamba Environment Recovery Plan

## Current State

- LightGBM autoresearch has already run.
- Mamba teacher smoke is blocked because the `telemetry-train-cu` env is missing a CUDA-enabled PyTorch install and `mamba-ssm`.
- `nvidia-smi` sees the RTX 4060, so the system NVIDIA driver is working.
- PyTorch currently reports:
  - `torch.version.cuda: None`
  - `torch.backends.cuda.is_built(): False`
  - `torch.cuda.is_available(): False`
- The current install attempt ran out of storage, so expand the Linux/conda partition from Windows before continuing.

## After Expanding Storage

Activate the env:

```bash
conda activate telemetry-train-cu
```

Remove CPU-only PyTorch:

```bash
python -m pip uninstall -y torch torchvision torchaudio
```

Install CUDA PyTorch using pip wheels:

```bash
python -m pip install --force-reinstall torch torchvision torchaudio \
  --index-url https://download.pytorch.org/whl/cu124
```

If CUDA 12.4 wheels fail, try CUDA 12.8:

```bash
python -m pip install --force-reinstall torch torchvision torchaudio \
  --index-url https://download.pytorch.org/whl/cu128
```

Verify CUDA PyTorch:

```bash
python - <<'PY'
import torch
print("torch:", torch.__version__)
print("torch file:", torch.__file__)
print("torch cuda build:", torch.version.cuda)
print("cuda built:", torch.backends.cuda.is_built())
print("cuda available:", torch.cuda.is_available())
print("gpu:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none")
PY
```

Expected:

```text
torch cuda build: 12.x
cuda built: True
cuda available: True
gpu: NVIDIA GeForce RTX 4060 ...
```

Install Mamba dependencies:

```bash
python -m pip install packaging ninja wheel setuptools
python -m pip install "mamba-ssm[causal-conv1d]" --no-build-isolation
```

Verify Mamba:

```bash
python - <<'PY'
import torch
from mamba_ssm import Mamba
print("torch:", torch.__version__)
print("cuda:", torch.cuda.is_available())
print("gpu:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none")
print("mamba ok")
PY
```

## Mamba Smoke Run

```bash
python3 training/train_quick_commerce_mamba_teacher.py \
  --device cuda \
  --profile local4060 \
  --max-sessions 500 \
  --epochs 1 \
  --overwrite \
  --output-dir training/artifacts/quick_commerce/mamba_smoke
```

## Full Local Mamba Teacher

Run only after the smoke succeeds:

```bash
python3 training/train_quick_commerce_mamba_teacher.py \
  --device cuda \
  --profile local4060 \
  --distill-if-better \
  --overwrite
```

Check:

```bash
python3 -m json.tool training/artifacts/quick_commerce/mamba_teacher/teacher_metrics.json
```

Keep LightGBM as the browser model unless `distillation.export.ok` is `true`.
