"""Loads config.yaml, .env and the sample orders/replies."""

import csv
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .schemas import Order

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / "cache"
OUTPUT_DIR = ROOT / "outputs"

load_dotenv(ROOT / ".env")


def load_config(path: Path = ROOT / "config.yaml") -> dict:
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["gemini_model"] = os.getenv("GEMINI_MODEL") or cfg.get("gemini_model", "gemini-3.6-flash")
    return cfg


def load_orders(path: Path = DATA_DIR / "orders.csv") -> list[Order]:
    with open(path, encoding="utf-8", newline="") as f:
        return [Order(**row) for row in csv.DictReader(f)]


def load_reply(order_id: str, replies_dir: Path = DATA_DIR / "replies") -> str | None:
    """Returns the customer's reply text, or None if they have not replied."""
    path = replies_dir / f"{order_id}.txt"
    return path.read_text(encoding="utf-8") if path.exists() else None


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value or value.startswith("your-"):
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and add your key.")
    return value
