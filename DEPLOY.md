# Deploy the backend on PythonAnywhere

Site: https://dojotraining.pythonanywhere.com

1. **Code** (Bash console):
   ```bash
   git clone <this repo> ~/Dojo2.0_back
   cd ~/Dojo2.0_back/backend
   mkvirtualenv dojo --python=python3.10   # or python3.11+
   pip install -r requirements.txt
   ```
2. **Settings**: `cp .env.example .env`, then edit `.env`: set `DJANGO_SECRET_KEY`
   and `CORS_ALLOWED_ORIGINS` (the Vercel URL).
3. **Database and files**:
   ```bash
   python manage.py migrate
   python manage.py collectstatic --noinput
   python manage.py create_default_admin          # admin@training.local / Admin@123 - change it after login
   python manage.py load_demo_data --content-only # optional: sample training material
   ```
   To move the existing data instead, upload `db.sqlite3` and the `media/` folder
   into `~/Dojo2.0_back/backend/` with the Files tab.
4. **Web tab** -> Add a new web app -> Manual configuration (same Python version):
   - Source code: `/home/DojoTraining/Dojo2.0_back/backend`
   - Virtualenv: `/home/DojoTraining/.virtualenvs/dojo`
   - Static files: URL `/static/` -> `/home/DojoTraining/Dojo2.0_back/backend/staticfiles`
   - Do NOT add a static mapping for `/media/`: Django serves media so the Vercel site
     gets the right headers (PDF viewer, video seeking).
   - WSGI file (replace its contents):
     ```python
     import os, sys
     path = "/home/DojoTraining/Dojo2.0_back/backend"
     if path not in sys.path:
         sys.path.insert(0, path)
     os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
     from django.core.wsgi import get_wsgi_application
     application = get_wsgi_application()
     ```
   - Turn on "Force HTTPS", then **Reload**.
5. Check: https://dojotraining.pythonanywhere.com/api/auth/me/ should answer 401 (JSON).

After any change to `.env` or code: `git pull`, `python manage.py migrate`, Reload.
