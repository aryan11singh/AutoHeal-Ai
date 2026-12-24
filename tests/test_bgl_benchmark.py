import unittest
from pathlib import Path
from bgl_benchmark import evaluate

class BGLBenchmarkTests(unittest.TestCase):
    def test_real_log_aggregate_split_and_metrics(self):
        report = evaluate(Path(__file__).resolve().parents[1] / 'datasets/bgl_alert_counts.json')
        self.assertEqual(report['training_samples'], 1400)
        self.assertEqual(report['test_samples'], 600)
        self.assertEqual(report['test_alerts'], 34)
        matrix = report['model_metrics']['confusion_matrix']
        self.assertEqual(sum(map(sum, matrix)), 600)
        self.assertEqual(sum(matrix[1]), 34)
        self.assertTrue(all(0 <= report['model_metrics'][metric] <= 1 for metric in ('precision', 'recall', 'f1')))
        self.assertTrue(all(name.startswith(('type=', 'component=', 'level=')) for name in report['features']))
