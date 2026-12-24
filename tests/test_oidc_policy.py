import time
import unittest
from flask import Flask, session
from oidc import role_from_claims, session_role

class OIDCPolicyTests(unittest.TestCase):
    def test_only_named_roles_are_admitted(self):
        self.assertEqual(role_from_claims({'autoheal_roles':['autoheal-operator']}),'operator')
        self.assertEqual(role_from_claims({'autoheal_roles':['autoheal-viewer']}),'viewer')
        self.assertIsNone(role_from_claims({'autoheal_roles':['admin']}))
        self.assertIsNone(role_from_claims({'autoheal_roles':'autoheal-operator'}))
        self.assertIsNone(role_from_claims({}))
    def test_expired_and_invalid_session_roles_fail_closed(self):
        app=Flask(__name__);app.secret_key='test-only-session-key'
        with app.test_request_context('/'):
            session['autoheal_role']='operator';session['autoheal_expiry']=time.time()-1
            self.assertIsNone(session_role())
            session['autoheal_expiry']=time.time()+60
            self.assertEqual(session_role(),'operator')
            session['autoheal_role']='admin'
            self.assertIsNone(session_role())
