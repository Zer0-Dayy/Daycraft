from pathlib import Path

from daycraft import create_app


def signed_in(config):
    client = create_app(config).test_client()
    client.environ_base["HTTP_X_DAYCRAFT"] = "1"
    setup = Path(config["DATABASE"]).with_name("setup-code.txt")
    body = {"username": "owner", "password": "testing1234"}
    if setup.exists():
        response = client.post("/api/signup", json={**body, "code": setup.read_text().strip()})
    else:
        response = client.post("/api/login", json=body)
    assert response.status_code == 200, response.json
    return client
