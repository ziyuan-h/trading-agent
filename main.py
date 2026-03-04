"""
main.py – Entry point for the Value-Averaging Bitcoin Trading Agent.

Usage:
    python main.py              # Start scheduler (runs every day at configured time)
    python main.py --run-now    # Execute one trade cycle immediately (for testing)
    python main.py --status     # Print current portfolio state and exit
"""

import argparse
import logging
import sys
import time

import schedule
import yaml

from va_engine import ValueAveragingEngine, load_config, setup_logging


def parse_args():
    parser = argparse.ArgumentParser(
        description="Value-Averaging Bitcoin Trading Agent (Coinbase)"
    )
    parser.add_argument(
        "--run-now",
        action="store_true",
        help="Execute one VA trade cycle immediately, then exit.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print current portfolio state and exit.",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to YAML config file (default: config.yaml).",
    )
    return parser.parse_args()


def print_status(engine: ValueAveragingEngine) -> None:
    summary = engine.state.get_summary()
    print("\n=== Value-Averaging Agent Status ===")
    print(f"  Periods completed  : {summary['period']}")
    print(f"  Last trade date    : {summary['last_trade_date'] or 'Never'}")
    print(f"  Cumulative invested: ${summary['cumulative_invested_usd']:,.2f}")
    print(f"  Total trades       : {summary['total_trades']}  "
          f"(Buys: {summary['total_buys']}, Sells: {summary['total_sells']})")
    print(f"  Daily increment    : ${engine.daily_increment:.2f}")
    next_target = (summary['period'] + 1) * engine.daily_increment
    print(f"  Next period target : ${next_target:,.2f}")
    print("====================================\n")


def run_scheduler(engine: ValueAveragingEngine, execution_time: str, logger: logging.Logger) -> None:
    """Start the daily scheduler loop."""
    logger.info(f"Scheduler started. Trade will execute daily at {execution_time}.")
    print(f"[Scheduler] Running. Next trade at {execution_time} each day. Press Ctrl+C to stop.")

    schedule.every().day.at(execution_time).do(engine.execute_daily_trade)

    try:
        while True:
            schedule.run_pending()
            time.sleep(30)  # Check every 30 seconds
    except KeyboardInterrupt:
        logger.info("Scheduler stopped by user.")
        print("\n[Scheduler] Stopped.")


def main():
    args = parse_args()
    cfg = load_config(args.config)
    logger = setup_logging(cfg)

    logger.info("Value-Averaging Bitcoin Trading Agent starting up.")
    logger.info(f"Config: product={cfg['trading']['product_id']}, "
                f"daily_increment=${cfg['trading']['daily_increment']}, "
                f"sandbox={cfg['coinbase']['sandbox']}")

    try:
        engine = ValueAveragingEngine(cfg, logger)
    except ValueError as exc:
        logger.critical(f"Configuration error: {exc}")
        sys.exit(1)

    if args.status:
        print_status(engine)
        return

    if args.run_now:
        logger.info("--run-now flag set. Executing one trade cycle immediately.")
        result = engine.execute_daily_trade()
        print(f"\n[Result] Action: {result['action']}  |  "
              f"Trade: ${result['trade_usd']:+,.2f}  |  "
              f"BTC price: ${result['btc_price']:,.2f}")
        if result.get("order_id"):
            print(f"[Result] Order ID: {result['order_id']}")
        if result.get("error"):
            print(f"[Result] Error: {result['error']}")
        return

    # Default: start scheduler
    execution_time = cfg["trading"].get("execution_time", "09:00")
    run_scheduler(engine, execution_time, logger)


if __name__ == "__main__":
    main()
