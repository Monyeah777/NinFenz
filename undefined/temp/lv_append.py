import pathlib, json
pairs = [(r'D:\NinFenz\app\docs\CLI.md', r'undefined\temp\lv_docs_append.txt'), (r'D:\NinFenz\.nf-logs\plans\2026-12-15_V7-34_LENGTH_VARIANTS_TOP_BENCHMARK.md', r'undefined\temp\lv_plan_append.txt')]
for dest, src in pairs:
    d = pathlib.Path(dest); s = pathlib.Path(src)
    raw = d.read_bytes()
    assert b'\r\n' not in raw and not raw.startswith(b'\xef\xbb\xbf')
    add = s.read_bytes()
    assert b'\r\n' not in add and b'\r' not in add
    if dest.endswith('CLI.md'):
        assert b'## 96.' not in raw
    else:
        assert b'## 10.' not in raw
    if not raw.endswith(b'\n'): raw += b'\n'
    d.write_bytes(raw + add)
    print(dest, len(d.read_bytes()))