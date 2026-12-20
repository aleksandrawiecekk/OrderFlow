from datetime import datetime, timedelta

import pytest

import main
import orders
from orders import (
    calculate_order_total,
    cancel_order,
    find_order_by_id,
    get_next_order_id,
    load_orders,
)

def test_finds_existing_order():
    orders = load_orders()

    order = find_order_by_id(orders, "ORD-0001")

    assert order is not None
    assert order["customer_id"] == "CUS-001"


def test_returns_none_for_unknown_order():
    orders = load_orders()

    order = find_order_by_id(orders, "ORD-9999")

    assert order is None


def test_calculates_total_from_items():
    items = [
        {"product_id": "PRD-001", "quantity": 2, "unit_price": 10.50},
        {"product_id": "PRD-002", "quantity": 1, "unit_price": 5.25},
    ]

    assert calculate_order_total(items) == 26.25


def test_generates_next_order_id():
    orders = [{"id": "ORD-0003"}, {"id": "ORD-0011"}]

    assert get_next_order_id(orders) == "ORD-0012"


def make_order(status, minutes_ago=0):
    """Tworzy przykładowe zamówienie do testów anulowania."""
    created_at = datetime(2026, 12, 12, 12, 0, 0) - timedelta(
        minutes=minutes_ago
    )

    return {
        "id": "ORD-TEST",
        "status": status,
        "created_at": created_at.isoformat(timespec="seconds"),
        "payment_method": "CARD",
        "delivery_method": "COURIER",
        "customer_id": "CUS-001",
        "items": [],
        "total": 100.00,
    }


def test_cancels_new_order():
    order = make_order("NEW")

    cancel_order(order)

    assert order["status"] == "CANCELLED"


def test_cancels_processing_order_at_15_minutes(monkeypatch):
    order = make_order("PROCESSING", minutes_ago=15)
    now = datetime.fromisoformat(order["created_at"]) + timedelta(minutes=15)
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)

    cancel_order(order)

    assert order["status"] == "CANCELLED"


def test_rejects_processing_order_after_15_minutes(monkeypatch):
    order = make_order("PROCESSING", minutes_ago=15)
    now = datetime.fromisoformat(order["created_at"]) + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)

    with pytest.raises(ValueError):
        cancel_order(order)

    assert order["status"] == "PROCESSING"


def test_cancels_paid_order_at_30_minutes(monkeypatch):
    order = make_order("PAID", minutes_ago=30)
    now = datetime.fromisoformat(order["created_at"]) + timedelta(minutes=30)
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)

    cancel_order(order)

    assert order["status"] == "CANCELLED"


def test_rejects_paid_order_after_30_minutes(monkeypatch):
    order = make_order("PAID", minutes_ago=30)
    now = datetime.fromisoformat(order["created_at"]) + timedelta(minutes=30, seconds=1)
    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)

    with pytest.raises(ValueError):
        cancel_order(order)

    assert order["status"] == "PAID"


@pytest.mark.parametrize("status", ["SHIPPED", "DELIVERED", "CANCELLED"])
def test_rejects_cancellation_for_ineligible_statuses(status):
    order = make_order(status)

    with pytest.raises(ValueError):
        cancel_order(order)

    assert order["status"] == status

def test_cancellation_preserves_order_data():
    order = make_order("NEW")
    original_data = order.copy()

    cancel_order(order)

    assert order["status"] == "CANCELLED"

    for key, value in original_data.items():
        if key != "status":
            assert order[key] == value

def test_rejects_order_with_invalid_created_at():
    order = make_order("PROCESSING")
    order["created_at"] = "nieprawidlowa-data"

    with pytest.raises(ValueError, match="Nieprawidłowa data utworzenia"):
        cancel_order(order)

    assert order["status"] == "PROCESSING"

def test_rejects_order_with_invalid_created_at():
    order = make_order("PROCESSING")
    order["created_at"] = "nieprawidlowa-data"

    with pytest.raises(ValueError, match="Nieprawidłowa data utworzenia"):
        cancel_order(order)

    assert order["status"] == "PROCESSING"


def test_rejects_order_without_created_at():
    order = make_order("PROCESSING")
    del order["created_at"]

    with pytest.raises(ValueError, match="Nieprawidłowa data utworzenia"):
        cancel_order(order)

    assert order["status"] == "PROCESSING"


def test_rejects_order_with_future_created_at(monkeypatch):
    order = make_order("PROCESSING")
    now = datetime(2026, 12, 12, 12, 0, 0)
    future_time = now + timedelta(minutes=5)

    monkeypatch.setattr(orders, "get_current_datetime", lambda: now)
    order["created_at"] = future_time.isoformat(timespec="seconds")

    with pytest.raises(ValueError, match="Data utworzenia zamówienia jest nieprawidłowa"):
        cancel_order(order)

    assert order["status"] == "PROCESSING"


def test_rejects_unknown_order_status():
    order = make_order("INVALID")

    with pytest.raises(ValueError, match="Nieznany status zamówienia"):
        cancel_order(order)

    assert order["status"] == "INVALID"


def test_declining_cancellation_does_not_change_order_or_save(monkeypatch):
    order = make_order("NEW")
    order["id"] = "ORD-0001"
    original_data = order.copy()
    orders_list = [order]

    monkeypatch.setattr(main, "load_orders", lambda: orders_list)
    monkeypatch.setattr(main, "find_order_by_id", lambda orders, order_id: order)

    save_calls = []
    monkeypatch.setattr(
        main,
        "save_orders",
        lambda orders: save_calls.append(orders)
    )

    answers = iter(["ORD-0001", "N", ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))

    main.handle_order_cancellation()

    assert order == original_data
    assert save_calls == []


@pytest.mark.parametrize(
    ("payment_method", "refund_message_expected"),
    [
        ("CARD", True),
        ("TRANSFER", True),
        ("CASH_ON_DELIVERY", False),
    ],
)
def test_refund_message_depends_on_payment_method(
    monkeypatch,
    capsys,
    payment_method,
    refund_message_expected,
):
    order = make_order("NEW")
    order["id"] = "ORD-0001"
    order["payment_method"] = payment_method
    orders_list = [order]

    monkeypatch.setattr(main, "load_orders", lambda: orders_list)
    monkeypatch.setattr(main, "find_order_by_id", lambda orders, order_id: order)
    monkeypatch.setattr(main, "save_orders", lambda orders: None)

    def fake_cancel_order(order):
        order["status"] = "CANCELLED"

    monkeypatch.setattr(main, "cancel_order", fake_cancel_order)

    answers = iter(["ORD-0001", "T"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))

    main.handle_order_cancellation()

    output = capsys.readouterr().out

    assert order["status"] == "CANCELLED"

    if refund_message_expected:
        assert "Zwrot środków należy wykonać ręcznie" in output
    else:
        assert "Zwrot środków należy wykonać ręcznie" not in output




    