"""Which provider this process may call, and where its key comes from.

No key literal lives in this package. The caller may hand in a `key_provider` callable, which is
how Sanad keeps the Groq key in a settings row instead of the environment; without one, the module
falls back to the environment names listed here.
"""
import os

# provider -> environment names that may carry the credential, in order of preference
ENV_NAMES = {
    "groq": ("GROQ_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "cloudflare": ("CF_API_TOKEN", "CLOUDFLARE_API_TOKEN"),
}
ACCOUNT_NAMES = {"cloudflare": ("CF_ACCOUNT_ID", "CLOUDFLARE_ACCOUNT_ID")}
# the model id is configuration too: the deployment supplies the id its own working call uses,
# and this module carries no default, because a guessed id fails the key with BAD_REQUEST
MODEL_ENV = {"groq": "AE_GROQ_MODEL", "gemini": "AE_GEMINI_MODEL", "cloudflare": "AE_CF_MODEL"}
# gemini first: groq is the key the live platform grades student answers with, and a deck
# attempt spends most of a day of that quota. The engine goes to gemini unless the deployment
# names another provider (main 2026-12-16 13:54).
# cloudflare first: Workers AI is the one provider nothing else in the product uses, so the
# engine cannot collide with grading (groq) or page explanation (gemini). Then gemini, then groq
# behind its explicit override (main 2026-12-16 15:37).
PREFERENCE = ("cloudflare", "gemini", "groq")
GRADING_KEY_PROVIDER = "groq"


def _grading_key_allowed():
    return (os.environ.get("AE_ALLOW_GRADING_KEY") or "").strip() == "1"


def _from_env(provider):
    for name in ENV_NAMES.get(provider, ()):
        value = os.environ.get(name)
        if value:
            return value
    return None


def _account_from_env():
    for name in ACCOUNT_NAMES["cloudflare"]:
        if os.environ.get(name):
            return os.environ[name]
    return None


def resolve(key_provider=None, want=None):
    """Return (provider, credentials, reason).

    `key_provider` is an optional callable(provider_name) -> key or None. `want` forces a
    provider. `credentials` is a dict of the values the engine needs for that provider.
    """
    order = (want,) if want else PREFERENCE
    refused = []
    for provider in order:
        if provider == GRADING_KEY_PROVIDER and not _grading_key_allowed():
            refused.append("groq is the key that grades student answers on the live platform, so "
                           "the engine does not spend its quota (set AE_ALLOW_GRADING_KEY=1 to "
                           "override, or supply a gemini key)")
            continue
        key = None
        if key_provider is not None:
            try:
                key = key_provider(provider)
            except Exception as exc:                     # a broken callback must not crash a run
                return None, {}, "key_provider(%r) raised %s" % (provider, type(exc).__name__)
        if not key:
            key = _from_env(provider)
        if not key:
            continue
        model = None
        if key_provider is not None:
            try:
                model = key_provider("%s_model" % provider)
            except Exception:
                model = None
        model = (model or os.environ.get(MODEL_ENV[provider]) or "").strip()
        if not model:
            return None, {}, ("%s needs a model id: pass key_provider(%r) or set %s"
                              % (provider, "%s_model" % provider, MODEL_ENV[provider]))
        creds = {"key": key, "model": model}
        if provider == "cloudflare":
            account = None
            if key_provider is not None:
                try:
                    account = key_provider("cloudflare_account_id")
                except Exception:
                    account = None
            creds["account"] = account or _account_from_env()
            if not creds["account"]:
                return None, {}, "cloudflare needs an account id (key_provider('cloudflare_account_id') or CF_ACCOUNT_ID)"
        return provider, creds, "credential for %s supplied by %s" % (
            provider, "the caller" if key_provider is not None else "the environment")
    reason = "no provider credential was supplied by the caller or found in the environment"
    if refused:
        reason += "; " + "; ".join(refused)
    return None, {}, reason


def install(provider, creds):
    """Put the credentials where the engine's provider client reads them, and return a restore fn."""
    saved = {}
    # pin the provider as well: the pipeline's own brief stage asks for a call without naming
    # one, and an unpinned environment sent that call to the keyless route
    saved["AE_PROVIDER"] = os.environ.get("AE_PROVIDER")
    os.environ["AE_PROVIDER"] = provider
    model_var = MODEL_ENV[provider]
    saved[model_var] = os.environ.get(model_var)
    os.environ[model_var] = creds["model"]
    if provider == "groq":
        saved["GROQ_API_KEY"] = os.environ.get("GROQ_API_KEY")
        os.environ["GROQ_API_KEY"] = creds["key"]
    elif provider == "gemini":
        saved["GEMINI_API_KEY"] = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = creds["key"]
    elif provider == "cloudflare":
        saved["CF_API_TOKEN"] = os.environ.get("CF_API_TOKEN")
        saved["CF_ACCOUNT_ID"] = os.environ.get("CF_ACCOUNT_ID")
        os.environ["CF_API_TOKEN"] = creds["key"]
        os.environ["CF_ACCOUNT_ID"] = creds["account"]

    def restore():
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    return restore
