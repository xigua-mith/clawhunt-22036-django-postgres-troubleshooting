"""读取环境变量。必填项缺失时立刻报错退出，不给不安全的默认值。"""
import os


class MissingEnv(RuntimeError):
    pass


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise MissingEnv(f"缺少环境变量 {name}，请参考 .env.example")
    return value


def text(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def integer(name: str, default: int) -> int:
    return int(text(name, str(default)))


def boolean(name: str, default: bool = False) -> bool:
    return text(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


def csv(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in text(name, default).split(",") if item.strip()]
