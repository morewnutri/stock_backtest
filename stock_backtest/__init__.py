"""Notebook-friendly daily A-share portfolio research."""
from .data import load_baostock, load_csv, save_data, symbol
from .engine import Context, Costs, Portfolio, Position, run_backtest
from .report import Result
from .demo import demo_data

__all__ = ["Context", "Costs", "Portfolio", "Position", "Result", "run_backtest",
           "load_baostock", "load_csv", "save_data", "symbol", "demo_data"]
