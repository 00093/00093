from __future__ import annotations

import re


SKILL_PATTERNS: dict[str, list[str]] = {
    "PickAndPlace": [
        r"\bpick\s*(and|&)?\s*place\b",
        r"\bgrasp\b",
        r"\bgrab\b",
        r"\bput\b",
        r"\bplace\b",
        r"拿起",
        r"抓取",
        r"夹取",
        r"放到",
        r"放入",
        r"放置",
        r"移动.*到",
        r"把.+放",
    ],
    "Wipe": [
        r"\bwipe\b",
        r"\bclean\b",
        r"\bscrub\b",
        r"擦拭",
        r"擦干",
        r"清洁",
        r"抹去",
    ],
    "Insert": [
        r"\binsert\b",
        r"\bplug\b",
        r"\bslot\b",
        r"插入",
        r"插上",
        r"装入",
        r"对准.*孔",
    ],
    "Open": [
        r"\bopen\b",
        r"打开",
        r"拉开",
        r"掀开",
    ],
    "Close": [
        r"\bclose\b",
        r"\bshut\b",
        r"关闭",
        r"合上",
        r"关上",
    ],
    "PushPull": [
        r"\bpush\b",
        r"\bpull\b",
        r"\bslide\b",
        r"推动",
        r"推开",
        r"拉动",
        r"拖动",
        r"滑动",
    ],
    "Pour": [
        r"\bpour\b",
        r"倒入",
        r"倾倒",
        r"倒出",
    ],
    "Press": [
        r"\bpress\b",
        r"\btap\b",
        r"\bbutton\b",
        r"按下",
        r"点击",
        r"按钮",
    ],
    "Rotate": [
        r"\brotate\b",
        r"\bturn\b",
        r"\btwist\b",
        r"旋转",
        r"拧开",
        r"拧紧",
        r"转动",
    ],
    "Navigate": [
        r"\bnavigate\b",
        r"\bgo to\b",
        r"\bmove to\b",
        r"导航",
        r"移动到",
        r"前往",
        r"到达",
    ],
    "Handover": [
        r"\bhand\s*over\b",
        r"\bpass\b",
        r"递给",
        r"交给",
        r"传递",
    ],
}

CANONICAL_LABELS = {name.lower(): name for name in SKILL_PATTERNS}
ALIASES = {
    "pickandplace": "PickAndPlace",
    "pick_and_place": "PickAndPlace",
    "pick-and-place": "PickAndPlace",
    "pick place": "PickAndPlace",
    "pick_place": "PickAndPlace",
    "pickand place": "PickAndPlace",
    "clean": "Wipe",
    "wiping": "Wipe",
    "insertation": "Insert",
    "opening": "Open",
    "closing": "Close",
    "push": "PushPull",
    "pull": "PushPull",
    "other": "Other",
    "其他": "Other",
    "其它": "Other",
}


def infer_skills(instruction: str, source_skill: str = "") -> list[str]:
    skills: list[str] = []
    for label in _split_source_labels(source_skill):
        canonical = canonicalize_skill(label)
        if canonical and canonical not in skills:
            skills.append(canonical)

    text = f"{source_skill} {instruction}".lower()
    for skill, patterns in SKILL_PATTERNS.items():
        if any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns):
            if skill not in skills:
                skills.append(skill)

    return [skill for skill in skills if skill != "Other"]


def canonicalize_skill(label: str) -> str | None:
    normalized = re.sub(r"\s+", " ", label.strip().lower())
    normalized = normalized.replace("/", "").replace("\\", "")
    if not normalized:
        return None
    if normalized in CANONICAL_LABELS:
        return CANONICAL_LABELS[normalized]
    compact = normalized.replace(" ", "").replace("-", "_")
    return ALIASES.get(normalized) or ALIASES.get(compact)


def _split_source_labels(value: str) -> list[str]:
    return [chunk.strip() for chunk in re.split(r"[,;，；|/]+", value or "") if chunk.strip()]
