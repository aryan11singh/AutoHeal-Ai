# Optional Locust read-only load test. Set target explicitly before running.
import os
from locust import HttpUser, task, between

class AutoHealReader(HttpUser):
    wait_time=between(.5,2)
    def on_start(self):
        password=os.environ.get('AUTOHEAL_VIEWER_PASSWORD')
        if password:self.client.auth=('viewer',password)
    @task(3)
    def health(self):self.client.get('/healthz')
    @task(1)
    def overview(self):self.client.get('/api/overview')
    @task(1)
    def metrics(self):self.client.get('/metrics')
