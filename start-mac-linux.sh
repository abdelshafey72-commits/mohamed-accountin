#!/usr/bin/env bash
# تشغيل برنامج حساب بنقرة واحدة (macOS / Linux)
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  echo "Python 3.11+ is required: https://www.python.org/downloads/"; exit 1
fi
if [ ! -d .venv ]; then echo "First run: preparing the program, please wait..."; python3 -m venv .venv; fi
source .venv/bin/activate
pip install -q --disable-pip-version-check -r requirements.txt
echo "The program is running at http://localhost:8000 (Ctrl+C to stop)"
( sleep 4; (command -v open >/dev/null && open http://localhost:8000) || xdg-open http://localhost:8000 ) >/dev/null 2>&1 &
python -m uvicorn app.main:app --port 8000
