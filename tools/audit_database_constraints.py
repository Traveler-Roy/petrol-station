"""Read-only SQLite constraint audit. Never initializes, migrates or repairs a DB."""
from pathlib import Path
import argparse
import json
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from petrol_station_app.database_constraints import foreign_key_violations


def audit(database):
    database = Path(database).resolve(strict=True)
    connection = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)
    try:
        connection.execute('PRAGMA query_only=ON')
        connection.execute('BEGIN')
        integrity = [row[0] for row in connection.execute('PRAGMA integrity_check')]
        violations = sorted(foreign_key_violations(connection))
        return {'read_only': True, 'integrity': integrity,
                'foreign_key_violation_count': len(violations),
                'foreign_key_violations': [dict(zip(('table', 'rowid', 'parent', 'constraint'), row)) for row in violations],
                'policy': 'legacy business compatibility; strict standalone configuration; nested configuration delta guard',
                'automatic_repairs': False}
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output:
        protected = [args.database, *(Path(str(args.database) + suffix) for suffix in ('-wal', '-shm', '-journal'))]
        if any(args.output.resolve() == path.resolve() or
               (args.output.exists() and path.exists() and args.output.samefile(path)) for path in protected):
            parser.error('审计输出不能覆盖数据库或事务文件。')
    result = audit(args.database)
    content = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.write_text(content, encoding='utf-8')
    else:
        print(content, end='')
    return 0 if result['integrity'] == ['ok'] and not result['foreign_key_violation_count'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
