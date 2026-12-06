"""Leitura de configuracao local (.env) para os scripts."""
import os


def load_local_env(path: str = "") -> None:
    """Carrega variaveis de um .env local (fora do git) sem sobrescrever o ambiente."""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Defina {name} no ambiente ou no arquivo .env (veja .env.example).")
    return value
