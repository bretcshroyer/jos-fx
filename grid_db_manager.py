import sqlite3
import logging
from datetime import datetime

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

DB_NAME = 'oanda_grid.db'

# Constants for pip calculation (matching grid_setup.py)
PIP_VALUES = {
    'EUR_USD': 0.0001,
    'USD_JPY': 0.01,
    'EUR_GBP': 0.0001,
    'EUR_JPY': 0.01
}

def get_pip_value(instrument):
    if instrument not in PIP_VALUES:
        logging.warning(f"Instrument {instrument} not in PIP_VALUES, defaulting to 0.0001")
        return 0.0001
    return PIP_VALUES[instrument]

def get_connection():
    return sqlite3.connect(DB_NAME)

def init_db():
    """Initializes the database and creates the grid_orders table if it doesn't exist."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS grid_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                instrument TEXT NOT NULL,
                direction TEXT NOT NULL,
                price DECIMAL(10, 5) NOT NULL,
                units INTEGER NOT NULL,
                tp_price DECIMAL(10, 5),
                order_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Check if tp_price column exists (for backward compatibility if user already ran it)
        cursor.execute("PRAGMA table_info(grid_orders)")
        columns = [column[1] for column in cursor.fetchall()]
        if 'tp_price' not in columns:
            logging.info("Adding tp_price column to grid_orders table.")
            cursor.execute("ALTER TABLE grid_orders ADD COLUMN tp_price DECIMAL(10, 5)")
            
        conn.commit()
    logging.info(f"Database {DB_NAME} initialized.")

def add_grid_order(instrument, direction, price, units, tp_price=None, order_id=None):
    """Adds a new grid order record to the database."""
    now = datetime.now().isoformat()
    price = round(float(price), 5)
    if tp_price is not None:
        tp_price = round(float(tp_price), 5)
        
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO grid_orders (instrument, direction, price, units, tp_price, order_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (instrument, direction, price, units, tp_price, order_id, now, now))
        conn.commit()
    logging.info(f"Logged order to DB: {instrument} {direction} {units} units at {price} (TP: {tp_price}), ID: {order_id}")

def get_grid_orders(instrument):
    """Fetches all grid orders for a given instrument from the database."""
    with get_connection() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM grid_orders WHERE instrument = ?', (instrument,))
        return [dict(row) for row in cursor.fetchall()]

def sync_grid_orders(client, instrument, tp_pips=None):
    """
    Examines current OANDA pending orders and compares them to the grid_orders in the database.
    If an order exists in the DB but not on OANDA, it recreates it.
    """
    db_orders = get_grid_orders(instrument)
    oanda_orders = client.get_pending_orders(instrument)
    
    # Map OANDA orders by integer unit size (unit size is unique for each grid rung)
    oanda_units = {int(o['units']): o for o in oanda_orders}
    
    logging.info(f"Syncing grid for {instrument}. DB orders: {len(db_orders)}, OANDA pending: {len(oanda_orders)}")
    
    # Get current market price to determine order type
    prices = client.get_pricing([instrument])
    mid_price = (float(prices[instrument]['bids'][0]['price']) + float(prices[instrument]['asks'][0]['price'])) / 2
    pip_value = get_pip_value(instrument)
    
    for db_order in db_orders:
        units = db_order['units']
        price = db_order['price']
        if units not in oanda_units:
            logging.info(f"Missing order on OANDA for {instrument} with {units} units (Price: {price:.5f}). Recreating...")
            
            # Recreate the order
            units = db_order['units']
            direction = db_order['direction']
            tp_price = db_order['tp_price']
            
            # If tp_price is missing in DB, calculate it from tp_pips
            if not tp_price and tp_pips is not None:
                is_long = units > 0
                tp_price = round(price + (tp_pips * pip_value) if is_long else price - (tp_pips * pip_value), 5)
                logging.info(f"Calculated TP price: {tp_price:.5f} ({tp_pips} pips)")

            # Determine order type (LIMIT or STOP)
            is_long = units > 0
            if is_long:
                order_type = "LIMIT" if price < mid_price else "MARKET_IF_TOUCHED"
            else:
                order_type = "LIMIT" if price > mid_price else "MARKET_IF_TOUCHED"
                
            order_data = {
                "order": {
                    "type": order_type,
                    "instrument": instrument,
                    "units": str(units),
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
                logging.info(f"Successfully recreated order at {price:.4f}, new ID: {new_order_id}")
                
                # Update DB with new order_id and calculated tp_price (rounded to 5 decimals)
                if tp_price is not None:
                    tp_price = round(float(tp_price), 5)
                    
                with get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute('UPDATE grid_orders SET order_id = ?, tp_price = ?, updated_at = ? WHERE id = ?', 
                                 (new_order_id, tp_price, datetime.now().isoformat(), db_order['id']))
                    conn.commit()
            except Exception as e:
                logging.error(f"Failed to recreate order at {price:.4f}: {e}")
        else:
            logging.debug(f"Order for {instrument} with {units} units already exists on OANDA.")

if __name__ == "__main__":
    init_db()
