"""Explainable lexical evidence checks; these verdicts are not semantic proofs."""

import re
from decimal import Decimal

SUPPORTED_THRESHOLD = 0.8
PARTIAL_THRESHOLD = 0.5
STOPWORDS = frozenset("""
a an the i me my mine you your yours we us our ours they them their theirs
it its he him his she her hers this that these those
get can will may be have has had is are was were been being am
do does did could would should to of in on at for from with by as and or
""".split())
NEGATIONS = frozenset("not no never without non cannot".split())
RISK = NEGATIONS | frozenset(
    "only free all always guaranteed any unlimited extra bonus".split()
)
CONDITIONS = frozenset("only unless except if within before after".split())
UNIT_QUALIFIERS = frozenset("business calendar working".split())
NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
QUANTITY = re.compile(
    rf"(?P<currency>[$£€])?(?P<value>{NUMBER}(?:\s*[-–]\s*{NUMBER})?)"
    r"(?P<percent>\s*%)?"
)


def split_claims(text):
    """Retain punctuation; split sentences, semicolons and lines, not decimals."""
    return [part.strip() for part in re.findall(
        r".*?(?:[!?;]+|\.(?!\d)|\n+|$)", text, re.DOTALL
    ) if part.strip()]


def stem(word):
    if word in RISK | CONDITIONS:
        return word
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[:-len(suffix)]
    return word


def quantities(text):
    """Parse numeric values and a unit, retaining a bounded set of qualifiers."""
    found = set()
    for match in QUANTITY.finditer(text.lower()):
        values = re.split(r"\s*[-–]\s*", match["value"].replace(",", ""))
        value = "-".join(format(Decimal(v).normalize(), "f") for v in values)
        unit = match["currency"] or ("%" if match["percent"] else "")
        if not unit:
            tail = re.match(r"\s+([a-z]+)(?:\s+([a-z]+))?", text[match.end():].lower())
            if tail and tail[1] not in STOPWORDS | CONDITIONS | NEGATIONS:
                qualifier = tail[1] + " " if tail[1] in UNIT_QUALIFIERS else ""
                word = tail[2] if qualifier else tail[1]
                if word:
                    singular = word[:-1] if word.endswith("s") and not word.endswith("ss") else word
                    unit = qualifier + singular
        found.add((value, unit))
    return found


def analyze(text):
    normalized = text.lower().replace("’", "'")
    normalized = re.sub(r"\b(cannot|can't)\b", "can not", normalized)
    normalized = re.sub(r"\bwon't\b", "will not", normalized)
    normalized = re.sub(r"n't\b", " not", normalized)
    ordered = list(re.finditer(r"[a-z]+", normalized))
    words = {word[0] for word in ordered}
    negated = set()
    for index, word in enumerate(ordered[:-1]):
        if word[0] not in NEGATIONS:
            continue
        if word[0] == "non":
            following = ordered[index + 1]
            if normalized[word.end():following.start()] == "-":
                negated.add(stem(following[0]))
        else:
            target = next((item[0] for item in ordered[index + 1:]
                           if item[0] not in STOPWORDS | NEGATIONS), None)
            if target:
                negated.add(stem(target))
    return {
        "tokens": {stem(word) for word in words - STOPWORDS},
        "negated": negated,
        "risks": words & RISK,
        "conditions": words & CONDITIONS,
        "quantities": quantities(normalized),
    }


def quantity_text(quantity):
    return " ".join(part for part in quantity if part)


def guards(claim, reference):
    """Only same-unit differences contradict; missing units are unmatched risk."""
    mismatches, unmatched = [], []
    shared = claim["tokens"] & reference["tokens"]
    for target in sorted((claim["negated"] ^ reference["negated"]) & shared):
        left = "negated" if target in claim["negated"] else "affirmed"
        right = "negated" if target in reference["negated"] else "affirmed"
        mismatches.append(f"negation mismatch for {target}: claim {left}; anchor {right}")
    for value, unit in sorted(claim["quantities"]):
        alternatives = sorted(v for v, u in reference["quantities"] if u == unit)
        if unit and alternatives and value not in alternatives:
            mismatches.append(
                f"quantity mismatch: {quantity_text((value, unit))} vs "
                + ", ".join(quantity_text((v, unit)) for v in alternatives)
            )
        elif (value, unit) not in reference["quantities"]:
            unmatched.append(quantity_text((value, unit)))
    return mismatches, unmatched


def check(reference, answer):
    """Return one explained verdict per claim, using exactly one anchor each."""
    if not reference.strip() or not answer.strip():
        raise ValueError("reference and answer must both be non-empty")
    sentences = split_claims(reference)
    references = [analyze(sentence) for sentence in sentences]
    results = []
    for text in split_claims(answer):
        claim = analyze(text)
        tokens = claim["tokens"]
        scores = [len(tokens & ref["tokens"]) / len(tokens) if tokens else 0.0
                  for ref in references]
        # Numbers/negations participate only in breaking a coverage tie.
        best = max(scores)
        candidates = [i for i, score in enumerate(scores) if score == best]
        index = max(candidates, key=lambda i: (not any(guards(claim, references[i])), -i)) if best else None
        anchor = references[index] if index is not None else analyze("")
        mismatches, unmatched_quantities = guards(claim, anchor) if best else ([], [])
        risks = sorted(claim["risks"] - anchor["risks"])
        risk_reasons = [f"unmatched risk token: {word}" for word in risks]
        risk_reasons.extend(f"unmatched quantity: {quantity}" for quantity in unmatched_quantities)
        dropped = []
        if not best:
            verdict = "UNSUPPORTED"
            reasons = ["no overlapping reference sentence"]
        elif best >= PARTIAL_THRESHOLD and mismatches:
            verdict = "CONTRADICTED"
            reasons = mismatches.copy()
        elif risk_reasons:
            verdict = "UNSUPPORTED" if best < SUPPORTED_THRESHOLD else "PARTIAL"
            reasons = risk_reasons
        elif best < PARTIAL_THRESHOLD:
            verdict = "UNSUPPORTED"
            reasons = ["coverage below 0.5"]
        elif best < SUPPORTED_THRESHOLD:
            verdict = "PARTIAL"
            reasons = ["coverage below 0.8"]
        else:
            dropped = sorted(anchor["conditions"] - claim["conditions"])
            verdict = "PARTIAL" if dropped else "SUPPORTED"
            reasons = [f"drops condition: {word}" for word in dropped] or [
                "coverage >= 0.8; guards pass; no unmatched risk tokens; conditions retained"
            ]
        results.append({
            "claim": text,
            "verdict": verdict,
            "ref_index": index,
            "reference_sentence": sentences[index] if index is not None else None,
            "coverage": best,
            "matched_tokens": sorted(tokens & anchor["tokens"]),
            "unmatched_tokens": sorted(tokens - anchor["tokens"]),
            "unmatched_risk_tokens": risks,
            "unmatched_quantities": unmatched_quantities,
            "guard_mismatches": mismatches,
            "dropped_conditions": dropped,
            "reasons": reasons,
        })
    return results
