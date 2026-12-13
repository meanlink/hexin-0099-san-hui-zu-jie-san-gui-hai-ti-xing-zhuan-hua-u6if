"""SQLite transaction isolation for counter and campaign tests."""
from tempfile import TemporaryDirectory
import unittest

from domain import seed, touches
from runtime.errors import BusinessError
from runtime.storage import connect


class CounterTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.conn = connect(scratch.name + "/counter.sqlite3")
        self.addCleanup(self.conn.close)
        self.conn.execute("BEGIN")
        seed.seed(self.conn)

    def reject(self, code, handler, data, role="operator"):
        with self.assertRaises(BusinessError) as failure:
            handler(self.conn, data, role)
        self.assertEqual(failure.exception.code, code)

    def exposures(self, second=False):
        data = seed.second_delivery(self.conn) if second else seed.first_delivery(self.conn)
        exposure, click = data
        touches.expose(self.conn, exposure, "operator")
        touches.click(self.conn, click, "operator")
        return exposure, click
