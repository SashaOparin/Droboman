.PHONY: look install run

look: install run

install:
	@if not exist ".venv\Scripts\python.exe" python -m venv .venv
	@.\.venv\Scripts\python.exe -m pip install -r requirements.txt
	@if not exist ".env" copy ".env.example" ".env"

run:
	@.\.venv\Scripts\python.exe -c "from bot.config import BOT_TOKEN; print('Starting bot...' if BOT_TOKEN else 'Missing token')"
	@.\.venv\Scripts\python.exe main.py
