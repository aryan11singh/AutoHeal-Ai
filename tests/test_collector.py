import unittest
from collector import parse_entries

class CollectorTests(unittest.TestCase):
    def test_structured_lines_parsed_and_bad_lines_counted(self):
        records,bad=parse_entries(['{"service":"api","level":"INFO","message":"request complete"}', 'bad json', '[]', ''])
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['service'],'api')
        self.assertEqual(bad,2)

if __name__=='__main__': unittest.main()
