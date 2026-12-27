"""Draw which complete reference routes survive the T4 input constraints."""
from pathlib import Path
from xml.sax.saxutils import escape

from . import verify

LABELS = {"P3": "稠密检索", "P3_rerank": "稠密加重排", "P2_formal": "签名 BM25",
          "P2_informal": "描述 BM25", "P2_rrf60": "RRF 融合"}
STEPS = ("top50", "present", "eligible", "shown")
LEGEND = [("—", "#edf1f4", "#798993", "前 50 名未覆盖"),
          ("导", "#fce1cd", "#85340a", "导入后未找到"),
          ("类", "#ede2fa", "#62438c", "定理筛选"),
          ("限", "#d8e7fd", "#274d8d", "输入预算"),
          ("全", "#00685e", "#ffffff", "保留完整路线")]


def draw(folder: Path):
    data = verify.keyed(verify.table(folder / "funnel.csv"), "method", "stage")
    groups = {m: [set(data[m, step]["covered_ids"].split()) for step in STEPS] for m in LABELS}
    for m, seq in groups.items():
        if not all(b <= a for a, b in zip(seq, seq[1:])):
            raise ValueError("non-nested coverage")
        for step, ids in zip(STEPS, seq):
            if len(ids) != int(data[m, step]["covered"]) or int(data[m, step]["tasks"]) != 50:
                raise ValueError((m, step, "inconsistent coverage"))
    tasks = sorted(set.union(*(g[0] for g in groups.values())))
    survivors = set.union(*(g[-1] for g in groups.values()))
    ink, muted = "#142c3b", "#415b6b"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1220" height="540" viewBox="0 0 1220 540" '
           'role="img" aria-labelledby="t d">',
           '<title id="t">前 50 名中的完整路线，有多少能送进证明器？</title>',
           f'<desc id="d">50 道原题中，{len(tasks)} 题至少在一种检索方法中完整覆盖，'
           f'{len(survivors)} 题在筛选后仍有一种方法保留完整路线。颜色表示失去覆盖的步骤。</desc>',
           '<rect width="1220" height="540" fill="#fff"/>',
           '<g font-family="Microsoft YaHei, Noto Sans CJK SC, PingFang SC, Arial, sans-serif">']

    def text(x, y, s, size=18, weight=400, color=ink, anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
                   f'text-anchor="{anchor}" fill="{color}">{escape(str(s))}</text>')

    def cell(x, y, w, h, k):
        char, bg, fg, _ = LEGEND[k]
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="5" fill="{bg}"/>')
        text(x + w/2, y + h/2 + 6, char, 18, 600, fg, "middle")

    text(34, 47, "前 50 名中的完整路线，有多少能送进证明器？", 29, 700)
    text(34, 82, f"50 题中有 {len(tasks)} 题至少被一种方法完整覆盖。筛选后只剩 {len(survivors)} 题。"
         "列号对应原题编号，省略五种方法均未完整覆盖的题。", 18, color=muted)
    text(34, 132, "检索方法", 17, 600, muted)
    text(1122, 132, "原始 → 送入", 17, 600, muted, "middle")
    spacing = 860 / len(tasks)
    for j, task in enumerate(tasks):
        text(round(177 + (j + .5) * spacing, 1), 132, task[-3:], 17, 600, muted, "middle")
    for row, (m, title) in enumerate(LABELS.items()):
        y = 148 + 52 * row
        text(34, y + 29, title, 20, 600)
        for j, task in enumerate(tasks):
            k = sum(task in s for s in groups[m])
            cell(round(180 + j * spacing, 1), y, round(spacing-6, 1), 44, k)
        text(1122, y + 29, f"{len(groups[m][0])} → {len(groups[m][-1])}", 21, 600, ink, "middle")
    svg.append('<path d="M34 423 H1186" stroke="#d2dbe0" fill="none"/>')
    for k, x in enumerate((34, 280, 515, 730, 950)):
        cell(x, 445, 32, 32, k)
        text(x+43, 467, LEGEND[k][-1], 18)
    text(34, 513, "覆盖按标注路线计算。导、类、限标出首次失去完整覆盖的环节。Lean 原题通过率另行计分。", 17, color=muted)
    svg.append("</g></svg>")
    (folder / "coverage.svg").write_bytes(("\n".join(svg) + "\n").encode())


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    draw(parser.parse_args().folder)
