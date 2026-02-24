import sys
from unittest.mock import MagicMock
import grid_db_manager
import logging

# Setup logging to see what's happening
logging.basicConfig(level=logging.INFO)

def test_sync_tp():
    # 1. Setup Mock Client
    client = MagicMock()
    
    # Mock get_pending_orders (return empty to trigger recreation)
    client.get_pending_orders.return_value = []
    
    # Mock get_pricing
    client.get_pricing.return_value = {
        'EUR_USD': {
            'bids': [{'price': '1.1800'}],
            'asks': [{'price': '1.1802'}]
        }
    }
    
    # Mock create_order
    client.create_order.return_value = {
        'orderCreateTransaction': {'id': 'MOCK_ORDER_ID'}
    }
    
    # 2. Setup DB with an order that has no tp_price
    grid_db_manager.init_db()
    
    # Clear existing data for test
    with grid_db_manager.get_connection() as conn:
        conn.execute("DELETE FROM grid_orders WHERE instrument = 'EUR_USD'")
    
    # Add a test order with units=1000 (LONG), price=1.1810, tp_price=None
    grid_db_manager.add_grid_order("EUR_USD", "LONG", 1.1810, 1000, tp_price=None, order_id=None)
    
    # 3. Call sync_grid_orders with tp_pips=10
    print("\n--- Running sync_grid_orders ---")
    grid_db_manager.sync_grid_orders(client, "EUR_USD", tp_pips=10)
    
    # 4. Verify create_order call
    # For EUR_USD LONG at 1.1810, TP 10 pips should be 1.1820
    # Price is 1.1810, Mid is 1.1801 -> Price > Mid -> STOP order
    args, kwargs = client.create_order.call_args
    order_data = args[0]
    
    print(f"Order Type: {order_data['order']['type']}")
    print(f"Order Price: {order_data['order']['price']}")
    print(f"Order TP: {order_data['order']['takeProfitOnFill']['price']}")
    
    assert order_data['order']['takeProfitOnFill']['price'] == '1.18200'
    print("Verification: TakeProfit price is correct!")

    # 5. Verify DB Update
    orders = grid_db_manager.get_grid_orders("EUR_USD")
    order = orders[0]
    print(f"DB Order_ID: {order['order_id']}")
    print(f"DB TP_Price: {order['tp_price']}")
    
    assert order['order_id'] == 'MOCK_ORDER_ID'
    assert order['tp_price'] == 1.1820
    print("Verification: Database updated correctly!")

if __name__ == "__main__":
    try:
        test_sync_tp()
        print("\nALL TESTS PASSED!")
    except Exception as e:
        print(f"\nTEST FAILED: {e}")
        sys.exit(1)
