"""Fixed Tree-sitter query executed inside the sandbox, never repository code."""

SYMBOL_QUERY = """
import json, pathlib, sys
from tree_sitter import Language, Parser
import tree_sitter_python
source = pathlib.Path(sys.argv[1]).read_bytes()
query, exact, offset = sys.argv[2], sys.argv[3] == 'exact', int(sys.argv[4])
module = '.'.join(pathlib.Path(sys.argv[1]).with_suffix('').parts)
query = query.removeprefix(module + '.')
tree = Parser(Language(tree_sitter_python.language())).parse(source)
nodes, matches = [tree.root_node], []
while nodes:
    node = nodes.pop()
    nodes.extend(reversed(node.children))
    if node.type not in ('function_definition', 'class_definition'):
        continue
    name = node.child_by_field_name('name')
    value = source[name.start_byte:name.end_byte].decode()
    ancestors, parent = [], node.parent
    while parent:
        if parent.type in ('class_definition', 'function_definition'):
            ancestor = parent.child_by_field_name('name')
            ancestors.append(source[ancestor.start_byte:ancestor.end_byte].decode())
        parent = parent.parent
    qualified = '.'.join([*reversed(ancestors), value])
    if (query not in (value, qualified) if exact else
            not (value.startswith(query) or qualified.startswith(query))):
        continue
    matches.append(dict(name=value,
        qualified_name=qualified,
        kind='function' if node.type == 'function_definition' else 'class',
        start_line=node.start_point[0]+1, end_line=node.end_point[0]+1))
limit = 2 if exact else 30
selected = matches[offset:offset+limit]
print(json.dumps(dict(symbols=selected, total=len(matches),
    truncated=offset+len(selected)<len(matches),
    next_offset=offset+len(selected) if offset+len(selected)<len(matches) else None)))
"""
