import pathlib

ROOT = pathlib.Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app")

# 1. semantic_request.py
sr_path = ROOT / "sql_agent" / "semantic_request.py"
sr_text = sr_path.read_text(encoding="utf-8")

old_eq = """        if p.operator=='eq':
            return (isinstance(node,exp.EQ) and column(node.this,p.column)
                and isinstance(node.expression,(exp.Literal,exp.National))
                and node.expression.this==p.values[0]
                and (str(p.values[0]).isascii() or isinstance(node.expression,exp.National)))"""

new_eq = """        if p.operator in ('eq', '='):
            if isinstance(node, (exp.EQ, exp.In)) and column(node.this, p.column):
                val = str(p.values[0]).lower()
                if isinstance(node, exp.EQ) and isinstance(node.expression, (exp.Literal, exp.National)):
                    return str(node.expression.this).lower() == val
                if isinstance(node, exp.In) and len(node.expressions) == 1:
                    return str(node.expressions[0].this).lower() == val"""

assert old_eq in sr_text, "old_eq not found"
sr_text = sr_text.replace(old_eq, new_eq, 1)
sr_path.write_text(sr_text, encoding="utf-8")
print("1. semantic_request.py eq/= updated.")

# 2. owner_tools.py
ot_path = ROOT / "sql_agent" / "owner_tools.py"
ot_text = ot_path.read_text(encoding="utf-8")

old_where = """        if p.operator == 'like':
            where.append('['+p.column+'] LIKE ?')
            params.append(p.values[0])
        else:
            where.append('['+p.column+'] IN ('+','.join('?' for _ in p.values)+')')
            params.extend(p.values)"""

new_where = """        if p.operator == 'like':
            where.append('['+p.column+'] LIKE ?')
            params.append(p.values[0])
        elif p.operator == '=' and len(p.values) == 1:
            where.append('['+p.column+'] = ?')
            params.append(p.values[0])
        else:
            where.append('['+p.column+'] IN ('+','.join('?' for _ in p.values)+')')
            params.extend(p.values)"""

assert old_where in ot_text, "old_where not found"
ot_text = ot_text.replace(old_where, new_where, 1)
ot_path.write_text(ot_text, encoding="utf-8")
print("2. owner_tools.py where updated.")
