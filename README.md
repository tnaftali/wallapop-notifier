# Wallapop Notifier

Monitors Wallapop for new listings and sends Telegram notifications.

## Setup

1. Install dependencies:
   ```bash
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   playwright install chromium
   ```

2. Configure Telegram:
   ```bash
   cp .env.example .env
   # Edit .env with your bot token (from @BotFather) and chat ID (from @userinfobot)
   ```

## Usage

```bash
source .env

# Using a Wallapop search URL:
python wallapop_monitor.py --url "https://es.wallapop.com/search?keywords=..."

# Using keywords:
python wallapop_monitor.py "steam deck" --max-price 400
```

Options: `--min-price`, `--max-price`, `--category`, `--latitude`, `--longitude`, `--reset`, `-v`

## Cron

See `crontab.txt` for an example. Edit with `crontab -e`.
