"""Offline PNG rendering for evidence-bound industry report visuals."""
from functools import lru_cache
from html import escape
from io import BytesIO
from math import isfinite
import os
from pathlib import Path
import re
from shutil import which
import subprocess

BLUE, TEAL, AMBER = '#1B4F72', '#2E86AB', '#D97706'
GRID, INK, PAPER = '#E5E7EB', '#1F2937', '#F8FAFC'
WIDTH = 960
SCALE = 2
FONT_FILES = ('msyh.ttc', 'simhei.ttf', 'PingFang.ttc', 'NotoSansCJK-Regular.ttc',
              'NotoSansSC-Regular.ttf', 'wqy-zenhei.ttc', 'SourceHanSansSC-Regular.otf')


@lru_cache(maxsize=1)
def _font_paths():
    windows = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    paths = [windows / name for name in FONT_FILES]
    paths += [Path('/System/Library/Fonts/PingFang.ttc')]
    if which('fc-list'):
        try:
            result = subprocess.run(['fc-list', ':lang=zh-cn', '-f', '%{file}\n'],
                                    capture_output=True, text=True, timeout=3, check=True)
            paths += [Path(name) for name in sorted(set(result.stdout.splitlines())) if name]
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass
    for root in (Path('/usr/share/fonts'), Path('/usr/local/share/fonts'), Path.home() / '.local/share/fonts'):
        for name in FONT_FILES:
            paths.extend(sorted(root.rglob(name)))
    return tuple(dict.fromkeys(str(path) for path in paths if path.is_file()))


def _font(strings):
    from PIL import ImageFont

    characters = {char for string in strings for char in string if ord(char) > 127 and not char.isspace()}
    for path in _font_paths():
        try:
            font = ImageFont.truetype(path, 20)
            missing = tuple(font.getmask('\U0010ffff'))
            if all(tuple(font.getmask(char)) != missing for char in characters):
                return path, font.getname()[0]
        except (OSError, ValueError):
            continue
    if characters:
        raise ValueError('No font covers the chart labels')
    return None, 'DejaVu Sans'


@lru_cache(maxsize=16)
def _register_font(directory):
    import vl_convert

    vl_convert.register_font_directory(directory)


def clean_chart_label(value):
    text = re.sub(r'[^\u0000-\uffff]|[\u2600-\u27bf\ud800-\udfff\ufe0f]', '', str(value or ''))
    return re.sub(r'(?m)^[ \t]*#{1,6}(?:[ \t]+|$)', '', text).strip()


def _lines(value, width, count):
    if count <= 0:
        return []

    def visual_width(token):
        return sum(55 if ch.isascii() else 100 for ch in token)

    width *= 100
    lines, line, used = [], [], 0
    tokens = re.findall(r'\[E-[A-Z0-9-]+\]|[A-Za-z0-9]+(?:[./_+-][A-Za-z0-9]+)*|\s+|[^\s]',
                        clean_chart_label(value))
    for token in tokens:
        if token.isspace():
            if not line or used + 55 > width:
                continue
            token = ' '
        size = visual_width(token)
        if line and used + size > width:
            lines.append(line)
            line, used = [], 0
        line.append(token)
        used += size
    if line:
        lines.append(line)
    if len(lines) > count:
        last = lines[count - 1]
        while last and last[-1].isspace():
            last.pop()
        while len(last) > 1 and (last[-1].isspace() or sum(map(visual_width, last)) + 100 > width):
            last.pop()
        last.append('…')
    return [''.join(line).rstrip() for line in lines[:count]]


class _Canvas:
    def __init__(self, spec, height):
        self.height = height
        self.shapes = []
        self.text(32, 20, spec['title'], 28, BLUE, width=30)
        self.text(32, 57, spec.get('subtitle'), 17, width=51, count=2)
        sources = _lines(spec.get('sources'), 75, 8)
        for line in sources:
            self.text(32, self.height + 8, line, 12, width=75)
            self.height += 18
        if sources:
            self.height += 12

    def text(self, x, y, value, size=20, color=INK, *, width=32, count=1):
        for i, line in enumerate(_lines(value, width, count)):
            self.shapes.append(('text', x, y + i * (size + 5), line, size, color))

    def rect(self, x, y, width, height, color):
        self.shapes.append(('rect', x, y, width, height, color))

    def line(self, x, y, end_x, end_y, color, dashed=False):
        self.shapes.append(('line', x, y, end_x, end_y, color, dashed))

    def svg(self, family):
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{self.height}">',
                 f'<rect width="100%" height="100%" fill="{PAPER}"/>']
        for kind, *args in self.shapes:
            if kind == 'text':
                x, y, label, size, color = args
                parts.append(f'<text x="{x}" y="{y + size}" fill="{color}" font-size="{size}" '
                             f'font-family="{escape(family)}">{escape(label)}</text>')
            elif kind == 'rect':
                x, y, w, h, color = args
                parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>')
            else:
                x, y, end_x, end_y, color, dashed = args
                dash = ' stroke-dasharray="8 5"' if dashed else ''
                parts.append(f'<line x1="{x}" y1="{y}" x2="{end_x}" y2="{end_y}" '
                             f'stroke="{color}" stroke-width="3"{dash}/>')
        return ''.join(parts) + '</svg>'

    def matplotlib(self, path):
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.font_manager import FontProperties
        from matplotlib.patches import Rectangle

        figure = Figure(figsize=(WIDTH / 100, self.height / 100), dpi=100 * SCALE, facecolor=PAPER)
        axes = figure.add_axes([0, 0, 1, 1], xlim=(0, WIDTH), ylim=(self.height, 0))
        axes.set_axis_off()
        font = FontProperties(fname=path)
        for kind, *args in self.shapes:
            if kind == 'text':
                x, y, label, size, color = args
                axes.text(x, y, label, fontsize=size * .72, color=color, va='top',
                          fontproperties=font, parse_math=False)
            elif kind == 'rect':
                x, y, w, h, color = args
                axes.add_patch(Rectangle((x, y), w, h, color=color, linewidth=0))
            else:
                x, y, end_x, end_y, color, dashed = args
                axes.plot([x, end_x], [y, end_y], '--' if dashed else '-', color=color, linewidth=2)
        out = BytesIO()
        FigureCanvasAgg(figure).print_png(out)
        return out.getvalue()

    def pillow(self, path):
        from PIL import Image, ImageDraw, ImageFont

        image = Image.new('RGB', (WIDTH * SCALE, self.height * SCALE), PAPER)
        draw = ImageDraw.Draw(image)

        @lru_cache
        def font(size):
            return ImageFont.truetype(path, size * SCALE) if path else ImageFont.load_default(size * SCALE)

        for kind, *args in self.shapes:
            if kind == 'text':
                x, y, label, size, color = args
                draw.text((x * SCALE, y * SCALE), label, font=font(size), fill=color, anchor='lt')
            elif kind == 'rect':
                x, y, w, h, color = args
                draw.rectangle((x * SCALE, y * SCALE, (x + w) * SCALE, (y + h) * SCALE), fill=color)
            else:
                x, y, end_x, end_y, color, dashed = args
                length = max(1, round(((end_x - x)**2 + (end_y - y)**2)**.5))
                spans = [(0, length)] if not dashed else [(a, min(a + 8, length)) for a in range(0, length, 13)]
                for start, end in spans:
                    coords = [(round((x + (end_x - x) * i / length) * SCALE),
                               round((y + (end_y - y) * i / length) * SCALE)) for i in (start, end)]
                    draw.line(coords, fill=color, width=3 * SCALE)
        out = BytesIO()
        image.save(out, format='PNG')
        return out.getvalue()


def _render(canvas, vega=None):
    path, family = _font([args[3] for args in canvas.shapes if args[0] == 'text'])
    try:
        import vl_convert

        if path:
            _register_font(str(Path(path).parent))
        if vega:
            vega['config'] = {'font': family, 'axis': {'gridColor': GRID,
                              'labelColor': INK, 'labelFontSize': 16, 'title': None},
                              'view': {'stroke': None}}
            vega['title']['font'] = vega['title']['subtitleFont'] = family
            for layer in vega['layer']:
                if layer['mark']['type'] == 'text':
                    layer['mark']['font'] = family
            return vl_convert.vegalite_to_png(vega, scale=SCALE, allowed_base_urls=[])
        return vl_convert.svg_to_png(canvas.svg(family), scale=SCALE)
    except Exception:
        try:
            return canvas.matplotlib(path)
        except Exception:
            return canvas.pillow(path)


def _attempt(layout):
    def render(spec):
        try:
            return _render(*layout(spec))
        except Exception:
            return None
    return render


def _numeric_rows(rows, label):
    labels = set()
    result = []
    for row in rows:
        name = str(row[label]).strip()
        value = float(row['value'])
        if not name or name in labels or not isfinite(value) or value < 0:
            raise ValueError('Invalid or ambiguous data point')
        labels.add(name)
        result.append({**row, label: name, 'value': value,
                       'display': str(row.get('display') or row['value'])})
    if not result or len(result) > 24:
        raise ValueError('Unsupported number of data points')
    return result


def _vega(spec, rows, height, layers):
    return {
        'background': PAPER, 'width': 800, 'height': height, 'padding': 30,
        'title': {'text': _lines(spec['title'], 30, 1),
                  'subtitle': _lines(spec.get('subtitle'), 51, 2) + _lines(spec.get('sources'), 51, 9),
                  'anchor': 'start', 'fontSize': 28, 'subtitleFontSize': 17,
                  'color': BLUE, 'subtitleColor': INK, 'offset': 22},
        'data': {'values': rows}, 'layer': layers,
    }


@_attempt
def render_market_trend_chart(spec):
    """Render points with year, value, and optional is_forecast/display."""
    points = sorted(_numeric_rows(spec['points'], 'year'), key=lambda row: row['year'])
    if any(not re.fullmatch(r'\d{4}', row['year']) for row in points):
        raise ValueError('Expected calendar years')
    years = [p['year'] for p in points]
    ceiling = max(1, max(p['value'] for p in points)) * 1.25
    canvas = _Canvas(spec, 455)
    for y in range(128, 379, 50):
        canvas.rect(55, y, 850, 1, GRID)
    step = 840 / len(points)
    coords = []
    for i, point in enumerate(points):
        x = 55 + step * (i + .5)
        y = 379 - 255 * point['value'] / ceiling
        forecast = point.get('is_forecast') is True
        color = AMBER if forecast else BLUE
        if coords:
            prev_x, prev_y, prev_forecast = coords[-1]
            if forecast or not prev_forecast:
                canvas.line(prev_x, prev_y, x, y, color, dashed=forecast)
        coords.append((x, y, forecast))
        canvas.rect(x - 4, y - 4, 8, 8, color)
        canvas.text(x - 16, 390 + (i % 2) * 20, point['year'], 14)
        canvas.text(x - 18, y - 40 - (i % 2) * 12, point['display'], 15, color, width=11)
    shown_legend = []
    if any(p.get('is_forecast') is not True for p in points):
        shown_legend.append(('来源列示历史值', BLUE))
    if any(p.get('is_forecast') is True for p in points):
        shown_legend.append(('预测值', AMBER))
    for index, (label, color) in enumerate(shown_legend):
        canvas.text(60 + index * 160, 428, label, 15, color)

    encoding = {'x': {'field': 'year', 'type': 'ordinal', 'sort': years, 'axis': {'labelAngle': 0}},
                'y': {'field': 'value', 'type': 'quantitative', 'scale': {'domain': [0, ceiling]}}}
    history = [p for p in points if p.get('is_forecast') is not True]
    forecast = [p for p in points if p.get('is_forecast') is True]
    layers = []
    # Join the forecast to the preceding historical point only when all targets follow it.
    future = ([history[-1]] if history and forecast and history[-1]['year'] < forecast[0]['year'] else []) + forecast
    for series, color, dash in ((history, BLUE, []), (future, AMBER, [8, 5])):
        if len(series) >= 2:
            layers.append({'data': {'values': series}, 'mark': {'type': 'line', 'color': color,
                'strokeDash': dash, 'strokeWidth': 3}, 'encoding': encoding})
    display_points = [{**p, '性质': '预测值' if p.get('is_forecast') else '来源列示历史值',
                       'display': _lines(p['display'], 11, 1)[0]} for p in points]
    color = {'field': '性质', 'type': 'nominal',
             'scale': {'domain': ['来源列示历史值', '预测值'], 'range': [BLUE, AMBER]},
             'legend': {'title': None, 'orient': 'bottom', 'labelFontSize': 15,
                        'values': [label for label, _ in shown_legend]}}
    layers += [
        {'mark': {'type': 'point', 'filled': True, 'size': 80},
         'encoding': {**encoding, 'color': color}},
        {'mark': {'type': 'text', 'dy': -24, 'baseline': 'bottom', 'fontSize': 15, 'color': INK},
         'encoding': {**encoding, 'text': {'field': 'display'}}},
    ]
    return canvas, _vega(spec, display_points, 300, layers)


@_attempt
def render_industry_chain_diagram(spec):
    """Render three stages with source-derived details and examples."""
    stages = spec['stages']
    if len(stages) != 3:
        raise ValueError('Expected three supply-chain stages')
    has_samples = any('samples' in stage for stage in stages)
    detail_lines = max(3, max(len(_lines(s.get('detail'), 14, 8)) for s in stages))
    sample_y = 197 + detail_lines * 22
    sample_labels = ['、'.join(s.get('samples', [])) or '公开资料未核实' for s in stages]
    sample_lines = max(len(_lines(items, 15, 5)) for items in sample_labels)
    card_h = (sample_y - 120 + 24 + sample_lines * 21 + 16 if has_samples
              else max(177, 58 + detail_lines * 22 + 18))
    canvas = _Canvas(spec, max(330, 120 + card_h + 26))
    arrow_y = 120 + card_h // 2
    for i, (stage, samples) in enumerate(zip(stages, sample_labels)):
        x = 32 + 308 * i
        canvas.rect(x, 120, 280, card_h, 'white')
        canvas.rect(x, 120, 280, 5, (BLUE, TEAL, AMBER)[i])
        canvas.text(x + 16, 135, stage['label'], 23, BLUE, width=10)
        if has_samples:
            canvas.text(x + 16, 170, '环节定位', 15, TEAL, width=14)
            canvas.text(x + 16, sample_y, '代表企业/样本', 15, TEAL, width=14)
            canvas.text(x + 16, sample_y + 24, samples, 16, width=15, count=5)
        canvas.text(x + 16, 194 if has_samples else 175, stage.get('detail'), 17, width=14, count=8)
        if i < 2:
            canvas.line(x + 281, arrow_y, x + 303, arrow_y, TEAL)
            canvas.line(x + 296, arrow_y - 6, x + 303, arrow_y, TEAL)
            canvas.line(x + 296, arrow_y + 6, x + 303, arrow_y, TEAL)
    return (canvas,)


@_attempt
def render_timeline_diagram(spec):
    """Render events with an explicit YYYY年MM月 date and a text summary."""
    def month(row):
        match = re.fullmatch(r'(\d{4})\s*年\s*(0?[1-9]|1[0-2])\s*月', row['date'])
        if not match:
            raise ValueError('Expected a calendar month')
        return tuple(map(int, match.groups()))

    events = sorted(spec['events'], key=month)[:10]
    if not events:
        raise ValueError('Missing events')
    wrapped = [_lines(row['event'], 38, 5) for row in events]
    row_heights = [max(64, len(lines) * (18 + 5) + 22) for lines in wrapped]
    ys = []
    cursor = 120
    for row_h in row_heights:
        ys.append(cursor)
        cursor += row_h
    canvas = _Canvas(spec, max(200, cursor + 16))
    canvas.line(176, ys[0] + 11, 176, ys[-1] + 11, TEAL)
    for y, row in zip(ys, events):
        year, m = month(row)
        canvas.text(36, y, f'{year}年{m:02d}月', 19, BLUE, width=12)
        canvas.rect(172, y + 7, 8, 8, AMBER)
        canvas.text(202, y, row['event'], 18, width=38, count=5)
    return (canvas,)


@_attempt
def render_horizontal_bar_chart(spec):
    """Render distinct labels with comparable nonnegative values."""
    bars = _numeric_rows(spec['bars'], 'label')[:12]
    ceiling = max(1, max(b['value'] for b in bars)) * 1.3
    canvas = _Canvas(spec, 140 + 48 * len(bars))
    for i in range(5):
        canvas.rect(260 + i * 132, 113, 1, 48 * len(bars), GRID)
    for i, bar in enumerate(bars):
        y = 118 + i * 48
        width = 650 * bar['value'] / ceiling
        color = AMBER if bar.get('highlight') else TEAL
        bar['label'] = _lines(bar['label'], 12, 1)[0]
        bar['display'] = _lines(bar['display'], 13, 1)[0]
        canvas.text(32, y + 2, bar['label'], 18, width=12)
        canvas.rect(260, y, width, 28, color)
        canvas.text(269 + width, y + 3, bar['display'], 17, width=13)
    encoding = {'x': {'field': 'value', 'type': 'quantitative', 'scale': {'domain': [0, ceiling]}},
                'y': {'field': 'label', 'type': 'nominal', 'sort': None, 'axis': {'labelLimit': 220}}}
    layers = [
        {'mark': {'type': 'bar', 'cornerRadiusEnd': 3, 'color': TEAL},
         'encoding': {**encoding, 'color': {'condition': {'test': 'datum.highlight === true',
                      'value': AMBER}, 'value': TEAL}}},
        {'mark': {'type': 'text', 'align': 'left', 'dx': 7, 'fontSize': 17, 'color': INK},
         'encoding': {**encoding, 'text': {'field': 'display'}}},
    ]
    return canvas, _vega(spec, bars, 42 * len(bars), layers)



@_attempt
def render_market_scale_comparison(spec):
    bars = spec['bars']
    ceiling = max(1, max(b['value'] for b in bars))
    canvas = _Canvas(spec, 122 + len(bars) * 87)
    for i, b in enumerate(bars):
        y = 115 + 87*i
        canvas.text(32, y, b['label'], 16, width=52, count=2)
        width = 620*b['value']/ceiling
        canvas.rect(32, y+46, width, 15, TEAL)
        canvas.text(50+width, y+42, b['display'], 15, width=18)
    return (canvas,)


@_attempt
def render_competition_landscape(spec):
    groups = spec['groups']
    labels = ['、'.join(group['companies']) for group in groups]
    heights = [max(66, len(_lines(label, 30, len(label))) * 23 + 24) for label in labels]
    canvas = _Canvas(spec, 118 + sum(h + 16 for h in heights))
    y = 112
    for group, label, height in zip(groups, labels, heights):
        canvas.rect(32, y, 884, height, 'white')
        canvas.rect(32, y, 5, height, TEAL)
        canvas.text(50, y+17, group['role'], 20, BLUE, width=14, count=2)
        canvas.text(354, y+12, label, 18, width=30, count=len(label))
        y += height + 16
    return (canvas,)
