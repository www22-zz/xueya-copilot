"""Parse the public DzmingLi 2026 Typst source into clean, directly renderable local HTML.

Why this script exists
----------------------
The 2026 exam is only published as Typst source (DzmingLi/408-official-resources).
The raw source contains Typst markup (#statements, #subquestions, #inline-node),
CeTZ drawings (#cetz.canvas / #figure) and markup tables (#table) that cannot be
inserted into the question bank as-is.  This script converts every question into
sanitised, self-contained HTML that the existing .e4-rich renderer can display:

* formulas    -> Unicode / basic HTML (<i>, <sub>, <sup>), never raw Typst math
* statements  -> a readable CSS grid of I/II/III/IV statements
* subquestions-> a structured ordered list (also drives parts scoring points)
* tables      -> real HTML tables with colspan support and a caption
* CeTZ figures-> compiled locally to SVG with the public Typst compiler and embedded
                 as a data URI <img> (the SVG files are also kept under
                 .tmp/real-408/2026-figures/ for inspection)
* raw code    -> <figure class="code-block"><pre><code>...</code></pre></figure>

The parser never invents content: text, options, answers and reference solutions
all come from the official Typst sources.  If the local Typst compiler is not
available the cached SVG figures are reused; if those are missing too, a readable
"figure placeholder + source note" is emitted instead of leaking raw commands.

Default outputs (never writes the database):
  .tmp/real-408/bank-2026-clean.json
  docs/redesign/第二轮整改/R8_证据/2026-clean-report.json
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import textwrap
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRUSTED = '<!--xueya-trusted-html-->'
BT = chr(96)  # backtick, kept as a constant so this file itself stays plain ASCII source
DEFAULT_SOURCE = ROOT / '.tmp/real-408/source/408-official-resources-master/历年真题+参考解答/2026/2026.typ'
DEFAULT_OUT = ROOT / '.tmp/real-408/bank-2026-clean.json'
DEFAULT_REPORT = ROOT / 'docs/redesign/第二轮整改/R8_证据/2026-clean-report.json'
FIG_DIR = ROOT / '.tmp/real-408/2026-figures'
WORK_DIR = ROOT / '.tmp/real-408/_typst_work'
TYPST_PY_HINT = ROOT / '.tmp/real-408/_typst_py'

SUBJECT_NO = {**{i: '数据结构' for i in range(1, 23)},
              **{i: '计算机组成原理' for i in range(23, 33)},
              **{i: '操作系统' for i in range(33, 41)},
              41: '数据结构', 42: '数据结构', 43: '计算机组成原理',
              44: '计算机组成原理', 45: '操作系统', 46: '操作系统',
              47: '计算机网络'}

# ---------------------------------------------------------------------------
# low level Typst scanning helpers
# ---------------------------------------------------------------------------

OPEN_CLOSE = {'[': ']', '(': ')', '{': '}'}
CLOSE_OPEN = {v: k for k, v in OPEN_CLOSE.items()}
_CMD_NAME = re.compile(r'[A-Za-z][A-Za-z0-9_.\-]*')


def _skip_literal(text: str, i: int) -> int | None:
    """If a string / raw / comment literal starts at i, return the index after it."""
    c = text[i]
    if c == '"':
        j = i + 1
        while j < len(text):
            if text[j] == '\\':
                j += 2
                continue
            if text[j] == '"':
                return j + 1
            j += 1
        return None
    if c == BT:
        n = 1
        while i + n < len(text) and text[i + n] == BT:
            n += 1
        fence = BT * n
        j = text.find(fence, i + n)
        return None if j < 0 else j + n
    if text.startswith('//', i):
        j = text.find('\n', i)
        return len(text) if j < 0 else j
    if text.startswith('/*', i):
        j = text.find('*/', i + 2)
        return None if j < 0 else j + 2
    return None


def find_matching(text: str, start: int) -> int:
    """Return the index of the bracket that closes text[start] (skips literals)."""
    stack = [text[start]]
    i = start + 1
    while i < len(text):
        literal_end = _skip_literal(text, i)
        if literal_end is not None:
            i = literal_end
            continue
        c = text[i]
        if c == '\\':
            i += 2
            continue
        if c == '$':
            j = text.find('$', i + 1)
            if j > 0:
                i = j + 1
                continue
            i += 1
            continue
        if c in OPEN_CLOSE:
            stack.append(c)
        elif c in CLOSE_OPEN:
            if not stack or stack[-1] != CLOSE_OPEN[c]:
                raise ValueError('unbalanced %r at %d' % (c, i))
            stack.pop()
            if not stack:
                return i
        i += 1
    raise ValueError('unclosed bracket from %d' % start)


def _depth0_split(text: str, separator: str = ',') -> list[str]:
    """Split by separator at bracket depth 0 (strings, raw, math are opaque)."""
    parts, buf = [], []
    depth = 0
    i = 0
    while i < len(text):
        literal_end = _skip_literal(text, i)
        if literal_end is not None:
            buf.append(text[i:literal_end])
            i = literal_end
            continue
        c = text[i]
        if c == '\\':
            buf.append(text[i:i + 2])
            i += 2
            continue
        if c == '$':
            j = text.find('$', i + 1)
            if j > 0:
                buf.append(text[i:j + 1])
                i = j + 1
                continue
        if c in OPEN_CLOSE:
            depth += 1
        elif c in CLOSE_OPEN:
            depth -= 1
        if c == separator and depth == 0:
            parts.append(''.join(buf))
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    parts.append(''.join(buf))
    return parts


def parse_args(argstr: str | None) -> tuple[dict[str, str], list[str]]:
    """Split a Typst call argument list into (named args, positional args)."""
    named, pos = {}, []
    if argstr is None:
        return named, pos
    for part in _depth0_split(argstr):
        part = part.strip()
        if not part:
            continue
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_\-]*)\s*:\s*(.*)$', part, re.S)
        if m:
            named[m.group(1)] = m.group(2).strip()
        else:
            pos.append(part)
    return named, pos


def parse_call(src: str) -> tuple[str, str | None, str | None] | None:
    """Parse name(args)[content] (no leading '#'); returns (name, args, content)."""
    src = src.strip()
    m = _CMD_NAME.match(src)
    if not m:
        return None
    name = m.group(0)
    i = m.end()
    args = content = None
    if i < len(src) and src[i] == '(':
        end = find_matching(src, i)
        args = src[i + 1:end]
        i = end + 1
    if i < len(src) and src[i] == '[':
        end = find_matching(src, i)
        content = src[i + 1:end]
        i = end + 1
    if src[i:].strip():
        return None
    return name, args, content


def read_command(text: str, i: int) -> tuple[str, str | None, str | None, int] | None:
    """Read #name(args)[content] starting at text[i] == '#'."""
    m = _CMD_NAME.match(text, i + 1)
    if not m:
        return None
    name = m.group(0)
    j = m.end()
    args = content = None
    if j < len(text) and text[j] == '(':
        end = find_matching(text, j)
        args = text[j + 1:end]
        j = end + 1
    if j < len(text) and text[j] == '[':
        end = find_matching(text, j)
        content = text[j + 1:end]
        j = end + 1
    return name, args, content, j


def strip_html(value: str) -> str:
    text = re.sub(r'<br\s*/?>', '\n', value or '')
    text = re.sub(r'<[^>]+>', '', text)
    return re.sub(r'\s+', ' ', html_lib.unescape(text)).strip()


def esc(value: str) -> str:
    return html_lib.escape(value, quote=False)


# ---------------------------------------------------------------------------
# Typst math -> Unicode / basic HTML
# ---------------------------------------------------------------------------

MATH_SYMBOLS = {
    'times': '×', 'cdot': '·', 'dot': '·', 'dots.c': '⋯', 'cdots': '⋯',
    'dots.h': '…', 'ldots': '…', 'oo': '∞', 'infty': '∞', 'emptyset': '∅',
    'nothing': '∅', 'cap': '∩', 'cup': '∪', 'subset': '⊂', 'supset': '⊃',
    'in': '∈', 'in.not': '∉', 'tilde': '~', 'minus': '−', 'plus': '+',
    'sum': '∑', 'product': '∏', 'int': '∫', 'partial': '∂', 'nabla': '∇',
    'arrow.r': '→', 'arrow.l': '←', 'arrow': '→', 'to': '→', 'diff': '∂',
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'theta': 'θ',
    'lambda': 'λ', 'mu': 'μ', 'pi': 'π', 'sigma': 'σ', 'Delta': 'Δ',
    'Omega': 'Ω', 'degree': '°', 'angle': '∠', 'parallel': '∥',
    'perp': '⊥', 'therefore': '∴', 'because': '∵', 'equiv': '≡',
    'approx': '≈', 'lt': '<', 'gt': '>', 'thin': ' ', 'med': ' ',
    'quad': ' ', 'wide': ' ',
}
MATH_FUNCS = {'min', 'max', 'abs', 'floor', 'ceil', 'log', 'ln', 'lg', 'exp',
              'sin', 'cos', 'tan', 'cot', 'gcd', 'lcm', 'mod', 'lim', 'sup',
              'inf', 'det', 'dim', 'ker'}
_REL_OPS = ('>=', '<=', '!=', '=>', '->', '<-', '==', ':=', '<<', '>>')
_MATH_OPS = {
    '>=': '≥', '<=': '≤', '!=': '≠', '=>': '⇒', '->': '→', '<-': '←',
    '==': '=', ':=': ':=', '<<': '≪', '>>': '≫',
}


class _MathRenderer:
    def __init__(self, src: str):
        self.src = src
        self.i = 0
        self.n = len(src)

    def peek(self) -> str:
        return self.src[self.i] if self.i < self.n else ''

    def skip_ws(self) -> None:
        while self.i < self.n and self.src[self.i].isspace():
            self.i += 1

    def operand(self, strip_parens: bool = False) -> str:
        self.skip_ws()
        if self.i >= self.n:
            return ''
        c = self.src[self.i]
        if c == '{':
            end = find_matching(self.src, self.i)
            inner = self.src[self.i + 1:end]
            self.i = end + 1
            return _MathRenderer(inner).render()
        if c == '(':
            end = find_matching(self.src, self.i)
            inner = self.src[self.i + 1:end]
            self.i = end + 1
            rendered = _MathRenderer(inner).render()
            return rendered if strip_parens else '(' + rendered + ')'
        return self.atom()

    def atom(self) -> str:
        c = self.peek()
        if not c:
            return ''
        if c == '"':
            j = self.i + 1
            buf = []
            while j < self.n:
                if self.src[j] == '\\' and j + 1 < self.n:
                    buf.append(self.src[j + 1])
                    j += 2
                    continue
                if self.src[j] == '"':
                    j += 1
                    break
                buf.append(self.src[j])
                j += 1
            self.i = j
            return '<span class="math-rm">' + esc(''.join(buf)) + '</span>'
        if c == '\\':
            nxt = self.src[self.i + 1] if self.i + 1 < self.n else ''
            self.i += 2
            return esc(nxt)
        if c.isdigit():
            m = re.match(r'\d+(?:\.\d+)?', self.src[self.i:])
            self.i += len(m.group(0))
            return m.group(0)
        if c.isalpha() or c == '_':
            m = re.match(r'[A-Za-z][A-Za-z0-9.]*', self.src[self.i:])
            if not m:
                self.i += 1
                return esc(c)
            word = m.group(0)
            self.i += len(word)
            if word in MATH_FUNCS and self.peek() == '(':
                end = find_matching(self.src, self.i)
                inner = _MathRenderer(self.src[self.i + 1:end]).render()
                self.i = end + 1
                if word == 'abs':
                    return '|' + inner + '|'
                if word == 'floor':
                    return '⌊' + inner + '⌋'
                if word == 'ceil':
                    return '⌈' + inner + '⌉'
                return word + '(' + inner + ')'
            if word in MATH_SYMBOLS:
                return MATH_SYMBOLS[word]
            if len(word) == 1:
                return '<i>' + esc(word) + '</i>'
            return esc(word)
        if c == ',':
            self.i += 1
            return ', '
        if c == ';':
            self.i += 1
            return '; '
        if c == ':':
            self.i += 1
            return ': '
        for op in _REL_OPS:
            if self.src.startswith(op, self.i):
                self.i += len(op)
                return ' ' + _MATH_OPS[op] + ' '
        if c in '+-':
            self.i += 1
            return ' − ' if c == '-' else ' + '
        if c == '=':
            self.i += 1
            return ' = '
        if c in '<>':
            self.i += 1
            return ' ' + esc(c) + ' '
        if c == '/':
            self.i += 1
            return '/'
        if c in '()[]{}|':
            self.i += 1
            return esc(c)
        if c == '&':
            self.i += 1
            return ' '
        if c == '~':
            self.i += 1
            return ' '
        self.i += 1
        return esc(c)

    def render(self) -> str:
        out = []
        while self.i < self.n:
            out.append(self.atom())
            while True:
                self.skip_ws()
                if self.peek() not in ('_', '^'):
                    break
                marker = self.peek()
                self.i += 1
                self.skip_ws()
                inner = self.operand(strip_parens=True)
                if marker == '_':
                    out.append('<sub>' + inner + '</sub>')
                else:
                    out.append('<sup>' + inner + '</sup>')
        text = ''.join(out)
        return re.sub(r'[ ]{2,}', ' ', text).strip()


def math_to_html(src: str) -> str:
    """Convert a Typst inline math body ($...$ content) to basic HTML/Unicode."""
    try:
        rendered = _MathRenderer(src).render()
    except Exception:
        rendered = esc(src)
    rendered = re.sub(r'[ ]{2,}', ' ', rendered).strip()
    return '<span class="math-text">' + rendered + '</span>'

# ---------------------------------------------------------------------------
# HTML renderer for the Typst question bodies
# ---------------------------------------------------------------------------

ALIGN_TOKENS = re.compile(r'^(?:center|left|right|top|bottom|horizon)(?:\s*\+\s*(?:center|left|right|top|bottom|horizon))*$')
BLOCK_COMMANDS = {'statements', 'subquestions', 'figure', 'align', 'grid', 'block',
                  'table', 'text', 'choices'}
SKIP_LINE_COMMANDS = {'set', 'show', 'import', 'let', 'mode-state.update',
                      'answer-state.update', 'answer-counter.update', 'answer-key',
                      'answer-question'}
INLINE_TAGS = {'emphasis': 'em', 'emph': 'em', 'strong': 'strong', 'underline': 'u'}

FIG_STYLE_CAPTION = 'margin-top:6px;font-size:12.5px;opacity:.75'
FIG_STYLE_FRAME = 'margin:14px 0;text-align:center'


def _match_single_bracket(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith('['):
        end = find_matching(raw, 0)
        if end == len(raw) - 1:
            return raw[1:end]
    return raw


class Renderer:
    """Renders one Typst question/answer body into a trusted HTML fragment."""

    def __init__(self, number: int, figures: dict, warnings: list, canvas_count: int = 0):
        self.number = number
        self.figures = figures
        self.warnings = warnings
        self.fig_idx = 0
        self.canvas_count = canvas_count
        self.last_subquestions = []

    # -- public entry ----------------------------------------------------
    def render_markup(self, text: str) -> str:
        text = (text or '').replace('\r', '')
        out, buf = [], []
        n = len(text)
        i = 0

        def flush():
            if not buf:
                return
            raw = ''.join(buf)
            buf.clear()
            rendered = self.render_paragraph(raw)
            if rendered:
                out.append(rendered)

        while i < n:
            c = text[i]
            fence_at = self._fence_start(text, i)
            if fence_at is not None:
                flush()
                i = self._raw_block(text, fence_at, out)
                continue
            if c == '#':
                parsed = None
                try:
                    parsed = read_command(text, i)
                except ValueError as error:
                    self.warnings.append('scan:%d:%s' % (self.number, error))
                if parsed is None:
                    buf.append(c)
                    i += 1
                    continue
                name, args, content, end = parsed
                if name in BLOCK_COMMANDS:
                    flush()
                    out.append(self.command(name, args, content))
                    i = end
                    continue
                if name in SKIP_LINE_COMMANDS:
                    j = text.find('\n', i)
                    i = n if j < 0 else j + 1
                    continue
                buf.append(text[i:end])
                i = end
                continue
            buf.append(c)
            i += 1
        flush()
        return '\n'.join(part for part in out if part)

    # -- block helpers ---------------------------------------------------
    @staticmethod
    def _fence_start(text: str, i: int) -> int | None:
        """Return the index of a raw fence marker at the start of a line, else None."""
        if i > 0 and text[i - 1] != '\n':
            return None
        j = i
        while j < len(text) and text[j] in ' \t':
            j += 1
        if text.startswith(BT * 3, j):
            return j
        return None

    def _raw_block(self, text: str, i: int, out: list) -> int:
        """Consume a raw fence starting at i and append a code-block figure."""
        n = len(text)
        head_end = text.find('\n', i)
        if head_end < 0:
            out.append(self._code_block(text[i + 3:].strip(), ''))
            return n
        lang = text[i + 3:head_end].strip()
        content_start = head_end + 1
        close = -1
        line_start = content_start
        probe = content_start
        while probe < n:
            k = text.find(BT * 3, probe)
            if k < 0:
                break
            line_start = text.rfind('\n', 0, k) + 1
            if not text[line_start:k].strip():
                close = k
                break
            probe = k + 3
        if close < 0:
            tail = text[content_start:]
            end = n
        else:
            tail = text[content_start:line_start]
            end = close + 3
            if end < n and text[end] == '\n':
                end += 1
        out.append(self._code_block(textwrap.dedent(tail).rstrip('\n'), lang))
        return end

    @staticmethod
    def _code_block(code: str, lang: str) -> str:
        caption = '<figcaption>' + esc(lang or '代码') + '</figcaption>' if lang else ''
        return ('<figure class="code-block">' + caption +
                '<pre><code>' + esc(code) + '</code></pre></figure>')

    def render_paragraph(self, raw: str) -> str:
        paragraphs = re.split(r'\n[ \t]*\n', raw)
        rendered = []
        for paragraph in paragraphs:
            paragraph = re.sub(r'\n[ \t]*', ' ', paragraph).strip()
            if not paragraph:
                continue
            rendered.append('<p>' + self.render_inline(paragraph) + '</p>')
        return '\n'.join(rendered)

    def render_inline(self, text: str) -> str:
        text = (text or '').replace('\r', '')
        out, buf = [], []
        n = len(text)
        i = 0

        def flush():
            if buf:
                out.append(esc(''.join(buf)))
                buf.clear()

        while i < n:
            c = text[i]
            if c == '\\':
                nxt = text[i + 1] if i + 1 < n else ''
                if nxt == '\\' or nxt == '\n':
                    flush()
                    out.append('<br>')
                    i += 2
                    continue
                if nxt == ' ':
                    flush()
                    out.append('&nbsp;')
                    i += 2
                    continue
                buf.append(nxt)
                i += 2
                continue
            if c == '$':
                j = self._math_end(text, i)
                if j < 0:
                    buf.append(c)
                    i += 1
                    continue
                flush()
                out.append(math_to_html(text[i + 1:j]))
                i = j + 1
                continue
            if c == BT:
                literal_end = _skip_literal(text, i)
                if literal_end is None:
                    buf.append(c)
                    i += 1
                    continue
                run = 1
                while i + run < n and text[i + run] == BT:
                    run += 1
                inner = text[i + run:literal_end - run]
                if inner.startswith(' ') and inner.endswith(' ') and len(inner) > 1:
                    inner = inner[1:-1]
                flush()
                out.append('<code>' + esc(inner) + '</code>')
                i = literal_end
                continue
            if c == '#':
                parsed = None
                try:
                    parsed = read_command(text, i)
                except ValueError as error:
                    self.warnings.append('inline:%d:%s' % (self.number, error))
                if parsed is None:
                    buf.append(c)
                    i += 1
                    continue
                name, args, content, end = parsed
                flush()
                out.append(self.command(name, args, content))
                i = end
                continue
            buf.append(c)
            i += 1
        flush()
        return ''.join(out)

    @staticmethod
    def _math_end(text: str, start: int) -> int:
        j = start + 1
        while j < len(text):
            if text[j] == '\\':
                j += 2
                continue
            if text[j] == '$':
                return j
            j += 1
        return -1

    # -- expression helper ----------------------------------------------
    def expr(self, src: str) -> str:
        src = (src or '').strip()
        if not src:
            return ''
        if src.startswith('['):
            end = find_matching(src, 0)
            return self.render_markup(src[1:end])
        parsed = parse_call(src)
        if parsed is not None:
            name, args, content = parsed
            return self.command(name, args, content)
        return self.render_inline(src)

    def command(self, name: str, args: str | None, content: str | None) -> str:
        if name in INLINE_TAGS:
            inner = content if content is not None else ' '.join(parse_args(args)[1])
            return '<%s>%s</%s>' % (INLINE_TAGS[name], self.render_inline(_match_single_bracket(inner)),
                                    INLINE_TAGS[name])
        if name in SKIP_LINE_COMMANDS or name in ('set', 'show', 'import', 'let'):
            return ''
        if name == 'h':
            return '&nbsp;'
        if name == 'inline-node':
            return self._inline_node(args)
        if name == 'text':
            if content is None:
                _, pos = parse_args(args)
                inner = ' '.join(_match_single_bracket(p) for p in pos)
            else:
                inner = content
            if re.search(r'#(?:table|grid|figure|block|statements|subquestions|align|set)\b', inner) or BT * 3 in inner:
                return self.render_markup(inner)
            return self.render_inline(inner)
        if name == 'statements':
            return self._statements(args)
        if name == 'subquestions':
            return self._subquestions(content)
        if name == 'figure':
            return self._figure(args)
        if name == 'align':
            return self._align(args, content)
        if name == 'grid':
            return self._grid(args)
        if name == 'block':
            return self._block(args, content)
        if name == 'table':
            return self._table(args)
        if name == 'cetz.canvas':
            return self.next_figure()
        if name == 'choices':
            return ''
        # unknown command: keep its textual content, never its syntax
        if content is not None:
            return self.render_inline(content)
        _, pos = parse_args(args)
        if pos:
            return ''.join(self.expr(p) for p in pos)
        self.warnings.append('unknown-command:%d:%s' % (self.number, name))
        return ''

    # -- command implementations -----------------------------------------
    def _inline_node(self, args: str | None) -> str:
        _, pos = parse_args(args)
        cells = [self.render_inline(_match_single_bracket(p)) for p in pos if p.strip()]
        if not cells:
            return ''
        cell_html = []
        for index, cell in enumerate(cells):
            border = 'border-right:1px solid currentColor;' if index < len(cells) - 1 else ''
            cell_html.append('<span style="padding:0 5px;%s">%s</span>' % (border, cell))
        return ('<span class="typst-inline-node" style="display:inline-flex;align-items:stretch;'
                'border:1px solid currentColor;border-radius:4px;vertical-align:middle;'
                'font-size:.92em;line-height:1.5;overflow:hidden">' + ''.join(cell_html) + '</span>')

    def _statements(self, args: str | None) -> str:
        named, pos = parse_args(args)
        raw_columns = (named.get('columns') or '1').strip()
        if re.fullmatch(r'\d+', raw_columns):
            columns = max(1, int(raw_columns))
        elif raw_columns.startswith('('):
            end = find_matching(raw_columns, 0)
            columns = max(1, len([p for p in _depth0_split(raw_columns[1:end]) if p.strip()]))
        else:
            columns = 1
        items = [self.render_inline(_match_single_bracket(p)) for p in pos if p.strip()]
        if not items:
            return ''
        rows = ''.join('<div class="typst-statement">%s</div>' % item for item in items)
        return ('<div class="typst-statements" style="display:grid;grid-template-columns:'
                'repeat(%d,minmax(0,1fr));gap:6px 18px;margin:6px 0 10px">%s</div>' % (columns, rows))

    def split_subquestions(self, content: str | None) -> list[dict]:
        if not content:
            return []
        lines = content.replace('\r', '').split('\n')
        items, current = [], []
        in_fence = False
        for line in lines:
            if line.strip().startswith(BT * 3):
                in_fence = not in_fence
            if not in_fence and re.match(r'^[ \t]*\+[ \t]*', line):
                if current:
                    items.append('\n'.join(current).strip())
                current = [re.sub(r'^[ \t]*\+[ \t]*', '', line)]
            else:
                current.append(line)
        if current:
            items.append('\n'.join(current).strip())
        result = []
        for raw in items:
            if not raw:
                continue
            rendered = self.render_markup(raw)
            plain = strip_html(rendered)
            points = None
            m = re.search(r'[（(]\s*(\d+(?:\.\d+)?)\s*分\s*[）)]', plain)
            if m:
                points = float(m.group(1))
            result.append({'raw': raw, 'html': rendered, 'plain': plain, 'points': points})
        return result

    def _subquestions(self, content: str | None) -> str:
        items = self.split_subquestions(content)
        if not items:
            return ''
        self.last_subquestions = items
        parts = ['<ol class="typst-subquestions" style="list-style:none;padding-left:0;margin:8px 0">']
        for index, item in enumerate(items, 1):
            body = item['html']
            if body.count('<p>') == 1:
                match = re.fullmatch(r'<p>(.*)</p>', body, flags=re.S)
                if match:
                    body = match.group(1)
            parts.append('<li style="position:relative;margin:8px 0 8px 1.7em;line-height:1.8;'
                         'list-style:none"><span style="position:absolute;left:-1.7em">（%d）</span>%s</li>'
                         % (index, body))
        parts.append('</ol>')
        return ''.join(parts)

    def _figure(self, args: str | None) -> str:
        named, pos = parse_args(args)
        inner = ''.join(self.expr(p) for p in pos)
        caption_raw = named.get('caption')
        caption = self.render_inline(_match_single_bracket(caption_raw)) if caption_raw else ''
        if '<img' in inner:
            note = '来源：官方 Typst 源，本地编译 SVG'
        else:
            note = '来源：官方 Typst 源，HTML 重排'
        merged = (caption + '（' + note + '）') if caption else note
        figcaption = '<figcaption style="%s">%s</figcaption>' % (FIG_STYLE_CAPTION, merged)
        if '<figcaption' in inner:
            return re.sub(r'<figcaption[^>]*>.*?</figcaption>', figcaption, inner, count=1, flags=re.S)
        return '<figure class="typst-figure" style="%s">%s%s</figure>' % (FIG_STYLE_FRAME, inner, figcaption)

    def _align(self, args: str | None, content: str | None) -> str:
        _, pos = parse_args(args)
        inner = []
        if content is not None:
            inner.append(self.render_markup(content))
        for part in pos:
            part = part.strip()
            if not part or ALIGN_TOKENS.match(part):
                continue
            inner.append(self.expr(part))
        return ('<div class="typst-center" style="text-align:center;margin:10px 0">%s</div>'
                % ''.join(inner))

    def _grid(self, args: str | None) -> str:
        named, pos = parse_args(args)
        raw_columns = (named.get('columns') or '').strip()
        columns = 'repeat(auto-fit,minmax(240px,1fr))'
        if raw_columns.startswith('('):
            end = find_matching(raw_columns, 0)
            specs = [p.strip() for p in _depth0_split(raw_columns[1:end]) if p.strip()]
            if specs:
                columns = ' '.join('minmax(0,%s)' % spec for spec in specs)
        gutter = (named.get('gutter') or '12px').strip()
        children = ''.join(self.expr(p) for p in pos)
        return ('<div class="typst-grid" style="display:grid;grid-template-columns:%s;gap:%s;'
                'align-items:start;margin:10px 0">%s</div>' % (columns, esc(gutter), children))

    def _block(self, args: str | None, content: str | None) -> str:
        named, pos = parse_args(args)
        if content is not None:
            inner = self.render_markup(content)
        else:
            inner = ''.join(self.expr(p) for p in pos)
        stroke = (named.get('stroke') or '').strip()
        if not inner:
            return ''
        if stroke and stroke not in ('none', '(:)') and not inner.strip().startswith('<figure class="code-block"'):
            dash = 'dashed' if 'dash' in stroke else 'solid'
            return ('<div class="typst-box" style="border:1px %s rgba(148,163,184,.6);border-radius:8px;'
                    'padding:8px 10px;margin:10px 0">%s</div>' % (dash, inner))
        return inner

    def _table(self, argstr: str | None) -> str:
        named, pos = parse_args(argstr)
        raw_columns = (named.get('columns') or '').strip()
        ncols = 0
        if re.fullmatch(r'\d+', raw_columns):
            ncols = int(raw_columns)
        elif raw_columns.startswith('('):
            end = find_matching(raw_columns, 0)
            ncols = len([p for p in _depth0_split(raw_columns[1:end]) if p.strip()])
        cells = []
        for raw in pos:
            raw = raw.strip()
            cell_named = {}
            match = re.match(r'^table\.cell\s*\((.*)\)\s*\[(.*)\]$', raw, flags=re.S)
            if match:
                cell_named, _ = parse_args(match.group(1))
                body = match.group(2)
            elif raw.startswith('['):
                end = find_matching(raw, 0)
                body = raw[1:end]
            else:
                body = raw
            try:
                colspan = max(1, int((cell_named.get('colspan') or '1').strip()))
            except ValueError:
                colspan = 1
            try:
                rowspan = max(1, int((cell_named.get('rowspan') or '1').strip()))
            except ValueError:
                rowspan = 1
            cells.append({'body': self.render_inline(body), 'colspan': colspan, 'rowspan': rowspan})
        if ncols <= 0:
            ncols = max(1, sum(cell['colspan'] for cell in cells))
        rows, current, width = [], [], 0
        for cell in cells:
            if width + cell['colspan'] > ncols and current:
                rows.append(current)
                current, width = [], 0
            current.append(cell)
            width += cell['colspan']
            if width >= ncols:
                rows.append(current)
                current, width = [], 0
        if current:
            while width < ncols:
                current.append({'body': '', 'colspan': 1, 'rowspan': 1})
                width += 1
            rows.append(current)
        if not rows:
            return ''
        row_html = []
        for row in rows:
            cells_html = []
            for cell in row:
                attrs = ''
                if cell['colspan'] > 1:
                    attrs += ' colspan="%d"' % cell['colspan']
                if cell['rowspan'] > 1:
                    attrs += ' rowspan="%d"' % cell['rowspan']
                cells_html.append('<td%s>%s</td>' % (attrs, cell['body']))
            row_html.append('<tr>' + ''.join(cells_html) + '</tr>')
        return ('<div class="typst-table-wrap" style="overflow-x:auto;margin:10px 0">'
                '<table class="typst-table" style="margin:0 auto;border-collapse:collapse">'
                + ''.join(row_html) + '</table></div>')

    # -- figures ---------------------------------------------------------
    def next_figure(self) -> str:
        entries = self.figures.get(self.number) or []
        index = self.fig_idx
        self.fig_idx += 1
        if index < len(entries) and entries[index].get('html'):
            return entries[index]['html']
        return self._figure_placeholder(index)

    def _figure_placeholder(self, index: int) -> str:
        caption = '2026 年第 %d 题图示（第 %d 幅）' % (self.number, index + 1)
        body = ('<div style="border:1px dashed rgba(148,163,184,.6);border-radius:10px;'
                'padding:18px 14px;text-align:center;font-size:13px;line-height:1.8">'
                '【第 %d 题图示】官方题面含 CeTZ 图形，本机未编译为本地图像；'
                '请以官方原卷图形为准。</div>' % self.number)
        return ('<figure class="typst-figure" style="%s">%s'
                '<figcaption style="%s">%s · 来源：官方 Typst 源（未编译）</figcaption></figure>'
                % (FIG_STYLE_FRAME, body, FIG_STYLE_CAPTION, caption))

# ---------------------------------------------------------------------------
# CeTZ figure compilation (public Typst compiler -> local SVG)
# ---------------------------------------------------------------------------

def question_blocks(typst: str) -> list[str]:
    out, i = [], 0
    marker = '#question['
    while True:
        idx = typst.find(marker, i)
        if idx < 0:
            return out
        start = idx + len('#question')
        end = find_matching(typst, start)
        out.append(typst[start + 1:end])
        i = end + 1


def answer_blocks(typst: str) -> list[str]:
    out, i = [], 0
    marker = '#answer-question['
    while True:
        idx = typst.find(marker, i)
        if idx < 0:
            return out
        start = idx + len('#answer-question')
        end = find_matching(typst, start)
        out.append(typst[start + 1:end])
        i = end + 1


def canvas_spans(body: str) -> list[str]:
    spans, pos = [], 0
    pattern = re.compile(r'(?:#)?cetz\.canvas\(')
    while True:
        match = pattern.search(body, pos)
        if not match:
            return spans
        start = match.start()
        paren = match.end() - 1
        end = find_matching(body, paren)
        spans.append(body[start:end + 1])
        pos = end + 1


def prepare_work_assets(source_path: Path) -> None:
    assets_src = source_path.parents[2] / 'assets'
    if not assets_src.exists():
        return
    for name in ('network', 'file-system'):
        src = assets_src / name
        dst = WORK_DIR / 'assets' / name
        if not src.exists() or dst.exists():
            continue
        shutil.copytree(src, dst)


def _load_typst():
    try:
        import typst  # noqa: F401
        return typst
    except ImportError:
        pass
    if TYPST_PY_HINT.exists() and str(TYPST_PY_HINT) not in sys.path:
        sys.path.insert(0, str(TYPST_PY_HINT))
    try:
        import typst  # noqa: F401
        return typst
    except ImportError:
        return None


def _compile_canvas(typst, number: int, index: int, code: str) -> bytes:
    body = code[code.index('cetz.canvas') + len('cetz.canvas'):]
    body = body.replace('../../assets/', 'assets/')
    source = ('#import "@preview/cetz:0.5.2" as cetz\n'
              '#set page(width: auto, height: auto, margin: 3pt)\n'
              '#set text(size: 10.5pt)\n'
              '#cetz.canvas' + body + '\n')
    typ_path = WORK_DIR / ('2026-q%d-%d.typ' % (number, index))
    typ_path.write_text(source, encoding='utf-8')
    result = typst.compile_with_warnings(str(typ_path), root=str(WORK_DIR), format='svg')
    data = result[0] if isinstance(result, tuple) else result
    if not data:
        raise RuntimeError('empty svg')
    text = data.decode('utf-8', errors='replace')
    if '<script' in text.lower():
        raise RuntimeError('svg contains script')
    if re.search(r'(?:xlink:)?href\s*=\s*"(?!#|data:)', text):
        raise RuntimeError('svg references external resource')
    return data


def _svg_size(svg_text: str) -> dict:
    info = {}
    match = re.search(r'viewBox="([^"]+)"', svg_text)
    if match:
        info['viewBox'] = match.group(1)
        parts = match.group(1).split()
        if len(parts) == 4:
            try:
                info['width'] = round(float(parts[2]), 2)
                info['height'] = round(float(parts[3]), 2)
            except ValueError:
                pass
    return info


def compile_figures(blocks: list[str], source_path: Path, refresh: bool = False):
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    prepare_work_assets(source_path)
    typst = _load_typst()
    index_path = FIG_DIR / 'index.json'
    try:
        index = json.loads(index_path.read_text(encoding='utf-8')).get('figures', {})
    except (OSError, ValueError):
        index = {}
    figures, meta, errors = {}, [], []
    for number, body in enumerate(blocks, start=1):
        entries = []
        for idx, code in enumerate(canvas_spans(body), start=1):
            key = '%d-%d' % (number, idx)
            digest = hashlib.sha256(code.encode('utf-8')).hexdigest()[:16]
            svg_path = FIG_DIR / ('2026-q%s.svg' % key)
            cached = index.get(key) or {}
            status = 'cached'
            svg_bytes = None
            if not refresh and cached.get('digest') == digest and svg_path.exists():
                svg_bytes = svg_path.read_bytes()
            elif typst is not None:
                try:
                    svg_bytes = _compile_canvas(typst, number, idx, code)
                    svg_path.write_bytes(svg_bytes)
                    status = 'compiled'
                except Exception as error:  # noqa: BLE001 - report, never crash the bank build
                    errors.append({'question': number, 'index': idx, 'error': str(error)[:300]})
                    status = 'failed'
            if svg_bytes is None and svg_path.exists():
                svg_bytes = svg_path.read_bytes()
                status = 'stale-cache'
            entry = {'question': number, 'index': idx, 'key': key, 'status': status,
                     'digest': digest, 'svg': None, 'bytes': 0, 'html': ''}
            if svg_bytes:
                try:
                    svg_text = svg_bytes.decode('utf-8')
                except UnicodeDecodeError:
                    svg_text = ''
                entry.update(_svg_size(svg_text))
                entry['bytes'] = len(svg_bytes)
                entry['svg'] = str(svg_path.relative_to(ROOT)).replace('\\', '/')
                b64 = base64.b64encode(svg_bytes).decode('ascii')
                caption = '2026 年第 %d 题图示' % number
                entry['html'] = (
                    '<figure class="typst-figure" style="%s">'
                    '<img class="exam-figure" alt="2026 年第 %d 题官方图示" '
                    'src="data:image/svg+xml;base64,%s" '
                    'style="max-width:100%%;height:auto;display:block;margin:0 auto;background:#fff;border-radius:6px">'
                    '<figcaption style="%s">%s · 来源：官方 Typst 源，本地编译 SVG</figcaption></figure>'
                    % (FIG_STYLE_FRAME, number, b64, FIG_STYLE_CAPTION, caption))
                index[key] = {'digest': digest, 'svg': entry['svg'], 'bytes': entry['bytes'],
                              'viewBox': entry.get('viewBox')}
            entries.append(entry)
            meta.append(entry)
        if entries:
            figures[number] = entries
    index_path.write_text(json.dumps({'updatedAt': _now(), 'compiler': _typst_version(typst),
                                      'figures': index}, ensure_ascii=False, indent=1), encoding='utf-8')
    return figures, meta, errors


def _typst_version(typst_module) -> str:
    if typst_module is None:
        return 'unavailable'
    try:
        return str(getattr(typst_module, '__version__', 'unknown'))
    except Exception:  # noqa: BLE001
        return 'unknown'


# ---------------------------------------------------------------------------
# parse questions / answers
# ---------------------------------------------------------------------------

def parse_answer_key(answer_text: str) -> dict[int, str]:
    idx = answer_text.find('#answer-key(')
    if idx < 0:
        return {}
    start = idx + len('#answer-key')
    end = find_matching(answer_text, start)
    block = answer_text[start + 1:end]
    keys = {}
    for match in re.finditer(r'\[(\d+)\s*[．.、]?\s*([A-D])\]', block):
        keys[int(match.group(1))] = match.group(2)
    return keys


def _answer_block_texts(answer_text: str) -> dict[int, str]:
    marker = answer_text.find('二、综合应用题')
    if marker < 0:
        return {}
    blocks = answer_blocks(answer_text[marker:])
    return {41 + i: block for i, block in enumerate(blocks)}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _fix_points(points: list[float | None], total: float) -> list[float]:
    known = [p for p in points if p is not None]
    missing = [i for i, p in enumerate(points) if p is None]
    remaining = total - sum(known)
    if missing:
        share = round(max(0.5, remaining / len(missing)), 1)
        for i in missing:
            points[i] = share
    values = [round(float(p), 1) for p in points]
    diff = round(total - sum(values), 1)
    if values and abs(diff) >= 0.05:
        values[-1] = round(values[-1] + diff, 1)
    return values


def parse(source_path: Path, refresh_figures: bool = False) -> dict:
    source_text = source_path.read_text(encoding='utf-8')
    answer_path = source_path.with_name(source_path.stem + '-答案.typ')
    answer_text = answer_path.read_text(encoding='utf-8') if answer_path.exists() else source_text
    blocks = question_blocks(source_text)
    official_keys = parse_answer_key(answer_text)
    answers_raw = _answer_block_texts(answer_text)
    warnings: list[str] = []
    figures, figure_meta, figure_errors = compile_figures(blocks, source_path, refresh_figures)

    answer_rendered: dict[int, dict] = {}
    for number in sorted(answers_raw):
        renderer = Renderer(number, {}, warnings)
        rendered = renderer.render_markup(answers_raw[number])
        answer_rendered[number] = {'html': rendered, 'items': renderer.last_subquestions}

    records = []
    for number, body in enumerate(blocks, start=1):
        renderer = Renderer(number, figures, warnings)
        choices_at = re.search(r'#choices\s*\(', body)
        options = None
        head = body
        if choices_at:
            parsed = read_command(body, choices_at.start())
            if parsed is None:
                raise SystemExit('question %d: unreadable #choices' % number)
            _, choice_args, _, _ = parsed
            _, pos = parse_args(choice_args)
            options = [TRUSTED + '<p>' + renderer.render_inline(_match_single_bracket(p)) + '</p>'
                       for p in pos]
            head = body[:choices_at.start()]
        prompt = TRUSTED + renderer.render_markup(head)
        sub_items = renderer.last_subquestions
        subject = SUBJECT_NO.get(number, '数据结构')
        explanation = ''
        parts = None
        if number <= 40:
            score = 2.0
            type_ = 'single'
            key = official_keys.get(number)
            if key not in ('A', 'B', 'C', 'D'):
                raise SystemExit('question %d: missing official answer key' % number)
            if not options or len(options) != 4:
                raise SystemExit('question %d: expected 4 choices, got %r' % (number, len(options or [])))
            answer = 'ABCD'.index(key)
            explanation = TRUSTED + '<p>官方参考答案：%s（2026 年官方答案）。</p>' % key
        else:
            type_ = 'short'
            answer = None
            score = 10.0
            match = re.search(r'本题\s*(\d+)\s*分', head)
            if match:
                score = float(match.group(1))
            if not sub_items:
                raise SystemExit('question %d: no #subquestions found' % number)
            answer_entry = answer_rendered.get(number) or {'html': '', 'items': []}
            explanation = TRUSTED + '<p><strong>官方参考解答（2026）</strong></p>' + answer_entry['html']
            answer_plain = [item['plain'] for item in answer_entry['items']]
            points = _fix_points([item['points'] for item in sub_items], score)
            parts = []
            for index, item in enumerate(sub_items):
                parts.append({'id': 'p%d' % (index + 1), 'label': '[%d]' % (index + 1),
                              'points': points[index],
                              'reference': answer_plain[index] if index < len(answer_plain) else '',
                              'rubric': ['按官方参考解答要点给分']})
        records.append({
            'id': 'past-2026-%02d' % number, 'type': type_, 'subject': subject, 'topic': subject,
            'difficulty': '中等', 'prompt': prompt,
            'options': options if type_ == 'single' else None,
            'parts': parts,
            'answer': answer, 'explanation': explanation,
            'score': score, 'sourceType': 'past_exam', 'licenseStatus': 'local_reference',
            'scene': 'exam408', 'visibility': 'public_fixed',
            'sourceRef': {'kind': 'past_exam', 'year': 2026, 'number': number, 'subject': subject,
                          'source': 'DzmingLi/408-official-resources 2026 Typst',
                          'officialCrossCheck': '2026-答案.typ',
                          'answerBasis': 'official answer key + reference solution',
                          'verified': True, 'localOnly': True},
            'version': 1, 'questionVersion': 1,
        })
    return {'records': records, 'figureMeta': figure_meta, 'figureErrors': figure_errors,
            'warnings': warnings, 'officialKeys': official_keys,
            'answerRendered': answer_rendered, 'sourceText': source_text,
            'answerText': answer_text, 'blocks': blocks}

# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

LEAK_PATTERNS = [
    ('typst-command', re.compile(r'#[A-Za-z][A-Za-z0-9_.\-]*')),
    ('dollar-math', re.compile(r'\$')),
    ('backtick', re.compile(re.escape(BT))),
    ('cetz', re.compile(r'cetz')),
    ('typst-math-word', re.compile(r'\b(?:times|emptyset|dots\.c|dots\.h|thin|tilde|oo)\b')),
    ('typst-escape', re.compile(r'\\[\[\]_/]')),
    ('table-cell', re.compile(r'table\.cell')),
    ('typst-command-word', re.compile(r'\b(?:statements|subquestions|inline-node|answer-question)\b')),
]


def scan_leaks(value: str) -> list[dict]:
    """Find raw Typst syntax in a rendered HTML fragment (code blocks excluded)."""
    text = re.sub(r'<pre>.*?</pre>', '', value or '', flags=re.S)
    text = re.sub(r'<code>.*?</code>', '', text, flags=re.S)
    text = strip_html(text)
    hits = []
    for label, pattern in LEAK_PATTERNS:
        for match in pattern.finditer(text):
            hits.append({'pattern': label, 'text': match.group(0),
                         'context': text[max(0, match.start() - 15):match.end() + 15]})
    return hits


def _content_runs(text: str) -> list[str]:
    return [run for run in re.findall(r'[\u4e00-\u9fff]{4,}', text)]


def _strip_canvas_and_code(body: str) -> str:
    value = body
    for span in canvas_spans(value):
        value = value.replace(span, ' ')
    fence = re.escape(BT * 3)
    value = re.sub(fence + r'.*?' + fence, ' ', value, flags=re.S)
    return value


def _plain_of(record: dict, field: str) -> str:
    if field == 'options':
        return ' '.join(strip_html(option) for option in (record.get('options') or []))
    return strip_html(record.get(field) or '')


def validate(result: dict) -> tuple[list[dict], list[dict], list[dict]]:
    records = result['records']
    blocks = result['blocks']
    keys = result['officialKeys']
    answer_text = result['answerText']
    figure_meta = result['figureMeta']
    checks, problems, per_question = [], [], []

    def add(check_id: str, label: str, ok: bool, detail):
        checks.append({'id': check_id, 'check': label, 'ok': bool(ok), 'detail': detail})
        if not ok:
            problems.append({'id': check_id, 'detail': detail})

    singles = [q for q in records if q['type'] == 'single']
    shorts = [q for q in records if q['type'] == 'short']
    add('count-47', '恰好 47 道题', len(records) == 47, len(records))
    add('single-40', '40 道单项选择题', len(singles) == 40, len(singles))
    add('short-7', '7 道综合应用题', len(shorts) == 7, len(shorts))
    total_score = round(sum(q['score'] for q in records), 1)
    single_score = round(sum(q['score'] for q in singles), 1)
    short_score = round(sum(q['score'] for q in shorts), 1)
    add('score-150', '总分 150（单选 80 + 综合 70）',
        abs(total_score - 150.0) < 1e-6 and abs(single_score - 80.0) < 1e-6 and abs(short_score - 70.0) < 1e-6,
        {'total': total_score, 'single': single_score, 'short': short_score})

    # official answer key match
    bad_keys = []
    for record in singles:
        number = record['sourceRef']['number']
        expected = keys.get(number)
        if expected not in ('A', 'B', 'C', 'D') or record['answer'] != 'ABCD'.index(expected):
            bad_keys.append({'number': number, 'record': record['answer'], 'official': expected})
    add('answer-key-match', '40 道单选答案与官方答案表一致', not bad_keys, bad_keys[:10])
    add('answer-key-count', '官方答案表包含 40 个答案', len(keys) == 40, len(keys))

    # options
    option_problems = []
    for record in singles:
        options = record.get('options') or []
        plain = [strip_html(option) for option in options]
        if len(options) != 4 or any(not text for text in plain) or len(set(plain)) != 4:
            option_problems.append({'id': record['id'], 'count': len(options), 'plain': plain})
    add('options-4', '每题 4 个非空且互不相同的选项', not option_problems, option_problems[:5])

    # subjective parts
    part_problems = []
    for record in shorts:
        parts = record.get('parts') or []
        points = round(sum(float(part.get('points') or 0) for part in parts), 1)
        if not parts or abs(points - float(record['score'])) > 1e-6:
            part_problems.append({'id': record['id'], 'parts': len(parts), 'points': points,
                                  'score': record['score']})
        if any(not part.get('reference') for part in parts):
            part_problems.append({'id': record['id'], 'reason': 'empty-reference'})
    add('short-parts', '综合题评分点齐全且总分吻合，每问附带官方参考要点',
        not part_problems, part_problems[:5])

    # explanations
    explanation_problems = []
    for record in records:
        explanation = record.get('explanation') or ''
        if not explanation.startswith(TRUSTED):
            explanation_problems.append({'id': record['id'], 'reason': 'missing-trusted-marker'})
            continue
        plain = strip_html(explanation)
        if len(plain) < 20:
            explanation_problems.append({'id': record['id'], 'reason': 'too-short'})
        if record['type'] == 'single' and '官方参考答案' not in plain:
            explanation_problems.append({'id': record['id'], 'reason': 'missing-answer'})
        if record['type'] == 'short' and '官方参考解答' not in plain:
            explanation_problems.append({'id': record['id'], 'reason': 'missing-reference-heading'})
    add('explanations', '每题都有解析，单选给出官方答案，综合题给出官方参考解答',
        not explanation_problems, explanation_problems[:5])

    # trusted markers
    marker_problems = []
    for record in records:
        if not (record.get('prompt') or '').startswith(TRUSTED):
            marker_problems.append({'id': record['id'], 'field': 'prompt'})
        for index, option in enumerate(record.get('options') or []):
            if not option.startswith(TRUSTED):
                marker_problems.append({'id': record['id'], 'field': 'option-%d' % index})
    add('trusted-markers', '可信 HTML 标记覆盖题面/选项', not marker_problems, marker_problems[:5])

    # leaks
    leaks = []
    for record in records:
        for field in ('prompt', 'options', 'explanation'):
            value = record.get(field) if field != 'options' else ' '.join(record.get('options') or [])
            for hit in scan_leaks(value):
                leaks.append({'id': record['id'], 'field': field, **hit})
    add('no-typst-leak', '题面/选项/解析不残留 Typst 命令、数学定界符或反引号',
        not leaks, {'count': len(leaks), 'samples': leaks[:12]})

    # html safety
    unsafe = []
    for record in records:
        blob = (record.get('prompt') or '') + (record.get('explanation') or '') + ''.join(record.get('options') or [])
        lower = blob.lower()
        for pattern in ('<script', 'javascript:', ' onerror=', ' onload=', ' onclick='):
            if pattern in lower:
                unsafe.append({'id': record['id'], 'pattern': pattern})
        for source in re.findall(r'src="([^"]+)"', blob):
            if not source.startswith('data:image/'):
                unsafe.append({'id': record['id'], 'src': source[:60]})
    add('html-safe', '不包含脚本/事件属性或外链资源', not unsafe, unsafe[:5])

    # figures
    figure_numbers = [36, 37, 44, 46, 47]
    figure_problems = []
    for record in records:
        number = record['sourceRef']['number']
        if number not in figure_numbers:
            continue
        count = record['prompt'].count('data:image/svg+xml;base64,')
        expected = len(canvas_spans(blocks[number - 1]))
        if count != expected:
            figure_problems.append({'id': record['id'], 'images': count, 'expected': expected})
        if '来源：官方 Typst 源' not in record['prompt']:
            figure_problems.append({'id': record['id'], 'reason': 'missing-source-note'})
    compiled = [item for item in figure_meta if item.get('svg')]
    failed = [item for item in figure_meta if not item.get('svg')]
    add('figures-compiled', 'CeTZ 图示编译为本地 SVG 并以 data URI 内嵌（含来源说明）',
        not figure_problems and not failed and len(compiled) == len(figure_meta),
        {'compiled': len(compiled), 'failed': failed, 'problems': figure_problems[:5],
         'files': [item['svg'] for item in compiled]})

    # dynamic structural counts against the Typst source
    structural = []
    for record in records:
        number = record['sourceRef']['number']
        body = blocks[number - 1]
        prompt = record['prompt']
        expected = {
            'table': len(re.findall(r'(?<![A-Za-z0-9_.])table\s*\(', body)),
            'statements': len(re.findall(r'#statements\s*\(', body)),
            'subquestions': len(re.findall(r'#subquestions\s*[\(\[]', body)),
            'canvas': len(canvas_spans(body)),
        }
        found = {
            'table': len(re.findall(r'<table\b', prompt)),
            'statements': prompt.count('class="typst-statements"'),
            'subquestions': prompt.count('class="typst-subquestions"'),
            'canvas': prompt.count('data:image/svg+xml;base64,'),
        }
        for kind, wanted in expected.items():
            if found[kind] != wanted:
                structural.append({'id': record['id'], 'kind': kind,
                                   'rendered': found[kind], 'source': wanted})
        if expected['subquestions']:
            item_count = len(re.findall(r'(?m)^[ \t]*\+[ \t]+', body))
            if len(record.get('parts') or []) != item_count:
                structural.append({'id': record['id'], 'kind': 'parts-count',
                                   'rendered': len(record.get('parts') or []), 'source': item_count})
    add('structure-counts', '表格/陈述/小问/图示数量与 Typst 源一一对应', not structural, structural[:8])

    # captions from source must be visible
    caption_problems = []
    for record in records:
        number = record['sourceRef']['number']
        body = blocks[number - 1]
        for caption in re.findall(r'caption:\s*\[([^\]]*)\]', body):
            plain_caption = strip_html(re.sub(r'#\w+', '', caption))
            if plain_caption and plain_caption not in strip_html(record['prompt']):
                caption_problems.append({'id': record['id'], 'caption': plain_caption})
    add('figure-captions', '图/表标题在题面中可见', not caption_problems, caption_problems[:5])

    # content completeness: every Chinese run of the source must survive rendering
    completeness = []
    for record in records:
        number = record['sourceRef']['number']
        body = _strip_canvas_and_code(blocks[number - 1])
        if record['type'] == 'single':
            choices_at = re.search(r'#choices\s*\(', body)
            if choices_at:
                body = body[:choices_at.start()]
        rendered_plain = _plain_of(record, 'prompt') + ' ' + _plain_of(record, 'options')
        runs = _content_runs(body)
        missing = [run for run in runs if run not in rendered_plain]
        ratio = round(1 - len(missing) / len(runs), 4) if runs else 1.0
        completeness.append({'id': record['id'], 'runs': len(runs), 'missing': missing[:6], 'ratio': ratio})
    worst = sorted(completeness, key=lambda item: item['ratio'])[:5]
    add('content-complete', '题面中文内容完整保留（覆盖率 >= 99%）',
        all(item['ratio'] >= 0.99 for item in completeness), worst)

    # answer content completeness
    answer_checks = []
    answer_rendered = result['answerRendered']
    for record in shorts:
        number = record['sourceRef']['number']
        entry = answer_rendered.get(number) or {}
        rendered_plain = strip_html(record.get('explanation') or '')
        runs = _content_runs(_strip_canvas_and_code(result['answersRaw'].get(number, '')))
        missing = [run for run in runs if run not in rendered_plain]
        ratio = round(1 - len(missing) / len(runs), 4) if runs else 1.0
        answer_checks.append({'id': record['id'], 'runs': len(runs), 'missing': missing[:5], 'ratio': ratio})
    add('answer-complete', '综合题官方参考解答完整保留（覆盖率 >= 99%）',
        all(item['ratio'] >= 0.99 for item in answer_checks),
        sorted(answer_checks, key=lambda item: item['ratio'])[:5])

    for record in records:
        number = record['sourceRef']['number']
        leaks = scan_leaks((record.get('prompt') or '') + ''.join(record.get('options') or []) +
                           (record.get('explanation') or ''))
        prompt = record.get('prompt') or ''
        per_question.append({
            'id': record['id'], 'number': number, 'type': record['type'],
            'subject': record['subject'], 'score': record['score'],
            'answer': record['answer'], 'parts': len(record.get('parts') or []),
            'promptChars': len(prompt),
            'options': len(record.get('options') or []),
            'tables': len(re.findall(r'<table\b', prompt)),
            'statements': prompt.count('class="typst-statements"'),
            'subquestions': prompt.count('class="typst-subquestions"'),
            'figures': prompt.count('data:image/svg+xml;base64,'),
            'codeBlocks': prompt.count('class="code-block"'),
            'leaks': len(leaks),
            'warnings': sorted({hit['pattern'] for hit in leaks}),
        })
    return checks, problems, per_question

# ---------------------------------------------------------------------------
# real-browser verification (headless Chrome/Edge, read-only preview pages)
# ---------------------------------------------------------------------------

PREVIEW_CSS = """
body{margin:0;padding:24px 28px;background:#0f1523;color:#e7eaf3;font-family:system-ui,'Segoe UI','Microsoft YaHei',sans-serif;line-height:1.7}
h1{font-size:20px;border-bottom:1px solid #333c50;padding-bottom:8px;margin:0 0 16px}
section.q{border:1px solid #2a3346;border-radius:12px;padding:14px 18px;margin:0 0 16px;background:#1b2231}
section.q h3{font-size:14px;color:#9fb3ff;margin:0 0 10px}
.e4-rich p{margin:0 0 8px;line-height:1.8}
.e4-rich ul,.e4-rich ol{padding-left:22px;margin:6px 0}
.e4-rich li{line-height:1.8}
.e4-rich code{font-family:Consolas,'Cascadia Mono',monospace;background:rgba(127,127,160,.18);border-radius:4px;padding:1px 5px;font-size:.92em}
.e4-rich pre{max-width:100%;overflow:auto;white-space:pre-wrap;margin:0;padding:10px 12px;font-size:12.5px;line-height:1.6}
.e4-rich .code-block{border:1px solid #2a3346;border-radius:8px;overflow:hidden;background:#101624;margin:10px 0}
.e4-rich .code-block figcaption{font-size:11px;color:#8d9bb5;padding:5px 10px;border-bottom:1px solid #2a3346}
.e4-rich table{border-collapse:collapse;margin:10px auto;max-width:100%}
.e4-rich td,.e4-rich th{border:1px solid rgba(148,163,184,.35);padding:5px 9px;font-size:13px}
.e4-rich img,.e4-rich svg{max-width:100%;height:auto;display:block;margin:10px auto;border-radius:6px}
.e4-rich figure{margin:12px 0}
.e4-rich .typst-statement{line-height:1.8}
.math-text i{font-style:italic}
.math-text sub,.math-text sup{font-size:.72em}
.opts{list-style:none;padding:0;margin:8px 0;display:flex;flex-direction:column;gap:6px}
.opts li{border:1px solid #2a3346;border-radius:8px;padding:6px 10px;background:#151c2b}
.opts li p{margin:0}
.expl{border-top:1px dashed #3a465c;margin-top:12px;padding-top:10px}
.paper{background:#f7f3ea;color:#23262e}
.paper h1{border-color:#d5d0c6}
.paper section.q{background:#fffdf8;border-color:#d5d0c6}
.paper section.q h3{color:#4f3fd6}
.paper .e4-rich code{background:#eef0f4;color:#1f2937}
.paper .e4-rich .code-block{background:#fffdf8;border-color:#d5d0c6}
.paper .e4-rich pre{background:#fffdf8;color:#23262e}
.paper .e4-rich td,.paper .e4-rich th{border-color:#cfc9be}
.paper .opts li{background:#fbfaf6;border-color:#d3cec4}
.paper .expl{border-color:#cfc9be}
"""


def _preview_html(records: list[dict], mode: str) -> str:
    body_class = 'paper' if mode == 'paper' else 'dark'
    title = '2026 真题本地预览 · ' + ('浅色' if mode == 'paper' else '深色')
    chunks = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width, initial-scale=1">'
              '<title>' + esc(title) + '</title><style>' + PREVIEW_CSS + '</style></head>'
              '<body class="' + body_class + '"><h1>' + esc(title) + ' · '
              + str(len(records)) + ' 题</h1>']
    for record in records:
        number = record['sourceRef']['number']
        prompt = (record.get('prompt') or '').replace(TRUSTED, '', 1)
        options = ''
        if record.get('options'):
            items = ''.join('<li>' + option.replace(TRUSTED, '', 1) + '</li>'
                            for option in record['options'])
            options = '<ul class="opts">' + items + '</ul>'
        explanation = ''
        if mode in ('answers', 'paper'):
            explanation = ('<div class="expl e4-rich">'
                           + (record.get('explanation') or '').replace(TRUSTED, '', 1) + '</div>')
        meta = '第 %d 题 · %s · %s · %s 分' % (number, record['subject'],
                                              '单选' if record['type'] == 'single' else '综合',
                                              record['score'])
        chunks.append('<section class="q"><h3>' + esc(meta) + '</h3>'
                      '<div class="e4-rich">' + prompt + '</div>' + options + explanation + '</section>')
    chunks.append('</body></html>')
    return ''.join(chunks)


def _find_chrome() -> str | None:
    candidates = [os.environ.get('CHROME_PATH'),
                  r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                  r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
                  r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                  r'C:\Program Files\Microsoft\Edge\Application\msedge.exe']
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    for name in ('chrome', 'chrome.exe', 'msedge', 'msedge.exe'):
        found = shutil.which(name)
        if found:
            return found
    return None


def _chrome_run(exe: str, args: list[str], timeout: int = 240):
    command = [exe, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
               '--disable-extensions', '--hide-scrollbars', '--virtual-time-budget=8000'] + args
    return subprocess.run(command, capture_output=True, timeout=timeout, cwd=str(ROOT))


def _png_size(path: Path) -> dict:
    try:
        data = path.read_bytes()[:33]
    except OSError:
        return {}
    if len(data) < 24 or data[:8] != b'\x89PNG\r\n\x1a\n':
        return {}
    width = int.from_bytes(data[16:20], 'big')
    height = int.from_bytes(data[20:24], 'big')
    return {'width': width, 'height': height}


def _dom_text(dom: str) -> str:
    value = re.sub(r'<pre.*?</pre>', ' ', dom, flags=re.S)
    value = re.sub(r'<script.*?</script>', ' ', value, flags=re.S)
    value = re.sub(r'<style.*?</style>', ' ', value, flags=re.S)
    return strip_html(value)


def scan_leaks_text(text: str) -> list[dict]:
    hits = []
    for label, pattern in LEAK_PATTERNS:
        for match in pattern.finditer(text or ''):
            hits.append({'pattern': label, 'text': match.group(0),
                         'context': text[max(0, match.start() - 20):match.end() + 20]})
    return hits


def run_browser_check(records: list[dict]) -> dict:
    outdir = ROOT / '.tmp/real-408/2026-browser-check'
    outdir.mkdir(parents=True, exist_ok=True)
    exe = _find_chrome()
    if not exe:
        return {'ok': False, 'skipped': True, 'reason': '未找到本机 Chrome/Edge，跳过真实浏览器验证'}
    pages = [
        {'name': 'single-dark', 'mode': 'answers', 'records': records[:40],
         'window': (1400, 13000), 'questionRange': '1-40'},
        {'name': 'subjective-dark', 'mode': 'answers', 'records': records[40:],
         'window': (1400, 9000), 'questionRange': '41-47'},
        {'name': 'subjective-paper', 'mode': 'paper', 'records': records[40:],
         'window': (1400, 9000), 'questionRange': '41-47'},
    ]
    result = {'ok': True, 'chrome': exe, 'runAt': _now(), 'pages': [], 'checks': []}
    for page in pages:
        html_text = _preview_html(page['records'], page['mode'])
        html_path = outdir / ('preview-%s.html' % page['name'])
        html_path.write_text(html_text, encoding='utf-8')
        url = 'file:///' + str(html_path).replace('\\', '/')
        entry = {'page': page['name'], 'mode': page['mode'], 'questionRange': page['questionRange'],
                 'html': _rel(html_path), 'url': url, 'ok': True}
        try:
            dom_proc = _chrome_run(exe, ['--dump-dom', url], timeout=180)
            dom = dom_proc.stdout.decode('utf-8', 'replace')
            dom_path = outdir / ('dom-%s.html' % page['name'])
            dom_path.write_text(dom, encoding='utf-8')
            text = _dom_text(dom)
            leaks = scan_leaks_text(text)
            counts = {
                'questions': len(page['records']),
                'images': len(re.findall(r'<img\b', dom)),
                'svgDataImages': len(re.findall(r'src="data:image/svg\+xml;base64,', dom)),
                'tables': len(re.findall(r'<table\b', dom)),
                'codeBlocks': len(re.findall(r'class="code-block"', dom)),
                'statements': len(re.findall(r'class="typst-statements"', dom)),
                'subquestionLists': len(re.findall(r'class="typst-subquestions"', dom)),
                'visibleTextChars': len(text),
            }
            entry.update({'dom': _rel(dom_path), 'counts': counts, 'leaks': leaks[:10],
                          'leakCount': len(leaks)})
            if leaks:
                entry['ok'] = False
                result['ok'] = False
            result['checks'].append({'id': 'dom-' + page['name'], 'ok': not leaks,
                                     'detail': {'counts': counts, 'leakSamples': leaks[:5]}})
        except Exception as error:  # noqa: BLE001
            entry['ok'] = False
            entry['error'] = str(error)[:300]
            result['ok'] = False
            result['checks'].append({'id': 'dom-' + page['name'], 'ok': False, 'detail': str(error)[:300]})
        try:
            shot = outdir / ('shot-%s.png' % page['name'])
            width, height = page['window']
            _chrome_run(exe, ['--screenshot=' + str(shot), '--window-size=%d,%d' % (width, height), url])
            size = _png_size(shot)
            entry['screenshot'] = {'path': _rel(shot), 'bytes': shot.stat().st_size if shot.exists() else 0, **size}
            ok = bool(size) and size.get('width') == width
            entry['ok'] = entry['ok'] and ok
            if not ok:
                result['ok'] = False
            result['checks'].append({'id': 'screenshot-' + page['name'], 'ok': ok,
                                     'detail': entry['screenshot']})
        except Exception as error:  # noqa: BLE001
            entry['screenshot'] = {'error': str(error)[:200]}
            entry['ok'] = False
            result['ok'] = False
            result['checks'].append({'id': 'screenshot-' + page['name'], 'ok': False,
                                     'detail': str(error)[:300]})
        result['pages'].append(entry)
    return result


# ---------------------------------------------------------------------------
# report + main
# ---------------------------------------------------------------------------

def _rel(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT)).replace('\\', '/')
    except ValueError:
        return str(path)


def _sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ''


def build_report(result: dict, checks: list[dict], problems: list[dict],
                 per_question: list[dict], browser: dict | None,
                 out_path: Path, report_path: Path) -> dict:
    records = result['records']
    figures = []
    for item in result['figureMeta']:
        figures.append({key: item.get(key) for key in
                        ('question', 'index', 'status', 'svg', 'bytes', 'viewBox', 'width', 'height')})
    source_path = Path(result['sourcePath'])
    answer_path = Path(result['answerPath'])
    output_bytes = out_path.stat().st_size if out_path.exists() else 0
    return {
        'task': 'task-40 · 2026 真题题面清洗与图形/公式结构化',
        'generatedAt': _now(),
        'branch': 'feat/real-exam-408',
        'parser': {'script': 'scripts/parse_2026_typst.py', 'version': '2.0-clean',
                   'python': sys.version.split()[0],
                   'typstCompiler': result.get('typstVersion')},
        'source': {
            'exam': _rel(source_path), 'answer': _rel(answer_path),
            'repo': 'https://github.com/DzmingLi/408-official-resources',
            'sha256': {'exam': _sha256(source_path), 'answer': _sha256(answer_path)},
            'license': 'local_reference（公开来源，仅本地题库使用，不提交原始资源）',
        },
        'output': {
            'bank': _rel(out_path), 'report': _rel(report_path),
            'records': len(records),
            'single': sum(1 for q in records if q['type'] == 'single'),
            'short': sum(1 for q in records if q['type'] == 'short'),
            'totalScore': round(sum(q['score'] for q in records), 1),
            'bankBytes': output_bytes,
        },
        'ok': not problems,
        'checks': checks,
        'problems': problems,
        'figures': figures,
        'questions': per_question,
        'browserCheck': browser,
        'warnings': result.get('warnings', [])[:60],
        'method': {
            'formulas': 'Typst math -> Unicode 字符 + <i>/<sub>/<sup> 基础 HTML（不使用 KaTeX/MathJax 依赖）',
            'statements': '#statements -> CSS grid 段落块',
            'subquestions': '#subquestions -> <ol> 结构化小问，并据此生成 parts 评分点',
            'tables': '#table/table.cell -> 原生 HTML table（保留 colspan 与标题）',
            'figures': 'CeTZ 画布由公开 Typst 编译器本地编译为 SVG，内嵌为 data URI <img>；SVG 文件留在 .tmp/real-408/2026-figures/',
            'code': 'Typst raw 代码块 -> <figure class="code-block"><pre><code>',
            'integrity': '文本/选项/答案全部来自官方 Typst 源；未编造内容，未调用付费资源',
        },
        'limitations': [
            '单项选择题的解析仅为官方答案（官方源未提供逐题解析），综合题解析为官方参考解答全文。',
            'SVG 图示由本地 Typst 0.15.2 + CeTZ 0.5.2 从官方 Typst 源码编译，字体回退可能与原 PDF 略有差异，但图形内容一致。',
            '题面中文化覆盖率、结构数量、答案一致性由自动校验给出；浏览器渲染以本机 Chrome headless 截图为证据。',
        ],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Clean the 2026 Typst exam source into renderable HTML.')
    parser.add_argument('--source', default=str(DEFAULT_SOURCE))
    parser.add_argument('--answer', default=None, help='answer typst (default: <source stem>-答案.typ)')
    parser.add_argument('--out', default=str(DEFAULT_OUT))
    parser.add_argument('--report', default=str(DEFAULT_REPORT))
    parser.add_argument('--refresh-figures', action='store_true')
    parser.add_argument('--skip-browser', action='store_true')
    options = parser.parse_args(argv)
    source_path = Path(options.source)
    if options.answer:
        answer_path = Path(options.answer)
    else:
        answer_path = source_path.with_name(source_path.stem + '-答案.typ')
    result = parse(source_path, options.refresh_figures)
    result['sourcePath'] = str(source_path)
    result['answerPath'] = str(answer_path)
    result['answersRaw'] = _answer_block_texts(answer_path.read_text(encoding='utf-8'))
    result['typstVersion'] = _typst_version(_load_typst())
    checks, problems, per_question = validate(result)
    browser = None
    if not options.skip_browser:
        try:
            browser = run_browser_check(result['records'])
            if browser and not browser.get('skipped'):
                checks.append({'id': 'browser-check', 'check': '真实浏览器（headless Chrome/Edge）渲染验证',
                               'ok': bool(browser.get('ok')), 'detail': {
                                   'chrome': browser.get('chrome'),
                                   'pages': [page.get('page') for page in browser.get('pages', [])]}})
                if not browser.get('ok'):
                    problems.append({'id': 'browser-check', 'detail': '浏览器渲染校验未通过'})
        except Exception as error:  # noqa: BLE001
            browser = {'ok': False, 'error': str(error)[:300]}
            checks.append({'id': 'browser-check', 'check': '真实浏览器渲染验证', 'ok': False,
                           'detail': str(error)[:300]})
            problems.append({'id': 'browser-check', 'detail': str(error)[:300]})
    out_path = Path(options.out)
    report_path = Path(options.report)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {'source': 'DzmingLi/408-official-resources 2026 Typst（官方题面清洗）',
               'generatedAt': _now(), 'generator': 'scripts/parse_2026_typst.py',
               'questions': result['records'], 'missing': []}
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    report = build_report(result, checks, problems, per_question, browser, out_path, report_path)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    summary = {
        'ok': not problems,
        'records': len(result['records']),
        'single': sum(1 for q in result['records'] if q['type'] == 'single'),
        'short': sum(1 for q in result['records'] if q['type'] == 'short'),
        'totalScore': round(sum(q['score'] for q in result['records']), 1),
        'figures': len(result['figureMeta']),
        'figureFailures': len(result['figureErrors']),
        'checks': len(checks),
        'failedChecks': [problem['id'] for problem in problems],
        'bank': _rel(out_path), 'report': _rel(report_path),
        'bankBytes': out_path.stat().st_size,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if not problems else 1


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass
    raise SystemExit(main())
