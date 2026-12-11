from decimal import Decimal

import pytest


@pytest.fixture
def unit_id(user_client):
    response = user_client.post("/api/units", json={"name": "Килограмм", "short_name": "кг"})
    return response.json()["id"]


def test_create_material(user_client, unit_id):
    response = user_client.post("/api/materials", json={"name": "Цемент М500", "unit_id": unit_id})
    assert response.status_code == 201
    body = response.json()
    assert body["unit"]["short_name"] == "кг"
    assert Decimal(body["stock"]) == 0


def test_new_material_has_zero_stock_even_if_sent(user_client, unit_id):
    response = user_client.post(
        "/api/materials", json={"name": "Песок", "unit_id": unit_id, "stock": 100}
    )
    assert response.status_code == 201
    assert Decimal(response.json()["stock"]) == 0


def test_material_with_unknown_unit(user_client):
    response = user_client.post("/api/materials", json={"name": "Песок", "unit_id": 999})
    assert response.status_code == 404


def test_duplicate_material(user_client, unit_id):
    user_client.post("/api/materials", json={"name": "Песок", "unit_id": unit_id})
    response = user_client.post("/api/materials", json={"name": "Песок", "unit_id": unit_id})
    assert response.status_code == 409


def test_update_material(user_client, unit_id):
    material_id = user_client.post(
        "/api/materials", json={"name": "Песок", "unit_id": unit_id}
    ).json()["id"]
    response = user_client.put(
        f"/api/materials/{material_id}",
        json={"name": "Песок речной", "unit_id": unit_id, "description": "мытый"},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Песок речной"


def test_delete_material(admin_client):
    unit_id = admin_client.post("/api/units", json={"name": "Метр", "short_name": "м"}).json()["id"]
    material_id = admin_client.post(
        "/api/materials", json={"name": "Кабель", "unit_id": unit_id}
    ).json()["id"]
    assert admin_client.delete(f"/api/materials/{material_id}").status_code == 204
    assert admin_client.get(f"/api/materials/{material_id}").status_code == 404


def test_materials_web_page(user_client, unit_id):
    user_client.post("/materials/new", data={"name": "Гвозди", "unit_id": unit_id})
    page = user_client.get("/materials")
    assert page.status_code == 200
    assert "Гвозди" in page.text


def test_material_summary_requires_login(client):
    assert client.get("/api/materials/summary").status_code == 401


def test_stock_summary_on_home_page_and_api(user_client, unit_id):
    assert user_client.get("/api/materials/summary").json() == {
        "total": 0,
        "without_shortage": 0,
        "needs_order": 0,
    }
    for name, minimum in [("Гвозди", 0), ("Цемент", 5)]:
        response = user_client.post(
            "/api/materials", json={"name": name, "unit_id": unit_id, "min_stock": minimum}
        )
        assert response.status_code == 201

    response = user_client.get("/api/materials/summary")
    assert response.status_code == 200
    assert response.json() == {"total": 2, "without_shortage": 1, "needs_order": 1}
    home = user_client.get("/")
    assert home.status_code == 200
    assert "Сводка остатков" in home.text
    assert "Всего материалов: <b>2</b>" in home.text
    assert "Без дефицита: <b>1</b>" in home.text
    assert 'href="/materials?needs_order=1">К заказу</a>: <b>1</b>' in home.text


def test_materials_web_form_shows_errors(user_client, unit_id):
    response = user_client.post("/materials/new", data={"name": "", "unit_id": ""})
    assert response.status_code == 422
    assert "Поле не может быть пустым" in response.text


def test_material_with_fractional_stock_cannot_be_deleted(admin_client, unit_id):
    material = admin_client.post("/api/materials", json={"name": "Цемент", "unit_id": unit_id})
    supplier = admin_client.post(
        "/api/suppliers", json={"name": "ООО Ромашка", "inn": "7701234567"}
    )
    receipt = admin_client.post(
        "/api/receipts",
        json={
            "supplier_id": supplier.json()["id"],
            "items": [{"material_id": material.json()["id"], "quantity": "0.5", "price": "1"}],
        },
    ).json()
    admin_client.post(f"/api/receipts/{receipt['id']}/post")
    response = admin_client.delete(f"/api/materials/{material.json()['id']}")
    assert response.status_code == 409
    assert response.json()["detail"] == "Нельзя удалить материал, пока он есть на складе"
