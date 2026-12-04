"""Run only the ``logic.py`` inside the selected strategy folder."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parent
STRATEGIES_DIR = ROOT_DIR / "strategies"


def selected_strategy_folder() -> str:
    folder = str(os.getenv("TRADING_STRATEGY_FOLDER") or "shiva_ema50").strip()
    if not folder or Path(folder).name != folder or not folder.replace("_", "").isalnum():
        raise RuntimeError(
            "TRADING_STRATEGY_FOLDER must be a simple folder name such as 'shiva_ema50'."
        )
    return folder


def load_selected_strategy(folder: str | None = None) -> ModuleType:
    selected = folder or selected_strategy_folder()
    logic_path = STRATEGIES_DIR / selected / "logic.py"
    if not logic_path.is_file():
        raise RuntimeError(f"Selected strategy logic file does not exist: {logic_path}")

    module_name = f"strategies.{selected}.logic"
    spec = importlib.util.spec_from_file_location(module_name, logic_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot create a module loader for {logic_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


def main() -> None:
    load_dotenv()
    strategy = load_selected_strategy()
    entrypoint = getattr(strategy, "main", None)
    if not callable(entrypoint):
        raise RuntimeError(
            f"Selected strategy strategies/{selected_strategy_folder()}/logic.py "
            "must define a callable main()."
        )
    entrypoint()


if __name__ == "__main__":
    main()
