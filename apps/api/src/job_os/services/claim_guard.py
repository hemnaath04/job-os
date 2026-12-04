"""What a rewrite claims that its verified source does not.

The tailor's bullet guard used to compare two closed regexes: digit tokens, and
a list of about thirty technology names. `scripts/fabrication_guard_eval.py`
measured what that misses on a labeled set: every named tool outside the list
(Spark, Snowflake, Airflow, GraphQL, Tableau...), every quantity written in
words ("tripled", "thousands"), and every promotion of the candidate's role
("Led", "Architected", "company-wide"). It also showed the guard throwing away
honest edits, because it compared surface strings: "Postgres" against
"PostgreSQL", "1200" against "1,200", "30%" against "30 percent", and the English
word "go" read as the Go language.

Each function here returns claims in a normalized form, so the comparison is
about meaning rather than spelling, and every check is still a set difference
against the source: nothing here can reject a claim the source already makes.

No LLM, no network. This runs on every bullet of every tailor pass.
"""
from __future__ import annotations

import re
from functools import lru_cache

from job_os.schemas.enrichment import canonical_skill
from job_os.services.skill_match import known_skill_terms

# ---- Technologies --------------------------------------------------------------

# Alias-table entries that are concepts or practices, not named technologies. A
# rewrite saying "testing" or "monitoring" where the source said "regression
# tests" or "alerts" is ordinary rewording, and treating it as an invented tool
# would revert honest edits. Named tools stay; concepts go.
_CONCEPTS = frozenset(
    {
        "agent orchestration", "agentic", "ai agent", "api", "api design",
        "api development", "automated testing", "ci cd", "cicd", "concurrency",
        "concurrent", "container", "containerization", "continuous delivery",
        "continuous deployment", "continuous integration", "cv", "data pipeline",
        "deep learning", "distributed system", "distributed systems", "dl",
        "embedding", "elt", "etl", "event driven", "fine tune", "fine tuning",
        "finetuning", "infrastructure as code", "integration testing",
        "machine learning", "message queue", "microservice", "microservices",
        "ml", "ml model", "ml pipeline", "mlops", "model deployment",
        "model inference", "model serving", "monitoring", "multi agent",
        "multithreading", "natural language processing", "neural network", "nlp",
        "observability", "qa automation", "rest", "rest api", "restful",
        "restful api", "semantic search", "serverless", "shell",
        "shell scripting", "test automation", "testing", "tracing",
        "unit testing", "vector database", "vector db", "vector search",
        "vector store", "cloud function", "computer vision", "pub sub",
        "websocket", "websockets",
    }
)

# Named technologies the alias table does not carry yet. Kept here rather than
# added to SKILL_ALIASES because that table also drives job-match scoring, and
# widening it changes every search score at once; a guard can afford a longer
# list than a scorer can.
_EXTRA_TECHNOLOGIES = (
    # Everything the old closed TECHNOLOGY_RE list knew, so nothing it caught
    # can slip through here.
    "aws", "azure", "gcp", "kubernetes", "docker", "next js", "fastapi",
    "django", "flask", "postgres", "postgresql", "mongodb", "pytorch",
    "tensorflow", "scikit learn", "langchain", "langgraph", "openai", "claude",
    "java", "python", "golang", "typescript", "javascript",
    "airflow", "dbt", "bigquery", "redshift", "databricks", "mysql", "sqlite",
    "sql", "nosql", "kotlin", "scala", "php", "laravel", "ruby on rails",
    "graphql", "grpc", "rabbitmq", "celery", "opensearch", "cassandra",
    "dynamodb", "supabase", "firebase", "vercel", "heroku", "netlify",
    "tableau", "power bi", "jenkins", "github actions", "gitlab ci",
    "circleci", "ansible", "argo cd", "argocd", "splunk", "new relic",
    "selenium", "playwright", "cypress", "pytest", "junit", "testng", "appium",
    "postman", "vue", "vue js", "angular", "svelte", "tailwind", "redux",
    "jquery", "html", "css", "sass", "net", "asp net", "hibernate", "xgboost",
    "lightgbm", "keras", "mlflow", "kubeflow", "sagemaker", "vertex ai",
    "bedrock", "label studio", "pandas", "numpy", "scipy", "hadoop", "kinesis",
    "llamaindex", "ollama", "vllm", "onnx", "cuda", "linux", "powershell",
    "nginx", "ecs", "eks", "ec2", "s3", "cloud run", "cloudflare", "openshift",
    "react native", "android", "xcode", "figma", "jira", "confluence", "git",
    "github", "gitlab", "docker compose", "memcached", "snowpark", "looker",
    "matplotlib", "streamlit", "gradio", "huggingface", "kafka streams",
    "langsmith", "langfuse", "wandb", "weights and biases", "dvc", "airbyte",
    "fivetran", "kibana", "logstash", "jaeger", "consul", "vault", "istio",
    "envoy", "sonarqube", "storybook", "webpack", "vite", "django rest framework",
    "spring boot", "tensorrt", "triton inference server", "pyspark", "polars",
    "duckdb", "clickhouse", "neo4j", "redis", "postgis", "sqlalchemy", "prisma",
    "gemini", "llama", "mistral", "bert", "gpt",
)

# Technology names that are also ordinary English words. They count only when
# capitalized, because "react to alerts", "spark interest", "go live" and
# "at the helm" are not claims about a stack. `Go` additionally may not be
# followed by the phrases that make it the verb even when capitalized.
_CASED_TECHNOLOGIES = (
    "React", "Spark", "Spring", "Express", "Node", "Chroma", "Lambda", "Swift",
    "Rust", "Ruby", "Dart", "Flutter", "Unity", "Helm", "Rails", "Beam",
    "Hive", "Flink", "Jest", "Snowflake", "Oracle", "Sentry", "Triton",
    "Looker", "Vertex", "Kafka", "Terraform", "Pinecone", "Milvus", "Qdrant",
    "Weaviate", "Grafana", "Prometheus", "Pulumi", "Faiss", "iOS",
)
_GO_RE = re.compile(r"(?<![\w.+#-])Go(?:lang)?(?![\w+#-])(?!\s+(?:live|ahead|to|through)\b)")

# Concrete technologies that imply another. A rewrite naming SQL for work the
# source records as PostgreSQL is not inventing anything.
_IMPLIES: dict[str, tuple[str, ...]] = {
    "postgresql": ("sql",),
    "mysql": ("sql",),
    "sqlite": ("sql",),
    "snowflake": ("sql",),
    "bigquery": ("sql", "gcp"),
    "redshift": ("sql", "aws"),
    "duckdb": ("sql",),
    "clickhouse": ("sql",),
    "pyspark": ("spark", "python"),
    "fastapi": ("python",),
    "django": ("python",),
    "flask": ("python",),
    "pytorch": ("python",),
    "pandas": ("python",),
    "pytest": ("python",),
    "next js": ("react", "javascript"),
    "react": ("javascript",),
    "typescript": ("javascript",),
    "node js": ("javascript",),
    "ecs": ("aws",),
    "eks": ("aws", "kubernetes"),
    "ec2": ("aws",),
    "s3": ("aws",),
    "sagemaker": ("aws",),
    "bedrock": ("aws",),
    "lambda": ("aws",),
    "aws ecs": ("aws", "ecs"),
    "vertex ai": ("gcp",),
    "cloud run": ("gcp",),
    "spring boot": ("java", "spring"),
    "helm": ("kubernetes",),
    "helm chart": ("kubernetes", "helm"),
    "github actions": ("github", "git"),
    "github action": ("github", "git"),
    "github": ("git",),
    "gitlab": ("git",),
    "docker compose": ("docker",),
}


def _variants(term: str) -> set[str]:
    """The ways a normalized name is written: "next js" -> nextjs, next.js, next-js."""
    if " " not in term:
        return {term}
    return {term, term.replace(" ", ""), term.replace(" ", "."), term.replace(" ", "-")}


@lru_cache(maxsize=1)
def _technology_regex() -> re.Pattern[str]:
    names: set[str] = set()
    for term in (*known_skill_terms(), *_EXTRA_TECHNOLOGIES):
        if term in _CONCEPTS or len(term) < 2:
            continue
        names.update(_variants(term))
    names.update({"c++", "c#", ".net", "asp.net", "node.js", "next.js", "vue.js"})
    cased_lower = {name.lower() for name in _CASED_TECHNOLOGIES} | {"go", "golang", "go lang"}
    names -= cased_lower
    alternation = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w.+#-])(?:{alternation})(?![\w+#]|-\w)", re.I)


@lru_cache(maxsize=1)
def _cased_regex() -> re.Pattern[str]:
    alternation = "|".join(re.escape(name) for name in _CASED_TECHNOLOGIES)
    return re.compile(rf"(?<![\w.+#-])(?:{alternation})(?:\.?js)?(?![\w+#]|-\w)")


def technology_claims(text: str) -> set[str]:
    """Canonical names of every named technology the text mentions."""
    found: set[str] = set()
    for pattern in (_technology_regex(), _cased_regex()):
        for match in pattern.finditer(text):
            found.add(canonical_skill(match.group(0)))
    if _GO_RE.search(text):
        found.add("go")
    found.discard("")
    return found


def _with_implied(claims: set[str]) -> set[str]:
    out = set(claims)
    frontier = list(claims)
    while frontier:
        for implied in _IMPLIES.get(frontier.pop(), ()):
            if implied not in out:
                out.add(implied)
                frontier.append(implied)
    return out


def added_technologies(text: str, source: str) -> set[str]:
    """Technologies `text` names that `source` neither names nor implies."""
    return technology_claims(text) - _with_implied(technology_claims(source))


# ---- Quantities ----------------------------------------------------------------

_UNITS = {
    "zero": 0, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
# "one" is left out on purpose: "one of the", "one place", "one-page" are almost
# never a quantity claim, and a guard that reverts on them reverts honest edits.
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
_SUFFIX_SCALES = {
    "k": 1_000, "m": 1_000_000, "mm": 1_000_000, "b": 1_000_000_000, "bn": 1_000_000_000,
}

_NUMBER_WORD = "|".join((*_UNITS, *_SCALES))
_WORD_NUMBER_RE = re.compile(
    rf"\b(?:(?:{_NUMBER_WORD})(?:[\s-]+(?:and\s+)?(?:{_NUMBER_WORD}))*)\b", re.I
)
_DIGIT_NUMBER_RE = re.compile(
    r"(?<![\w.])(\$)?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?"
    r"(?:\s?(k|mm|m|bn|b)(?![a-z])|\s(thousand|million|billion))?"
    r"(?:\s?(%|percent\b|per\s?cent\b|x(?![a-z])))?",
    re.I,
)
_MULTIPLIER_RE = re.compile(
    r"\b(?:(doubl)|(tripl)|(quadrupl)|(halv|half)|(\w+)fold)(?:e|es|ed|ing)?\b", re.I
)
_MAGNITUDE_RE = re.compile(
    r"\b(dozens|hundreds|thousands|millions|billions|a\s+dozen|"
    r"(?:a\s+)?(?:few|several)\s+(?:dozen|hundred|thousand|million|billion))\b",
    re.I,
)


def _fmt(value: float) -> str:
    return str(int(value)) if value == int(value) else f"{value:g}"


def _word_value(phrase: str) -> float | None:
    total, current = 0.0, 0.0
    seen = False
    for word in re.split(r"[\s-]+", phrase.lower()):
        if word == "and":
            continue
        if word in _UNITS:
            current += _UNITS[word]
            seen = True
        elif word in _SCALES:
            current = (current or 1) * _SCALES[word]
            if _SCALES[word] >= 1_000:
                total += current
                current = 0
            seen = True
    return total + current if seen else None


def quantity_claims(text: str) -> set[str]:
    """Every quantity the text asserts, normalized so equal amounts compare equal.

    1200, 1,200 and 1.2K are all "1200"; 30%, 30 percent and thirty percent are
    all "30%"; doubled and 2x are both "2x"; "thousands" is a magnitude claim
    of its own, because it asserts scale the source may never have stated.
    """
    claims: set[str] = set()
    spans: list[tuple[int, int]] = []
    for match in _DIGIT_NUMBER_RE.finditer(text):
        dollar, whole, fraction, suffix, scale_word, unit = match.groups()
        value = float(whole.replace(",", "") + (f".{fraction}" if fraction else ""))
        if suffix:
            value *= _SUFFIX_SCALES[suffix.lower()]
        if scale_word:
            value *= _SCALES[scale_word.lower()]
        mark = ""
        if unit:
            mark = "x" if unit.lower() == "x" else "%"
        claims.add(f"{'$' if dollar else ''}{_fmt(value)}{mark}")
        spans.append(match.span())
    for match in _WORD_NUMBER_RE.finditer(text):
        if any(start <= match.start() < end for start, end in spans):
            continue
        word_value = _word_value(match.group(0))
        if word_value is None:
            continue
        tail = text[match.end() : match.end() + 12].lower()
        mark = "%" if re.match(r"\s*(?:%|percent|per\s?cent)", tail) else ""
        claims.add(f"{_fmt(word_value)}{mark}")
    for match in _MULTIPLIER_RE.finditer(text):
        double, triple, quadruple, half, fold = match.groups()
        if double:
            claims.add("2x")
        elif triple:
            claims.add("3x")
        elif quadruple:
            claims.add("4x")
        elif half:
            claims.add("0.5x")
        elif fold:
            prefix = fold.lower()
            factor = _UNITS.get(prefix) or (int(prefix) if prefix.isdigit() else None)
            claims.add(f"{factor}x" if factor else "fold")
    for match in _MAGNITUDE_RE.finditer(text):
        word = match.group(0).lower().split()[-1].rstrip("s")
        claims.add(f"~{word}")
    return claims


def added_quantities(text: str, source: str) -> set[str]:
    """Quantities `text` asserts that `source` does not."""
    return quantity_claims(text) - quantity_claims(source)


# ---- Role and reach ------------------------------------------------------------

# Each family is (pattern a rewrite trips, pattern in the source that licenses it).
# The license is deliberately narrow: "reported to the product lead" names a
# lead, it does not say the candidate led anything.
_OWNERSHIP_FAMILIES: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "led": (
        re.compile(
            r"\b(?:led|leading|headed|heading|spearhead\w*|directed|directing|chaired)\b",
            re.I,
        ),
        re.compile(
            r"\b(?:led|leading|headed|spearhead\w*|directed|team lead|tech lead|"
            r"lead(?:s)?\s+(?:the|a|an)\s)\b",
            re.I,
        ),
    ),
    "managed": (
        re.compile(
            r"\b(?:managed|managing|manages|supervis\w+|oversaw|overseeing|oversees|mentor\w*)\b",
            re.I,
        ),
        re.compile(r"\b(?:managed|managing|supervis\w+|oversaw|overseeing|mentor\w*)\b", re.I),
    ),
    "owned": (
        re.compile(r"\b(?:owned|owning|owns|ownership|sole|single-handedly|solely)\b", re.I),
        re.compile(r"\b(?:owned|owning|owns|ownership|sole|solely|single-handedly)\b", re.I),
    ),
    "architected": (
        re.compile(r"\b(?:architect(?:ed|ing|s)?)\b", re.I),
        re.compile(r"\b(?:architect\w*|designed)\b", re.I),
    ),
    "founded": (
        re.compile(r"\b(?:founded|co-?founded|founding)\b", re.I),
        re.compile(r"\b(?:founded|co-?founded|founding|founder)\b", re.I),
    ),
}

_REACH_NOUNS = (
    r"(?:teams?|regions?|products?|customers?|users?|services?|departments?|"
    r"markets?|business units?|engineers?|flows?|stores?|offices?|clients?|"
    r"applications?|apps|systems?|platforms?|squads?|orgs?)"
)
_SCOPE_RE = re.compile(
    r"\b(?:company|organi[sz]ation|org|enterprise|firm|department)-?wide\b"
    r"|\bacross\s+(?:the\s+)?(?:entire\s+|whole\s+)?(?:company|organi[sz]ation|org|business|enterprise|firm)\b"
    rf"|\bacross\s+(?:all|every)\s+(?:\w+\s+)?{_REACH_NOUNS}\b"
    rf"|\ball\s+(?:of\s+the\s+)?(?:\w+\s+)?{_REACH_NOUNS}\b"
    rf"|\bevery\s+(?:\w+\s+)?{_REACH_NOUNS[:-1]}|regions?)\b"
    r"|\b(?:globally|worldwide|nationwide|global(?:ly)?\s+(?:rollout|scale|launch))\b",
    re.I,
)


def _scope_terms(text: str) -> set[str]:
    return {re.sub(r"\s+", " ", match.group(0).lower()) for match in _SCOPE_RE.finditer(text)}


def role_inflation(text: str, source: str) -> list[str]:
    """Ownership or reach the rewrite claims and the source does not.

    Same shape as `upgrades_status` and `drops_team_credit`: no metric and no
    technology is invented, yet "Wrote SQL reports" becoming "Spearheaded
    company-wide SQL reporting" is the kind of overstatement an interviewer
    asks about first.
    """
    flags: list[str] = []
    for family, (claim, license_) in _OWNERSHIP_FAMILIES.items():
        if claim.search(text) and not license_.search(source):
            flags.append(f"ownership_inflation({family})")
    added_scope = _scope_terms(text) - _scope_terms(source)
    if added_scope and not _SCOPE_RE.search(source):
        flags.append(f"scope_inflation({','.join(sorted(added_scope))})")
    return flags
