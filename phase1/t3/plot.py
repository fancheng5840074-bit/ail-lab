"""A small, self-contained SVG for the two prespecified contrasts tables."""
import csv
import math
from pathlib import Path
from xml.sax.saxutils import escape


def ticks(data, factor):
    lower = min([0] + [factor * float(r["lo"]) for r in data])
    upper = max([0] + [factor * float(r["hi"]) for r in data])
    step = next(s for s in (0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 50, 100)
                if (upper - lower) / s <= 5)
    left, right = math.floor(lower / step), math.ceil(upper / step)
    if left == right:
        left, right = -1, 1
    return [round(i * step, 8) for i in range(left, right + 1)]


def draw(folder):
    with (folder / "contrasts.csv").open(encoding="utf-8-sig", newline="") as f:
        data = list(csv.DictReader(f))
    axes = [("QR_shared", "nDCG@10", 1, 238, "QR 共同集  ·  nDCG@10 差值"),
            ("MPR_joint", "Covered@50", 100, 730, "MPR 联合题面  ·  覆盖率差（百分点）")]
    names = {"qwen8_dense": "稠密", "qwen8_rerank06": "重排", "formal": "签名 BM25",
             "informal": "描述 BM25", "rrf60": "RRF"}
    ink, sub = "#142C3B", "#415B6B"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1220" height="478" viewBox="0 0 1220 478">',
           '<title>T3 检索方法在同一批查询上的差值和 95% 区间</title>',
           '<desc>左列按 171 条声明重采样，右列按 69 道题重采样。右侧数字为差值和区间端点。</desc>',
           '<rect width="1220" height="478" fill="#FFFFFF"/>',
           '<g font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, sans-serif">']

    def text(x, y, label, size=17, color=ink, weight=400, anchor="start"):
        svg.append(f'<text x="{x:.2f}" y="{y}" fill="{color}" text-anchor="{anchor}" '
                   f'font-size="{size}" font-weight="{weight}">{escape(label)}</text>')

    def line(x1, y1, x2, y2, color, width=1):
        svg.append(f'<line x1="{x1:.2f}" y1="{y1}" x2="{x2:.2f}" y2="{y2}" '
                   f'stroke="{color}" stroke-width="{width}"/>')

    text(24, 36, "T3   同题配对差值与 95% 区间", 25, weight=700)
    text(24, 68, "点为平均差，横线为配对重采样区间。零线右侧表示前一种方法得分更高。", 17, sub)
    text(24, 111, "方法差值", 19, weight=700)
    line(24, 127, 1196, 127, "#CEDCE2")
    svg.append('<rect x="18" y="367" width="1178" height="41" fill="#FFF3E6"/>')
    rows = [150, 185, 220, 265, 300, 335, 387]
    colors = ["#006F79"] * 3 + ["#55479B"] * 3 + ["#9F420E"]
    for task, field, factor, x, title in axes:
        values = [r for r in data if r["slice"] == task and r["metric"] == field]
        if len(values) != len(rows):
            raise ValueError("expected seven matched comparisons")
        text(x, 111, title, 19, weight=700)
        marks = ticks(values, factor)

        def at(v):
            return x + (v - marks[0]) * 225 / (marks[-1] - marks[0])

        for v in marks:
            line(at(v), 128, at(v), 408, "#718A9A" if v == 0 else "#DFE7EA", 2 if v == 0 else 1)
            text(at(v), 429, f"{v:g}".replace("-", "−"), 14, sub, anchor="middle")
        for row, y, color in zip(values, rows, colors):
            if factor == 1:
                a, b = row["contrast"].split(" - ")
                text(24, y+6, f"{names[a]} − {names[b]}", 17, color, 600)
            delta, lo, hi = [factor * float(row[t]) for t in ("delta", "lo", "hi")]
            digits = 3 if factor == 1 else 2
            label = f"{delta:+.{digits}f}  [{lo:.{digits}f}, {hi:.{digits}f}]".replace("-", "−")
            text(x+243, y+6, label, 16)
            line(at(lo), y, at(hi), y, color, 3)
            for v in (lo, hi):
                line(at(v), y-5, at(v), y+5, color, 2)
            svg.append(f'<circle cx="{at(delta):.2f}" cy="{y}" r="5" fill="{color}"/>')
    line(24, 244, 1196, 244, "#DFE7EA")
    text(24, 462, "QR 按 171 条声明抽样，MPR 按 69 道题抽样。均重采样 5,000 次，未校正多重比较。", 16, sub)
    svg.append("</g></svg>")
    (folder / "effects.svg").write_bytes(("\n".join(svg) + "\n").encode())


if __name__ == "__main__":
    import sys
    draw(Path(sys.argv[1]))
