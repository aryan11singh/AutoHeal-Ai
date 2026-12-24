import csv
import tempfile
import unittest
from pathlib import Path
from advanced_ml import encode_events, hdfs_sessions, graph_dataset, telemetry_windows

class AdvancedDataTests(unittest.TestCase):
    def test_hdfs_block_join_preserves_sequence_and_excludes_unknowns(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            labels=root/'labels.csv';logs=root/'logs.csv'
            with labels.open('w',newline='') as f:
                writer=csv.writer(f);writer.writerow(['BlockId','Label'])
                for i in range(24):writer.writerow([f'blk_{i}','Normal' if i%2==0 else 'Anomaly'])
            with logs.open('w',newline='') as f:
                writer=csv.writer(f);writer.writerow(['Content','EventId'])
                for i in range(24):
                    writer.writerow([f'block blk_{i}','E1']);writer.writerow([f'block blk_{i}','E2'])
                writer.writerow(['unknown blk_999','E3'])
            sequences,y,lines=hdfs_sessions(logs,labels)
            self.assertEqual((len(sequences),int(y.sum()),lines),(24,12,49))
            self.assertEqual(sequences[0],['E1','E2'])
            self.assertEqual(encode_events([['E1','unknown']],{'E1':3},limit=4).tolist(),[[2,3,1,0]])
    def test_controlled_data_shapes(self):
        self.assertEqual(telemetry_windows(1,8).shape,(8,12,4))
        x,y=graph_dataset(1,12)
        self.assertEqual(x.shape,(12,5,3));self.assertEqual(len(y),12)
