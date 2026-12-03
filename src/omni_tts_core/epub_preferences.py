"""Upgrade the former EPUB Han default once, while keeping later user choices."""

HAN_DEFAULT_REVISION_KEY = "epub_han_default_revision"
HAN_DEFAULT_REVISION = 1


def migrate_epub_han_preferences(preferences: dict) -> dict:
    result = dict(preferences)
    if result.get(HAN_DEFAULT_REVISION_KEY) == HAN_DEFAULT_REVISION:
        return result
    options = dict(result.get("epub_options") or {})
    content = dict(options.get("content") or {})
    if content.get("han_mode", "prefer_vietnamese") == "prefer_vietnamese":
        content["han_mode"] = "skip"
    options["content"] = content
    result["epub_options"] = options
    result[HAN_DEFAULT_REVISION_KEY] = HAN_DEFAULT_REVISION
    return result
