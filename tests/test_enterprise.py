import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, quote
from app import create_app

def schema_dsn(url, schema):
    parts=urlsplit(url)
    # libpq decodes %-escapes but does not treat '+' as a space.
    return urlunsplit(parts._replace(query=urlencode(parse_qsl(parts.query)+[('options','-c search_path='+schema)],quote_via=quote)))

class EnterpriseTests(unittest.TestCase):
    def test_postgres_options_use_percent_encoded_space(self):
        dsn=schema_dsn('postgresql://db.example/test?sslmode=require','test_schema')
        self.assertIn('options=-c%20search_path%3Dtest_schema',dsn)
        self.assertNotIn('+',dsn)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'test.db'
    def tearDown(self): self.tmp.cleanup()
    def test_optional_advisor_never_changes_incident_state(self):
        evidence=[]
        def adviser(context):
            evidence.append(context); return 'Inspect dependency health before the approved repair.'
        c=create_app(self.path,advisor=adviser).test_client()
        i=c.post('/api/simulate',json={'scenario':'latency'}).get_json()['incident']['id']
        result=c.post(f'/api/incidents/{i}/advice').get_json()
        self.assertIn('Inspect dependency',result['advice'])
        self.assertEqual(evidence[0]['plan']['action'],'restore_dependency')
        self.assertEqual(c.get(f'/api/lab/{i}').status_code,503)
        self.assertEqual(c.get('/api/overview').get_json()['incidents'][0]['status'],'open')
    def test_unconfigured_advisor_fails_closed(self):
        c=create_app(self.path).test_client()
        i=c.post('/api/simulate',json={'scenario':'cpu'}).get_json()['incident']['id']
        self.assertEqual(c.post(f'/api/incidents/{i}/advice').status_code,503)
    def test_failed_advisor_is_non_destructive(self):
        def adviser(_): raise RuntimeError('sensitive provider error')
        c=create_app(self.path,advisor=adviser).test_client()
        i=c.post('/api/simulate',json={'scenario':'cpu'}).get_json()['incident']['id']
        result=c.post(f'/api/incidents/{i}/advice')
        self.assertEqual(result.status_code,502)
        self.assertNotIn('sensitive provider error',result.get_data(as_text=True))
    def test_database_url_validation(self):
        with self.assertRaises(ValueError): create_app(self.path,database_url='https://example.com')

@unittest.skipUnless(os.environ.get('AUTOHEAL_TEST_POSTGRES_URL'),'PostgreSQL integration requires dedicated test server')
class PostgreSQLTests(unittest.TestCase):
    def test_postgres_workflow(self):
        import psycopg
        from psycopg import sql
        from uuid import uuid4
        url=os.environ['AUTOHEAL_TEST_POSTGRES_URL']; schema='test_'+uuid4().hex
        with psycopg.connect(url,autocommit=True) as con:
            con.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            try:
                dsn=schema_dsn(url,schema)
                c=create_app(database_url=dsn).test_client()
                i=c.post('/api/simulate',json={'scenario':'memory'}).get_json()['incident']['id']
                self.assertEqual(c.get(f'/api/lab/{i}').status_code,503)
                self.assertEqual(c.post(f'/api/incidents/{i}/approve').status_code,200)
                self.assertEqual(c.post(f'/api/incidents/{i}/recover').get_json()['status'],'resolved')
                self.assertEqual(c.get(f'/api/lab/{i}').status_code,200)
                self.assertEqual(c.post('/api/logs/ingest',json={'entries':[{'service':'test','level':'INFO','message':'ready'}]}).status_code,201)
                self.assertEqual(len(c.get('/api/logs/batches').get_json()['batches']),1)
            finally: con.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

if __name__=='__main__': unittest.main()
