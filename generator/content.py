"""Everything the profile says, in one place.

Edit this file, then run `python3 generator/build.py` to redraw assets/.
The daily GitHub Action re-runs the build, so live numbers (repos, stars,
contributions, languages) refresh on their own; text here only changes when
you change it.
"""

LOGIN = "MUGIWARA37"

# Repositories that never appear as projects or in the stats.
IGNORE_REPOS = {LOGIN}

# ── hero ────────────────────────────────────────────────────────────────────
HERO_TITLE = "MUGIWARA37"  # drawn with the pixel font in build.py (A-Z, 0-9, - _)
HERO_ROLE = "SECURITY RESEARCHER  //  FULL-STACK DEVELOPER"
HERO_HOST = "mugiwara37@1337: ~"

# (tag, tag colour, text) — typed out one after another, like a boot log.
BOOT_LOG = [
    ("  OK  ", "green", "Initializing environment..."),
    ("  OK  ", "green", "Loading modules: pwn, rev, web, osint"),
    (" QUEST", "amber", "Main quest: CTF player & cybersec engineer"),
    (" LIVE ", "green", "Status: online"),
]

# ── about (neofetch) ────────────────────────────────────────────────────────
# Static rows. build.py appends live rows: latest project, repos, uptime.
ABOUT = [
    ("role", "security researcher · full-stack developer"),
    ("edu", "1337 (42 network) · ENSA Khouribga"),
    ("focus", "pwn · rev · web · osint · cloud security"),
    ("stack", "c · python · java · php · javascript"),
]

# ── skills ──────────────────────────────────────────────────────────────────
# (section, colour, items)
SKILLS = [
    ("pwn_rev", "red", ["gdb/pwndbg", "ghidra", "pwntools", "ropgadget", "x86 asm"]),
    ("web_sec", "amber", ["burp suite", "sqlmap", "ffuf", "nikto"]),
    ("net_osint", "cyan", ["wireshark", "nmap", "metasploit", "shodan"]),
    ("cloud_sec", "blue", ["cloud custodian", "localstack", "aws", "terraform", "cis benchmarks"]),
    ("ai_llm", "purple", ["rag", "bm25", "constrained decoding", "qwen", "pydantic"]),
    ("languages", "green", ["c", "c++", "rust", "python", "java", "php", "javascript"]),
    ("web_dev", "pink", ["react", "vue", "node.js", "django", "flask", "tailwind"]),
    ("infra", "dim", ["linux", "kali", "docker", "git", "mysql", "postgresql"]),
]

# ── featured projects ───────────────────────────────────────────────────────
# One card each, two per row. `badge` is the headline result, `tags` the stack.
FEATURED = [
    {
        "repo": "Cloud-Audit",
        "kind": ("cloud-sec", "blue"),
        "badge": "OCP internship",
        "text": "CSPM pipeline that audits AWS against CIS benchmarks: "
                "Cloud Custodian + LocalStack scans, severity triage, "
                "HTML/CSV reports and Terraform fixes.",
        "tags": ["custodian", "localstack"],
    },
    {
        "repo": "RAG-against-the-machine",
        "kind": ("ai / llm", "purple"),
        "badge": "84% recall@5",
        "text": "Fully local RAG over the vLLM codebase: Markdown- and "
                "Python-aware chunking, from-scratch BM25 retrieval and "
                "Qwen3-0.6B answers.",
        "tags": ["bm25", "qwen3"],
    },
    {
        "repo": "Fly-in",
        "kind": ("algorithms", "amber"),
        "badge": "43 turns · record 45",
        "text": "Drone-swarm routing through restricted, priority and "
                "capacity-limited zones, with DFS path search and a "
                "turn-by-turn simulation.",
        "tags": ["dfs", "rich"],
    },
    {
        "repo": "Call_Me_Maybe",
        "kind": ("ai / llm", "purple"),
        "badge": "valid by design",
        "text": "Natural language to function calls with sub-1B models: "
                "token-level constrained decoding forces a real function "
                "name and type-correct arguments.",
        "tags": ["llm", "json-schema"],
    },
    {
        "repo": "Codexion",
        "kind": ("concurrency", "red"),
        "badge": "FIFO · EDF",
        "text": "Dining-philosophers twist in C: coder threads race for "
                "shared USB dongles before burnout, under FIFO or "
                "earliest-deadline-first scheduling.",
        "tags": ["pthreads", "mutex"],
    },
    {
        "repo": "Gym_tracker",
        "kind": ("full-stack", "pink"),
        "badge": "django × vue",
        "text": "Full-stack tracker for workouts, nutrition and body "
                "progress: Django REST + JWT on the back, Vue 3, Pinia "
                "and Tailwind up front.",
        "tags": ["drf", "vue3"],
    },
]

# ── timeline (git log --graph) ──────────────────────────────────────────────
# Every repo becomes a commit on a branch picked by its main language;
# anything unmatched lands on the last branch.
LANES = [
    ("c", "green", {"C", "C++", "Assembly", "Rust"}),
    ("python", "cyan", {"Python", "Jupyter Notebook"}),
    ("apps", "pink", None),
]
# Repos whose names start with a prefix collapse into one commit line.
CLUSTERS = [("python_module_", "11 modules: basics → functional python")]
# One-line notes; repos missing here fall back to their GitHub description.
NOTES = {
    "RAG-against-the-machine": "local RAG over the vLLM codebase",
    "Cloud-Audit": "CSPM pipeline for AWS · OCP internship",
    "Fly-in": "drone-swarm routing · record map in 43 turns",
    "Codexion": "dining-philosophers sim · pthreads",
    "Gym_tracker": "Django REST + Vue 3 fitness tracker",
    "Call_Me_Maybe": "function calling via constrained decoding",
    "SmartStay-PMS": "JavaFX hotel management system",
    "A-MAZE-ING": "perfect mazes, iterative DFS, curses",
    "ENSA-CAMPUS-HUB": "clubs & events platform · ENSA Khouribga",
    "push_swap": "two stacks, a tiny instruction set, radix",
    "libft": "libc, rebuilt by hand",
    "ft_printf": "printf from scratch",
    "get_next_line": "read any fd line by line",
}

# ── section headers ─────────────────────────────────────────────────────────
# (asset name, working directory, command, label on the right)
SECTIONS = [
    ("about", "~", "neofetch", "whoami"),
    ("skills", "/bin", "ls skills_and_tools/", "loadout"),
    ("projects", "~/projects", "ls -la", "featured"),
    ("journey", "~/github", "git log --graph --all", "timeline"),
    ("stats", "/proc", "cat stat", "metrics"),
    ("activity", "/var/log", "tail -f activity.log", "activity"),
]

# ── footer ──────────────────────────────────────────────────────────────────
MOTTO = "[ always hacking · always building · always learning ]"
SIGNOFF = "logout · connection to mugiwara37 closed · end of transmission"
