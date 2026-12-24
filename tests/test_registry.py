from pathlib import Path
import hashlib
import json
import tempfile
import unittest
from mlflow_export import validated_registry

class ModelRegistryTests(unittest.TestCase):
    def test_integrity_check_detects_mismatched_artifact(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp); model=path/'model.joblib'; model.write_bytes(b'trusted')
            (path/'registry.json').write_text(json.dumps([{'file':model.name,'sha256':hashlib.sha256(b'trusted').hexdigest()}]),encoding='utf-8')
            self.assertEqual(len(validated_registry(path)),1)
            model.write_bytes(b'tampered')
            with self.assertRaises(ValueError): validated_registry(path)

if __name__=='__main__': unittest.main()
