# Value-Averaging Bitcoin Trading Agent

A Python trading bot that implements the **Value-Averaging (VA)** strategy for Bitcoin on Coinbase Advanced Trade.

## What is Value Averaging?

Value Averaging adjusts your investment each period to keep your portfolio on a predetermined growth path:

```
Target Value at period t = daily_increment × t
Trade Amount             = Target(t) − Current Portfolio Value
```

- When BTC price is **low** → portfolio value falls below target → **buy more**
- When BTC price is **high** → portfolio value exceeds target → **buy less or sell**

This naturally achieves a lower average cost basis vs. simple Dollar-Cost Averaging.

**Example with $42.80/day:**

| Day | Target ($) | BTC Price | BTC Held | Portfolio ($) | Action       |
|----:|----------:|----------:|---------:|--------------:|:-------------|
|   1 |     42.80 |  50,000   | 0.000856 |         42.80 | Buy $42.80   |
|   2 |     85.60 |  40,000   | 0.001928 |         77.12 | Buy $8.48    |
|   3 |    128.40 |  60,000   | 0.002780 |        166.80 | Sell $38.40  |

---

## Project Structure

```
trading-agent/
├── main.py              # Entry point & CLI
├── va_engine.py         # Core Value-Averaging logic
├── coinbase_client.py   # Coinbase Advanced Trade API wrapper
├── state_manager.py     # Persistent state (JSON)
├── config.yaml          # Configuration
├── requirements.txt     # Python dependencies
├── .env.example         # Credentials template
├── tests/
│   └── test_va_engine.py
├── state/               # Auto-created: portfolio_state.json
└── logs/                # Auto-created: trading_agent.log
```

---

## Setup

### 1. Install dependencies

```bash
cd trading-agent
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure credentials

```bash
cp .env.example .env
# Edit .env — add your Coinbase API key and secret
```

Generate a Coinbase API key at: **Settings → API → New API Key**  
Required permissions: `View`, `Trade`

### 3. Configure trading parameters

Edit `config.yaml`:

```yaml
trading:
  product_id: "BTC-USD"
  daily_increment: 42.8      # USD growth target per day
  execution_time: "09:00"    # Time to trade (HH:MM, local)
  min_order_usd: 1.0
  max_order_usd: 500.0       # Safety cap per single trade

coinbase:
  sandbox: true              # ← Change to false for real trading!
```

> ⚠️ **Start with `sandbox: true`** to verify behavior before risking real funds.

---

## Usage

```bash
# Start the daily scheduler
python main.py

# Execute one trade cycle right now (testing)
python main.py --run-now

# Check current state / stats
python main.py --status

# Use a custom config file
python main.py --config my_config.yaml
```

---

## Running Tests

```bash
pip install pytest
pytest tests/ -v
```

---

## Safety Features

| Feature | Details |
|---------|---------|
| **Max order cap** | `max_order_usd` hard-caps any single trade (default $500) |
| **Min order threshold** | Skips trade if amount < `min_order_usd` (avoids dust orders) |
| **Idempotent execution** | Running agent twice on the same day is safe — state tracks last trade date |
| **Sandbox mode** | Test with paper money before going live |
| **Persistent state** | Survives restarts; period counter saved to `state/portfolio_state.json` |
| **Rotating logs** | Up to 5 × 5 MB log files before rotation |

---

## Deployment (Always-On)

To run continuously on a server, use a process manager:

```bash
# Using nohup
nohup python main.py > /dev/null 2>&1 &

# Using systemd (recommended for Linux)
# Create /etc/systemd/system/va-trader.service
```

---

## Disclaimer

This software is for educational purposes. Cryptocurrency trading carries significant risk. Past performance does not guarantee future results. Always test in sandbox mode first.
