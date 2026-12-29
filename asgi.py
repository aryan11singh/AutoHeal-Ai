"""Deployment entry point. One worker preserves owned lab state."""
import os
from pathlib import Path
from advisor import local_advisor
from fastapi_app import create_fastapi_app

password=os.environ.get('AUTOHEAL_PASSWORD')
if not password:raise RuntimeError('Set AUTOHEAL_PASSWORD before deployment.')
oidc_config=None
if os.environ.get('AUTOHEAL_OIDC_ISSUER'):
    oidc_config=dict(issuer=os.environ['AUTOHEAL_OIDC_ISSUER'],client_id=os.environ['AUTOHEAL_OIDC_CLIENT_ID'],client_secret=os.environ['AUTOHEAL_OIDC_CLIENT_SECRET'],redirect_uri=os.environ['AUTOHEAL_OIDC_CALLBACK'],session_secret=os.environ['AUTOHEAL_SESSION_SECRET'])
app=create_fastapi_app(Path(os.environ.get('AUTOHEAL_DB','/data/autoheal.db')),operator_password=password,viewer_password=os.environ.get('AUTOHEAL_VIEWER_PASSWORD') or None,collector_password=os.environ.get('AUTOHEAL_COLLECTOR_PASSWORD') or None,database_url=os.environ.get('AUTOHEAL_DATABASE_URL'),advisor=local_advisor(os.environ.get('AUTOHEAL_OLLAMA_MODEL')),oidc_config=oidc_config,trust_tls_proxy=os.environ.get('AUTOHEAL_TRUST_TLS_PROXY')=='1',local_web_auth=os.environ.get('AUTOHEAL_WEB_AUTH')=='1',local_short_password=os.environ.get('AUTOHEAL_LOCAL_SHORT_PASSWORD')=='1',demo_short_viewer_password=os.environ.get('AUTOHEAL_DEMO_SHORT_VIEWER_PASSWORD')=='1',workspace_registration=os.environ.get('AUTOHEAL_WORKSPACE_REGISTRATION')=='1')

