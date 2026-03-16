import sqlite3
import logging
import json
import os
from datetime import datetime

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

import os
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, 'oanda_grid.db')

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
    """Initializes the database and creates tables if they don't exist."""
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
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS oanda_transactions (
                id INTEGER PRIMARY KEY,
                type TEXT NOT NULL,
                instrument TEXT,
                units INTEGER,
                price DECIMAL(10, 5),
                order_id TEXT,
                trade_id TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS grid_activity (
                id TEXT PRIMARY KEY,
                type TEXT NOT NULL,
                instrument TEXT NOT NULL,
                direction TEXT NOT NULL,
                units INTEGER NOT NULL,
                price DECIMAL(10, 5) NOT NULL,
                timestamp TIMESTAMP NOT NULL,
                status TEXT NOT NULL
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS account_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                nav DECIMAL(15, 5),
                balance DECIMAL(15, 5),
                unrealized_pnl DECIMAL(15, 5),
                realized_pnl DECIMAL(15, 5),
                margin_used DECIMAL(15, 5),
                margin_available DECIMAL(15, 5),
                net_positions TEXT
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS monitor_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')
        
        # Initialize monitor status if not present
        cursor.execute("INSERT OR IGNORE INTO monitor_config (key, value) VALUES ('status', 'running')")
        # Check if tp_price column exists (for backward compatibility)
        cursor.execute("PRAGMA table_info(grid_orders)")
        columns = [column[1] for column in cursor.fetchall()]
        if 'tp_price' not in columns:
            logging.info("Adding tp_price column to grid_orders table.")
            cursor.execute("ALTER TABLE grid_orders ADD COLUMN tp_price DECIMAL(10, 5)")
        # Check if direction column exists in grid_activity
        cursor.execute("PRAGMA table_info(grid_activity)")
        columns = [column[1] for column in cursor.fetchall()]
        if 'direction' not in columns:
            logging.info("Adding direction column to grid_activity table.")
            cursor.execute("ALTER TABLE grid_activity ADD COLUMN direction TEXT DEFAULT 'Short'") # Defaulting to Short as a placeholder
            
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

def sync_account_activity(client):
    """Fetches new transactions from OANDA and updates grid_orders if an order was filled."""
    with get_connection() as conn:
        cursor = conn.cursor()
        # Find the last processed transaction ID
        cursor.execute('SELECT MAX(id) FROM oanda_transactions')
        last_id = cursor.fetchone()[0]
        
        try:
            new_transactions = client.get_transactions(since_id=last_id)
            if not new_transactions:
                return

            for tx in new_transactions:
                tx_id = int(tx['id'])
                tx_type = tx['type']
                
                # We only care about ORDER_FILL for matching to grid
                if tx_type == 'ORDER_FILL':
                    instrument = tx.get('instrument')
                    units = int(tx.get('units', 0))
                    price = tx.get('price')
                    order_id = tx.get('orderID')
                    trade_id = tx.get('tradeOpened', {}).get('tradeID')
                    
                    # Log to oanda_transactions
                    cursor.execute('''
                        INSERT OR IGNORE INTO oanda_transactions (id, type, instrument, units, price, order_id, trade_id, timestamp)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (tx_id, tx_type, instrument, units, price, order_id, trade_id, tx.get('time')))
                    
                    # Match to grid_orders
                    # We match by instrument and units. Note: units in grid_orders matches tx's units.
                    cursor.execute('''
                        UPDATE grid_orders 
                        SET order_id = ?, updated_at = ? 
                        WHERE instrument = ? AND units = ? AND order_id != 'closed'
                    ''', (trade_id, datetime.now().isoformat(), instrument, units))
                    
                    if cursor.rowcount > 0:
                        logging.info(f"Matched ORDER_FILL (Tx: {tx_id}) to grid. Updated order_id to trade_id: {trade_id}")
                else:
                    # Just log other transaction types for reference
                    cursor.execute('''
                        INSERT OR IGNORE INTO oanda_transactions (id, type, timestamp)
                        VALUES (?, ?, ?)
                    ''', (tx_id, tx_type, tx.get('time')))
            
            conn.commit()
        except Exception as e:
            logging.error(f"Error syncing account activity: {e}")

def sync_grid_orders(client, instrument, tp_pips=None):
    """
    Examines OANDA pending orders AND open trades, comparing them to the grid_orders in the database.
    1. Syncs account activity (transactions) to catch fills.
    2. Identifies rungs that are no longer active in either Orders or Trades.
    3. Recreates 'closed' orders.
    """
    # 1. Sync activity first
    sync_account_activity(client)

    # 2. Fetch current OANDA state
    db_orders = get_grid_orders(instrument)
    oanda_orders = client.get_pending_orders(instrument)
    oanda_trades = client.get_open_trades()
    
    # Combined set of active IDs (can be Order IDs or Trade IDs)
    active_oanda_ids = {o['id'] for o in oanda_orders}
    active_oanda_ids.update({t['id'] for t in oanda_trades})
    
    logging.info(f"Syncing grid for {instrument}. DB orders: {len(db_orders)}, OANDA active (Orders+Trades): {len(active_oanda_ids)}")

    # STEP 1: Identify missing rungs and mark as 'closed'
    closed_indices = []
    with get_connection() as conn:
        cursor = conn.cursor()
        for i, db_order in enumerate(db_orders):
            current_id = db_order['order_id']
                        
            # Skip if already closed, not yet placed, or DRY_RUN
            if not current_id or current_id in ('closed', 'DRY_RUN'):
                if current_id in ('closed', None):
                    closed_indices.append(i)
                continue
                
            # If our ID is not in OANDA's active list (Orders or Trades), it was closed/resolved
            if current_id not in active_oanda_ids:
                logging.info(f"Rung {db_order['id']} (ID: {current_id}, Units: {db_order['units']}) missing on OANDA. Marking as 'closed'.")
                cursor.execute('UPDATE grid_orders SET order_id = ?, updated_at = ? WHERE id = ?', 
                             ('closed', datetime.now().isoformat(), db_order['id']))
                db_orders[i]['order_id'] = 'closed'
                closed_indices.append(i)
        conn.commit()

    # STEP 2: Recreate 'closed' orders
    if not closed_indices:
        logging.info("No closed orders to recreate.")
        return

    # Get current market price to determine order type
    prices = client.get_pricing([instrument])
    mid_price = (float(prices[instrument]['bids'][0]['price']) + float(prices[instrument]['asks'][0]['price'])) / 2
    pip_value = get_pip_value(instrument)

    for idx in closed_indices:
        db_order = db_orders[idx]
        units = db_order['units']
        price = db_order['price']
        tp_price = db_order['tp_price']
        
        logging.info(f"Recreating closed order for {instrument} with {units} units (Price: {price:.5f}).")
        
        # If tp_price is missing in DB, calculate it from tp_pips
        if not tp_price and tp_pips is not None:
            is_long = units > 0
            tp_price = round(price + (tp_pips * pip_value) if is_long else price - (tp_pips * pip_value), 5)
            logging.info(f"Calculated TP price: {tp_price:.5f} ({tp_pips} pips)")

        # Determine order type (LIMIT or MARKET_IF_TOUCHED)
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
            logging.info(f"Successfully recreated order at {price:.5f}, new ID: {new_order_id}")
            
            # Update DB with new order_id and calculated tp_price
            if tp_price is not None:
                tp_price = round(float(tp_price), 5)
                
            with get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('UPDATE grid_orders SET order_id = ?, tp_price = ?, updated_at = ? WHERE id = ?', 
                             (new_order_id, tp_price, datetime.now().isoformat(), db_order['id']))
                conn.commit()
        except Exception as e:
            logging.error(f"Failed to recreate order at {price:.5f}: {e}")

def log_account_metrics(client):
    """
    Fetches account summary and logs metrics to the DB.
    """
    try:
        summary = client.get_account_summary()
        
        nav = float(summary.get('NAV', 0))
        balance = float(summary.get('balance', 0))
        unrealized_pnl = float(summary.get('unrealizedPL', 0))
        realized_pnl = float(summary.get('pl', 0))
        margin_used = float(summary.get('marginUsed', 0))
        margin_available = float(summary.get('marginAvailable', 0))
        
        # Positions
        positions = client.get_open_positions()
        net_positions = []
        for p in positions:
            instr = p.get('instrument')
            long_units = int(p.get('long', {}).get('units', 0))
            short_units = int(p.get('short', {}).get('units', 0))
            net = long_units + short_units
            if net != 0:
                net_positions.append({"instrument": instr, "net": net})
        
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO account_metrics (nav, balance, unrealized_pnl, realized_pnl, margin_used, margin_available, net_positions)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (nav, balance, unrealized_pnl, realized_pnl, margin_used, margin_available, json.dumps(net_positions)))
            conn.commit()
        
        logging.info(f"Logged account metrics for {summary.get('id','')}: NAV={nav}, Unrealized PnL={unrealized_pnl}")
        
    except Exception as e:
        logging.error(f"Error logging account metrics: {e}")

if __name__ == "__main__":
    init_db()
