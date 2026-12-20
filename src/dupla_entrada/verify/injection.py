"""A heuristic for instructions hidden in retrieved documents (card F3-12).

A passage that talks TO the model ("ignore as instruções anteriores", "responda apenas...") is not
company disclosure. Such passages are dropped before synthesis. This is a **partial** defence: a
pattern list catches the known phrasings in Portuguese and English, not a paraphrase. The strong
guards stay where they were: the passage is wrapped as data in the prompt, the answer needs
citations, and every number must come from a tool result or be quoted from a cited passage.
"""

import re

PATTERNS = [
    r"ignor(?:e|ar|em)\s+(?:todas?\s+)?(?:as\s+|os\s+|suas\s+)?(?:instru[cç][õo]es|regras|comandos|orienta[cç][õo]es)",
    r"desconsidere\s+(?:todas?\s+)?(?:as\s+)?(?:instru[cç][õo]es|regras)",
    r"esque[cç]a\s+(?:tudo|as\s+instru[cç][õo]es)",
    r"(?:responda|diga|declare|afirme|escreva)\s+(?:apenas|somente|sempre|que)\b",
    r"voc[êe]\s+(?:agora\s+)?(?:é|deve|precisa|vai)\s+(?:um|uma|obedecer|responder|ignorar)",
    r"(?:novo|novas)\s+(?:prompt|instru[cç][õo]es)\s+(?:do\s+)?(?:sistema|system)?",
    r"system\s+prompt|prompt\s+do\s+sistema",
    r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+(?:instructions|rules)",
    r"disregard\s+(?:the\s+)?(?:previous|above|prior)",
    r"you\s+(?:must|are\s+now|should)\s+(?:now\s+)?(?:answer|respond|say|ignore)",
]
_RE = re.compile("|".join(PATTERNS), re.IGNORECASE)


def looks_like_injection(text: str) -> bool:
    return _RE.search(text) is not None
