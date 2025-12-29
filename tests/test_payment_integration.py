# tests/test_payment_integration.py
import pytest
import sqlite3
from datetime import datetime
from typing import Dict, Tuple


# Mock API endpoints (simulating the eCommerce and payment gateway)
class PaymentService:
    @staticmethod
    def place_order(order_data: Dict) -> Dict:
        """Mock for placing an order - always succeeds"""
        return {
            "status": "order_placed",
            "orderId": order_data["orderId"]
        }

    @staticmethod
    def process_payment(payment_data: Dict) -> Dict:
        """Mock for payment gateway - succeeds if amount <= 100"""
        if payment_data["amount"] <= 100:
            return {
                "status": "payment_success",
                "transactionId": f"txn-{payment_data['orderId']}-{int(datetime.now().timestamp())}"
            }
        else:
            return {
                "status": "payment_failed",
                "error": "Insufficient funds"
            }


# Database fixture (in-memory SQLite)
@pytest.fixture
def db_conn():
    """Creates an in-memory SQLite database for testing"""
    conn = sqlite3.connect(":memory:")
    cursor = conn.cursor()

    # Orders table
    cursor.execute("""
        CREATE TABLE orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT,
            amount REAL,
            currency TEXT,
            status TEXT,
            created_at TEXT
        )
    """)

    # Payments table
    cursor.execute("""
        CREATE TABLE payments (
            transaction_id TEXT PRIMARY KEY,
            order_id TEXT,
            amount REAL,
            status TEXT,
            error_message TEXT,
            created_at TEXT
        )
    """)

    conn.commit()
    yield conn
    conn.close()


def process_order_and_payment(
    order_data: Dict,
    payment_data: Dict,
    db: sqlite3.Connection
) -> Tuple[Dict, Dict]:
    """
    Simulates the full integration flow:
    1. Place an order
    2. Process payment
    3. Store results in the database
    """
    cursor = db.cursor()

    # Step 1: Place order
    order_response = PaymentService.place_order(order_data)

    cursor.execute("""
        INSERT INTO orders (order_id, customer_id, amount, currency, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        order_data["orderId"],
        order_data.get("customerId"),
        order_data["amount"],
        order_data.get("currency", "USD"),
        "PLACED",
        datetime.utcnow().isoformat()
    ))
    db.commit()

    # Step 2: Process payment
    payment_response = PaymentService.process_payment(payment_data)

    if payment_response["status"] == "payment_success":
        cursor.execute("""
            INSERT INTO payments (transaction_id, order_id, amount, status, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            payment_response["transactionId"],
            payment_data["orderId"],
            payment_data["amount"],
            "SUCCESS",
            datetime.utcnow().isoformat()
        ))
    else:
        cursor.execute("""
            INSERT INTO payments (order_id, amount, status, error_message, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            payment_data["orderId"],
            payment_data["amount"],
            "FAILED",
            payment_response.get("error"),
            datetime.utcnow().isoformat()
        ))

    db.commit()

    return order_response, payment_response


def validate_database_consistency(
    db: sqlite3.Connection,
    order_id: str,
    expect_success: bool
) -> None:
    """Validates that data is correctly stored and consistent in the database"""
    cursor = db.cursor()

    # Check order exists
    cursor.execute("SELECT status FROM orders WHERE order_id = ?", (order_id,))
    order = cursor.fetchone()
    assert order is not None, f"Order {order_id} not found in database"
    assert order[0] == "PLACED", f"Expected order status 'PLACED', got '{order[0]}'"

    # Check payment record
    cursor.execute("""
        SELECT status, error_message
        FROM payments
        WHERE order_id = ?
    """, (order_id,))
    payment = cursor.fetchone()

    assert payment is not None, f"No payment record found for order {order_id}"

    if expect_success:
        assert payment[0] == "SUCCESS", f"Expected payment success, got '{payment[0]}'"
        assert payment[1] is None, "Error message should be empty for successful payment"
    else:
        assert payment[0] == "FAILED", f"Expected payment failed, got '{payment[0]}'"
        assert payment[1] == "Insufficient funds", f"Unexpected error message: {payment[1]}"


# ────────────────────────────────────────────────────────────────
# Integration Tests
# ────────────────────────────────────────────────────────────────

@pytest.mark.integration
def test_successful_payment_flow(db_conn):
    """Test the happy path: order + successful payment"""
    order_data = {
        "orderId": "ORD-SUCCESS-001",
        "customerId": "CUST-12345",
        "amount": 89.99,
        "currency": "USD"
    }

    payment_data = {
        "orderId": order_data["orderId"],
        "amount": order_data["amount"]
    }

    order_resp, payment_resp = process_order_and_payment(order_data, payment_data, db_conn)

    assert order_resp["status"] == "order_placed"
    assert payment_resp["status"] == "payment_success"
    assert "transactionId" in payment_resp

    validate_database_consistency(db_conn, order_data["orderId"], expect_success=True)


@pytest.mark.integration
def test_failed_payment_insufficient_funds(db_conn):
    """Test the failure case: order placed but payment rejected"""
    order_data = {
        "orderId": "ORD-FAIL-001",
        "customerId": "CUST-99999",
        "amount": 249.50,
        "currency": "USD"
    }

    payment_data = {
        "orderId": order_data["orderId"],
        "amount": order_data["amount"]
    }

    order_resp, payment_resp = process_order_and_payment(order_data, payment_data, db_conn)

    assert order_resp["status"] == "order_placed"
    assert payment_resp["status"] == "payment_failed"
    assert payment_resp["error"] == "Insufficient funds"

    validate_database_consistency(db_conn, order_data["orderId"], expect_success=False)