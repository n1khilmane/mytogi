"""Fixed lists for the Project Architecture classification (handoff spec, Sep 2026).

Plain constants, not DB enums: lists are reviewed quarterly and any list where Other
exceeds ~10% gets a new value. Every list carries "Other" (with a one-line reason);
an empty judgment field means "not yet classified", a separate, counted state.
Product line uses "Unknown" instead of Other — it is a fact that couldn't be read.
"""

OTHER = "Other"
DOMAIN_WIDE = "Domain-wide"

INITIATIVE_TYPES = ("relationship", "project", "operation", "other")

INITIATIVE_STATUSES = {
    "project": ("proposed", "active", "paused", "done"),
    # Relationship status mirrors the CRM at query time and is never stored.
    "operation": ("active",),
}

RECURRENCES = ("weekly", "monthly", "quarterly", "none")

FUNCTIONS = (
    "Commercial", "Product and R&D", "Production and Supply Chain",
    "Finance", "People", "Corporate", OTHER,
)

# Only Commercial has domains defined; the other functions are placeholders (spec: open).
DOMAINS = {
    "Opportunity Creation": (
        "Content and search", "Events and conferences", "Outbound and campaigns",
        "Web, brand and collateral", "Social, PR and community",
    ),
    "Opportunity Conversion": (
        "Qualification", "Demos, trials and loaners", "Quoting and pricing",
        "Negotiation and closing", "Orders and handoff", "Tenders and procurement",
    ),
    "Customer Success and Expansion": (
        "Support", "Installation, training and onboarding", "Renewals and licenses",
        "Expansion", "References and advocacy", "Escalations and complaints",
    ),
    "Channel and Partnerships": (
        "Partner sourcing", "Agreements and terms", "Partner pricing and enablement",
        "Partner orders and demo units", "Co-marketing", "Partner reviews and performance",
    ),
    "Product Commercialization": (
        "Market and use-case analysis", "Launch readiness", "Pilots and beta",
        "Collateral and documentation", "Pricing and packaging", "Voice of customer",
        "End of life",
    ),
    "Commercial Operations": (
        "Data and systems", "Analytics and forecasting", "Planning and reporting",
        "Tools and vendors", "Enablement and knowledge", "Team and organization",
    ),
}

DOMAIN_TO_FUNCTION = {domain: "Commercial" for domain in DOMAINS}

LAYERS = ("Strategy", "Design", "Execution", "People", "Administration", OTHER)
MODES = ("Run", "Build", "Fix", "Decide", OTHER)

TEAMS = ("Sales", "Marketing", "Sales Ops", "Management", "Product", "Finance", "Production", OTHER)

# Set once per company. Interpretation (worked examples 1-6): "my team" in initiative
# status means same function — Sales Ops waiting on Sales TSEs is "my team" (ex. 4),
# Sales waiting on Management/Finance/Production is "another team" (ex. 1, 2, 3, 6).
TEAM_TO_FUNCTION = {
    "Sales": "Commercial",
    "Marketing": "Commercial",
    "Sales Ops": "Commercial",
    "Management": "Corporate",
    "Product": "Product and R&D",
    "Finance": "Finance",
    "Production": "Production and Supply Chain",
}

# Lumen-specific; per-company config once there is a second tenant.
PRODUCT_LINES = ("Photon Counter", "Signal Sequencer", "PCX", "OptiCat", "Cross-product", "Unknown")

REGIONS = ("US", "EU", "China", "Global", OTHER)

_EU_COUNTRIES = frozenset({
    "Austria", "Belgium", "Bulgaria", "Croatia", "Cyprus", "Czech Republic", "Czechia",
    "Denmark", "Estonia", "Finland", "France", "Germany", "Greece", "Hungary", "Ireland",
    "Italy", "Latvia", "Lithuania", "Luxembourg", "Malta", "Netherlands", "Poland",
    "Portugal", "Romania", "Slovakia", "Slovenia", "Spain", "Sweden",
})
_US = frozenset({"US", "USA", "United States", "United States of America"})


def subtypes_for(domain: str) -> tuple[str, ...]:
    """A domain's subtypes, always including Domain-wide and Other."""
    return DOMAINS.get(domain, ()) + (DOMAIN_WIDE, OTHER)


def region_for(country: str | None, initiative_type: str | None = None) -> str | None:
    """Region derives from country by a fixed map. Projects and operations are Global
    unless the work names a territory (i.e. a country was set)."""
    if not country:
        return "Global" if initiative_type in ("project", "operation") else None
    if country in _US:
        return "US"
    if country in _EU_COUNTRIES:
        return "EU"
    if country == "China":
        return "China"
    return OTHER


def function_for_team(team: str | None) -> str | None:
    return TEAM_TO_FUNCTION.get(team) if team else None


def validate_classification(
    domain: str | None, subtype: str | None, layer: str | None, mode: str | None,
) -> list[str]:
    """Return problems (empty = valid). None on any field = not yet classified, valid.
    Domain "Other" admits only subtype "Other"."""
    problems = []
    if domain is not None and domain not in DOMAINS and domain != OTHER:
        problems.append(f"unknown domain {domain!r}")
    if subtype is not None:
        if domain is None:
            problems.append("subtype set without a domain")
        elif domain == OTHER and subtype != OTHER:
            problems.append("domain Other admits only subtype Other")
        elif domain in DOMAINS and subtype not in subtypes_for(domain):
            problems.append(f"subtype {subtype!r} not in {domain!r}")
    if layer is not None and layer not in LAYERS:
        problems.append(f"unknown layer {layer!r}")
    if mode is not None and mode not in MODES:
        problems.append(f"unknown mode {mode!r}")
    return problems
