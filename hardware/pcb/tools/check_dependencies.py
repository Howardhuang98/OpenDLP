"""Check project-local KiCad libraries and models without KiCad or network access."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys


class Node:
    def __init__(self, items, start, end):
        self.items, self.start, self.end = items, start, end

    @property
    def kind(self):
        return self.items[0] if self.items else ''

    @property
    def value(self):
        return self.items[1] if len(self.items) > 1 else None

    def children(self, kind):
        return [item for item in self.items if isinstance(item, Node) and item.kind == kind]

    def walk(self, kind):
        if self.kind == kind:
            yield self
        for item in self.items:
            if isinstance(item, Node):
                yield from item.walk(kind)


def parse(text):
    tokens = list(re.finditer(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', text))
    stack, root = [], None
    for token in tokens:
        word = token.group()
        if word == '(':
            stack.append(([], token.start()))
        elif word == ')':
            if not stack:
                raise ValueError('Unmatched closing parenthesis')
            items, start = stack.pop()
            node = Node(items, start, token.end())
            if stack:
                stack[-1][0].append(node)
            elif root is None:
                root = node
            else:
                raise ValueError('Multiple top-level expressions')
        elif stack:
            stack[-1][0].append(json.loads(word) if word.startswith('"') else word)
        else:
            raise ValueError('Token outside expression')
    if stack or root is None:
        raise ValueError('Incomplete expression')
    return root


def read(path):
    return parse(path.read_text(encoding='utf-8-sig'))


def local_path(root, path, *, variable=True):
    prefix = '${KIPRJMOD}/'
    if variable:
        if not path.startswith(prefix):
            raise ValueError(f'Non-project dependency: {path}')
        path = path[len(prefix):]
    if '$' in path or ':' in path or path.startswith(('/', '\\')):
        raise ValueError(f'External/unresolved path: {path}')
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f'Path escapes project: {path}')
    return resolved


def library_table(root, filename):
    result = {}
    for entry in read(root / filename).children('lib'):
        name = entry.children('name')[0].value
        path = local_path(root, entry.children('uri')[0].value)
        if name in result or not path.exists():
            raise ValueError(f'Missing/duplicate library: {name}: {path}')
        result[name] = path
    return result


def check(root, *, include_models=True):
    root = root.resolve()
    board = read(root / 'PCB-v1.kicad_pcb')
    schematic = read(root / 'PCB-v1.kicad_sch')
    symbols = library_table(root, 'sym-lib-table')
    footprints = library_table(root, 'fp-lib-table')
    symbol_names = {name: {s.value for s in read(path).children('symbol')}
                    for name, path in symbols.items()}
    symbol_ids = {node.value for node in schematic.walk('lib_id')}
    for identifier in symbol_ids:
        nickname, name = identifier.split(':', 1)
        if name not in symbol_names.get(nickname, set()):
            raise ValueError(f'Missing symbol: {identifier}')
    footprint_ids = {node.value for node in board.children('footprint')}
    for tree in [schematic, *[read(p) for p in symbols.values()]]:
        for prop in tree.walk('property'):
            if prop.value == 'Footprint' and prop.items[2]:
                footprint_ids.add(prop.items[2])
    for identifier in sorted(footprint_ids):
        nickname, name = identifier.split(':', 1)
        if nickname not in footprints:
            raise ValueError(f'Missing footprint library: {identifier}')
        path = local_path(root, str((footprints[nickname] / (name + '.kicad_mod')).relative_to(root)), variable=False)
        if not path.is_file():
            raise ValueError(f'Missing footprint: {identifier}')
        tree = read(path)
        if tree.kind != 'footprint' or tree.value != name:
            raise ValueError(f'Footprint name mismatch: {path}')
    models = set()
    # Check every vendored footprint, not only the instances currently on the board.
    all_footprints = [read(path) for path in (root / 'libs').rglob('*.kicad_mod')]
    missing_models = set()
    for tree in [board, *all_footprints]:
        for node in tree.walk('model'):
            path = local_path(root, node.value)
            if not path.is_file() or path.stat().st_size == 0:
                missing_models.add(node.value)
            models.add(path)
    for tree in [board, schematic]:
        for node in tree.walk('sheetfile'):
            if not local_path(root, node.value, variable=False).is_file():
                raise ValueError(f'Missing schematic sheet: {node.value}')
        for node in tree.walk('property'):
            if node.value == 'Sheetfile':
                if not local_path(root, node.items[2], variable=False).is_file():
                    raise ValueError(f'Missing schematic sheet: {node.items[2]}')
    for node in board.walk('outputdirectory'):
        local_path(root, node.value, variable=False)
    project = json.loads((root / 'PCB-v1.kicad_pro').read_text(encoding='utf-8-sig'))
    plot = project.get('pcbnew', {}).get('last_paths', {}).get('plot')
    if plot:
        local_path(root, plot, variable=False)
    if missing_models and include_models:
        raise ValueError('Missing models:\n' + '\n'.join(sorted(missing_models)))
    print(f'PASS: {len(symbol_ids)} symbols, {len(footprint_ids)} footprints; '
          f'{len(models) - len(missing_models)}/{len(models)} models available; '
          'all references project-local')
    if missing_models:
        print('2D-only check: missing 3D models were not treated as success.')
    return symbol_ids, footprint_ids, models


if __name__ == '__main__':
    try:
        arguments = [arg for arg in sys.argv[1:] if arg != '--2d-only']
        check(Path(arguments[0]) if arguments else Path(__file__).resolve().parents[1],
              include_models='--2d-only' not in sys.argv)
    except (ValueError, OSError, KeyError, IndexError) as exc:
        print(f'FAIL: {exc}', file=sys.stderr)
        sys.exit(1)
