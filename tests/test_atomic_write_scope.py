import pytest

from petrol_station_app import database


def _prepare():
    with database.connect() as connection:
        connection.execute('CREATE TABLE IF NOT EXISTS atomic_scope_sample(id INTEGER PRIMARY KEY, value TEXT)')
        connection.execute('DELETE FROM atomic_scope_sample')


def test_services_share_one_transaction_and_cannot_commit_it_early():
    _prepare()
    with database.atomic_write_scope():
        with database.connect() as first:
            first.execute("INSERT INTO atomic_scope_sample VALUES (1, 'first')")
            first.commit()
        with database.connect() as second:
            database.begin_read(second)
            assert second.execute('SELECT value FROM atomic_scope_sample').fetchone()[0] == 'first'
            database.begin_immediate(second)
            second.execute("INSERT INTO atomic_scope_sample VALUES (2, 'second')")
            second.close()
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM atomic_scope_sample').fetchone()[0] == 2


def test_caught_nested_failure_still_rolls_back_whole_batch_and_scope_resets():
    _prepare()
    with pytest.raises(RuntimeError, match='整批保存失败'):
        with database.atomic_write_scope():
            with database.connect() as first:
                first.execute("INSERT INTO atomic_scope_sample VALUES (1, 'first')")
            try:
                with database.connect() as second:
                    second.execute("INSERT INTO atomic_scope_sample VALUES (2, 'second')")
                    raise ValueError('second failed')
            except ValueError:
                pass
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM atomic_scope_sample').fetchone()[0] == 0
        connection.execute("INSERT INTO atomic_scope_sample VALUES (3, 'scope reset')")
    with database.connect() as connection:
        assert connection.execute('SELECT value FROM atomic_scope_sample').fetchone()[0] == 'scope reset'


def test_rollback_cleanup_runs_while_the_writer_still_owns_the_database_lock():
    import sqlite3
    from petrol_station_app import paths

    _prepare()
    other = sqlite3.connect(paths.database_path(), timeout=0)
    cleanup_called = []

    def cleanup():
        with pytest.raises(sqlite3.OperationalError, match='locked'):
            other.execute('BEGIN IMMEDIATE')
        cleanup_called.append(True)

    try:
        with pytest.raises(ValueError):
            with database.atomic_write_scope(before_rollback=cleanup):
                raise ValueError('模拟原件导入失败')
        assert cleanup_called == [True]
        other.execute('BEGIN IMMEDIATE')
    finally:
        other.close()
