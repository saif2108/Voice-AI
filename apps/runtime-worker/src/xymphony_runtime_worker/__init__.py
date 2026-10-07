"""Xymphony runtime worker CLI without eager service imports."""


def main() -> None:
    from xymphony_runtime_worker.main import main as run

    run()


__all__ = ["main"]
