"""WSGI wrapper untuk cPanel "Setup Python App".

Konfigurasi di cPanel → Setup Python App:
    Application startup file : passenger_wsgi.py
    Application entry point  : application

Membutuhkan: pip install a2wsgi (sudah ada di requirements.txt).
"""
from a2wsgi import WSGIMiddleware

from app.main import app

application = WSGIMiddleware(app)
