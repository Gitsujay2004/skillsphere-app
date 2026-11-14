import logging

import google.generativeai as genai
from app.core.config import settings

logger = logging.getLogger(__name__)

_configured = False

# Ordered fallback models, tried after GEMINI_MODEL.  The first entry is the
# historical default used when GEMINI_MODEL is unset.
_FALLBACK_MODELS = [
    "gemini-3.5-flash",
    "gemini-flash-latest",
]


def _model_candidates() -> list[str]:
    """Candidate models in priority order: GEMINI_MODEL first (when set),
    then the fallbacks, without duplicates."""
    candidates: list[str] = []
    configured = (settings.gemini_model or "").strip()
    if configured:
        candidates.append(configured)
    for model in _FALLBACK_MODELS:
        if model not in candidates:
            candidates.append(model)
    return candidates

_active_model_name: str | None = None


def _ensure_configured():
    global _configured
    if _configured:
        return True
    if not settings.gemini_api_key:
        logger.warning("Gemini API key not configured — AI features disabled")
        return False
    genai.configure(api_key=settings.gemini_api_key)
    _configured = True
    return True


def _resolve_model_name() -> str:
    """Return the first model name from ``_model_candidates()`` that is actually
    available for ``generateContent``.  Results are cached so the network call
    only happens once per process.

    If the API call itself fails (network error, etc.) we fall back to the
    first candidate without crashing.
    """
    global _active_model_name
    if _active_model_name is not None:
        return _active_model_name

    candidates = _model_candidates()

    available_names: set[str] = set()
    try:
        for m in genai.list_models():
            if "generateContent" in m.supported_generation_methods:
                # m.name comes back as "models/gemini-3.5-flash" — strip prefix
                short = m.name.split("/")[-1]
                available_names.add(short)
    except Exception:
        logger.debug("Could not enumerate models via API; will try candidates directly")

    for candidate in candidates:
        if candidate in available_names:
            _active_model_name = candidate
            logger.info("[GEMINI] Resolved active model: %s", candidate)
            return candidate

    # None of the candidates were found in the list — pick the first anyway
    # and let the caller handle a potential 404 at request time.
    _active_model_name = candidates[0]
    logger.warning(
        "[GEMINI] None of the candidate models were found in the API model list. "
        "Falling back to %s.  If this fails at runtime, run list_models.py to "
        "discover currently available models.",
        _active_model_name,
    )
    return _active_model_name


def _get_model() -> genai.GenerativeModel | None:
    """Return a ``GenerativeModel`` instance with fallback-on-NotFound logic.

    If the preferred model raises a ``NotFound`` (404) error on the very first
    generate call, the caller should invoke ``_get_model.retry_model()``
    (handled in ``generate_with_fallback`` below).
    """
    if not _ensure_configured():
        return None
    name = _resolve_model_name()
    return genai.GenerativeModel(name)


def get_gemini_client():
    return _get_model()


def get_gemini_vision_model():
    return _get_model()


def generate_with_fallback(prompt, *, generation_config=None, safety_settings=None):
    """Send *prompt* to the preferred Gemini model.  If a ``NotFound`` error
    is raised (model deprecated), automatically retry once with the next
    candidate from ``_model_candidates()``.

    Returns the response object on success, or re-raises on final failure.
    """
    global _active_model_name

    candidates = _model_candidates()
    for idx, candidate in enumerate(candidates):
        if not _ensure_configured():
            return None
        model = genai.GenerativeModel(candidate)
        try:
            kwargs = {}
            if generation_config is not None:
                kwargs["generation_config"] = generation_config
            if safety_settings is not None:
                kwargs["safety_settings"] = safety_settings
            response = model.generate_content(prompt, **kwargs)
            # Cache the working model for future non-fallback calls
            _active_model_name = candidate
            return response
        except Exception as exc:
            is_notfound = "404" in str(exc) or "NotFound" in type(exc).__name__
            if is_notfound and idx < len(candidates) - 1:
                logger.warning(
                    "[GEMINI] Model %s returned NotFound — retrying with %s",
                    candidate,
                    candidates[idx + 1],
                )
                continue
            raise


def log_available_models():
    """Log every Gemini model that supports ``generateContent``.

    Intended to be called once at application startup so operators can see at a
    glance which models are live and whether the configured model name still
    exists.
    """
    if not _ensure_configured():
        return

    try:
        flash_models: list[str] = []
        all_models: list[str] = []
        for m in genai.list_models():
            if "generateContent" in m.supported_generation_methods:
                short = m.name.split("/")[-1]
                all_models.append(short)
                if "flash" in short.lower():
                    flash_models.append(short)

        logger.info("[STARTUP] Gemini models supporting generateContent: %s", all_models)
        logger.info("[STARTUP] Gemini flash models available: %s", flash_models)

        resolved = _resolve_model_name()
        if resolved in [m.split("/")[-1] for m in all_models] or resolved in all_models:
            logger.info("[STARTUP] Configured model '%s' is AVAILABLE", resolved)
        else:
            logger.warning(
                "[STARTUP] Configured model '%s' was NOT found in available models. "
                "Update GEMINI_MODEL in backend/.env or _FALLBACK_MODELS in "
                "app/core/gemini.py.  Available: %s",
                resolved,
                flash_models or all_models,
            )
    except Exception:
        logger.exception("[STARTUP] Failed to enumerate Gemini models")
