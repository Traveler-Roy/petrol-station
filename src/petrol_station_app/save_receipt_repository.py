"""Durable command receipts shared by both save protocols.

The caller owns the transaction: receipt and business mutation commit together.
"""


class SaveReceiptRepository:
    def __init__(self, connection):
        self.connection = connection

    def find(self, station, namespace, request_id):
        return self.connection.execute(
            'SELECT digest,response FROM report_save_receipts WHERE station=? AND day=? AND request_id=?',
            (station, namespace, request_id)).fetchone()

    def add(self, station, namespace, request_id, digest, response):
        self.connection.execute(
            'INSERT INTO report_save_receipts(station,day,request_id,digest,response) VALUES (?,?,?,?,?)',
            (station, namespace, request_id, digest, response))
