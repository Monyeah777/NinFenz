#!/usr/bin/env python3
"""R-01 red-team mutation check for REDTEAM #1 (zip slip).

1. Copies App.Core + CoreClient + App.Core.Tests into a throwaway tree under .ptc-tmp/.
2. In the COPY ONLY, disables SafeZip's boundary guard with a runtime-false prefix.
3. Runs App.Core.Tests: exit must be non-zero and the FAIL labels must name zip slip.
4. Runs the unmodified workspace suite: exit must be 0 (PASS).
5. Writes logs under R01_EVIDENCE/.  The workspace SafeZip.cs is never edited.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EVIDENCE = ROOT / "results" / "app" / "WINDOWS_IADE_AUDIT-2026-12-21" / "R01_EVIDENCE"
TESTS = "app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj"
SAFEZIP = Path("app/windows/src/NFStudio.App.Core/SafeZip.cs")
GUARD = "if (!target.StartsWith(boundary, StringComparison.OrdinalIgnoreCase) && !string.Equals(target, destFull, StringComparison.OrdinalIgnoreCase))"
MUTATED = "if (boundary.Length < 0 && !target.StartsWith(boundary, StringComparison.OrdinalIgnoreCase) && !string.Equals(target, destFull, StringComparison.OrdinalIgnoreCase))"


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding='utf-8', errors='replace')
    return p.returncode, p.stdout


def write_log(name, cmd, cwd, code, out):
    text = "$ (cd " + str(cwd) + ")\n$ " + " ".join(cmd) + "\n# exit=" + str(code) + "\n" + out
    (EVIDENCE / name).write_text(text, encoding="utf-8")


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    original_digest = hashlib.sha256((ROOT / SAFEZIP).read_bytes()).hexdigest()
    tmp_parent = ROOT / ".ptc-tmp"
    tmp_parent.mkdir(exist_ok=True)
    cmd_tests = ["dotnet", "run", "--project", TESTS, "-c", "Release", "--nologo"]
    with tempfile.TemporaryDirectory(prefix='r01-zip-mutation-', dir=tmp_parent) as td:
        work = Path(td)
        ignore = shutil.ignore_patterns('bin', 'obj')
        src = ROOT / "app/windows/src"
        for name in ('NFStudio.App.Core', 'NFStudio.CoreClient'):
            shutil.copytree(src / name, work / "app/windows/src" / name, ignore=ignore)
        shutil.copytree(ROOT / 'app/windows/tests/NFStudio.App.Core.Tests',
                        work / 'app/windows/tests/NFStudio.App.Core.Tests', ignore=ignore)
        shutil.copy2(ROOT / 'app/capability-registry.json', work / 'app/capability-registry.json')
        for extra in ('capability-index.json', 'capability-consistency-matrix.json',
                      'mcp-capability-tools.json', 'nf-tools.json', 'agent-tools.json'):
            if (ROOT / 'app' / extra).exists():
                shutil.copy2(ROOT / 'app' / extra, work / 'app' / extra)

        mutated_file = work / SAFEZIP
        original = mutated_file.read_text(encoding='utf-8')
        if original.count(GUARD) != 1:
            print('cannot locate the SafeZip guard in the copied tree; aborting', file=sys.stderr)
            return 2
        mutated_file.write_text(original.replace(GUARD, MUTATED), encoding='utf-8')

        red_code, red_out = run(cmd_tests, work)
        write_log('03-zip-mutation-red.log', cmd_tests, work, red_code, red_out)
        red_ok = (red_code != 0 and "FAIL:" in red_out
                  and 'R-01 zip slip rejected: ../escape.txt' in red_out)
        print('mutation-in-copy exit:', red_code, '| detected by R-01 zip slip probe:', red_ok)
        if not red_ok:
            print(red_out[-2000:])
            return 1

        green_code, green_out = run(cmd_tests, ROOT)
        write_log('04-zip-mutation-restored-green.log', cmd_tests, ROOT, green_code, green_out)
        green_ok = green_code == 0 and green_out.startswith('PASS:')
        print('unmodified workspace exit:', green_code, '| PASS:', green_ok)
        if not green_ok:
            print(green_out[-2000:])
            return 1

        after_digest = hashlib.sha256((ROOT / SAFEZIP).read_bytes()).hexdigest()
        summary = {
            'schema': 'nf-r01-redteam-mutation/1',
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'item': 'REDTEAM #1 zip slip',
            'mutation': 'SafeZip boundary guard disabled in an isolated copy only',
            'red': {'exit': red_code, 'detected': red_ok},
            'green': {'exit': green_code, 'pass': green_ok},
            'workspace_safezip_sha256_before': original_digest,
            'workspace_safezip_sha256_after': after_digest,
            'workspace_safezip_unchanged': original_digest == after_digest,
        }
        (EVIDENCE / '05-zip-mutation-summary.json').write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return 0 if original_digest == after_digest else 1


if __name__ == '__main__':
    raise SystemExit(main())
