import asyncio
import hashlib
import inspect
import json
import re
from datetime import datetime
from typing import Any, Optional

from app.core.gemini import generate_with_fallback
from app.models.quiz_cache import QuizCache
from app.models.resume_analysis import ResumeAnalysis

_SKILL_DEFINITIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "Python": ("Programming Languages", ("Python", "Python 3")),
    "JavaScript": ("Programming Languages", ("JavaScript", "JS", "ECMAScript")),
    "TypeScript": ("Programming Languages", ("TypeScript", "TS")),
    "Java": ("Programming Languages", ("Java",)),
    "Go": ("Programming Languages", ("Go", "Golang")),
    "Rust": ("Programming Languages", ("Rust",)),
    "C++": ("Programming Languages", ("C++",)),
    "C#": ("Programming Languages", ("C#", "C Sharp")),
    "Ruby": ("Programming Languages", ("Ruby",)),
    "PHP": ("Programming Languages", ("PHP",)),
    "Swift": ("Programming Languages", ("Swift",)),
    "Kotlin": ("Programming Languages", ("Kotlin",)),
    "SQL": ("Programming Languages", ("SQL",)),
    "R": ("Programming Languages", ("R",)),
    "HTML": ("Frontend Technologies", ("HTML", "HTML5")),
    "CSS": ("Frontend Technologies", ("CSS", "CSS3")),
    "React": ("Frontend Technologies", ("React", "React.js", "ReactJS", "React JS")),
    "Angular": ("Frontend Technologies", ("Angular", "AngularJS")),
    "Vue.js": ("Frontend Technologies", ("Vue.js", "Vue", "VueJS")),
    "Next.js": ("Frontend Technologies", ("Next.js", "NextJS")),
    "Tailwind CSS": ("Frontend Technologies", ("Tailwind CSS", "TailwindCSS")),
    "Bootstrap": ("Frontend Technologies", ("Bootstrap",)),
    "jQuery": ("Frontend Technologies", ("jQuery",)),
    "Django": ("Backend Technologies", ("Django",)),
    "Flask": ("Backend Technologies", ("Flask",)),
    "FastAPI": ("Backend Technologies", ("FastAPI", "Fast API")),
    "Node.js": ("Backend Technologies", ("Node.js", "NodeJS", "Node JS")),
    "Express.js": ("Backend Technologies", ("Express.js", "ExpressJS", "Express")),
    "Spring Boot": ("Backend Technologies", ("Spring Boot", "SpringBoot")),
    "Laravel": ("Backend Technologies", ("Laravel",)),
    "Ruby on Rails": ("Backend Technologies", ("Ruby on Rails", "Rails")),
    "ASP.NET": ("Backend Technologies", ("ASP.NET", "ASP.NET Core")),
    "REST APIs": ("Backend Technologies", ("REST API", "REST APIs", "RESTful API", "RESTful APIs")),
    "GraphQL": ("Backend Technologies", ("GraphQL",)),
    "MySQL": ("Databases", ("MySQL",)),
    "PostgreSQL": ("Databases", ("PostgreSQL", "Postgres")),
    "MongoDB": ("Databases", ("MongoDB", "Mongo DB")),
    "SQLite": ("Databases", ("SQLite",)),
    "Redis": ("Databases", ("Redis",)),
    "Oracle": ("Databases", ("Oracle", "Oracle DB")),
    "SQL Server": ("Databases", ("SQL Server", "MSSQL")),
    "DynamoDB": ("Databases", ("DynamoDB", "Dynamo DB")),
    "AWS": ("Cloud Platforms", ("AWS", "Amazon Web Services")),
    "Azure": ("Cloud Platforms", ("Azure", "Microsoft Azure")),
    "Google Cloud": ("Cloud Platforms", ("Google Cloud", "Google Cloud Platform", "GCP")),
    "Heroku": ("Cloud Platforms", ("Heroku",)),
    "Vercel": ("Cloud Platforms", ("Vercel",)),
    "Netlify": ("Cloud Platforms", ("Netlify",)),
    "Cloudflare": ("Cloud Platforms", ("Cloudflare",)),
    "Docker": ("DevOps Tools", ("Docker",)),
    "Kubernetes": ("DevOps Tools", ("Kubernetes", "K8s")),
    "Jenkins": ("DevOps Tools", ("Jenkins",)),
    "GitHub Actions": ("DevOps Tools", ("GitHub Actions",)),
    "GitLab CI": ("DevOps Tools", ("GitLab CI", "GitLab CI/CD")),
    "Terraform": ("DevOps Tools", ("Terraform",)),
    "Ansible": ("DevOps Tools", ("Ansible",)),
    "Nginx": ("DevOps Tools", ("Nginx",)),
    "CI/CD": ("DevOps Tools", ("CI/CD", "Continuous Integration", "Continuous Delivery")),
    "Git": ("Software Development Tools", ("Git",)),
    "GitHub": ("Software Development Tools", ("GitHub",)),
    "GitLab": ("Software Development Tools", ("GitLab",)),
    "Jira": ("Software Development Tools", ("Jira",)),
    "Figma": ("Software Development Tools", ("Figma",)),
    "Postman": ("Software Development Tools", ("Postman",)),
    "VS Code": ("Software Development Tools", ("VS Code", "Visual Studio Code")),
    "IntelliJ IDEA": ("Software Development Tools", ("IntelliJ IDEA", "IntelliJ")),
    "Eclipse": ("Software Development Tools", ("Eclipse",)),
    "Data Structures": ("Technical Concepts", ("Data Structures",)),
    "Algorithms": ("Technical Concepts", ("Algorithms", "Algorithm Design")),
    "Object-Oriented Programming": ("Technical Concepts", ("Object-Oriented Programming", "OOP")),
    "Microservices": ("Technical Concepts", ("Microservices", "Microservices Architecture")),
    "Machine Learning": ("Technical Concepts", ("Machine Learning", "ML")),
    "Deep Learning": ("Technical Concepts", ("Deep Learning",)),
    "Natural Language Processing": ("Technical Concepts", ("Natural Language Processing", "NLP")),
    "Computer Networks": ("Technical Concepts", ("Computer Networks", "Networking")),
    "Operating Systems": ("Technical Concepts", ("Operating Systems",)),
    "DBMS": ("Technical Concepts", ("DBMS", "Database Management Systems")),
    "Agile": ("Technical Concepts", ("Agile",)),
    "Scrum": ("Technical Concepts", ("Scrum",)),
    "SDLC": ("Technical Concepts", ("SDLC", "Software Development Life Cycle")),
    "Unit Testing": ("Technical Concepts", ("Unit Testing", "Unit Tests")),
    "Test-Driven Development": ("Technical Concepts", ("Test-Driven Development", "TDD")),
    "Authentication": ("Technical Concepts", ("Authentication",)),
    "Authorization": ("Technical Concepts", ("Authorization",)),
    "JWT": ("Technical Concepts", ("JWT", "JSON Web Token")),
    "OAuth": ("Technical Concepts", ("OAuth", "OAuth 2.0")),
    "WebSockets": ("Technical Concepts", ("WebSockets", "WebSocket")),
    "Caching": ("Technical Concepts", ("Caching",)),
    "Responsive Design": ("Technical Concepts", ("Responsive Design",)),
    "Accessibility": ("Technical Concepts", ("Accessibility", "a11y")),
    "Communication": ("Soft Skills", ("Communication", "Communication Skills")),
    "Teamwork": ("Soft Skills", ("Teamwork", "Team Work")),
    "Collaboration": ("Soft Skills", ("Collaboration",)),
    "Leadership": ("Soft Skills", ("Leadership",)),
    "Problem Solving": ("Soft Skills", ("Problem Solving",)),
    "Time Management": ("Soft Skills", ("Time Management",)),
    "Adaptability": ("Soft Skills", ("Adaptability",)),
    "Critical Thinking": ("Soft Skills", ("Critical Thinking",)),
    "Mentoring": ("Soft Skills", ("Mentoring", "Mentorship")),
    "Presentation": ("Soft Skills", ("Presentation", "Presentation Skills")),
}

_SKILL_ALIASES: dict[str, str] = {}
_SKILL_PATTERNS: dict[str, list[re.Pattern[str]]] = {}
for _canonical, (_category, _aliases) in _SKILL_DEFINITIONS.items():
    _all_aliases = tuple(dict.fromkeys((_canonical, *_aliases)))
    for _alias in _all_aliases:
        _SKILL_ALIASES[_alias.casefold()] = _canonical
    _SKILL_PATTERNS[_canonical] = [
        re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.I) for alias in _all_aliases
    ]

_RESUME_LOCKS: dict[str, asyncio.Lock] = {}

SKILL_EXTRACTION_SCHEMA = """{
  "skills": [
    {
      "name": "canonical skill name",
      "category": "one of the allowed categories",
      "evidence": "verbatim snippet from the resume that contains the skill"
    }
  ]
}"""

SKILL_EXTRACTION_PROMPT = """You extract skills from ONE uploaded resume. The resume text below is the only source of truth.

Rules:
- Return only skills explicitly mentioned or directly supported by the resume text.
- Never infer a skill from a job title, a related technology, popular stacks, or general AI knowledge.
- Never add a skill unless the evidence snippet is a verbatim substring of the resume text and contains the skill.
- Use the canonical spelling when possible. Soft skills are allowed only when the resume explicitly mentions them.
- If no skill is supported, return an empty skills list.
- Preserve the order in which skills first appear in the resume.

Allowed categories:
Programming Languages, Frontend Technologies, Backend Technologies, Frameworks, Databases, Cloud Platforms, DevOps Tools, Software Development Tools, Technical Concepts, Soft Skills

Output ONLY valid JSON matching this schema:
{schema}

Resume text:
---
{resume_text}
---"""

FEEDBACK_SCHEMA = """{
  "summary": "string",
  "skill_gaps": ["string"],
  "recommended_skills_to_learn": [
    {"skill": "string", "reason": "string"}
  ],
  "resume_feedback": {
    "strengths": ["string"],
    "weaknesses": ["string"],
    "formatting_suggestions": ["string"],
    "missing_sections": ["string"],
    "improvement_tips": ["string"]
  }
}"""

FEEDBACK_PROMPT = """You write constructive resume feedback for ONE uploaded resume. The resume text is the only source of truth for strengths and weaknesses.

Detected resume skills (already validated against the resume):
{detected_skills}

Rules:
- Do not list any detected skill as a skill gap or recommended skill.
- summary must describe only what is visible in the resume.
- skill_gaps and recommended_skills_to_learn are suggestions, not detected skills.
- Keep all arrays concise and specific. Use empty arrays when unsupported.
- Output ONLY valid JSON matching this schema:
{schema}

Resume text:
---
{resume_text}
---"""


def resume_lock(user_id: Any) -> asyncio.Lock:
    return _RESUME_LOCKS.setdefault(str(user_id), asyncio.Lock())


def hash_resume_content(content: bytes | bytearray) -> str:
    return hashlib.sha256(bytes(content)).hexdigest()


def _collapse(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _parse_json_response(raw: Any) -> Optional[dict]:
    if raw is None:
        return None
    text = str(getattr(raw, "text", raw)).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    text = text.strip()
    try:
        payload = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


async def _call_json(prompt: str) -> Optional[dict]:
    try:
        result = await asyncio.to_thread(
            generate_with_fallback,
            prompt,
            generation_config={"temperature": 0.0},
        )
        if inspect.isawaitable(result):
            result = await result
        return _parse_json_response(result)
    except Exception:
        return None


def normalize_skill_name(value: Any) -> str:
    cleaned = _collapse(value)
    if not cleaned:
        return ""
    key = cleaned.casefold()
    if key in _SKILL_ALIASES:
        return _SKILL_ALIASES[key]
    for alias, canonical in sorted(_SKILL_ALIASES.items(), key=lambda item: -len(item[0])):
        if len(alias) >= 3 and alias in key:
            return canonical
    return cleaned


def _evidence_window(text: str, match: re.Match[str]) -> str:
    start = max(0, match.start() - 100)
    end = min(len(text), match.end() + 180)
    snippet = _collapse(text[start:end])
    if len(snippet) <= 240:
        return snippet
    offset = min(100, max(0, match.start() - start))
    return snippet[max(0, offset - 60):offset + 180].strip()


def _first_skill_match(text: str, canonical: str) -> Optional[tuple[int, re.Match[str]]]:
    best: Optional[tuple[int, re.Match[str]]] = None
    for pattern in _SKILL_PATTERNS.get(canonical, []):
        match = pattern.search(text)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), match)
    return best


def _evidence_supports_skill(evidence: str, canonical: str, resume_text: str) -> bool:
    snippet = _collapse(evidence)
    if not snippet:
        return False
    if not any(pattern.search(snippet) for pattern in _SKILL_PATTERNS.get(canonical, [])):
        return False
    return snippet.casefold() in _collapse(resume_text).casefold()


def extract_detected_skills(resume_text: str, ai_payload: Optional[dict] = None) -> list[dict]:
    text = str(resume_text or "")
    found: dict[str, tuple[int, str]] = {}
    for canonical in _SKILL_DEFINITIONS:
        match_info = _first_skill_match(text, canonical)
        if match_info:
            position, match = match_info
            found[canonical] = (position, _evidence_window(text, match))

    if isinstance(ai_payload, dict):
        items = ai_payload.get("skills")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                canonical = normalize_skill_name(item.get("name"))
                if canonical not in _SKILL_DEFINITIONS:
                    continue
                evidence = _collapse(item.get("evidence"))
                if not _evidence_supports_skill(evidence, canonical, text):
                    continue
                if canonical not in found:
                    match_info = _first_skill_match(text, canonical)
                    position = match_info[0] if match_info else len(text)
                    found[canonical] = (position, evidence)

    ordered = sorted(found.items(), key=lambda entry: (entry[1][0], entry[0].casefold()))
    return [
        {
            "name": canonical,
            "category": _SKILL_DEFINITIONS[canonical][0],
            "evidence": evidence,
        }
        for canonical, (_position, evidence) in ordered
    ]


def _string_list(value: Any, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        cleaned = _collapse(item)
        if cleaned and cleaned not in result:
            result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def normalize_feedback(payload: Optional[dict], detected_names: list[str]) -> dict:
    data = payload if isinstance(payload, dict) else {}
    detected_keys = {name.casefold() for name in detected_names}
    gaps = [item for item in _string_list(data.get("skill_gaps"), 8) if item.casefold() not in detected_keys]

    recommendations: list[dict] = []
    raw_recommendations = data.get("recommended_skills_to_learn")
    if isinstance(raw_recommendations, list):
        for item in raw_recommendations:
            if not isinstance(item, dict):
                continue
            skill = _collapse(item.get("skill"))
            reason = _collapse(item.get("reason"))
            if not skill or skill.casefold() in detected_keys:
                continue
            recommendations.append({"skill": skill, "reason": reason})

    raw_feedback = data.get("resume_feedback")
    feedback = raw_feedback if isinstance(raw_feedback, dict) else {}
    return {
        "summary": _collapse(data.get("summary")),
        "skill_gaps": gaps,
        "recommended_skills_to_learn": recommendations[:8],
        "resume_feedback": {
            "strengths": _string_list(feedback.get("strengths"), 5),
            "weaknesses": _string_list(feedback.get("weaknesses"), 5),
            "formatting_suggestions": _string_list(feedback.get("formatting_suggestions"), 5),
            "missing_sections": _string_list(feedback.get("missing_sections"), 5),
            "improvement_tips": _string_list(feedback.get("improvement_tips"), 8),
        },
    }


async def build_analysis(resume_text: str, resume_filename: str = "") -> dict:
    bounded_text = str(resume_text or "")[:15000]
    skill_payload = await _call_json(
        SKILL_EXTRACTION_PROMPT.format(schema=SKILL_EXTRACTION_SCHEMA, resume_text=bounded_text)
    )
    detected = extract_detected_skills(bounded_text, skill_payload)
    detected_names = [item["name"] for item in detected]
    feedback_payload = await _call_json(
        FEEDBACK_PROMPT.format(
            schema=FEEDBACK_SCHEMA,
            detected_skills=", ".join(detected_names) or "(none)",
            resume_text=bounded_text,
        )
    )
    feedback = normalize_feedback(feedback_payload, detected_names)
    if not feedback["summary"]:
        source = resume_filename or "the uploaded resume"
        feedback["summary"] = f"Resume content reviewed from {source}."
    return {
        "resume_skills": detected_names,
        "detected_skills": detected,
        "skill_categories": {item["name"]: item["category"] for item in detected},
        "evidence_snippets": {item["name"]: item["evidence"] for item in detected},
        "resume_text_sha256": hashlib.sha256(str(resume_text or "").encode("utf-8")).hexdigest(),
        **feedback,
    }


def attach_resume_identity(
    analysis: Optional[dict],
    *,
    resume_id: str,
    content_hash: str,
    resume_url: str = "",
    resume_filename: str = "",
) -> dict:
    payload = dict(analysis or {})
    payload["resume_id"] = resume_id
    payload["resume_content_hash"] = content_hash
    payload["resume_url"] = resume_url
    payload["resume_filename"] = resume_filename
    return payload


def current_analysis_for_user(user: Any) -> Optional[dict]:
    analysis = getattr(user, "resume_analysis", None)
    if not isinstance(analysis, dict):
        return None
    content_hash = getattr(user, "resume_content_hash", None)
    resume_id = getattr(user, "resume_id", None)
    if content_hash and analysis.get("resume_content_hash") not in (None, content_hash):
        return None
    if resume_id and analysis.get("resume_id") not in (None, resume_id):
        return None
    return analysis


async def clear_resume_derived_caches(user: Any) -> None:
    await QuizCache.find(QuizCache.user_id == str(getattr(user, "id", ""))).delete()
    user.cached_recommendations = None
    user.recommendations_updated_at = None
    user.cached_matches = None
    user.cached_matches_updated_at = None
    user.cached_matches_signature = None
    user.cached_matches_inputs_hash = None


async def find_analysis_by_hash(user_id: Any, content_hash: str) -> Optional[ResumeAnalysis]:
    return await ResumeAnalysis.find_one(
        ResumeAnalysis.user_id == str(user_id),
        ResumeAnalysis.resume_content_hash == content_hash,
    )


async def upsert_analysis(
    *,
    user_id: Any,
    resume_id: str,
    content_hash: str,
    resume_filename: str,
    resume_url: str,
    extracted_text: str,
    analysis: dict,
) -> ResumeAnalysis:
    payload = dict(analysis)
    payload["resume_id"] = resume_id
    payload["resume_content_hash"] = content_hash
    existing = await find_analysis_by_hash(user_id, content_hash)
    if existing:
        existing.resume_id = resume_id
        existing.resume_filename = resume_filename
        existing.resume_url = resume_url
        existing.extracted_text_ref = resume_url
        existing.extracted_text = extracted_text
        existing.resume_skills = list(payload.get("resume_skills") or [])
        existing.skill_categories = dict(payload.get("skill_categories") or {})
        existing.evidence_snippets = dict(payload.get("evidence_snippets") or {})
        existing.analysis = payload
        existing.updated_at = datetime.utcnow()
        await existing.save()
        return existing

    document = ResumeAnalysis(
        user_id=str(user_id),
        resume_id=resume_id,
        resume_content_hash=content_hash,
        resume_filename=resume_filename,
        resume_url=resume_url,
        extracted_text_ref=resume_url,
        extracted_text=extracted_text,
        resume_skills=list(payload.get("resume_skills") or []),
        skill_categories=dict(payload.get("skill_categories") or {}),
        evidence_snippets=dict(payload.get("evidence_snippets") or {}),
        analysis=payload,
    )
    await document.insert()
    return document
