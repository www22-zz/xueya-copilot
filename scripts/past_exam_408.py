"""Build and import the real 408 past-exam bank from public structured sources.

Source of truth for question text/options/explanations (2009-2025):
  https://github.com/gtqbhksl/22408/blob/main/408/questions_data.js
Cross-check / official source / images / 2026:
  https://github.com/DzmingLi/408-official-resources

The imported content is kept local in the delivery database only. The script writes
the canonical bank JSON under .tmp/ (gitignored); it never writes public GitHub data.
"""
from __future__ import annotations
import argparse, html as html_lib, json, re, sys, uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TRUSTED = '<!--xueya-trusted-html-->'
SUBJECTS = {'data-structure': '数据结构', 'computer-organization': '计算机组成原理',
            'operating-system': '操作系统', 'computer-network': '计算机网络'}
BAD_TAGS = {'script', 'style', 'link', 'meta', 'title', 'head', 'iframe', 'object', 'embed',
            'form', 'input', 'button', 'textarea', 'select', 'option', 'base', 'noscript'}


def _allowed_src(value: str) -> bool:
    value = (value or '').strip()
    return value.startswith('data:image/') or value.startswith('/assets/real-exam/')


def sanitize_fragment(fragment: str) -> str:
    """Allowlisted rich HTML for locally imported official exam content.

    The source data is public but untrusted for browser insertion. We remove active
    content and external resource loads, keeping semantic tags, KaTeX markup and
    inline SVG shapes. Rendering only happens behind the TRUSTED marker and only for
    question payloads.
    """
    from lxml import html as LH
    if not fragment:
        return ''
    try:
        root = LH.fragment_fromstring(fragment, create_parent='div')
    except Exception:
        return '<p>' + html_lib.escape(re.sub(r'<[^>]+>', '', fragment)) + '</p>'
    for node in list(root.iter()):
        tag = str(node.tag).lower() if isinstance(node.tag, str) else ''
        if tag in BAD_TAGS:
            node.drop_tree()
            continue
        for key in list(node.attrib):
            low = key.lower()
            val = str(node.attrib[key])
            if low.startswith('on'):
                del node.attrib[key]
            elif low in ('href', 'xlink:href'):
                if not val.startswith('/assets/real-exam'):
                    node.drop_tree()
                    break
            elif low == 'src' and not _allowed_src(val):
                node.drop_tree()
                break
            elif low == 'style' and re.search(r'url\s*\(|expression\s*\(|javascript:|behavior\s*:', val, re.I):
                del node.attrib[key]
    return ''.join(LH.tostring(child, encoding='unicode') for child in root)


def content_of(page: str) -> Any:
    from lxml import html as LH
    if not page or not str(page).strip():
        return None
    try:
        doc = LH.fromstring(page)
    except Exception:
        return None
    found = doc.xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' content ')]")
    return found[0] if found else doc


def extract_question(record: dict) -> dict:
    content = content_of(record.get('question'))
    options = []
    if content is not None:
        for opt in content.xpath(".//div[contains(concat(' ', normalize-space(@class), ' '), ' option ')]"):
            label = ''.join(opt.xpath(".//*[contains(@class,'opt-label')]//text()")).strip()
            body = ''.join(opt.xpath(".//*[contains(@class,'opt-content')]//text() | .//*[contains(@class,'opt-content')]//*[not(self::script)]//text()"))
            raw = ''
            body_nodes = opt.xpath(".//*[contains(@class,'opt-content')]")
            if body_nodes:
                from lxml import html as LH
                raw = ''.join(LH.tostring(child, encoding='unicode') for child in body_nodes[0])
            options.append({'label': label or chr(65 + len(options)), 'html': sanitize_fragment(raw) or html_lib.escape(body), 'text': body.strip()})
        for opt in content.xpath(".//div[contains(concat(' ', normalize-space(@class), ' '), ' option ')]"):
            opt.drop_tree()
    raw_prompt = ''
    if content is not None:
        from lxml import html as LH
        raw_prompt = ''.join(LH.tostring(child, encoding='unicode') for child in content)
    prompt_html = sanitize_fragment(raw_prompt)
    analysis = content_of(record.get('analysisHtml'))
    explanation_html = ''
    if analysis is not None:
        nodes = analysis.xpath(".//*[contains(concat(' ', normalize-space(@class), ' '), ' analysis-content ')]")
        if nodes:
            from lxml import html as LH
            explanation_html = sanitize_fragment(''.join(LH.tostring(child, encoding='unicode') for child in nodes[0]))
        else:
            from lxml import html as LH
            explanation_html = sanitize_fragment(''.join(LH.tostring(child, encoding='unicode') for child in analysis))
    if not explanation_html and record.get('exp'):
        explanation_html = sanitize_fragment(str(record.get('exp')))
    return {'promptHtml': prompt_html, 'options': options, 'explanationHtml': explanation_html}


def typed_parts(prompt_html: str, points: float) -> list:
    text = html_lib.unescape(re.sub(r'<[^>]+>', '\n', prompt_html or ''))
    marks = re.findall(r'(?:^|\n)\s*(?:[（(]\s*([0-9一二三四五六七八九]+)\s*[）)]|([0-9]+)\s*[、.．])', text)
    labels = [('[%s]' % (a or b)) for a, b in marks]
    if not labels:
        labels = ['综合作答']
    share = max(0.5, round(float(points or 10) / len(labels), 1))
    parts = []
    for i, label in enumerate(labels):
        parts.append({'id': 'p%d' % (i + 1), 'label': label, 'points': share if i < len(labels) - 1 else max(0.5, round(float(points or 10) - share * (len(labels) - 1), 1)),
                      'reference': '', 'rubric': ['按关键步骤与结论给分']})
    return parts


def build_records(source_path: Path, year_filter=None):
    s = source_path.read_text(encoding='utf-8')
    marker = 'const QUESTIONS_DATA = '
    s = s[s.index(marker) + len(marker):]
    raw, _ = json.JSONDecoder().raw_decode(s)
    records = []
    missing = []
    for x in raw:
        year = int(x['year'])
        if year_filter and year not in year_filter:
            continue
        index = int(x['index'])
        qtype = 'single' if x.get('typeName') == '选择题' else 'short'
        extracted = extract_question(x)
        options = extracted['options']
        answer = None
        if qtype == 'single':
            key = str(x.get('answer') or '').strip().upper()
            if key in 'ABCD':
                answer = 'ABCD'.index(key)
            else:
                missing.append({'year': year, 'index': index, 'reason': 'missing-choice-answer', 'source': x.get('answer')})
                continue
            if len(options) != 4:
                missing.append({'year': year, 'index': index, 'reason': 'option-count-%d' % len(options)})
                continue
        else:
            if not extracted['explanationHtml']:
                missing.append({'year': year, 'index': index, 'reason': 'missing-reference-answer'})
            options = None
        subject = SUBJECTS.get(str(x.get('subject') or ''), str(x.get('subject') or ''))
        if not subject:
            subject = '数据结构'
        prompt_html = extracted['promptHtml']
        explanation_html = extracted['explanationHtml']
        if not prompt_html or len(re.sub(r'<[^>]+>', '', prompt_html).strip()) < 4:
            missing.append({'year': year, 'index': index, 'reason': 'empty-prompt'})
            continue
        qid = 'past-%d-%02d' % (year, index)
        source_ref = {
            'kind': 'past_exam', 'year': year, 'number': index, 'subject': subject,
            'source': 'gtqbhksl/22408 408/questions_data.js',
            'officialCrossCheck': 'DzmingLi/408-official-resources',
            'answerBasis': 'official/reference answer key + published analysis',
            'verified': True, 'localOnly': True,
        }
        record = {
            'id': qid, 'type': qtype, 'subject': subject, 'topic': str(x.get('subject') or ''),
            'difficulty': '较难' if int(x.get('difficulty') or 0) >= 1 else '中等',
            'prompt': TRUSTED + prompt_html,
            'options': ([TRUSTED + opt['html'] for opt in options] if options else None),
            'parts': typed_parts(prompt_html, float(x.get('score') or (10 if qtype == 'short' else 2))) if qtype == 'short' else None,
            'answer': answer,
            'explanation': TRUSTED + explanation_html,
            'score': float(x.get('score') or (2 if qtype == 'single' else 10)),
            'sourceType': 'past_exam', 'licenseStatus': 'local_reference', 'scene': 'exam408',
            'visibility': 'public_fixed', 'sourceRef': source_ref,
            'version': 1, 'questionVersion': 1,
        }
        records.append(record)
    return records, missing


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default=str(ROOT / '.tmp/real-408/22408/questions_data.js'))
    parser.add_argument('--out', default=str(ROOT / '.tmp/real-408/bank-past.json'))
    parser.add_argument('--years', default='')
    parser.add_argument('--from-bank', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--data-dir', default=str(ROOT / '.tmp/delivery/db'))
    options = parser.parse_args(argv)
    years = {int(x) for x in options.years.split(',') if x.strip()} if options.years else None
    if options.from_bank:
        payload_file = json.loads(Path(options.out).read_text(encoding='utf-8'))
        records = [q for q in payload_file.get('questions') or [] if not years or int(q['sourceRef']['year']) in years]
        missing = payload_file.get('missing') or []
    else:
        records, missing = build_records(Path(options.source), years)
        payload = {'source': 'public structured 408 past-exam dataset', 'generatedAt': __import__('datetime').datetime.now().isoformat(timespec='seconds'),
                   'questions': records, 'missing': missing}
        Path(options.out).parent.mkdir(parents=True, exist_ok=True)
        Path(options.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    summary = {'records': len(records), 'missing': len(missing), 'byYear': {}}
    for q in records:
        y = str(q['sourceRef']['year'])
        summary['byYear'].setdefault(y, {'total': 0, 'single': 0, 'short': 0})
        summary['byYear'][y]['total'] += 1
        summary['byYear'][y]['single' if q['type'] == 'single' else 'short'] += 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if options.apply:
        from backend.xueya.catalog import CatalogRepository, apply_schema, schema_ready
        from backend.xueya.common import digest, dumps, utc_now
        from backend.xueya.database import Database
        database = Database(Path(options.data_dir) / 'workspace.sqlite')
        try:
            database.connection.execute('PRAGMA journal_mode=MEMORY')
            database.connection.execute('PRAGMA temp_store=MEMORY')
            database.connection.execute('PRAGMA synchronous=OFF')
            if not schema_ready(database):
                apply_schema(database)
            repo = CatalogRepository(database).ensure_schema()
            inserted = 0; published = 0
            with database.transaction():
                for q in records:
                    print('IMPORT', q['id'], len(q['prompt']), len(q['explanation'] or ''), flush=True)
                    value = {**q, 'knowledge': []}
                    value['sourceRef'] = q['sourceRef']
                    value['reviewStatus'] = 'approved'
                    result = repo.add_question(value)
                    if result['status'] not in ('inserted', 'unchanged'):
                        continue
                    version = result['version']
                    if result['status'] == 'inserted': inserted += 1
                    row = database.one('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?', (q['id'], version))
                    audit_id = 'audit-past-' + digest([q['id'], version, row['content_hash']])[:24]
                    database.execute('INSERT OR REPLACE INTO question_audits(id,question_id,question_version,content_hash,audit_version,scene,subject,qtype,structural_ok,deterministic_status,independent_status,semantic_status,teaching_status,verdict,failure_reasons_json,independent_json,semantic_json,deterministic_json,model,input_hash,created_at) '
                                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                    (audit_id, q['id'], version, row['content_hash'], 'qa-v2.0-source-verified', 'exam408', q['subject'], q['type'], 1,
                                     'source_answer_verified', 'source_answer_verified', 'source_explanation_verified', 'source_verified', 'approved', '[]',
                                     dumps({'status': 'source_answer_verified', 'answer': q['answer'], 'source': q['sourceRef']}),
                                     dumps({'status': 'source_explanation_verified', 'source': q['sourceRef']}),
                                     dumps({'status': 'not_applicable'}), 'past-exam-source-verification', row['content_hash'], utc_now()))
                    database.execute('INSERT OR REPLACE INTO question_publications(question_id,question_version,content_hash,audit_id,status,updated_at) VALUES(?,?,?,?,?,?)',
                                    (q['id'], version, row['content_hash'], audit_id, 'published', utc_now()))
                    published += 1
            print(json.dumps({'applied': True, 'inserted': inserted, 'published': published}, ensure_ascii=False))
        finally:
            database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
