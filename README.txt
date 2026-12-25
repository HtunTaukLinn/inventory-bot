RENDER TELEGRAM INVENTORY BOT

GitHub files:
- main.py
- requirements.txt
- .gitignore

Render Web Service settings:
- Runtime: Python 3
- Build Command: pip install -r requirements.txt
- Start Command: gunicorn --workers 1 --threads 4 --bind 0.0.0.0:$PORT main:web_app

Environment Variables:
- BOT_TOKEN = your Telegram BotFather token
- OWNER_ID = 1620419787
- DB_PATH = /var/data/inventory.db  (ONLY if you attach a Render Persistent Disk mounted at /var/data)
  If you do not have a persistent disk, remove DB_PATH or set DB_PATH=inventory.db.

IMPORTANT:
1. This version is for Render Web Service and exposes /healthz.
2. Use exactly ONE Render instance and Gunicorn workers=1 to avoid starting duplicate Telegram polling processes.
3. SQLite data on the default filesystem can be lost when Render redeploys/restarts.
   For persistent inventory data, attach a persistent disk mounted at /var/data and set DB_PATH=/var/data/inventory.db.
4. Do not put your BOT_TOKEN in GitHub or share it publicly.
5. Existing inventory.db from the old deployment is not automatically copied to this new service.
