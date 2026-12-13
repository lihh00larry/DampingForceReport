"""Independent MES workspace; runtime state is not stored in the release tree."""


def init_app(app):
    from .web import bp
    from . import chat, force

    app.register_blueprint(bp)
