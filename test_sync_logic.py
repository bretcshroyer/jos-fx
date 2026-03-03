import logging
from unittest.mock import MagicMock
from grid_db_manager import sync_grid_orders, init_db, get_connection, add_grid_order
from datetime import datetime

# Configure logging
logging.basicConfig(level=logging.INFO)

def test_sync_logic():
    print("Starting sync logic test...")
    init_db()
    
    # Clear DB for clean test
    with get_connection() as conn:
        conn.execute("DELETE FROM grid_orders")
        conn.execute("DELETE FROM oanda_transactions")
        conn.commit()

    # 1. Setup a mock client
    client = MagicMock()
    
    # 2. Add a dummy order to DB
    instrument = "EUR_USD"
    price = 1.1000
    units = 1000
    order_id = "1001"
    add_grid_order(instrument, "LONG", price, units, tp_price=1.1010, order_id=order_id)
    
    # 3. Simulate order being filled in transactions
    # Mock get_transactions to return an ORDER_FILL tx
    client.get_transactions.return_value = [
        {
            "id": "5001",
            "type": "ORDER_FILL",
            "instrument": instrument,
            "units": str(units),
            "price": str(price),
            "orderID": order_id,
            "tradeOpened": {"tradeID": "2001"},
            "time": datetime.now().isoformat()
        }
    ]
    
    # 4. Simulate current OANDA state: Order 1001 is gone, Trade 2001 is active
    client.get_pending_orders.return_value = []
    client.get_open_trades.return_value = [{"id": "2001", "instrument": instrument, "currentUnits": str(units)}]
    
    # 5. Run sync
    print("\nRunning sync_grid_orders...")
    sync_grid_orders(client, instrument)
    
    # 6. Verify DB was updated with Trade ID
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT order_id FROM grid_orders WHERE units = 1000")
        row = cursor.fetchone()
        new_id = row[0]
        print(f"New ID in DB: {new_id}")
        assert new_id == "2001", f"Expected 2001, got {new_id}"

    # 7. Simulate Trade being closed
    client.get_transactions.return_value = [] # No new tx
    client.get_open_trades.return_value = [] # Trade is gone
    
    print("\nRunning sync_grid_orders again (Trade closed)...")
    sync_grid_orders(client, instrument)
    
    # 8. Verify it was marked as 'closed'
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT order_id FROM grid_orders WHERE units = 1000")
        row = cursor.fetchone()
        final_status = row[0]
        print(f"Final status in DB: {final_status}")
        assert final_status == "closed", f"Expected 'closed', got {final_status}"

    print("\nTest passed successfully!")

if __name__ == "__main__":
    test_sync_logic()
