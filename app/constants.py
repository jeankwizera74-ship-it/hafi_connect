# slug: (English label, icon). Kinyarwanda labels live in i18n.py.
CATEGORIES = {
    "electrician": ("Electricians", "⚡"),
    "plumber": ("Plumbers", "🚰"),
    "mechanic": ("Mechanics", "🔧"),
    "carpenter": ("Carpenters", "🪚"),
    "tailor": ("Tailors", "🧵"),
    "computer": ("Computer technicians", "💻"),
    "cleaner": ("Cleaners", "🧹"),
    "construction": ("Construction workers", "🧱"),
    "beauty": ("Hair and beauty", "💇"),
    "transport": ("Transport and delivery", "🛵"),
    "food": ("Food and catering", "🍲"),
    "farming": ("Farming", "🌱"),
    "retail": ("Shops and sales", "🛒"),
    "education": ("Teaching and training", "📚"),
    "other": ("Other services", "✨"),
}

DISTRICTS = [
    "Gasabo", "Kicukiro", "Nyarugenge",
    "Burera", "Gakenke", "Gicumbi", "Musanze", "Rulindo",
    "Gisagara", "Huye", "Kamonyi", "Muhanga", "Nyamagabe", "Nyanza", "Nyaruguru", "Ruhango",
    "Bugesera", "Gatsibo", "Kayonza", "Kirehe", "Ngoma", "Nyagatare", "Rwamagana",
    "Karongi", "Ngororero", "Nyabihu", "Nyamasheke", "Rubavu", "Rusizi", "Rutsiro",
]

JOB_TYPES = {
    "full_time": "Full time",
    "part_time": "Part time",
    "temporary": "Temporary",
    "internship": "Internship",
}

MARKET_KINDS = {
    "agriculture": ("Farm produce", "🌽"),
    "product": ("Goods", "📦"),
    "service": ("Local services", "🤝"),
}

# Words often seen in job scams. A match does not block the advert, it warns the moderator.
SCAM_WORDS = [
    "registration fee", "application fee", "processing fee", "training fee", "deposit",
    "send money", "momo", "mobile money", "pay before", "guaranteed income", "visa fee",
    "amafaranga yo kwiyandikisha", "ohereza amafaranga", "banza wishyure",
]

REPORT_REASONS = {
    "fraud": "Fraud or asks for money",
    "fake": "Fake or false information",
    "offensive": "Offensive or abusive",
    "privacy": "Shows my information without permission",
    "other": "Other",
}

AUTO_HIDE_REPORTS = 3
PAGE_SIZE = 12
