#!/usr/bin/env python3
"""剥掉 index.html 里的 HTML 注释 —— 只在打包时对 build/pack/site/ 的副本执行，
源码里保留维护者看的说明。用法: python3 tools/strip_html_comments.py <file>"""

import re
import sys

html = open(sys.argv[1], "rb").read().decode("utf-8")
out = re.sub(r"<!--.*?-->", "", html, flags=re.S)
open(sys.argv[1], "wb").write(out.encode("utf-8"))
print(f"  已剥掉 HTML 注释：{sys.argv[1]}（{len(html.encode('utf-8'))} → {len(out.encode('utf-8'))} 字节）")
