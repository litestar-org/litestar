from docs.examples.getting_started import expanded, minimal

from litestar.testing import TestClient


def test_minimal() -> None:
    with TestClient(minimal.app) as client:
        assert client.get("/").text == "Hello, world!"
        assert client.get("/books/1").json() == {"book_id": 1}


def test_expanded() -> None:
    with TestClient(expanded.app) as client:
        res = client.post("/users", json={"first_name": "Ada", "last_name": "Lovelace"})
        assert res.status_code == 201
        user = res.json()

        assert client.get("/users").json() == [user]
        assert client.get(f"/users/{user['id']}").json() == user
        assert client.delete(f"/users/{user['id']}").status_code == 204
        assert client.get(f"/users/{user['id']}").status_code == 404
