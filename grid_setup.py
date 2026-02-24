import logging
import sys
import json
from oanda_client import OandaClient
import grid_db_manager

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Constants
PIP_VALUES = {
    'EUR_USD': 0.0001,
    'USD_JPY': 0.01,
    'EUR_GBP': 0.0001,
    'EUR_JPY': 0.01
}

DRY_RUN = True  # Set to False to actually place orders
# if there are some orders already live, and orders are manually deleted, this will repopulate the database with the entries needed to recreate 
def get_pip_value(instrument):
    if instrument not in PIP_VALUES:
        logging.error(f"Instrument {instrument} not supported. Supported: {list(PIP_VALUES.keys())}")
        sys.exit(1)
    return PIP_VALUES[instrument]

def setup_grid(instrument, direction, tp_pips, max_spread_pips, grid_min, grid_max, spacing_pips, target_order_size):
    pip_value = get_pip_value(instrument)
    client = OandaClient(config_section='oanda-demo')
    
    # Initialize DB
    grid_db_manager.init_db()

    # 1. Get current pricing and check spread
    prices = client.get_pricing([instrument])
    price_info = prices[instrument]
    bid = float(price_info['bids'][0]['price'])
    ask = float(price_info['asks'][0]['price'])
    mid = (bid + ask) / 2
    spread_pips = (ask - bid) / pip_value

    logging.info(f"Current Price: {mid:.5f} (Bid: {bid:.5f}, Ask: {ask:.5f})")
    logging.info(f"Current Spread: {spread_pips:.2f} pips (Threshold: {max_spread_pips} pips)")

    if spread_pips > max_spread_pips:
        logging.error("Spread exceeds threshold. Aborting grid setup.")
        return

    # 2. Calculate Grid Rungs
    # The requirement is half above, half below the current price.
    # However, we have grid_min and grid_max bounds.
    # Let's generate all possible rungs between min and max based on spacing.
    spacing = spacing_pips * pip_value
    
    # We find the rung closest to the current market price
    # We'll use the mid price as the reference for 'closest'
    center_index = round((mid - grid_min) / spacing)
    center_price = grid_min + (center_index * spacing)
    
    # Generate all rungs from grid_min to grid_max
    rungs = []
    current_rung_price = grid_min
    while current_rung_price <= grid_max:
        rungs.append(current_rung_price)
        current_rung_price += spacing

    # Sort rungs by distance to center_price to assign sizes correctly
    # The requirement: "Set the size of the order closest to the current price equal to 150% of this size"
    # "then moving away from the current rung, one up, one down, reduce the size by 1 unit each time"
    
    # Identify the closest rung (might not be exactly center_price if rounds didn't match)
    closest_rung = min(rungs, key=lambda x: abs(x - mid))
    closest_index = rungs.index(closest_rung)
    
    # Calculate sizes
    order_configs = {} # price -> size
    
    # Order rungs by distance in terms of steps
    # We'll use a simple strategy: expand outwards from the closest_index
    # We use a list of indices in the order they should be processed for sizing
    processing_order = [closest_index]
    left = closest_index - 1
    right = closest_index + 1
    while left >= 0 or right < len(rungs):
        if right < len(rungs):
            processing_order.append(right)
            right += 1
        if left >= 0:
            processing_order.append(left)
            left -= 1
            
    current_size = int(target_order_size * 1.5)
    for idx in processing_order:
        if current_size <= 0:
            logging.warning(f"Order size reached 0 at price {rungs[idx]:.5f}. Skipping further rungs.")
            break
        order_configs[rungs[idx]] = current_size
        current_size -= 1
    
    logging.info(f"Planned {len(order_configs)} orders from {min(order_configs.keys()):.5f} to {max(order_configs.keys()):.5f}")

    # 3. Place Orders
    is_long = direction.upper() == 'LONG'
    
    for price, units in order_configs.items():
        # Determine order type
        # For LONG: market < price -> STOP, market > price -> LIMIT
        # For SHORT: market > price -> STOP, market < price -> LIMIT
        
        # We need to decide if we use 'units' or '-units'
        order_units = units if is_long else -units
        
        # Calculate TP
        tp_price = price + (tp_pips * pip_value) if is_long else price - (tp_pips * pip_value)
        
        order_type = ""
        if is_long:
            order_type = "MARKET_IF_TOUCHED" if price < mid else "STOP"
            if price < mid:
                order_type = "LIMIT"
            else:
                order_type = "STOP"
        else:
            if price > mid:
                order_type = "LIMIT"
            else:
                order_type = "STOP"

        order_data = {
            "order": {
                "type": order_type,
                "instrument": instrument,
                "units": str(order_units),
                "price": f"{price:.5f}",
                "timeInForce": "GTC",
                "positionFill": "DEFAULT",
                "takeProfitOnFill": {"price": f"{tp_price:.5f}"}
            }
        }

        if DRY_RUN:
            logging.info(f"[DRY RUN] Would place {order_type} {direction} {units} units at {price:.5f}, TP: {tp_price:.5f}")
            grid_db_manager.add_grid_order(instrument, direction, price, order_units, tp_price=tp_price, order_id="DRY_RUN")
        else:
            try:
                response = client.create_order(order_data)
                order_id = response.get('orderCreateTransaction', {}).get('id')
                logging.info(f"Placed {order_type} order at {price:.5f}, ID: {order_id}")
                grid_db_manager.add_grid_order(instrument, direction, price, order_units, tp_price=tp_price, order_id=order_id)
            except Exception as e:
                logging.error(f"Failed to place order at {price:.5f}: {e}")

if __name__ == "__main__":
    import os
    
    config_file = 'grid_definition.txt'
    if not os.path.exists(config_file):
        logging.error(f"Configuration file {config_file} not found.")
        sys.exit(1)
        
    with open(config_file, 'r') as f:
        try:
            full_config = json.load(f)
        except Exception as e:
            logging.error(f"Failed to parse {config_file}: {e}")
            sys.exit(1)
            
    # Check if instrument is passed as argument
    if len(sys.argv) > 1:
        instrument = sys.argv[1]
    else:
        print("Available instruments in config:")
        for inst in full_config.keys():
            print(f" - {inst}")
        instrument = input("Enter instrument to setup: ").strip()
        
    if instrument not in full_config:
        logging.error(f"Instrument {instrument} not found in {config_file}")
        sys.exit(1)
        
    config = full_config[instrument]
    
    setup_grid(
        instrument=instrument,
        direction=config['direction'],
        tp_pips=config['target_profit_pips'],
        max_spread_pips=config['max_spread_pips'],
        grid_min=config['grid_min'],
        grid_max=config['grid_max'],
        spacing_pips=config['spacing_pips'],
        target_order_size=config['target_order_size']
    )
