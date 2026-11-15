# Nutcracker AI — Local Installation

## 1. Download from GitHub

```bash
git clone https://github.com/morgalut/nutcracker.git
cd YOUR_REPOSITORY/context-engine
```

Replace the GitHub URL with the actual Nutcracker AI repository URL.

## 2. Create a Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

## 3. Install build dependencies

```bash
python -m pip install --upgrade pip maturin
```

Rust and Cargo must also be installed.

## 4. Build Nutcracker AI

Run from the `context-engine` directory:

```bash
python -m maturin build --release --out dist
```

## 5. Install the local wheel

```bash
python -m pip install dist/*.whl
```

Alternatively, install a prebuilt wheel from your local ZIP:

```bash
unzip nutcracker_installation.zip -d wheels
python -m pip install wheels/*.whl
```

## 6. Verify installation

```bash
python -c "import nutcracker_ai; print(nutcracker_ai.__version__)"
```

Expected version:

```text
0.2.0
```

## 7. Quick test

```python
from nutcracker_ai import NutCracker

ctx = NutCracker(4000)
ctx.user("Hello Nutcracker!")

result = ctx.build()
print(result)
```

**Note:** Wheels are platform-specific. Use a wheel compatible with your operating system, architecture, and Python version.