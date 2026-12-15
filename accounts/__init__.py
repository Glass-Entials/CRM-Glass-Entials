"""GlassEntials Accounts Portal — Independent Flask Application Package.

Keep package initialization completely lazy so importing `accounts.wsgi` (or
`accounts.migrations.env`) runs `load_dotenv(...)` before any application or
extension modules evaluate environment variables.
"""

__all__ = ["create_app"]


def __getattr__(name: str):
    if name == "create_app":
        from accounts.app import create_app

        return create_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
