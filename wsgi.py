import os
from pathlib import Path
from app import create_app
from advisor import local_advisor

# Container startup fails closed if the operator password is missing or weak.
password=os.environ.get('AUTOHEAL_PASSWORD')
if not password: raise RuntimeError('Set AUTOHEAL_PASSWORD before deployment.')
oidc_config=None
if os.environ.get('AUTOHEAL_OIDC_ISSUER'):
    oidc_config=dict(issuer=os.environ['AUTOHEAL_OIDC_ISSUER'],client_id=os.environ['AUTOHEAL_OIDC_CLIENT_ID'],
        client_secret=os.environ['AUTOHEAL_OIDC_CLIENT_SECRET'],redirect_uri=os.environ['AUTOHEAL_OIDC_CALLBACK'],
        session_secret=os.environ['AUTOHEAL_SESSION_SECRET'])
app=create_app(Path(os.environ.get('AUTOHEAL_DB','/data/autoheal.db')),operator_password=password,database_url=os.environ.get("AUTOHEAL_DATABASE_URL"),advisor=local_advisor(os.environ.get("AUTOHEAL_OLLAMA_MODEL")),viewer_password=os.environ.get("AUTOHEAL_VIEWER_PASSWORD") or None,collector_password=os.environ.get("AUTOHEAL_COLLECTOR_PASSWORD") or None,oidc_config=oidc_config)


# Only trust the single TLS proxy when its Compose overlay removes host access
# to the backend. Never trust forwarded addresses, hostnames or identity.
if os.environ.get('AUTOHEAL_TRUST_TLS_PROXY') == '1':
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=0, x_port=0, x_prefix=0)
