def test_settings_report_whether_google_sign_in_can_work(client, monkeypatch):
    from app import main

    monkeypatch.setattr(main.settings, "google_client_id", "")
    assert client.get("/settings").json()["google_sign_in"] is False

    monkeypatch.setattr(main.settings, "google_client_id", "123.apps.googleusercontent.com")
    body = client.get("/settings").json()
    assert body["google_sign_in"] is True
    assert body["currency"]
