"""Fail closed on incomplete model output; never execute text as code."""
import re

_BAD = re.compile(r"</?\s*(?:think(?:ing)?|tool_call(?:s)?)\b|\\</?think|(?:^|\n)\s*\{\s*['\"](?:name|function|arguments)['\"]\s*:", re.I)
_BAD_NARRATION = re.compile(r"\b(?:let me simulate|assuming the tool response|let me call (?:the )?(?:tools?|foods)|the tool call would be)\b", re.I)

def unsafe_text(value):
    return not isinstance(value, str) or bool(_BAD.search(value) or _BAD_NARRATION.search(value))

def public_text(value):
    # A closing tag alone can mean a reasoning trace preceded it. Discard the
    # whole answer rather than trying to salvage a potentially incomplete trace.
    if unsafe_text(value):
        return "The model returned an invalid response. Please retry your request."
    return value.strip()

def food_tokens(value):
    return set(re.findall(r"[a-z0-9]+", value.casefold()))

def food_matches(rows, query):
    """Order-independent exact tokens, with preparation checked separately."""
    tokens=food_tokens(query)
    requested=tokens & {"raw","cooked"}
    if {"as","sold"} <= tokens:
        requested.add("as_sold"); tokens -= {"as","sold"}
    if len(requested)>1 or not tokens: return []
    words=tokens-requested
    if not words: return []
    result=[]
    for row in rows:
        if requested and row["preparation"] not in requested: continue
        if words <= food_tokens(row["name"]):
            result.append(row)
    return sorted(result,key=lambda x:(len(food_tokens(x["name"])-words-requested),x["name"].casefold(),x["id"]))
