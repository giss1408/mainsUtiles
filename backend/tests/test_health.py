def test_healthz_ok(client, db):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_readyz_ok_when_the_database_answers(client, db):
    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "checks": {"db": "ok"}}


def test_readyz_is_503_when_the_database_is_down_and_leaks_nothing(client, db, monkeypatch):
    from django.db.backends.utils import CursorWrapper

    def broken(self, *args, **kwargs):
        raise RuntimeError("password=hunter2 host=10.0.0.5")

    with monkeypatch.context() as broken_db:
        broken_db.setattr(CursorWrapper, "execute", broken)
        r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "checks": {"db": "down"}}
    assert "hunter2" not in r.text


def test_settings_use_postgres(settings):
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"
    assert settings.LANGUAGE_CODE == "fr"
    assert settings.TIME_ZONE == "Africa/Abidjan"
