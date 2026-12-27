"""Pure helpers (no Discord code) so they can be tested on their own."""
import re

MODES = {"spearmace": "SpearMace", "cartspear": "CartSpear", "lightspeedmace": "LightspeedMace"}
ALIASES = {
    "spearmace": ["spearmace"],
    "cartspear": ["cartspear", "cardspear"],
    "lightspeedmace": ["lightspeedmace", "lightspeedmaze"],
}
# worst -> best
TIERS = ["LT5", "HT5", "LT4", "HT4", "LT3", "HT3", "LT2", "HT2", "LT1", "HT1"]


def tier_label(code):
    return f"{'High' if code[0] == 'H' else 'Low'} Tier {code[2]}"


def normalize(name):
    s = name.lower()
    s = re.sub(r"high[\s_-]*tier", "ht", s)
    s = re.sub(r"low[\s_-]*tier", "lt", s)
    s = re.sub(r"load[\s_-]*tier", "lt", s)
    return re.sub(r"[^a-z0-9]", "", s)


def mode_of(role_name):
    n = normalize(role_name)
    for mode, names in ALIASES.items():
        if any(a in n for a in names):
            return mode
    return None


def tier_role(role_name):
    """'SpearMace LT3' / 'High Tier 2 CartSpear' -> (mode, tier), else None."""
    mode = mode_of(role_name)
    if not mode or "tester" in normalize(role_name):
        return None
    m = re.search(r"(ht|lt)([1-5])", normalize(role_name))
    return (mode, m.group(1)[0].upper() + "T" + m.group(2)) if m else None


def is_tester_role(role_name, mode):
    return "tester" in normalize(role_name) and mode_of(role_name) == mode


def best_tier(codes):
    return max(codes, key=TIERS.index) if codes else None
