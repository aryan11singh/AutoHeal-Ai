import unittest
from loghub_import import convert_row
class LogHubTests(unittest.TestCase):
    def test_structured_log_row_mapping(self):
        row=convert_row({'Component':'dfs.DataNode$PacketResponder','Level':'WARN','Content':'connection timeout'})
        self.assertEqual(row['level'],'WARN');self.assertEqual(row['service'],'dfs.DataNode_PacketResponder');self.assertEqual(row['message'],'connection timeout')
        self.assertIsNone(convert_row({'Level':'UNKNOWN','Content':'x','Component':'a'}))
        self.assertIsNone(convert_row({'Level':'INFO','Content':'','Component':'a'}))
if __name__=='__main__':unittest.main()
