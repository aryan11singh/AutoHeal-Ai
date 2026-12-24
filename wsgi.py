import os
from pathlib import Path
from app import create_app
from advisor import local_advisor

# Container startup fails closed if the operator password is missing or weak.
password=os.environ.get('AUTOHEAL_PASSWORD')
if not password: raise RuntimeError('Set AUTOHEAL_PASSWORD before deployment.')
app=create_app(Path(os.environ.get('AUTOHEAL_DB','/data/autoheal.db')),operator_password=password,database_url=os.environ.get("AUTOHEAL_DATABASE_URL"),advisor=local_advisor(os.environ.get("AUTOHEAL_OLLAMA_MODEL")),viewer_password=os.environ.get("AUTOHEAL_VIEWER_PASSWORD") or None,collector_password=os.environ.get("AUTOHEAL_COLLECTOR_PASSWORD") or None)
