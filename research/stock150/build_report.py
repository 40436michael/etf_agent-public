"""Assemble 150檔近一年分析_2026-10-22.md from report_template.txt + generated tables in out/.

Placeholder syntax inside the template (one per line):
    <<a_groups.md|## 依主題（本報告分組）>>
inserts the block that follows that heading line in out/a_groups.md, up to the next heading
(any level). The heading line itself is not inserted (the template supplies its own).
    <<a_detail.md|*>> inserts the whole file except its first heading line.

The narrative in the template is hand-written from the 2026-10-22 run; re-running the pipeline
refreshes the tables but not the narrative numbers.

Usage: python -I build_report.py
"""
import os, re, sys

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(BASE, '..', '..'))
OUT = os.path.join(BASE, 'out')
TARGET = os.path.join(ROOT, '150檔近一年分析_2026-10-22.md')


def block(fname, heading):
    lines = open(os.path.join(OUT, fname), encoding='utf-8').read().splitlines()
    if heading == '*':
        return '\n'.join(lines[1:]).strip('\n')
    try:
        i = lines.index(heading)
    except ValueError:
        sys.exit(f'heading not found: {fname} | {heading}')
    out = []
    for ln in lines[i + 1:]:
        if re.match(r'^#+ ', ln):      # stop at the next heading of any level
            break
        out.append(ln)
    return '\n'.join(out).strip('\n')


def main():
    tpl = open(os.path.join(BASE, 'report_template.txt'), encoding='utf-8').read()
    def rep(m):
        return block(m.group(1).strip(), m.group(2).strip())
    txt = re.sub(r'^<<([^|]+?)\|(.+)>>$', rep, tpl, flags=re.M)
    if os.path.exists(TARGET) and '--force' not in sys.argv:
        old = open(TARGET, encoding='utf-8').read()
        if old == txt:
            print('unchanged')
            return
    open(TARGET, 'w', encoding='utf-8').write(txt)
    print('wrote', TARGET, len(txt), 'chars')


if __name__ == '__main__':
    main()
