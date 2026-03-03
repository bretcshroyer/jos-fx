import logging
import sqlite3
from datetime import datetime
from oanda_client import OandaClient
import grid_db_manager

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def get_connection():
    return sqlite3.connect(grid_db_manager.DB_NAME)

def fetch_and_filter_tp_transactions(client, status_label):
    """
    Queries OANDA for the most recent 1000 transactions and filters for Take Profit entries.
    Saves those entries to the grid_activity database table with the given status.
    """
    # Note: Oanda's TransactionList usually works with ID ranges.
    # To get the last 1000, we might need to get the current state and work backwards.
    # However, for simplicity and assuming we want "recent", we can use a large range if we know the current ID.
    
    # Let's get the account summary to find the lastTransactionID
    summary = client.get_account_summary()
    last_tx_id = int(summary.get('lastTransactionID'))
    
    # We want the last 1000, but not going below 1
    start_id = max(1, last_tx_id - 1000)
    
    logging.info(f"Fetching transactions from {start_id} to {last_tx_id}")
    
    # We'll use get_transactions but we might need to handle paging or multiple calls if it's restricted
    # Actually, OandaClient.get_transactions uses TransactionSinceID. 
    # Let's use that.
    
    try:
        transactions = client.get_transactions(since_id=start_id)
        tp_entries = []
        for tx in transactions:
            # Look for ORDER_FILL transactions with reason TAKE_PROFIT_ORDER
            if tx.get('type') == 'ORDER_FILL' and tx.get('reason') == 'TAKE_PROFIT_ORDER':
                units = int(tx.get('units', 0))
                # If TP units < 0 (selling to close), original was Long
                # If TP units > 0 (buying to close), original was Short
                direction = "Long" if units < 0 else "Short"
                
                tp_entries.append({
                    'id': tx.get('id'),
                    'type': 'Take Profit',
                    'market': tx.get('instrument'),
                    'direction': direction,
                    'units': units,
                    'price': tx.get('price'),
                    'timestamp': tx.get('time'),
                    'status': status_label
                })
        
        if not tp_entries:
            logging.info("No Take Profit entries found in the last 1000 transactions.")
            return

        with get_connection() as conn:
            cursor = conn.cursor()
            for entry in tp_entries:
                cursor.execute('''
                    INSERT OR IGNORE INTO grid_activity (id, type, instrument, direction, units, price, timestamp, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (entry['id'], entry['type'], entry['market'], entry['direction'], entry['units'], entry['price'], entry['timestamp'], entry['status']))
            conn.commit()
        
        logging.info(f"Saved {len(tp_entries)} Take Profit entries to database with status '{status_label}'.")
        
    except Exception as e:
        logging.error(f"Error fetching/filtering transactions: {e}")

def get_initial_activity():
    """Queries OANDA and saves Take Profit entries with status 'prior'."""
    client = OandaClient(config_section='oanda-demo')
    fetch_and_filter_tp_transactions(client, 'prior')

def get_live_activity():
    """Queries OANDA and saves Take Profit entries with status 'live'."""
    client = OandaClient(config_section='oanda-demo')
    fetch_and_filter_tp_transactions(client, 'live')

def reload_grid():
    """
    Queries the database for 'live' entries and replaces orders for matching grid_orders.
    Updates statuses and tickets in the database.
    """
    client = OandaClient(config_section='oanda-demo')
    
    with get_connection() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Get all "live" entries from grid_activity
        cursor.execute("SELECT * FROM grid_activity WHERE status = 'live'")
        live_entries = [dict(row) for row in cursor.fetchall()]
        
        if not live_entries:
            logging.info("No 'live' activity entries to process.")
            return

        for activity in live_entries:
            market = activity['instrument']
            # units in grid_activity might be positive absolute values
            abs_units = abs(activity['units'])
            direction = activity['direction'].title()
            is_long = direction == 'Long'
            
            # Signed units for matching and replacement
            units_to_place = abs_units if is_long else -abs_units
            
            # Find matching entry in grid_orders
            cursor.execute('''
                SELECT * FROM grid_orders 
                WHERE instrument = ? AND units = ? 
                ORDER BY updated_at DESC LIMIT 1
            ''', (market, units_to_place))
            
            grid_order = cursor.fetchone()
            if not grid_order:
                logging.warning(f"No matching grid order found for {market} with {units_to_place} units ({direction}).")
                continue
            
            grid_order = dict(grid_order)
            
            # Re-place the order using the same parameters
            price = float(grid_order['price'])
            tp_price = grid_order['tp_price']
            
            # Determine order type
            prices = client.get_pricing([market])
            mid_price = (float(prices[market]['bids'][0]['price']) + float(prices[market]['asks'][0]['price'])) / 2
            
            if is_long:
                order_type = "LIMIT" if price < mid_price else "MARKET_IF_TOUCHED"
            else:
                order_type = "LIMIT" if price > mid_price else "MARKET_IF_TOUCHED"
                
            order_data = {
                "order": {
                    "type": order_type,
                    "instrument": market,
                    "units": str(units_to_place),
                    "price": f"{price:.5f}",
                    "timeInForce": "GTC",
                    "positionFill": "DEFAULT"
                }
            }
            if tp_price:
                order_data["order"]["takeProfitOnFill"] = {"price": f"{tp_price:.5f}"}
                
            try:
                response = client.create_order(order_data)
                new_order_id = response.get('orderCreateTransaction', {}).get('id')
                logging.info(f"Replaced order for {market} at {price:.5f}, new Ticket: {new_order_id}")
                
                # Update grid_activity
                new_status = f"replaced with new ticket # {new_order_id}"
                cursor.execute('''
                    UPDATE grid_activity 
                    SET status = ?, timestamp = ? 
                    WHERE id = ?
                ''', (new_status, datetime.now().isoformat(), activity['id']))
                
                # Update grid_orders
                cursor.execute('''
                    UPDATE grid_orders 
                    SET order_id = ?, updated_at = ? 
                    WHERE id = ?
                ''', (new_order_id, datetime.now().isoformat(), grid_order['id']))
                
                conn.commit()
            except Exception as e:
                logging.error(f"Failed to replace order: {e}")

if __name__ == "__main__":
    #grid_db_manager.init_db()
    # To run the reload cycle:
    #get_initial_activity()  # Run once to seed "prior"
    get_live_activity()     # Run to find new TPs
    reload_grid()           # Run to replace orders
    #pass
