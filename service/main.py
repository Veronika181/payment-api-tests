"""Run the service locally:  uvicorn service.main:app --reload

DB_PATH (default demo-bank.db) is created and seeded on first start.
KAFKA_BOOTSTRAP_SERVERS switches events from memory to a real Kafka broker.
"""
import os

from . import db
from .app import create_app
from .events import publisher_from_env

DB_PATH = os.getenv("DB_PATH", "demo-bank.db")
if not os.path.exists(DB_PATH):
    db.init_db(DB_PATH)

app = create_app(DB_PATH, publisher_from_env())
