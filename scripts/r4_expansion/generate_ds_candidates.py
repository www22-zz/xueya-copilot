"""Generate original 408-DS candidates with the real deepseek-v4.1-flash API.

Only writes under .tmp/r4-expansion/ds/. The blueprint lives there too.
No bank/DB/course JSON is touched.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from scripts.r4_expansion import ds_common

MODEL = "deepseek-v4.1-flash"
BLUEPRINT = ds_common.TMP / "blueprint.json"
RAW_DIR = ds_common.TMP / "generated"
RAW_DIR.mkdir(parents=True, exist_ok=True)

SYSTEM = (
    "你是全国硕士研究生招生考试 408 数据结构科目的资深命题专家，长期参与原创题库建设。"
    "你只输出严格合法的 JSON，不输出解释文字、Markdown 代码块或前后缀。"
)

COMMON = (
    "【通用要求】\n"
    "1. 全部题目必须原创自拟，禁止照抄历年真题、禁抄教材原题或原句；情境、数据与设问都要自拟。\n"
    "2. 本批各题不得使用同一模板只替换数字；各题情境、问法与数据必须明显不同。\n"
    "3. 每题条件充分、答案唯一；凡涉及下标起点、取整方式、存储顺序、比较次数定义等约定，必须在题干中写明。\n"
    "4. 题干中不得出现答案或选项字母；题干不要以（A）等选项标记结尾。\n"
    "5. 解析必须给出完整推导或逐项分析（计算题写清每一步数值来源），并明确写出最终结论，例如 故选 A / 故选 A、C。\n"
    "6. 解析中严禁出现以下措辞：选项中没有正确答案、无正确选项、选项设置有误、题目有误、修正题意、需重新审视、最终按、不能确定、无法确定、说法不成立。\n"
    "7. 只输出 JSON 对象：{\"questions\":[...]}，questions 数组元素个数必须等于槽位数，顺序与槽位一致。\n"
)

TYPE_RULES = (
    "【题型与字段规范】\n"
    "- 通用字段：id、type、topic、prompt、options、answer、explanation、difficulty（简单/中等/较难）。\n"
    "- single（单选）：options 恰好 4 项且互不相同；answer 为 0~3 的整数下标。\n"
    "- multiple（多选）：options 为 4~5 项；answer 为升序整数下标数组，正确项 2~3 个。\n"
    "- fill（填空）：prompt 必须包含至少一个 ____（四个下划线）；answer 为字符串且唯一简短（如 \"42\"）；prompt 只能留一个空。\n"
    "- short（综合）：prompt 含 (1)(2)... 小问；parts 为数组，每项 {\"id\":\"p1\",\"label\":\"小问内容\",\"points\":正整数,\"reference\":\"可复核的逐步解答\"}；answer 为字符串总述关键结论；explanation 覆盖每个小问的关键结论与数值。\n"
)


def build_prompt(batch, slots):
    lines = []
    lines.append("请原创命制 " + str(len(slots)) + " 道 408 数据结构题，逐个槽位生成，不得合并或增删题目。")
    lines.append("本批主题：" + batch["label"] + "。")
    lines.append("本批需要避开的既有题库常见角度（不要重复这些角度）：" + batch["avoid"] + "。")
    lines.append(COMMON)
    lines.append(TYPE_RULES)
    lines.append("【槽位清单】")
    for index, slot in enumerate(slots, 1):
        lines.append("[" + str(index) + "] id=" + slot["id"] + " type=" + slot["type"] + " topic=" + slot["topic"] + " 命题要点：" + slot["focus"])
    lines.append("【输出】严格按槽位顺序输出 {\"questions\":[...]}；每题必须含上述全部字段；short 题必须含 parts。")
    return "\n".join(lines)


def call_api(client, purpose, user_text, max_tokens=12000):
    record = client.call(
        purpose,
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_text}],
        model=MODEL, max_tokens=max_tokens, temperature=0.55,
        thinking={"type": "disabled"}, timeout=420,
    )
    return record


def normalize(raw, slot):
    q = dict(raw or {})
    q["id"] = slot["id"]
    q["type"] = slot["type"]
    q["topic"] = slot["topic"]
    q["subject"] = "\u6570\u636e\u7ed3\u6784"
    q["sourceType"] = "ai_original"
    q["licenseStatus"] = "original"
    q["scene"] = "exam408"
    q["version"] = 1
    if q.get("difficulty") not in ("\u7b80\u5355", "\u4e2d\u7b49", "\u8f83\u96be"):
        q["difficulty"] = "\u4e2d\u7b49"
    if q.get("type") == "short":
        parts = q.get("parts")
        if isinstance(parts, list):
            clean_parts = []
            for index, part in enumerate(parts, 1):
                if not isinstance(part, dict):
                    continue
                clean_parts.append({"id": str(part.get("id") or ("p" + str(index))),
                                    "label": str(part.get("label") or ""),
                                    "points": part.get("points"),
                                    "reference": str(part.get("reference") or part.get("answer") or "")})
            q["parts"] = clean_parts
    return q


def pick_questions(payload, slots):
    items = payload.get("questions") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        items = []
    by_id = {}
    for item in items:
        if isinstance(item, dict) and item.get("id"):
            by_id[str(item["id"])] = item
    picked = []
    for index, slot in enumerate(slots):
        raw = by_id.get(slot["id"])
        if raw is None and index < len(items) and isinstance(items[index], dict):
            raw = items[index]
        picked.append(normalize(raw, slot) if raw is not None else None)
    return picked


def run_batch(client, batch, slots):
    questions = []
    for attempt in range(3):
        user_text = build_prompt(batch, slots)
        if attempt:
            user_text += ("\n【重要】上一次输出不是合法 JSON 或 questions 数组元素不足。本次必须只输出一个合法 JSON 对象，"
                          "questions 数组恰好 " + str(len(slots)) + " 项，顺序与槽位一致，且不出现任何 JSON 之外的字符。")
        try:
            record = call_api(client, "ds-batch1:gen:" + batch["name"] + ":a" + str(attempt), user_text)
            payload = client.parse_json(record.get("content") or "")
            picked = pick_questions(payload, slots)
            questions = picked
            missing = [slot["id"] for slot, item in zip(slots, picked) if item is None]
            if not missing:
                RAW_DIR.joinpath("raw-" + batch["name"] + ".json").write_text(
                    json.dumps({"batch": batch["name"], "questions": picked, "usage": record.get("usage"), "attempt": attempt},
                               ensure_ascii=False, indent=1), encoding="utf-8")
                return picked, []
            print("batch " + batch["name"] + " attempt " + str(attempt) + " missing " + json.dumps(missing, ensure_ascii=False), flush=True)
        except Exception as error:
            print("batch " + batch["name"] + " attempt " + str(attempt) + " ERROR " + type(error).__name__ + ":" + str(error)[:300], flush=True)
    return questions, [slot["id"] for slot, item in zip(slots, questions) if item is None]


def repair_slot(client, slot, question, issues, attempt):
    problem = "；".join(issues[:6])
    old_text = ""
    if question:
        old_text = json.dumps({"prompt": question.get("prompt"), "options": question.get("options"),
                               "answer": question.get("answer"), "explanation": question.get("explanation")}, ensure_ascii=False)
    user_text = "\n".join([
        "请原创命制 1 道 408 数据结构题，严格满足以下槽位与要求。",
        "槽位：id=" + slot["id"] + " type=" + slot["type"] + " topic=" + slot["topic"] + "。",
        "命题要点：" + slot["focus"] + "。",
        COMMON,
        TYPE_RULES,
        "【本次需要修正的问题】" + problem + "。",
        ("【上一版题目（可完全重写，不要沿用其模板）】" + old_text + "。" if old_text else ""),
        "只输出 JSON 对象：{\"question\":{...}}，不要输出其他内容。",
    ])
    record = call_api(client, "ds-batch1:repair:" + slot["id"] + ":a" + str(attempt), user_text, max_tokens=5000)
    payload = client.parse_json(record.get("content") or "")
    item = payload.get("question") if isinstance(payload, dict) else None
    if item is None and isinstance(payload, dict):
        item = payload
    return normalize(item or {}, slot)


def main():
    client = ds_common.patch_client()
    blueprint = json.loads(BLUEPRINT.read_text(encoding="utf-8"))
    slots = {slot["id"]: slot for slot in blueprint["slots"]}
    existing = ds_common.load_existing_ds()
    all_questions = []
    for batch in blueprint["batches"]:
        batch_slots = [slots[i] for i in batch["ids"]]
        print("== batch " + batch["name"] + " (" + str(len(batch_slots)) + ") ==", flush=True)
        questions, missing = run_batch(client, batch, batch_slots)
        # structural repair loop
        for index, slot in enumerate(batch_slots):
            current = questions[index] if index < len(questions) else None
            for attempt in range(2):
                issues = ds_common.local_validate(current) if current else ["missing-question"]
                if not issues:
                    break
                print("repair " + slot["id"] + " attempt " + str(attempt) + " " + json.dumps(issues[:5], ensure_ascii=False), flush=True)
                try:
                    candidate = repair_slot(client, slot, current, issues, attempt)
                    if not ds_common.local_validate(candidate):
                        current = candidate
                        break
                    current = candidate
                except Exception as error:
                    print("repair ERROR " + slot["id"] + " " + type(error).__name__ + ":" + str(error)[:200], flush=True)
            questions[index] = current
        all_questions.extend(questions)
    # fill any remaining missing questions with a placeholder-free retry record
    final = []
    for index, question in enumerate(all_questions):
        if question is None:
            slot = next(s for s in blueprint["slots"] if s["id"] == blueprint["slots"][index]["id"])
            question = {"id": slot["id"], "type": slot["type"], "topic": slot["topic"], "prompt": "", "answer": "",
                        "explanation": "", "difficulty": "\u4e2d\u7b49", "subject": "\u6570\u636e\u7ed3\u6784",
                        "sourceType": "ai_original", "licenseStatus": "original", "scene": "exam408", "version": 1,
                        "_generationFailed": True}
        final.append(question)
    ds_common.TMP.joinpath("generated-raw.json").write_text(
        json.dumps({"model": MODEL, "blueprintVersion": blueprint.get("version"), "questions": final},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    issues_summary = {q["id"]: ds_common.local_validate(q) for q in final if ds_common.local_validate(q)}
    print(json.dumps({"generated": len(final), "structuralIssues": issues_summary}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
