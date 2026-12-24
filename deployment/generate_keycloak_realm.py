"""Create ephemeral Keycloak realm config from private CI environment variables."""
import json
import os
from pathlib import Path

secret = os.environ['AUTOHEAL_OIDC_CLIENT_SECRET']
users = [(name, os.environ[name.upper()+'_SSO_PASSWORD'], roles) for name,roles in
         [('operator',['autoheal-operator']),('viewer',['autoheal-viewer']),('unassigned',[])]]
realm = {
    'realm':'autoheal','enabled':True,'sslRequired':'all',
    'roles':{'realm':[{'name':'autoheal-operator'},{'name':'autoheal-viewer'}]},
    'clients':[{'clientId':'autoheal','enabled':True,'protocol':'openid-connect',
        'publicClient':False,'secret':secret,'standardFlowEnabled':True,
        'directAccessGrantsEnabled':False,'redirectUris':['https://127.0.0.1:8443/auth/callback'],
        'attributes':{'pkce.code.challenge.method':'S256'},
        'protocolMappers':[{'name':'autoheal realm roles','protocol':'openid-connect',
            'protocolMapper':'oidc-usermodel-realm-role-mapper',
            'config':{'claim.name':'autoheal_roles','jsonType.label':'String','multivalued':'true',
                      'id.token.claim':'true','access.token.claim':'false','userinfo.token.claim':'false'}}]}],
    'users':[{'username':name,'enabled':True,'emailVerified':True,
              'firstName':'Staging','lastName':name,'email':name+'@example.invalid',
              'realmRoles':roles,'credentials':[{'type':'password','value':password,'temporary':False}]}
             for name,password,roles in users]
}
Path(os.environ['KEYCLOAK_REALM_FILE']).write_text(json.dumps(realm),encoding='utf-8')
