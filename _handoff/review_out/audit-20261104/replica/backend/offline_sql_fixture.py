"""Strict in-memory SQL boundary for the canonical golden runner, never a DB client."""
import sqlite3
import sqlglot
from sqlglot import exp

def execute(sql, params, tables):
    statements=sqlglot.parse(sql,read='tsql')
    if len(statements)!=1 or not isinstance(statements[0],exp.Select):
        raise ValueError('FIXTURE_UNSUPPORTED_SQL')
    tree=statements[0].transform(lambda n:exp.Literal.string(n.this) if isinstance(n,exp.National) else n)
    if len(list(tree.find_all(exp.Placeholder)))!=len(params or []):
        raise ValueError('FIXTURE_BIND_MISMATCH')
    for table in tree.find_all(exp.Table):
        if table.name.lower() not in {name.lower() for name in tables} or table.db.lower() not in ('','dbo'):
            raise ValueError('FIXTURE_UNSUPPORTED_SOURCE')
        if table.catalog and table.catalog.lower()!='offline_mock_db':
            raise ValueError('FIXTURE_UNSUPPORTED_CATALOG')
        table.set('catalog',None)
    with sqlite3.connect(':memory:') as db:
        db.execute("ATTACH DATABASE ':memory:' AS dbo")
        for name,(columns,records) in tables.items():
            integer={'StateCode','StatusCode','PriorityCode','CustomerIdType','ObjectTypeCode','AttributeValue','LangId'}
            db.execute('CREATE TABLE dbo.['+name+'] ('+','.join('['+c+'] '+('INTEGER' if c in integer else 'TEXT') for c in columns)+')')
            if records:
                db.executemany('INSERT INTO dbo.['+name+'] VALUES ('+','.join('?' for _ in columns)+')',
                    [tuple(row.get(c) for c in columns) for row in records])
        try:
            cursor=db.execute(tree.sql(dialect='sqlite'),params or [])
            columns=[col[0] for col in cursor.description]
            return [dict(zip(columns,row)) for row in cursor.fetchall()]
        except sqlite3.Error as exc:
            raise ValueError('FIXTURE_SQL_REJECTED') from exc
