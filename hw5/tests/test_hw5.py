import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model import GRAPHS, EXPECTED, verify_model_files
from check import analyze, eventually, lasso, shortest_path


class ModelTests(unittest.TestCase):
    def test_smv_files(self):
        verify_model_files()

    def test_total_graph(self):
        for graph in GRAPHS.values():
            for successors in graph.values():
                self.assertTrue(successors)
                self.assertTrue(set(successors) <= set(graph))

    def test_all_verdicts(self):
        for name, graph in GRAPHS.items():
            with self.subTest(model=name):
                self.assertEqual(analyze(graph)[0], EXPECTED[name])

    def test_fixed_points(self):
        self.assertEqual(eventually(GRAPHS['base'], {'s2'})[0], {'s0', 's1', 's2'})
        self.assertEqual(eventually(GRAPHS['base'], {'s2'}, True)[0], {'s2'})
        self.assertEqual(eventually(GRAPHS['fixed'], {'s2'}, True)[0], {'s0', 's1', 's2'})
        self.assertEqual(eventually(GRAPHS['bug'], {'s3'})[0], set(GRAPHS['bug']))

    def test_counterexamples_and_witnesses(self):
        self.assertEqual(analyze(GRAPHS['base'])[3]['p4'], (('s0', 's1'), ('s1', 's1')))
        self.assertEqual(analyze(GRAPHS['bug'])[3]['p1'], ('s0', 's3'))
        self.assertEqual(analyze(GRAPHS['bug'])[3]['p2'], ('s0', 's3'))
        self.assertEqual(analyze(GRAPHS['bug'])[3]['p6'], ('s0', 's3'))
        for graph in GRAPHS.values():
            self.assertEqual(shortest_path(graph, 's0', {'s2'}), ('s0', 's1', 's2'))
        self.assertIsNone(lasso(GRAPHS['fixed'], 's1', {'s2'}))


if __name__ == '__main__':
    unittest.main()
