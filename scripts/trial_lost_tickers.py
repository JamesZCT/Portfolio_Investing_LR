"""Throwaway: what does the parallel download lose on a new machine, and what is left after the second try?"""
import yfinance as yf

from portfolio_agent.config import load_config
from portfolio_agent.historical_validation import fetch_validation_prices

real = yf.download
calls = []


def watched(*, tickers, threads, **options):
    frame = real(tickers=tickers, threads=threads, **options)
    empty = [t for t in tickers if t not in frame or frame[t].isna().all(axis=None)]
    calls.append(f"{'parallel' if threads else 'one by one'}: asked for {len(tickers)}, lost {empty}")
    return frame


yf.download = watched
prices = fetch_validation_prices(load_config("example_config.yaml"), years=-2)
print("TRIAL", "; ".join(calls), "| with prices:", int(prices.notna().any().sum()), "of", prices.shape[1])
