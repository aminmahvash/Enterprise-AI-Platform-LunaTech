from sqlglot import parse_one, exp
tree = parse_one("SELECT * FROM OpportunityBase WHERE [OwnerId] = 'B104A1B2-1234-5678-90AB-CDEF12345678'", read='tsql')
node = tree.args.get('where').this
print('node:', repr(node))
val = 'b104a1b2-1234-5678-90ab-cdef12345678'
match = isinstance(node, exp.EQ) and str(node.expression.this).lower() == val
print('matches:', match)

tree_in = parse_one("SELECT * FROM OpportunityBase WHERE [OwnerId] IN ('B104A1B2-1234-5678-90AB-CDEF12345678')", read='tsql')
node_in = tree_in.args.get('where').this
match_in = isinstance(node_in, exp.In) and len(node_in.expressions) == 1 and str(node_in.expressions[0].this).lower() == val
print('matches IN:', match_in)
